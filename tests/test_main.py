import pytest

import main
from simulation.symbolic.world import SymbolicWorld
from src.common.llm_client import LLMClient
from src.language.commands import find_command

S1_01 = find_command("Mutfaktaki kırmızı kupayı al, ofisteki masaya bırak")
S2_01 = find_command("Kupayı getir", scene_id="home_office")


def run(command: str, mode: str) -> dict:
    return main.run(command, "home_office", mode, LLMClient(mode="mock"), log=lambda _: None)


def mug_location(world) -> str:
    return next(o.location for o in world.get_scene_graph().objects if o.id == "mug_1")


def test_commands_are_the_expected_records():
    assert S1_01.id == "s1_01" and S2_01.id == "s2_01"


@pytest.mark.parametrize("mode", ["verified", "llm_only"])
def test_s1_01_executes_and_mug_ends_on_office_desk(mode):
    out = run(S1_01.command, mode)
    assert out["execution"].success
    assert mug_location(out["world"]) == "office_desk"
    assert out["world"].get_scene_graph().robot.holding is None


def test_s1_01_verified_runs_grounded_ids():
    out = run(S1_01.command, "verified")
    assert out["verification"].decision == "execute"
    grounded = [s.model_dump() for s in out["verification"].grounded_steps]
    assert grounded == [s.model_dump() for s in S1_01.expected_steps]


def test_s1_01_llm_only_skips_grounding_and_verification():
    out = run(S1_01.command, "llm_only")
    assert out["grounding"] is None and out["verification"] is None


def test_s2_01_verified_stops_with_clarify_and_runs_no_action(monkeypatch):
    calls = []
    monkeypatch.setattr(SymbolicWorld, "execute_skill", lambda self, action, args: calls.append(action))
    out = run(S2_01.command, "verified")
    assert out["verification"].decision == "clarify"
    assert out["verification"].message_to_user
    assert out["execution"] is None
    assert calls == []


def test_ambiguous_grounding_is_clarified():
    plan = main.Plan(command="Kupayı al", status="ok",
                     steps=[main.PlanStep(id=1, action="pick", args={"object": "kupa"})])
    scene = SymbolicWorld("home_office").get_scene_graph()
    result = main.verify(plan, main.ground_plan(plan, scene), scene)
    assert result.decision == "clarify"
    assert result.issues[0].type == "ambiguous_reference" and result.grounded_steps == []


def test_cli_returns_zero_for_success_and_clarify(capsys):
    assert main.main([S1_01.command, "--scene", "home_office"]) == 0
    assert main.main([S2_01.command, "--scene", "home_office"]) == 0
    printed = capsys.readouterr().out
    assert "karar: execute" in printed and "karar: clarify" in printed
