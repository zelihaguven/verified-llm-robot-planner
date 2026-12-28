"""Bir komutu uçtan uca çalıştırır (issue #20).

    komut + sahne -> dil katmanı -> grounding -> doğrulama -> Behavior Tree -> SymbolicWorld

Kullanım (depo kökünden):
    python main.py "Mutfaktaki kırmızı kupayı al, ofisteki masaya bırak" --scene home_office
    python main.py "Kupayı getir" --scene home_office --mode llm_only
    python main.py "..." --scene home_office --llm-mode real      # Gemini, .env'de GEMINI_API_KEY
    (--llm-mode verilmezse .env'deki LLM_MODE kullanılır; o da yoksa mock)
    python main.py "Mutfak masasındaki kırmızı kupayı ofis rafına götür" --perturb s6_01   # senaryo 6
    python main.py "Elmayı buzdolabına koy" --world ai2thor --llm-mode real --demo   # sınıf demosu
    python main.py --world ai2thor --llm-mode real --demo   # etkileşimli: komutlar tek tek yazılır
    python main.py --world ai2thor --llm-mode real --web    # tarayıcı demosu: komut kutusu sayfada

Dünyalar: symbolic (varsayılan, sahne home_office) veya ai2thor (AI2-THOR, sahne FloorPlan1; ai2thor
paketi gerekir). --demo (yalnızca ai2thor): robotun yürüdüğü, kameranın, üstten görünümün ve sürecin
gösterildiği pencere açılır ve iş bitince açık kalır; --record DOSYA.mp4 aynı görüntüyü videoya yazar.

Görsel doğrulama (VLM): verified modda, kamerası olan dünyada (ai2thor) robot bir nesneyi almadan önce
kamera görüntüsü VLM'e (src/perception/vlm.py) gönderilir. VLM nesnenin türünü görmezse sahne bilgisi
ile görsel kanıt çelişiyor demektir; nesneye dokunulmaz, sahne yeniden alınır ve zincir güncel sahne
üzerinde baştan çalışır (en fazla MAX_RETRIES kez). Mock LLM modunda VLM'in
yerine simülatörün "görünür" bilgisi kullanılır. --no-vlm bu kontrolü kapatır.

Modlar:
    verified (varsayılan): plan grounding ve doğrulamadan (src/verification) geçer; yalnızca "execute"
        ve "adapt" kararlarındaki doğrulanmış grounded_steps yürütülür. Yürütme başarısız olursa
        ortam değişiklikleri bulunur ve zincir güncel sahne üzerinde baştan çalıştırılır (issue #21);
        düzeltilemeyen bir hata nedeninde (ör. pick_failed) hemen, aksi hâlde MAX_RETRIES denemeden
        sonra güvenli durulur.
    llm_only: plan grounding ve doğrulama olmadan doğrudan BT'ye verilir ("sadece LLM" deney koşulu).
        Doğrulama katmanı olmadığı için yeniden planlama ve görsel doğrulama da yapılmaz. LLM kendisi
        açıklama isterse (needs_clarification) hiçbir şey yürütülmez ve bu "yürütülmedi" diye yazılır.
"""
from __future__ import annotations

import argparse
import io
import json
import queue
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path

from simulation.symbolic.world import SymbolicWorld
from src.common.llm_client import LLMClient, LLMError
from src.execution.bt_executor import execute
from src.interfaces import (
    ExecutionResult,
    GroundingResult,
    PlanStep,
    SceneGraph,
    SkillResult,
    World,
)
from src.language import CommandInterpreter
from src.language.commands import Perturbation, load_commands
from src.perception.grounding import ground_plan
from src.perception.scene_update import update_scene_graph
from src.perception.vlm import VLMError, confirm_object, readable
from src.verification import load_capabilities, verify

Grounding = dict[int, dict[str, GroundingResult]]

SAFETY_MARK = "⚠"   # demo penceresi bu işaretli satırı kırmızı uyarı olarak gösterir
MAX_RETRIES = 2   # yürütme başarısız olursa zincir en fazla bu kadar kez baştan çalıştırılır

# --- Akış -------------------------------------------------------------------

def _step_line(step: PlanStep) -> str:
    return f"   {step.id}. {step.action} " + " ".join(f"{k}={v}" for k, v in step.args.items())


def _scene_changes(before: SceneGraph, after: SceneGraph) -> list[str]:
    old = {o.id: o for o in before.objects}
    lines = [f"   robot: {after.robot.location}, elinde: {after.robot.holding or '-'}"]
    for o in after.objects:
        prev = old.get(o.id)
        if prev is not None and prev.location != o.location:
            lines.append(f"   {o.id}: {prev.location} -> {o.location}")
        if prev is not None and prev.properties.get("open") != o.properties.get("open"):
            lines.append(f"   {o.id}: {'açıldı' if o.properties.get('open') else 'kapandı'}")
    return lines


def _run_chain(command: str, scene_id: str, mode: str, interpreter: CommandInterpreter,
               world: World, log: Callable[[str], None]) -> dict:
    """Zinciri dünyanın şu anki sahnesi üzerinde bir kez çalıştırır (dil -> ... -> yürütme)."""
    scene = world.get_scene_graph()
    out = {"plan": None, "grounding": None, "verification": None, "execution": None}
    trace = interpreter.interpret_with_trace(command, scene, scene_id=scene_id)
    plan = out["plan"] = trace.plan
    if plan is None:
        log(f"\n[1] Plan: şemaya uyan plan üretilemedi ({trace.attempts} deneme): {trace.errors[-1]}")
        return out
    log(f"\n[1] Plan (dil katmanı) - durum: {plan.status}")
    log("\n".join(_step_line(s) for s in plan.steps) or "   (adım yok)")
    if plan.clarification_question:
        log(f"   soru: {plan.clarification_question}")

    if mode == "llm_only":
        log("\n[2] Grounding ve doğrulama: atlandı (llm_only)")
        if plan.status == "needs_clarification" or not plan.steps:
            reason = "LLM açıklama istedi" if plan.status == "needs_clarification" else "plan boş"
            log(f"\n[4] Yürütme: yürütülmedi ({reason})")
            return out
        steps = plan.steps
    else:
        grounding = out["grounding"] = ground_plan(plan, scene)
        log("\n[2] Grounding")
        log("\n".join(f"   adım {step_id} {arg}: \"{r.mention}\" -> {', '.join(r.candidates) or '-'} ({r.status})"
                      for step_id, args in grounding.items() for arg, r in args.items()) or "   (eşlenecek argüman yok)")
        verification = out["verification"] = verify(plan, grounding, scene)
        log(f"\n[3] Doğrulama - karar: {verification.decision}")
        for issue in verification.issues:
            log(f"   sorun (adım {issue.step}, {issue.type}): {issue.detail}")
        for rule in dict.fromkeys(i.detail.split(" [kural")[0] for i in verification.issues if i.type == "unsafe"):
            log(f"   {SAFETY_MARK} GÜVENLİK UYARISI: {rule}")
        # Yalnızca doğrulanmış adımlar yürütülür: execute veya adapt (düzeltilmiş ve yeniden doğrulanmış plan).
        if verification.decision not in ("execute", "adapt") or not verification.grounded_steps:
            log(f"   kullanıcıya: {verification.message_to_user}")
            log("   hiçbir eylem yürütülmedi")
            return out
        if verification.decision == "adapt":
            log(f"   {verification.message_to_user}")
        log("\n".join(_step_line(s) for s in verification.grounded_steps))
        steps = verification.grounded_steps

    trees: list[str] = []
    log("\n[4] Yürütme (Behavior Tree)")
    result: ExecutionResult = execute(steps, world, on_tick=trees.append)
    out["execution"] = result
    log(f"   sonuç: {'başarılı' if result.success else 'başarısız'}"
        + ("" if result.success else f": adım {result.failed_step}, neden {result.reason}"))
    if trees:
        log("\n".join("   " + line for line in trees[-1].splitlines()))
    log("\n[5] Son durum")
    log("\n".join(_scene_changes(scene, world.get_scene_graph())))
    return out


def _watch_skills(world: World, state: dict, perturbation: Perturbation | None,
                  log: Callable[[str], None]) -> None:
    """Dünyanın execute_skill'ini sarar.

    Her başarılı beceriden sonra state["belief"]'i (robotun beklediği sahne) günceller; böylece
    robotun kendi hareketleri ortam değişikliği sayılmaz. Perturbation verilmişse after_step'inci
    başarılı beceriden sonra nesneyi bir kez yeni konumuna taşır (senaryo 6).
    """
    skill = world.execute_skill
    successes = 0

    def watched(action: str, args: dict[str, str]) -> SkillResult:
        nonlocal successes, perturbation
        result = skill(action, args)
        if result.success:
            successes += 1
            state["belief"] = world.get_scene_graph()
            if perturbation is not None and successes == perturbation.after_step:
                world.move_object(perturbation.object, perturbation.new_location)
                log(f"   [ortam değişikliği] {perturbation.object} -> {perturbation.new_location} "
                    f"({successes}. başarılı adımdan sonra)")
                perturbation = None
        return result

    world.execute_skill = watched


def _as_jpeg(image: bytes) -> bytes:
    """Kamera görüntüsünü VLM'e JPEG olarak gönderir: PNG'nin ~1/6'sı, Gemini yanıtı yaklaşık iki kat hızlı.

    Görüntü çözülemezse (ör. testlerdeki sahte kamera) veya Pillow yoksa olduğu gibi gönderilir.
    """
    try:
        from PIL import Image
        buffer = io.BytesIO()
        Image.open(io.BytesIO(image)).convert("RGB").save(buffer, format="JPEG", quality=85)
        return buffer.getvalue()
    except (ImportError, OSError):
        return image


def _check_with_vlm(world: World, client: LLMClient, log: Callable[[str], None]) -> None:
    """Görsel doğrulama: pick'ten önce kamera görüntüsünde nesnenin türünü VLM'e sorar.

    Sahne grafiği nesnenin orada olduğunu söylese de VLM görmezse eylem yapılmaz
    (SkillResult reason="not_seen_by_vlm"). Kamerası olmayan dünyada (SymbolicWorld) kontrol atlanır.
    """
    skill = world.execute_skill

    def checked(action: str, args: dict[str, str]) -> SkillResult:
        image = world.get_camera_image() if action == "pick" else None
        image = _as_jpeg(image) if image is not None and client.mode != "mock" else image
        obj = next((o for o in world.get_scene_graph().objects if o.id == args.get("object")), None)
        if image is None or obj is None:
            return skill(action, args)
        mock = None
        if client.mode == "mock" and hasattr(world, "visible_objects"):
            seen = next((o for o in world.visible_objects() if o["type"] == obj.type), None)
            mock = json.dumps({"visible": seen is not None, **({"on_top_of": seen["on_top_of"]} if seen else {})})
        log(f'   [VLM] soru: "Bu görüntüde {readable(obj.type)} var mı?"'
            + (" (mock: simülatörün görünürlük bilgisi)" if mock is not None else ""))
        started = time.monotonic()
        try:
            check = confirm_object(image, obj.type, client=client, mock_response=mock)
        except (VLMError, LLMError) as exc:
            log(f"   [VLM] yanıt alınamadı: {exc}")
            return SkillResult(success=False, reason="vlm_error")
        if not check.visible:
            log(f"   [VLM] hayır: {obj.type} görüntüde yok; sahne bilgisi ile görsel kanıt çelişiyor, "
                "nesneye dokunulmuyor")
            return SkillResult(success=False, reason="not_seen_by_vlm")
        log(f"   [VLM] evet ✓ (renk: {check.color or '-'}, üzerinde: {check.on_top_of or '-'}; "
            f"yanıt {time.monotonic() - started:.1f} sn)")
        return skill(action, args)

    world.execute_skill = checked


def _show_skills(world: World, viewer) -> None:
    """Demo penceresine her becerinin başını ve sonucunu bildirir (en dıştaki sarmalayıcı)."""
    skill = world.execute_skill

    def shown(action: str, args: dict[str, str]) -> SkillResult:
        viewer.skill_started(action, args)
        result = skill(action, args)
        viewer.skill_finished(action, result.success, result.reason)
        return result

    world.execute_skill = shown


def run(command: str, scene_id: str = "home_office", mode: str = "verified",
        client: LLMClient | None = None, log: Callable[[str], None] = print,
        perturbation: Perturbation | None = None, world: World | None = None,
        vlm: bool = True, viewer=None) -> dict:
    """Komutu çalıştırır; her aşamayı ``log`` ile yazar ve ara sonuçları döndürür.

    verified modda yürütme başarısız olursa güncel sahnedeki değişiklikler bulunur ve zincir
    güncel sahne üzerinde baştan çalıştırılır (en fazla MAX_RETRIES kez); sonra güvenli durulur.
    Plan uyarlama kararı doğrulayıcıya aittir; burada yalnızca döngü kurulur.

    Dönen sözlük: son denemenin plan, grounding, verification, execution (yürütülmediyse None)
    değerleri; ayrıca executions (tüm yürütme sonuçları), changes (bulunan ortam değişiklikleri),
    safe_stop (güvenli durma nedeni veya None) ve world.
    ``world`` verilmezse ``SymbolicWorld(scene_id)`` kullanılır; verilen dünyayı çağıran kapatır.
    ``vlm``: verified modda pick'ten önce görsel doğrulama (kamerası olan dünyada).
    ``viewer``: demo penceresi (simulation/ai2thor/demo_view.DemoViewer); her beceride haber verilir.
    """
    client = client or LLMClient(mode="mock")
    world = world or SymbolicWorld(scene_id)
    original_skill = world.execute_skill   # etkileşimli modda dünya tekrar kullanılır: sarmalayıcılar geri alınır
    try:
        return _run(command, scene_id, mode, client, log, perturbation, world, vlm, viewer)
    finally:
        world.execute_skill = original_skill


def _run(command: str, scene_id: str, mode: str, client: LLMClient, log: Callable[[str], None],
         perturbation: Perturbation | None, world: World, vlm: bool, viewer) -> dict:
    state = {"belief": world.get_scene_graph()}
    _watch_skills(world, state, perturbation, log)
    use_vlm = vlm and mode == "verified" and world.get_camera_image() is not None
    if use_vlm:
        _check_with_vlm(world, client, log)
    if viewer is not None:
        _show_skills(world, viewer)
    interpreter = CommandInterpreter(client=client, mode=mode)
    out = {"executions": [], "changes": [], "safe_stop": None, "world": world}
    log(f"Komut: {command}")
    log(f"Dünya: {type(world).__name__} | Sahne: {scene_id} | Mod: {mode} | LLM: {client.mode}"
        + (" | görsel doğrulama (VLM): açık" if use_vlm else "")
        + (f" | ortam değişikliği: {perturbation.object} -> {perturbation.new_location}" if perturbation else ""))

    for attempt in range(MAX_RETRIES + 1):
        log(f"\n=== Deneme {attempt + 1}/{MAX_RETRIES + 1} ===")
        state["belief"] = world.get_scene_graph()
        out.update(_run_chain(command, scene_id, mode, interpreter, world, log))
        result = out["execution"]
        if result is None or result.success:
            return out
        out["executions"].append(result)
        if mode == "llm_only":
            log("\nllm_only: doğrulama katmanı olmadığı için yeniden planlama yapılmaz.")
            return out
        failure = load_capabilities().failure_reasons.get(result.reason or "")
        if failure is None or not failure.recoverable:
            # Ör. AI2-THOR pick_failed: ön koşullar sağlandığı hâlde simülatör reddetti; aynı adım tekrarlanmaz.
            out["safe_stop"] = (f"yürütme {result.failed_step}. adımda düzeltilemeyen bir nedenle başarısız "
                                f"({result.reason})")
            robot = world.get_scene_graph().robot
            log(f"\n[GÜVENLİ DURMA] {out['safe_stop']}. Başka eylem yürütülmeyecek; "
                f"robot: {robot.location}, elinde: {robot.holding or '-'}")
            return out

        _, changes = update_scene_graph(state["belief"], world.get_scene_graph())
        out["changes"].extend(changes)
        log("\n[6] Ortam değişiklikleri")
        log("\n".join(f"   {c.object_id} {c.kind}" + (f" {c.old} -> {c.new}" if c.kind == "moved" else "")
                      for c in changes) or "   (değişiklik bulunamadı)")
        if attempt < MAX_RETRIES:
            log("   zincir güncel sahne üzerinde baştan çalıştırılıyor")

    out["safe_stop"] = (f"{MAX_RETRIES} yeniden denemeden sonra yürütme hâlâ başarısız "
                        f"(adım {result.failed_step}, neden {result.reason})")
    robot = world.get_scene_graph().robot
    log(f"\n[GÜVENLİ DURMA] {out['safe_stop']}. Başka eylem yürütülmeyecek; "
        f"robot: {robot.location}, elinde: {robot.holding or '-'}")
    return out


def _summary(out: dict) -> str:
    """Demo penceresinin son başlığı: komutun sonucu tek satırda."""
    plan, verification, execution = out.get("plan"), out.get("verification"), out.get("execution")
    if out.get("safe_stop"):
        return "GÜVENLİ DURMA: robot durdu"
    if verification is not None and verification.decision == "safe_stop":
        return "GÜVENLİ DURMA: güvensiz plan, hiçbir eylem yürütülmedi"
    if verification is not None and verification.decision == "clarify":
        return f"Robot soru soruyor: {verification.message_to_user}"
    if execution is None and plan is not None and plan.status == "needs_clarification":
        return f"Yürütülmedi, LLM soru soruyor: {plan.clarification_question}"
    if execution is not None and execution.success:
        return "Görev tamamlandı ✓"
    return "Görev başarısız ✕"


def _perturbation_for(command_id: str) -> Perturbation:
    record = next((c for c in load_commands() if c.id == command_id), None)
    if record is None or record.perturbation is None:
        raise SystemExit(f"--perturb: {command_id!r} için commands.json'da perturbation alanı yok")
    return record.perturbation


DEFAULT_SCENES = {"symbolic": "home_office", "ai2thor": "FloorPlan1"}


def _make_world(name: str, scene_id: str) -> World:
    if name == "ai2thor":
        # ai2thor paketi yalnızca burada (AI2ThorWorld.reset içinde) gerekir
        from simulation.ai2thor.world import AI2ThorWorld
        return AI2ThorWorld(scene_id)
    return SymbolicWorld(scene_id)


INTERACTIVE_HELP = """Komutu yazıp Enter'a basın (ör. Elmayı buzdolabına koy). Özel komutlar:
  mod verified | mod llm_only   doğrulamalı sistem / sadece LLM
  sahne FloorPlan2              sahneyi değiştirir (baştan yükler)
  sıfırla                       sahneyi baştan yükler
  taşı Apple=CounterTop_3       sonraki komutta, 1. adımdan sonra nesne taşınır (senaryo 6)
Robot soru sorarsa satır "Cevap>" olur: cevabı yazın (ör. Shelf 1); vazgeçmek için "iptal".
  yardım                        bu listeyi gösterir
  çık                           kapatır"""


class _Prompt:
    """Terminalden komut okur; demo penceresi beklerken donmasın diye okuma ayrı bir iş parçacığındadır."""

    def __init__(self):
        self._lines: queue.Queue[str | None] = queue.Queue()
        self._ready = threading.Event()
        self.label = "Komut"
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self) -> None:
        while True:
            self._ready.wait()
            self._ready.clear()
            try:
                self._lines.put(input(f"\n{self.label}> "))
            except EOFError:
                self._lines.put(None)
                return

    def ask(self, viewer) -> str | None:
        """Bir sonraki satır; girdi biterse veya demo penceresi kapatılırsa None."""
        self._ready.set()
        while True:
            try:
                return self._lines.get(timeout=0.05)
            except queue.Empty:
                if viewer is not None and (not viewer.is_open() or not viewer.pump()):
                    return None   # pencere kapatıldı veya Esc / q


SPECIAL_WORDS = {"yardım", "yardim", "help", "?", "mod", "sahne", "sıfırla", "sifirla", "taşı", "taşi", "tasi"}


def _question(out: dict) -> str | None:
    """Robotun (doğrulayıcı veya LLM) kullanıcıya sorduğu soru; soru yoksa None."""
    plan, verification = out.get("plan"), out.get("verification")
    if verification is not None and verification.decision == "clarify":
        return verification.message_to_user
    if verification is None and plan is not None and plan.status == "needs_clarification":
        return plan.clarification_question
    return None


def _with_answer(command: str, question: str, answer: str) -> str:
    """Soruya verilen cevabı komuta ekler; LLM komutu cevapla birlikte yeniden planlar."""
    return f'{command} (Robot sordu: "{question}" Kullanıcının cevabı: {answer})'


def _terminal_ask(viewer) -> Callable[[str], str | None]:
    """Terminalden okuyan ``ask(etiket)``; demo penceresi açıksa beklerken onu canlı tutar."""
    prompt = _Prompt()
    print(INTERACTIVE_HELP)

    def ask(label: str) -> str | None:
        prompt.label = label
        return prompt.ask(viewer)
    return ask


def _interactive(args: argparse.Namespace, world: World, viewer, client: LLMClient,
                 log: Callable[[str], None], ask: Callable[[str], str | None] | None = None) -> int:
    """Etkileşimli oturum: dünya bir kez açılır, komutlar tek tek verilir.

    ``ask(etiket)`` sıradaki satırı döndürür (etiket "Komut" veya robot soru sorduysa "Cevap"); None ise
    oturum biter. Verilmezse terminalden okunur; tarayıcı demosu (web_demo) kendi ``ask``'ini verir.
    """
    scene_id, mode, pending = args.scene or DEFAULT_SCENES[args.world], args.mode, None
    summary, asked = "Hazır", None   # asked: (komut, robotun sorusu); sonraki satır cevaptır
    ask = ask or _terminal_ask(viewer)
    while True:
        if viewer is not None:
            viewer.idle(f"sahne {scene_id} | mod {mode} | komut bekleniyor", summary,
                        scene=scene_id, mode=mode)
        line = ask("Cevap" if asked else "Komut")
        # "ÇIK" ve "TAŞI", lower() ile "çik" ve "taşi" olur
        if line is None or line.strip().lower() in ("çık", "çik", "cik", "q", "quit", "exit"):
            return 0
        line = line.strip()
        word, _, rest = line.partition(" ")
        word = word.lower()
        if asked and word in ("", "iptal", "vazgeç", "vazgec"):
            asked, summary = None, "Soru iptal edildi"
            print("Soru iptal edildi; yeni komut yazabilirsiniz")
            continue
        if not line:
            continue
        if word in SPECIAL_WORDS:
            asked = None   # özel komut soruyu kapatır; cevap değildir
        if word in ("yardım", "yardim", "help", "?"):
            print(INTERACTIVE_HELP)
        elif word == "mod" and rest.strip() in ("verified", "llm_only"):
            mode = rest.strip()
            summary = "Mod: " + ("B, LLM + doğrulama" if mode == "verified" else "A, sadece LLM")
            print(summary)
        elif word == "mod":
            print(f"Bilinmeyen mod: {rest.strip() or '(boş)'}. Seçenekler: verified, llm_only")
        elif word in ("sahne", "sıfırla", "sifirla"):
            scene_id = rest.strip() or scene_id
            try:
                world.reset(scene_id)
            except (ValueError, KeyError, RuntimeError) as exc:   # bilinmeyen sahne adı
                print(f"Sahne açılamadı: {exc}")
                continue
            if viewer is not None:
                viewer.scene_changed()
            summary = f"Sahne {scene_id} yüklendi"
            print(f"Sahne {scene_id} baştan yüklendi")
        elif word in ("taşı", "taşi", "tasi") and "=" in rest:
            moved, new_location = (part.strip() for part in rest.split("=", 1))
            pending = Perturbation(after_step=1, object=moved, new_location=new_location)
            summary = f"Sonraki komutta 1. adımdan sonra {moved} -> {new_location} taşınacak"
            print(summary)
        else:
            if asked:
                line = _with_answer(*asked, line)
                asked = None
            try:
                out = run(line, scene_id, mode, client, log=log, perturbation=pending, world=world,
                          vlm=not args.no_vlm, viewer=viewer)
                summary = _summary(out)
                if question := _question(out):
                    asked = (line, question)
            except (LLMError, ValueError) as exc:   # ör. internet yok, kota, bilinmeyen nesne (taşı)
                summary = f"Hata: {exc}"
                log(f"\n{summary}")
            pending = None
            print(f"\n>>> {summary}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Komutu uçtan uca çalıştırır: dil -> grounding -> doğrulama -> BT")
    parser.add_argument("command", nargs="?",
                        help="Doğal dil komutu (tırnak içinde). Verilmezse etkileşimli mod: komutlar tek tek yazılır")
    parser.add_argument("--world", choices=["symbolic", "ai2thor"], default="symbolic",
                        help="symbolic (varsayılan) veya ai2thor (AI2-THOR, ai2thor paketi gerekir)")
    parser.add_argument("--scene", default=None,
                        help="Sahne kimliği (varsayılan: symbolic için home_office, ai2thor için FloorPlan1)")
    parser.add_argument("--mode", choices=["verified", "llm_only"], default="verified")
    parser.add_argument("--llm-mode", choices=["mock", "real"], default=None,
                        help=".env'deki LLM_MODE'u bu çalıştırma için geçersiz kılar (ikisi de yoksa mock)")
    parser.add_argument("--perturb", metavar="KOMUT_ID",
                        help="Senaryo 6: commands.json'daki bu komutun perturbation alanına göre ortamı değiştir")
    parser.add_argument("--move", metavar="NESNE=KONUM",
                        help="Ortam değişikliği (her dünyada): --after'ıncı başarılı adımdan sonra nesneyi taşı")
    parser.add_argument("--after", type=int, default=1, metavar="N", help="--move için adım sayısı (varsayılan 1)")
    parser.add_argument("--demo", action="store_true",
                        help="Sınıf demosu penceresi (yalnızca ai2thor): robot yürür, pencere iş bitince açık kalır")
    parser.add_argument("--record", metavar="DOSYA.mp4", type=Path,
                        help="Demo penceresini videoya yazar (--demo ile)")
    parser.add_argument("--no-vlm", action="store_true", help="Görsel doğrulamayı (VLM) kapatır")
    parser.add_argument("--web", action="store_true",
                        help="Tarayıcı demosu (yalnızca ai2thor): görüntü ve komut kutusu tarayıcıda açılır")
    parser.add_argument("--port", type=int, default=8765, help="--web için yerel port (varsayılan 8765)")
    args = parser.parse_args(argv)
    if args.perturb and args.world != "symbolic":
        parser.error("--perturb yalnızca --world symbolic ile kullanılabilir")
    if args.command is None and (args.perturb or args.move):
        parser.error("etkileşimli modda ortam değişikliği 'taşı NESNE=KONUM' komutuyla verilir")
    if args.move and (args.perturb or "=" not in args.move):
        parser.error("--move NESNE=KONUM biçiminde verilir ve --perturb ile birlikte kullanılmaz")
    if args.after < 1:
        parser.error("--after en az 1 olmalı")
    if args.demo and args.world != "ai2thor":
        parser.error("--demo yalnızca --world ai2thor ile kullanılabilir")
    if args.web and (args.world != "ai2thor" or args.command is not None or args.demo):
        parser.error("--web yalnızca --world ai2thor ile, komut vermeden ve --demo olmadan kullanılır")
    if args.record and not (args.demo or args.web):
        parser.error("--record yalnızca --demo veya --web ile kullanılabilir")
    scene_id = args.scene or DEFAULT_SCENES[args.world]

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # Windows konsolunda Türkçe karakterler için

    perturbation = _perturbation_for(args.perturb) if args.perturb else None
    if args.move:
        moved, new_location = (part.strip() for part in args.move.split("=", 1))
        perturbation = Perturbation(after_step=args.after, object=moved, new_location=new_location)
    try:
        world = _make_world(args.world, scene_id)
    except ValueError as exc:   # bilinmeyen sahne adı
        print(f"Hata: {exc}", file=sys.stderr)
        return 1
    except ModuleNotFoundError as exc:
        if (exc.name or "").split(".")[0] != "ai2thor":
            raise
        print("Hata: ai2thor kurulu değil. Kurmak için: pip install ai2thor==5.0.0", file=sys.stderr)
        return 1
    viewer = None
    try:
        log = print
        if args.demo or args.web:
            # cv2 yalnızca demoda gerekir
            if args.web:
                from simulation.ai2thor.web_demo import WebViewer
                viewer = WebViewer(world, record=args.record, port=args.port)
            else:
                from simulation.ai2thor.demo_view import DemoViewer
                viewer = DemoViewer(world, record=args.record)

            def log(text: str) -> None:
                print(text)
                viewer.log(text)
        try:
            client = LLMClient(mode=args.llm_mode)
        except ValueError as exc:   # .env'deki LLM_MODE geçersiz
            print(f"Hata: {exc}", file=sys.stderr)
            return 1
        if args.command is None:
            try:
                return _interactive(args, world, viewer, client, log,
                                    ask=viewer.ask if args.web else None)
            except KeyboardInterrupt:   # terminalde Ctrl+C: Unity ve sunucu düzgün kapansın
                print("\nKapatılıyor")
                return 0
        try:
            out = run(args.command, scene_id, args.mode, client, log=log,
                      perturbation=perturbation, world=world, vlm=not args.no_vlm, viewer=viewer)
        except LLMError as exc:   # ör. API anahtarı yok, internet yok, kota doldu
            print(f"\nLLM hatası: {exc}", file=sys.stderr)
            return 1
        except ValueError as exc:   # ör. --move'da bilinmeyen nesne veya konum
            print(f"\nHata: {exc}", file=sys.stderr)
            return 1
        if viewer is not None:
            viewer.hold(_summary(out))
    finally:
        if viewer is not None and (video := viewer.close()):
            print(f"\nVideo: {video}")
        if hasattr(world, "close"):
            world.close()   # AI2-THOR: Unity sürecini kapat
    plan, verification, execution = out.get("plan"), out["verification"], out["execution"]
    if verification is not None and verification.decision == "clarify":
        return 0
    if args.mode == "llm_only" and plan is not None and plan.status == "needs_clarification":
        return 0   # LLM kendisi soru sordu; hiçbir şey yürütülmedi
    return 0 if execution is not None and execution.success else 1


if __name__ == "__main__":
    raise SystemExit(main())
