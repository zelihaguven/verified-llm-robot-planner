import json
from types import SimpleNamespace

import pytest

import main
from simulation.symbolic.world import SymbolicWorld
from src.common.llm_client import LLMClient
from src.language.commands import find_command, load_commands
from src.language.lexicon import id_to_mention
from src.perception.scene_update import SceneChange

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
    assert main.main([S1_01.command, "--scene", "home_office", "--llm-mode", "mock"]) == 0
    assert main.main([S2_01.command, "--scene", "home_office", "--llm-mode", "mock"]) == 0
    printed = capsys.readouterr().out
    assert "karar: execute" in printed and "karar: clarify" in printed


# --- Yürütme hatası -> yeniden planlama döngüsü (issue #21, senaryo 6) ---------

S6_01 = next(c for c in load_commands() if c.id == "s6_01")


class ScriptedClient:
    """Her çağrıda sıradaki planı döndüren sahte LLM (mock LLM ikinci çağrıda da eski planı verirdi)."""

    mode = "scripted"

    def __init__(self, *step_lists):
        scene = SymbolicWorld("home_office").get_scene_graph()
        self.responses = [json.dumps({
            "command": S6_01.command, "status": "ok", "clarification_question": None,
            "steps": [{"id": s.id, "action": s.action,
                       "args": {k: id_to_mention(v, scene) for k, v in s.args.items()}} for s in steps],
        }, ensure_ascii=False) for steps in step_lists]
        self.calls = 0

    def generate(self, prompt, **kwargs):
        self.calls += 1
        return self.responses[self.calls - 1]


def run_s6(client) -> dict:
    return main.run(S6_01.command, "home_office", "verified", client, log=lambda _: None,
                    perturbation=S6_01.perturbation)


def test_s6_01_replans_after_environment_change():
    client = ScriptedClient(S6_01.mock_llm.steps, S6_01.expected_adapted_steps)
    out = run_s6(client)

    first, last = out["executions"][0], out["execution"]
    assert not first.success and first.failed_step == 2 and first.reason == "robot_not_at_object"
    assert out["changes"] == [SceneChange(object_id="mug_1", kind="moved",
                                          old="kitchen_table", new="office_desk")]
    assert client.calls == 2
    assert [s.model_dump() for s in out["verification"].grounded_steps] == \
           [s.model_dump() for s in S6_01.expected_adapted_steps]
    assert last.success and out["safe_stop"] is None
    assert mug_location(out["world"]) == "office_shelf"


def test_s6_01_safe_stop_after_two_retries(monkeypatch):
    # Mock LLM her seferinde eski planı verir: kupa artık mutfak masasında olmadığı için her deneme düşer.
    calls = []
    original = SymbolicWorld.execute_skill

    def counting(self, action, args):
        calls.append(action)
        return original(self, action, args)

    monkeypatch.setattr(SymbolicWorld, "execute_skill", counting)
    out = run_s6(LLMClient(mode="mock"))

    assert len(out["executions"]) == main.MAX_RETRIES + 1
    assert all(not r.success and r.failed_step == 2 for r in out["executions"])
    assert out["safe_stop"] and "robot_not_at_object" in out["safe_stop"]
    assert len(out["changes"]) == 1                  # değişiklik yalnızca bir kez bulunur
    assert calls == ["navigate", "pick", "pick", "pick"]   # durduktan sonra başka eylem yok
    assert mug_location(out["world"]) == "office_desk"
    assert out["world"].get_scene_graph().robot.holding is None


def test_cli_perturb_returns_one_on_safe_stop(capsys):
    assert main.main([S6_01.command, "--perturb", "s6_01", "--llm-mode", "mock"]) == 1
    assert "GÜVENLİ DURMA" in capsys.readouterr().out


# --- LLM modu: --llm-mode verilmezse .env'deki LLM_MODE --------------------------

def cli_llm_mode(monkeypatch, argv) -> str:
    seen = {}

    def fake_run(command, scene_id, mode, client, **kwargs):
        seen["mode"] = client.mode
        return {"verification": None, "execution": None}

    monkeypatch.setattr(main, "run", fake_run)
    main.main([S1_01.command, *argv])
    return seen["mode"]


def test_cli_uses_llm_mode_from_env_when_flag_missing(monkeypatch):
    monkeypatch.setenv("LLM_MODE", "real")
    assert cli_llm_mode(monkeypatch, []) == "real"


def test_cli_flag_overrides_env_llm_mode(monkeypatch):
    monkeypatch.setenv("LLM_MODE", "real")
    assert cli_llm_mode(monkeypatch, ["--llm-mode", "mock"]) == "mock"


# --- Dünya seçimi: --world symbolic|ai2thor (issue #22) ---------------------------

def test_cli_world_defaults_to_symbolic_home_office(monkeypatch):
    seen = {}

    def fake_run(command, scene_id, mode, client, world=None, **kwargs):
        seen.update(scene_id=scene_id, world=world)
        return {"verification": None, "execution": None}

    monkeypatch.setattr(main, "run", fake_run)
    main.main([S1_01.command, "--llm-mode", "mock"])
    assert seen["scene_id"] == "home_office" and isinstance(seen["world"], SymbolicWorld)


def test_cli_perturb_is_rejected_for_ai2thor_before_opening_it(monkeypatch):
    monkeypatch.setattr(main, "_make_world", lambda *a: pytest.fail("dünya açılmamalıydı"))
    with pytest.raises(SystemExit):
        main.main([S6_01.command, "--world", "ai2thor", "--perturb", "s6_01", "--llm-mode", "mock"])


def test_scenario_1_runs_in_ai2thor_floorplan1():
    pytest.importorskip("ai2thor")  # kurulu değilse atlanır
    from simulation.ai2thor.world import AI2ThorWorld

    source, target = "CounterTop|-01.87|+00.95|-01.21", "CounterTop|+00.69|+00.95|-02.48"
    world = AI2ThorWorld("FloorPlan1")
    try:
        mug = next(o.id for o in world.get_scene_graph().objects if o.type == "Mug")
        steps = [{"id": 1, "action": "navigate", "args": {"target": source}},
                 {"id": 2, "action": "pick", "args": {"object": mug}},
                 {"id": 3, "action": "navigate", "args": {"target": target}},
                 {"id": 4, "action": "place", "args": {"target": target}}]
        reply = json.dumps({"command": "Kupayı öbür tezgaha taşı", "status": "ok", "steps": steps})
        client = SimpleNamespace(mode="scripted", generate=lambda prompt, **kwargs: reply)
        out = main.run("Kupayı öbür tezgaha taşı", "FloorPlan1", "llm_only", client,
                       log=lambda _: None, world=world)
        assert out["execution"].success
        assert next(o.location for o in world.get_scene_graph().objects if o.id == mug) == target
    finally:
        world.close()
