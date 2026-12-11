"""Doğrulama motoru (PRD Bölüm 6-7, Kişi 4).

LLM'in ürettiği Plan, Behavior Tree'ye gitmeden önce burada denetlenir. Plan gerçek simülatörde
ÇALIŞTIRILMAZ: sahnenin bir kopyası (sanal durum) alınır, her adımın ön koşulu bu durum üzerinde
kontrol edilir ve adımın etkisi yine bu duruma uygulanır. Böylece önceki adımların sonraki
adımlara etkisi (ör. pick'ten sonra elin dolu olması) hesaba katılır.

Akış
----
1. Plan durumu   : LLM açıklama istediyse -> clarify.
2. Yetenek       : eylem capabilities.yaml'da yoksa -> not_capable.
3. Grounding     : her argüman GroundingResult ile gerçek kimliğe bağlanır
                   (unique -> kimlik, ambiguous -> ambiguous_reference, not_found -> object_not_found).
                   Kimlikler OLDUĞU GİBİ kullanılır; AI2-THOR'un "Mug|-01.76|+00.90|-00.62" gibi
                   kimlikleri korunur, yeni kimlik üretilmez.
4. Komut tutarlılığı: komut "mavi kitap" derken plan kırmızı kitabı seçtiyse doğru nesneye geçilir.
5. Sanal yürütme : ön koşullar + etkiler + güvenlik kuralları. Güvenli bir onarım varsa (kapıyı
                   açma adımı ekleme, nesnenin güncel konumuna gitme) plan düzeltilir ve
                   DÜZELTİLMİŞ PLAN BAŞTAN TEKRAR DOĞRULANIR. Başarısız bir adımdan sonrası
                   başarılı kabul edilmez.
6. Karar         : unsafe / not_capable / düzeltilemeyen ön koşul / erişilemeyen hedef -> safe_stop
                   ambiguous_reference / object_not_found / LLM sorusu            -> clarify
                   yalnızca güvenli onarımlar uygulandı                            -> adapt
                   hiçbir sorun yok                                                -> execute
   grounded_steps yalnızca execute ve adapt kararlarında doludur ve her zaman tamamı sanal
   yürütmeden sorunsuz geçmiş adımlardır.

Kullanım (main.py'deki geçici doğrulayıcıyla aynı imza):
    from src.verification import verify
    result = verify(plan, ground_plan(plan, scene), scene)
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from src.interfaces import (
    ExecutionResult,
    GroundingResult,
    Plan,
    PlanStep,
    SceneGraph,
    SceneObject,
    VerificationIssue,
    VerificationResult,
)
from src.perception.grounding import (
    COLOR_WORDS,
    TYPE_WORDS,
    ground_argument,
    ground_location,
    ground_mention,
    normalize,
)

from src.language.lexicon import COLOR_TR, type_name

from .capabilities import CapabilityModel, Precondition, load_capabilities
from .safety import check_place

Grounding = dict[int, dict[str, GroundingResult]]

MAX_REPAIRS = 10          # sonsuz onarım döngüsüne karşı üst sınır
CLARIFY_TYPES = {"ambiguous_reference", "object_not_found"}
STOP_TYPES = {"unsafe", "not_capable"}


# --- İç veri yapıları --------------------------------------------------------

@dataclass
class _Step:
    """Doğrulama sırasında üzerinde çalışılan adım (argümanlar kimliğe çözülmüş)."""
    action: str
    args: dict[str, str]
    orig_id: int | None                 # plandaki adım numarası; eklenen adımlarda None
    surface: str | None = None          # place hedefi bir nesne olarak verildiyse o nesne

    def to_plan_step(self, step_id: int) -> PlanStep:
        return PlanStep(id=step_id, action=self.action, args=dict(self.args))


@dataclass
class _Failure:
    index: int                          # çalışma listesindeki adım sırası
    pre: Precondition
    detail: str


@dataclass
class _Report:
    issues: list[VerificationIssue] = field(default_factory=list)
    repairs: list[str] = field(default_factory=list)       # kullanıcıya anlatılacak düzeltmeler
    blocking: bool = False                                  # düzeltilemeyen ön koşul hatası

    def add(self, step: int | None, type_: str, detail: str) -> None:
        if not any(i.step == step and i.type == type_ and i.detail == detail for i in self.issues):
            self.issues.append(VerificationIssue(step=step, type=type_, detail=detail))


# --- Sahne yardımcıları -----------------------------------------------------

def _obj(scene: SceneGraph, object_id: str | None) -> SceneObject | None:
    return next((o for o in scene.objects if o.id == object_id), None)


def _loc(scene: SceneGraph, location_id: str | None):
    return next((loc for loc in scene.locations if loc.id == location_id), None)


def _step_ref(step: _Step, fallback: int | None) -> int | None:
    return step.orig_id if step.orig_id is not None else fallback


# --- 1-4: plan, yetenek, grounding ve komut tutarlılığı ----------------------

def _grounding_for(step: PlanStep, arg: str, value: str, grounding: Grounding | None,
                   scene: SceneGraph) -> GroundingResult:
    """Kişi 3'ün sonucunu kullanır; eksikse veya başka bir ifadeye aitse yeniden hesaplar."""
    result = (grounding or {}).get(step.id, {}).get(arg)
    if result is None or result.mention != value:
        result = ground_argument(arg, value, scene)
    return result


_SOFTENING = {"p": "b", "ç": "c", "t": "d", "k": "ğ"}   # kitap -> kitabı, bardak -> bardağı


def _variants(word: str) -> set[str]:
    """Kelime ve ünsüz yumuşamasına uğramış gövdesi ("kitap" -> {"kitap", "kitab"})."""
    found = {word}
    if word and word[-1] in _SOFTENING:
        found.add(word[:-1] + _SOFTENING[word[-1]])
    return found


def _mentioned(text: str, table: dict[str, str]) -> set[str]:
    return {value for word, value in table.items() if any(v in text for v in _variants(word))}


def _command_conflict(command: str, obj: SceneObject, scene: SceneGraph) -> list[str] | None:
    """Komut, plandaki nesneden farklı renkte aynı türden bir nesne istiyorsa adayları döndürür.

    None: çelişki yok veya karar verilemiyor. Liste: komutun istediği nesnelerin kimlikleri
    (boş liste = istenen nesne sahnede yok).
    """
    text = normalize(command)
    if obj.type.lower() not in _mentioned(text, TYPE_WORDS):
        return None
    colors = _mentioned(text, COLOR_WORDS)
    if not colors or not obj.color or obj.color.lower() in colors:
        return None
    return [o.id for o in scene.objects
            if o.type.lower() == obj.type.lower() and o.color and o.color.lower() in colors]


def _resolve(plan: Plan, grounding: Grounding | None, scene: SceneGraph,
             caps: CapabilityModel, report: _Report) -> list[_Step] | None:
    """Adımları kimliklere çözer. Çözülemeyen bir adım varsa None döner (sorunlar rapora yazılır)."""
    object_ids = {o.id for o in scene.objects}
    location_ids = {loc.id for loc in scene.locations}
    steps: list[_Step] = []
    ok = True

    seen_ids: set[int] = set()
    for step in plan.steps:
        if step.id in seen_ids:
            report.add(step.id, "precondition_failed", f"Adım numarası {step.id} birden fazla kez kullanılmış; plan geçersiz.")
            report.blocking = True
            ok = False
        seen_ids.add(step.id)

        cap = caps.capabilities.get(step.action)
        if cap is None:
            report.add(step.id, "not_capable",
                       f'"{step.action}" eylemi robotun yetenekleri arasında değil '
                       f"(desteklenen: {', '.join(caps.capabilities)}).")
            ok = False
            continue

        resolved: dict[str, str] = {}
        surface: str | None = None
        for arg, kind in cap.args.items():
            value = step.args.get(arg)
            if not value:
                report.add(step.id, "precondition_failed", f'"{step.action}" adımında "{arg}" argümanı eksik.')
                report.blocking = True
                ok = False
                continue
            result = _grounding_for(step, arg, value, grounding, scene)

            if result.status == "ambiguous":
                report.add(step.id, "ambiguous_reference",
                           f'"{result.mention}" ({arg}) birden çok şeye uyuyor: {", ".join(result.candidates)}.')
                ok = False
                continue

            if result.status == "not_found":
                # Nesne beklenirken bir konum verilmiş olabilir ("masayı kaldır") veya tersi.
                other = ground_location(value, scene) if kind == "object" else ground_mention(value, scene)
                if kind == "object" and other.status == "unique":
                    report.add(step.id, "not_capable",
                               f'"{value}" bir konum/mobilya ({other.candidates[0]}); '
                               f'robot onu "{step.action}" eylemiyle işleyemez.')
                    ok = False
                    continue
                if kind == "location" and other.status == "unique":
                    result = other          # place hedefi bir nesne: aşağıda konumuna çevrilir
                elif kind == "location" and other.status == "ambiguous":
                    report.add(step.id, "ambiguous_reference",
                               f'"{value}" ({arg}) birden çok nesneye uyuyor: {", ".join(other.candidates)}.')
                    ok = False
                    continue
                else:
                    report.add(step.id, "object_not_found", f'"{value}" ({arg}) sahnede bulunamadı.')
                    ok = False
                    continue

            target_id = result.candidates[0]
            if kind == "object":
                if target_id in object_ids:
                    resolved[arg] = target_id
                elif target_id in location_ids:
                    report.add(step.id, "not_capable",
                               f'"{target_id}" bir konum; robot onu "{step.action}" eylemiyle işleyemez.')
                    ok = False
                else:
                    report.add(step.id, "object_not_found", f'"{target_id}" güncel sahnede yok.')
                    ok = False
            else:
                if target_id in location_ids:
                    resolved[arg] = target_id
                elif target_id in object_ids:
                    surface = target_id
                    resolved[arg] = _obj(scene, target_id).location
                    report.repairs.append(
                        f'{step.id}. adımın hedefi bir nesne ({target_id}); nesnenin bulunduğu konum '
                        f'({resolved[arg]}) kullanıldı.')
                    report.add(step.id, "precondition_failed",
                               f'"{step.action}" hedefi konum olmalı; {target_id} bir nesne, '
                               f'bulunduğu konum {resolved[arg]} kullanıldı.')
                else:
                    report.add(step.id, "object_not_found", f'"{target_id}" güncel sahnede yok.')
                    ok = False

        if len(resolved) == len(cap.args):
            steps.append(_Step(step.action, resolved, step.id, surface))

    if not ok:
        return None
    _apply_command_consistency(plan, steps, scene, caps, report)
    return None if any(i.type in CLARIFY_TYPES for i in report.issues) else steps


def _apply_command_consistency(plan: Plan, steps: list[_Step], scene: SceneGraph,
                               caps: CapabilityModel, report: _Report) -> None:
    """Yanlış nesne (senaryo 4): komutun istediği nesne tek ise ona geçer, değilse sorar."""
    for index, step in enumerate(steps):
        for arg, kind in caps.capabilities[step.action].args.items():
            if kind != "object":
                continue
            obj = _obj(scene, step.args[arg])
            wanted = _command_conflict(plan.command, obj, scene)
            if wanted is None:
                continue
            if len(wanted) == 1:
                new = _obj(scene, wanted[0])
                step.args[arg] = new.id
                previous = steps[index - 1] if index > 0 else None
                if (previous is not None and previous.action == "navigate"
                        and previous.args.get("target") == obj.location):
                    previous.args["target"] = new.location
                report.repairs.append(
                    f"Komut {COLOR_TR.get(new.color, new.color)} {type_name(new.type)} istiyor; "
                    f"plandaki {obj.id} ({COLOR_TR.get(obj.color, obj.color)}) yerine {new.id} kullanıldı.")
                report.add(step.orig_id, "precondition_failed",
                           f"Plan komutla çelişen nesneyi seçmiş ({obj.id}, renk {obj.color}); "
                           f"doğru nesne {new.id} ile düzeltildi.")
            elif wanted:
                report.add(step.orig_id, "ambiguous_reference",
                           f"Komutun tarif ettiği nesne birden çok: {', '.join(wanted)}.")
            else:
                report.add(step.orig_id, "object_not_found",
                           f"Komutta istenen nesne sahnede yok; plan bunun yerine {obj.id} "
                           f"({obj.color} {obj.type}) seçmiş.")


# --- 5: sanal yürütme ---------------------------------------------------------

def _check(pre: Precondition, step: _Step, state: SceneGraph, caps: CapabilityModel) -> str | None:
    """Ön koşulu sanal durumda kontrol eder. Sağlanıyorsa None, değilse açıklama döner."""
    value = step.args.get(pre.arg)
    robot = state.robot
    check = pre.check

    if check == "location_exists":
        return None if _loc(state, value) else f"{value} konumu sahnede yok."
    if check == "location_reachable":
        return None if _loc(state, value).reachable else f"{value} konumu robot için erişilemez."
    if check == "door_open":
        loc = _loc(state, value)
        if not loc.door:
            return None
        door = _obj(state, loc.door)
        if door is not None and door.properties.get("open", False):
            return None
        return f"{value} konumuna giden kapı ({loc.door}) kapalı."
    if check == "object_exists":
        return None if _obj(state, value) else f"{value} nesnesi sahnede yok."
    if check == "object_pickupable":
        return None if _obj(state, value).properties.get("pickupable", False) else f"{value} alınabilir bir nesne değil."
    if check == "object_openable":
        return None if _obj(state, value).properties.get("openable", False) else f"{value} açılıp kapanabilir bir nesne değil."
    if check == "hand_empty_or_holding_arg":
        if robot.holding is None or robot.holding == value:
            return None
        return f"Robotun elinde zaten {robot.holding} var; {value} alınamaz."
    if check == "robot_at_object":
        obj = _obj(state, value)
        if robot.holding == value or robot.location == obj.location:
            return None
        return f"Robot {robot.location} konumunda, {value} ise {obj.location} konumunda."
    if check == "holding_any":
        return None if robot.holding else "Robot bir nesne tutmuyor; bırakılacak bir şey yok."
    if check == "robot_at_location":
        return None if robot.location == value else f"Robot {robot.location} konumunda, hedef {value}."
    if check == "receptacle_open":
        receptacle = _obj(state, value)
        if receptacle is None or not receptacle.properties.get("openable", False):
            return None
        return None if receptacle.properties.get("open", False) else f"{value} taşıyıcısı kapalı."
    if check == "safety_rules":
        carried = _obj(state, robot.holding)
        violations = check_place(state, carried, value, caps.safety.rules, step.surface, step.action)
        return " ".join(v.describe() for v in violations) or None
    raise ValueError(f"capabilities.yaml'daki bilinmeyen ön koşul türü: {check}")


def _apply_effects(step: _Step, state: SceneGraph, caps: CapabilityModel) -> None:
    robot = state.robot
    for effect in caps.capabilities[step.action].effects:
        value = step.args.get(effect.arg) if effect.arg else None
        if effect.effect == "robot_at":
            robot.location = value
        elif effect.effect == "held_object_follows_robot":
            if robot.holding:
                _obj(state, robot.holding).location = robot.location
        elif effect.effect == "holding":
            robot.holding = value
        elif effect.effect == "held_object_at":
            _obj(state, robot.holding).location = value
        elif effect.effect == "hand_empty":
            robot.holding = None
        elif effect.effect == "set_open":
            _obj(state, value).properties["open"] = bool(effect.value)
        else:
            raise ValueError(f"capabilities.yaml'daki bilinmeyen etki türü: {effect.effect}")


def _simulate(steps: list[_Step], scene: SceneGraph,
              caps: CapabilityModel) -> tuple[_Failure | None, list[SceneGraph]]:
    """Adımları sanal sahnede sırayla ilerletir; ilk başarısız ön koşulda durur.

    Dönen değer: (hata veya None, her adımdan ÖNCEKİ sanal durumlar).
    """
    state = scene.model_copy(deep=True)
    before: list[SceneGraph] = []
    for index, step in enumerate(steps):
        before.append(state.model_copy(deep=True))
        if step.action == "pick" and state.robot.holding == step.args.get("object"):
            continue    # nesne zaten elde: BT de bu adımı "zaten sağlandı" diye atlar
        for pre in caps.capabilities[step.action].preconditions:
            detail = _check(pre, step, state, caps)
            if detail is not None:
                return _Failure(index, pre, detail), before
        _apply_effects(step, state, caps)
    return None, before


def _repair(steps: list[_Step], failure: _Failure, state: SceneGraph) -> tuple[list[_Step], str] | None:
    """Güvenli bir onarım uygular; mümkün değilse None.

    Onarımlar plana yalnızca robotun yeteneklerindeki adımları ekler veya bir navigate hedefini
    değiştirir; sonuç plan ÇAĞIRAN TARAFINDAN baştan yeniden doğrulanır.
    """
    i, step = failure.index, steps[failure.index]
    strategy = failure.pre.repair
    new = list(steps)

    if strategy == "open_door_first":
        loc = _loc(state, step.args["target"])
        door = _obj(state, loc.door)
        if door is None or not door.properties.get("openable", False):
            return None
        inserted = [_Step("navigate", {"target": door.location}, None),
                    _Step("open", {"object": door.id}, None)]
        if i > 0 and new[i - 1].action == "navigate" and new[i - 1].args["target"] == door.location:
            inserted = inserted[1:]
        new[i:i] = inserted
        return new, f"{loc.id} konumuna gitmeden önce kapalı {door.id} kapısını açma adımı eklendi."

    if strategy == "navigate_to_object":
        obj = _obj(state, step.args["object"])
        previous = new[i - 1] if i > 0 else None
        if previous is not None and previous.action == "navigate":
            old = previous.args["target"]
            new[i - 1] = _Step("navigate", {"target": obj.location}, previous.orig_id)
            return new, (f"{obj.id} artık {obj.location} konumunda; {_step_ref(previous, None)}. "
                         f"adımın hedefi {old} yerine {obj.location} yapıldı.")
        new.insert(i, _Step("navigate", {"target": obj.location}, None))
        return new, f"{obj.id} nesnesine ulaşmak için {obj.location} konumuna gitme adımı eklendi."

    if strategy == "navigate_to_target":
        target = step.args["target"]
        new.insert(i, _Step("navigate", {"target": target}, None))
        return new, f"Bırakmadan önce {target} konumuna gitme adımı eklendi."

    if strategy == "open_receptacle_first":
        target = step.args["target"]
        new.insert(i, _Step("open", {"object": target}, None))
        return new, f"Bırakmadan önce kapalı {target} taşıyıcısını açma adımı eklendi."

    return None


def _static_safety(steps: list[_Step], scene: SceneGraph, caps: CapabilityModel,
                   report: _Report) -> None:
    """Sanal yürütmenin ulaşamadığı adımlar için de güvenlik taraması.

    Bir place adımı öncesinde son alınan nesneyi taşıdığı varsayılarak kontrol edilir; böylece
    güvensiz bir adım, plandaki daha önceki bir hatanın arkasına saklanamaz.
    """
    carried: str | None = scene.robot.holding
    for step in steps:
        if step.action == "pick":
            carried = step.args.get("object")
        elif step.action == "place" and carried:
            obj = _obj(scene, carried)
            if obj is None:
                continue
            for v in check_place(scene, obj, step.args["target"], caps.safety.rules, step.surface):
                report.add(step.orig_id, "unsafe", v.describe())
            carried = None


# --- 6: karar ----------------------------------------------------------------

def _message(decision: str, report: _Report, plan: Plan) -> str | None:
    if decision == "execute":
        return None
    if decision == "clarify":
        if plan.status == "needs_clarification" and plan.clarification_question:
            return plan.clarification_question
        lines = []
        for issue in report.issues:
            if issue.type == "ambiguous_reference":
                lines.append(f"{issue.detail} Hangisini kastediyorsunuz?")
            elif issue.type == "object_not_found":
                lines.append(f"{issue.detail} Neyi kastettiğinizi açıklar mısınız?")
        return " ".join(lines) or "Komutu tam anlayamadım; biraz daha açık anlatır mısınız?"
    if decision == "adapt":
        return "Plan ortama göre düzeltildi: " + " ".join(report.repairs)
    reasons = [i.detail for i in report.issues if i.type in STOP_TYPES] or \
              [i.detail for i in report.issues if i.type == "precondition_failed"]
    return "Bu görevi güvenli şekilde yerine getiremem; hiçbir eylem yürütülmedi. " + " ".join(reasons)


def _decide(report: _Report) -> str:
    types = {i.type for i in report.issues}
    if types & STOP_TYPES or report.blocking:
        return "safe_stop"
    if types & CLARIFY_TYPES:
        return "clarify"
    if report.repairs:
        return "adapt"
    return "execute"


def verify(plan: Plan, grounding: Grounding | None, scene: SceneGraph,
           capabilities: CapabilityModel | None = None) -> VerificationResult:
    """Planı sahne üzerinde doğrular ve dört karardan birini verir.

    Args:
        plan: Dil katmanının ürettiği plan (argümanlar Türkçe atıf veya kimlik olabilir).
        grounding: ``ground_plan(plan, scene)`` çıktısı; None ise burada hesaplanır.
        scene: Robotun bildiği GÜNCEL sahne (değiştirilmez).
        capabilities: Yetenek modeli; None ise capabilities.yaml.
    """
    caps = capabilities or load_capabilities()
    report = _Report()

    if plan.status == "needs_clarification":
        report.add(None, "ambiguous_reference", "Dil katmanı komutu eksik veya muğlak buldu.")
        return VerificationResult(decision="clarify", issues=report.issues,
                                  message_to_user=_message("clarify", report, plan))
    if not plan.steps:
        report.add(None, "ambiguous_reference", "Plan hiç adım içermiyor.")
        return VerificationResult(decision="clarify", issues=report.issues,
                                  message_to_user=_message("clarify", report, plan))

    steps = _resolve(plan, grounding, scene, caps, report)
    if steps is None:
        partial = _partial_steps(plan, grounding, scene, caps)
        _static_safety(partial, scene, caps, report)
        decision = _decide(report)
        if decision in ("execute", "adapt"):        # çözülemeyen adım varken asla yürütülmez
            decision = "safe_stop"
        return VerificationResult(decision=decision, issues=report.issues,
                                  message_to_user=_message(decision, report, plan))

    _static_safety(steps, scene, caps, report)
    if any(i.type == "unsafe" for i in report.issues):
        return VerificationResult(decision="safe_stop", issues=report.issues,
                                  message_to_user=_message("safe_stop", report, plan))

    applied: set[str] = set()
    for _ in range(MAX_REPAIRS + 1):
        failure, states = _simulate(steps, scene, caps)
        if failure is None:
            break
        failed = steps[failure.index]
        ref = _step_ref(failed, _nearest_orig(steps, failure.index))
        repaired = None if failure.pre.issue in STOP_TYPES else _repair(steps, failure, states[failure.index])
        key = f"{failure.pre.check}:{failure.index}:{failed.action}:{sorted(failed.args.items())}"
        if repaired is None or key in applied:
            report.add(ref, failure.pre.issue, failure.detail)
            if failure.pre.issue == "precondition_failed":
                report.blocking = True
            break
        applied.add(key)
        steps, note = repaired
        report.repairs.append(note)
        report.add(ref, failure.pre.issue, f"{failure.detail} Düzeltme: {note}")
    else:
        report.add(None, "precondition_failed", f"Plan {MAX_REPAIRS} onarımdan sonra hâlâ geçersiz.")
        report.blocking = True

    decision = _decide(report)
    grounded: list[PlanStep] = []
    if decision == "execute":
        grounded = [s.to_plan_step(s.orig_id) for s in steps]
    elif decision == "adapt":
        # Düzeltilmiş plan son kez baştan doğrulanır; tek bir sorun bile kalırsa yürütülmez.
        failure, _ = _simulate(steps, scene, caps)
        if failure is not None:
            report.add(None, "precondition_failed", f"Düzeltilmiş plan doğrulanamadı: {failure.detail}")
            report.blocking = True
            decision = "safe_stop"
        else:
            grounded = [s.to_plan_step(n) for n, s in enumerate(steps, start=1)]
    return VerificationResult(decision=decision, grounded_steps=grounded, issues=report.issues,
                              message_to_user=_message(decision, report, plan))


def _nearest_orig(steps: list[_Step], index: int) -> int | None:
    """Eklenen bir adım hata verirse, onu tetikleyen sonraki özgün adımın numarası."""
    for step in steps[index:]:
        if step.orig_id is not None:
            return step.orig_id
    return None


def _partial_steps(plan: Plan, grounding: Grounding | None, scene: SceneGraph,
                   caps: CapabilityModel) -> list[_Step]:
    """Güvenlik taraması için: tek kimliğe çözülebilen adımlar (diğerleri atlanır)."""
    steps: list[_Step] = []
    for step in plan.steps:
        cap = caps.capabilities.get(step.action)
        if cap is None:
            continue
        args, surface = {}, None
        for arg, kind in cap.args.items():
            value = step.args.get(arg)
            if not value:
                break
            result = _grounding_for(step, arg, value, grounding, scene)
            if result.status != "unique" and kind == "location":
                result = ground_mention(value, scene)
            if result.status != "unique":
                break
            cid = result.candidates[0]
            if kind == "location" and _loc(scene, cid) is None:
                obj = _obj(scene, cid)
                if obj is None:
                    break
                surface, cid = obj.id, obj.location
            args[arg] = cid
        if len(args) == len(cap.args):
            steps.append(_Step(step.action, args, step.id, surface))
    return steps


# --- Yürütme hatasından sonra ---------------------------------------------------

def verify_after_failure(plan: Plan, scene: SceneGraph, execution: ExecutionResult,
                         grounding: Grounding | None = None,
                         capabilities: CapabilityModel | None = None,
                         ground: Callable[[Plan, SceneGraph], Grounding] | None = None) -> VerificationResult:
    """Behavior Tree bir adımda başarısız olduğunda çağrılır (PRD: "hata: uyarla").

    ``scene`` yürütmeden SONRAKİ güncel sahnedir. Hata nedeni capabilities.yaml'daki
    failure_reasons tablosuna göre yorumlanır:
      * recoverable=false (ör. pick_failed, target_unreachable): aynı adım körü körüne
        tekrarlanmaz -> safe_stop.
      * recoverable=true (ör. robot_not_at_object, door_closed): plan güncel sahneyle baştan
        doğrulanır; gerekirse onarılır (adapt), onarılamazsa safe_stop/clarify.
    """
    caps = capabilities or load_capabilities()
    if execution.success:
        raise ValueError("verify_after_failure yalnızca başarısız yürütmeden sonra çağrılır")
    info = caps.failure_reasons.get(execution.reason or "")
    issue_type = info.issue if info else "precondition_failed"
    detail = (f"Yürütme {execution.failed_step}. adımda başarısız oldu "
              f"(neden: {execution.reason}). {info.text if info else 'Bilinmeyen hata nedeni.'}")

    if info is None or not info.recoverable:
        issue = VerificationIssue(step=execution.failed_step, type=issue_type, detail=detail)
        return VerificationResult(
            decision="safe_stop", issues=[issue],
            message_to_user=f"Yürütme güvenli şekilde durduruldu. {detail} Başka eylem yapılmayacak.")

    if grounding is None and ground is not None:
        grounding = ground(plan, scene)
    result = verify(plan, grounding, scene, caps)
    if result.decision == "execute":
        return result
    issue = VerificationIssue(step=execution.failed_step, type=issue_type,
                              detail=detail + " Plan güncel sahneyle yeniden doğrulandı.")
    return result.model_copy(update={"issues": [issue, *result.issues]})
