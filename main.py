"""Bir komutu uçtan uca çalıştırır (issue #20).

    komut + sahne -> dil katmanı -> grounding -> doğrulama -> Behavior Tree -> SymbolicWorld

Kullanım (depo kökünden):
    python main.py "Mutfaktaki kırmızı kupayı al, ofisteki masaya bırak" --scene home_office
    python main.py "Kupayı getir" --scene home_office --mode llm_only
    python main.py "..." --scene home_office --llm-mode real      # Gemini, .env'de GEMINI_API_KEY

Modlar:
    verified (varsayılan): plan grounding ve doğrulamadan geçer, yalnızca "execute" kararında yürütülür.
    llm_only: plan grounding ve doğrulama olmadan doğrudan BT'ye verilir ("sadece LLM" deney koşulu).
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
    Plan,
    PlanStep,
    SceneGraph,
    VerificationIssue,
    VerificationResult,
)
from src.language import CommandInterpreter
from src.perception.grounding import ground_plan

Grounding = dict[int, dict[str, GroundingResult]]

ISSUE_TYPE = {"ambiguous": "ambiguous_reference", "not_found": "object_not_found"}


# Tuğba'nın src/verification modülü gelince bununla değiştirilecek.
def _temporary_verify(plan: Plan, grounding: Grounding, scene: SceneGraph) -> VerificationResult:
    """Geçici doğrulayıcı: yalnızca açıklama gereken durumları yakalar, başka kontrol yapmaz.

    Plan açıklama istiyorsa veya bir argüman tek bir kimliğe eşlenemediyse "clarify";
    değilse "execute" ve argümanları grounding'den gelen kimliklerle doldurulmuş adımlar.
    """
    if plan.status == "needs_clarification":
        return VerificationResult(decision="clarify", message_to_user=plan.clarification_question)

    issues = [
        VerificationIssue(step=step_id, type=ISSUE_TYPE[result.status],
                          detail=f'"{result.mention}" ({arg}): {result.status} {result.candidates}')
        for step_id, args in grounding.items()
        for arg, result in args.items()
        if result.status != "unique"
    ]
    if issues:
        lines = [_clarify_line(result) for args in grounding.values() for result in args.values()
                 if result.status != "unique"]
        return VerificationResult(decision="clarify", issues=issues, message_to_user=" ".join(lines))

    grounded_steps = [
        step.model_copy(update={"args": {arg: grounding[step.id][arg].candidates[0] for arg in step.args}})
        for step in plan.steps
    ]
    return VerificationResult(decision="execute", grounded_steps=grounded_steps)


def _clarify_line(result: GroundingResult) -> str:
    if result.status == "ambiguous":
        return f'"{result.mention}" birden çok şeye uyuyor ({", ".join(result.candidates)}). Hangisini kastediyorsunuz?'
    return f'"{result.mention}" sahnede bulunamadı.'


verify = _temporary_verify   # Tuğba'nın modülü gelince: from src.verification import verify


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


def run(command: str, scene_id: str = "home_office", mode: str = "verified",
        client: LLMClient | None = None, log: Callable[[str], None] = print) -> dict:
    """Komutu çalıştırır; her aşamayı ``log`` ile yazar ve ara sonuçları döndürür.

    Dönen sözlük: plan, grounding, verification, execution (yürütülmediyse None) ve world.
    """
    client = client or LLMClient(mode="mock")
    world = SymbolicWorld(scene_id)
    scene = world.get_scene_graph()
    out = {"plan": None, "grounding": None, "verification": None, "execution": None, "world": world}
    log(f"Komut: {command}")
    log(f"Sahne: {scene_id} | Mod: {mode} | LLM: {client.mode}")

    interpreter = CommandInterpreter(client=client, mode=mode)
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
        if verification.decision != "execute":
            log(f"   kullanıcıya: {verification.message_to_user}")
            log("   hiçbir eylem yürütülmedi")
            return out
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Komutu uçtan uca çalıştırır: dil -> grounding -> doğrulama -> BT")
    parser.add_argument("command", help="Doğal dil komutu (tırnak içinde)")
    parser.add_argument("--scene", default="home_office", help="Sahne kimliği (simulation/symbolic/scenes)")
    parser.add_argument("--mode", choices=["verified", "llm_only"], default="verified")
    parser.add_argument("--llm-mode", choices=["mock", "real"], default="mock")
    args = parser.parse_args(argv)

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # Windows konsolunda Türkçe karakterler için

    out = run(args.command, args.scene, args.mode, LLMClient(mode=args.llm_mode))
    verification, execution = out["verification"], out["execution"]
    if verification is not None and verification.decision == "clarify":
        return 0
    return 0 if execution is not None and execution.success else 1


if __name__ == "__main__":
    raise SystemExit(main())
