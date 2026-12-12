"""Bir komutu uçtan uca çalıştırır (issue #20).

    komut + sahne -> dil katmanı -> grounding -> doğrulama -> Behavior Tree -> SymbolicWorld

Kullanım (depo kökünden):
    python main.py "Mutfaktaki kırmızı kupayı al, ofisteki masaya bırak" --scene home_office
    python main.py "Kupayı getir" --scene home_office --mode llm_only
    python main.py "..." --scene home_office --llm-mode real      # Gemini, .env'de GEMINI_API_KEY
    (--llm-mode verilmezse .env'deki LLM_MODE kullanılır; o da yoksa mock)
    python main.py "Mutfak masasındaki kırmızı kupayı ofis rafına götür" --perturb s6_01   # senaryo 6
    python main.py "<komut>" --world ai2thor --mode llm_only --llm-mode real   # AI2-THOR FloorPlan1

Dünyalar: symbolic (varsayılan, sahne home_office) veya ai2thor (AI2-THOR, sahne FloorPlan1; ai2thor
paketi gerekir). Grounding AI2-THOR konumlarının Türkçe adlarını henüz bilmediği için ai2thor'da
llm_only modu kullanılır.

Modlar:
    verified (varsayılan): plan grounding ve doğrulamadan (src/verification) geçer; yalnızca "execute"
        ve "adapt" kararlarındaki doğrulanmış grounded_steps yürütülür. Yürütme başarısız olursa
        ortam değişiklikleri bulunur ve zincir güncel sahne üzerinde baştan çalıştırılır (issue #21);
        düzeltilemeyen bir hata nedeninde (ör. pick_failed) hemen, aksi hâlde MAX_RETRIES denemeden
        sonra güvenli durulur.
    llm_only: plan grounding ve doğrulama olmadan doğrudan BT'ye verilir ("sadece LLM" deney koşulu).
        Doğrulama katmanı olmadığı için yeniden planlama da yapılmaz.
"""
from __future__ import annotations

import argparse
import sys
from collections.abc import Callable

from simulation.symbolic.world import SymbolicWorld
from src.common.llm_client import LLMClient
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
from src.verification import load_capabilities, verify

Grounding = dict[int, dict[str, GroundingResult]]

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
    result: ExecutionResult = execute(steps, world, on_tick=trees.append)
    out["execution"] = result
    log(f"\n[4] Yürütme (Behavior Tree) - {'başarılı' if result.success else 'başarısız'}"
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


def run(command: str, scene_id: str = "home_office", mode: str = "verified",
        client: LLMClient | None = None, log: Callable[[str], None] = print,
        perturbation: Perturbation | None = None, world: World | None = None) -> dict:
    """Komutu çalıştırır; her aşamayı ``log`` ile yazar ve ara sonuçları döndürür.

    verified modda yürütme başarısız olursa güncel sahnedeki değişiklikler bulunur ve zincir
    güncel sahne üzerinde baştan çalıştırılır (en fazla MAX_RETRIES kez); sonra güvenli durulur.
    Plan uyarlama kararı doğrulayıcıya aittir; burada yalnızca döngü kurulur.

    Dönen sözlük: son denemenin plan, grounding, verification, execution (yürütülmediyse None)
    değerleri; ayrıca executions (tüm yürütme sonuçları), changes (bulunan ortam değişiklikleri),
    safe_stop (güvenli durma nedeni veya None) ve world.
    ``world`` verilmezse ``SymbolicWorld(scene_id)`` kullanılır; verilen dünyayı çağıran kapatır.
    """
    client = client or LLMClient(mode="mock")
    world = world or SymbolicWorld(scene_id)
    state = {"belief": world.get_scene_graph()}
    _watch_skills(world, state, perturbation, log)
    interpreter = CommandInterpreter(client=client, mode=mode)
    out = {"executions": [], "changes": [], "safe_stop": None, "world": world}
    log(f"Komut: {command}")
    log(f"Dünya: {type(world).__name__} | Sahne: {scene_id} | Mod: {mode} | LLM: {client.mode}"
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Komutu uçtan uca çalıştırır: dil -> grounding -> doğrulama -> BT")
    parser.add_argument("command", help="Doğal dil komutu (tırnak içinde)")
    parser.add_argument("--world", choices=["symbolic", "ai2thor"], default="symbolic",
                        help="symbolic (varsayılan) veya ai2thor (AI2-THOR, ai2thor paketi gerekir)")
    parser.add_argument("--scene", default=None,
                        help="Sahne kimliği (varsayılan: symbolic için home_office, ai2thor için FloorPlan1)")
    parser.add_argument("--mode", choices=["verified", "llm_only"], default="verified")
    parser.add_argument("--llm-mode", choices=["mock", "real"], default=None,
                        help=".env'deki LLM_MODE'u bu çalıştırma için geçersiz kılar (ikisi de yoksa mock)")
    parser.add_argument("--perturb", metavar="KOMUT_ID",
                        help="Senaryo 6: commands.json'daki bu komutun perturbation alanına göre ortamı değiştir")
    args = parser.parse_args(argv)
    if args.perturb and args.world != "symbolic":
        parser.error("--perturb yalnızca --world symbolic ile kullanılabilir")
    scene_id = args.scene or DEFAULT_SCENES[args.world]

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # Windows konsolunda Türkçe karakterler için

    perturbation = _perturbation_for(args.perturb) if args.perturb else None
    world = _make_world(args.world, scene_id)
    try:
        out = run(args.command, scene_id, args.mode, LLMClient(mode=args.llm_mode),
                  perturbation=perturbation, world=world)
    finally:
        if hasattr(world, "close"):
            world.close()   # AI2-THOR: Unity sürecini kapat
    verification, execution = out["verification"], out["execution"]
    if verification is not None and verification.decision == "clarify":
        return 0
    return 0 if execution is not None and execution.success else 1


if __name__ == "__main__":
    raise SystemExit(main())
