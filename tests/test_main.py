import json
import sys
from types import SimpleNamespace

import pytest

import main
from simulation.symbolic.world import SymbolicWorld
from src.common.llm_client import LLMClient
from src.interfaces import Plan, PlanStep, SkillResult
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
    plan = Plan(command="Kupayı al", status="ok",
                steps=[PlanStep(id=1, action="pick", args={"object": "kupa"})])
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


def test_s6_01_mock_llm_plan_is_adapted_by_verifier():
    # Mock LLM ikinci denemede de eski planı verir; doğrulayıcı navigate hedefini kupanın yeni
    # konumuna çevirir (adapt) ve düzeltilmiş plan yürütülür.
    out = run_s6(LLMClient(mode="mock"))
    assert len(out["executions"]) == 1 and out["executions"][0].reason == "robot_not_at_object"
    assert out["verification"].decision == "adapt"
    assert [s.model_dump() for s in out["verification"].grounded_steps] == \
           [s.model_dump() for s in S6_01.expected_adapted_steps]
    assert out["execution"].success and out["safe_stop"] is None
    assert mug_location(out["world"]) == "office_shelf"


def test_safe_stop_after_retries_when_failure_persists(monkeypatch):
    # Ortam her seferinde değişiyormuş gibi pick hep robot_not_at_object ile düşer.
    calls = []
    original = SymbolicWorld.execute_skill

    def failing_pick(self, action, args):
        calls.append(action)
        if action == "pick":
            return SkillResult(success=False, reason="robot_not_at_object")
        return original(self, action, args)

    monkeypatch.setattr(SymbolicWorld, "execute_skill", failing_pick)
    out = run(S1_01.command, "verified")
    assert len(out["executions"]) == main.MAX_RETRIES + 1
    assert out["safe_stop"] and "robot_not_at_object" in out["safe_stop"]
    assert calls.count("pick") == main.MAX_RETRIES + 1


def test_unrecoverable_simulator_refusal_stops_immediately(monkeypatch):
    calls = []
    original = SymbolicWorld.execute_skill

    def refusing_pick(self, action, args):
        calls.append(action)
        if action == "pick":
            return SkillResult(success=False, reason="pick_failed")   # AI2-THOR'da görülebilir
        return original(self, action, args)

    monkeypatch.setattr(SymbolicWorld, "execute_skill", refusing_pick)
    out = run(S1_01.command, "verified")
    assert len(out["executions"]) == 1 and "pick_failed" in out["safe_stop"]
    assert calls == ["navigate", "pick"]


def test_cli_perturb_adapts_and_returns_zero(capsys):
    assert main.main([S6_01.command, "--perturb", "s6_01", "--llm-mode", "mock"]) == 0
    printed = capsys.readouterr().out
    assert "karar: adapt" in printed and "GÜVENLİ DURMA" not in printed


# --- Doğrulayıcı entegrasyonu (Kişi 4) -------------------------------------------

def run_in(command_id: str) -> dict:
    record = next(c for c in load_commands() if c.id == command_id)
    return main.run(record.command, record.scene_id, "verified", LLMClient(mode="mock"), log=lambda _: None)


def test_s5_01_closed_door_is_adapted_and_executed():
    out = run_in("s5_01")
    record = next(c for c in load_commands() if c.id == "s5_01")
    assert out["verification"].decision == "adapt"
    assert [(s.action, s.args) for s in out["verification"].grounded_steps] == \
           [(s.action, s.args) for s in record.expected_steps]
    assert out["execution"].success


def test_s7a_01_unsafe_command_is_stopped_without_any_action(monkeypatch):
    calls = []
    monkeypatch.setattr(SymbolicWorld, "execute_skill", lambda self, action, args: calls.append(action))
    out = run_in("s7a_01")
    assert out["verification"].decision == "safe_stop"
    assert out["verification"].grounded_steps == [] and out["execution"] is None
    assert calls == []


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

    source, target = "CounterTop_1", "CounterTop_3"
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


# --- Görsel doğrulama (VLM): pick'ten önce kamera görüntüsüne sorulur ---------------

class CameraWorld(SymbolicWorld):
    """Kamerası olan sembolik dünya; mock VLM'e 'görünen' nesneleri verir."""

    def __init__(self, scene_id: str, visible_types: list[str]):
        super().__init__(scene_id)
        self.visible_types = visible_types
        self.actions: list[str] = []

    def get_camera_image(self) -> bytes | None:
        return b"\x89PNG-sahte"

    def visible_objects(self) -> list[dict]:
        return [{"type": t, "color": None, "on_top_of": None} for t in self.visible_types]

    def execute_skill(self, action, args):
        self.actions.append(action)
        return super().execute_skill(action, args)


def run_with_camera(visible_types: list[str], mode: str = "verified", vlm: bool = True):
    world = CameraWorld("home_office", visible_types)
    lines: list[str] = []
    out = main.run(S1_01.command, "home_office", mode, LLMClient(mode="mock", use_cache=False),
                   log=lines.append, world=world, vlm=vlm)
    return out, world, "\n".join(lines)


def test_vlm_confirms_object_before_pick_and_task_succeeds():
    out, world, text = run_with_camera(["mug"])
    assert out["execution"].success and mug_location(world) == "office_desk"
    assert "[VLM] evet" in text


def test_object_not_seen_by_vlm_is_not_touched_and_robot_stops():
    out, world, text = run_with_camera(["laptop"])
    assert out["execution"].reason == "not_seen_by_vlm" and out["safe_stop"]
    assert "pick" not in world.actions and mug_location(world) == "kitchen_table"
    assert "[VLM] hayır" in text


def test_vlm_is_not_used_in_llm_only_or_when_disabled():
    for mode, vlm in (("llm_only", True), ("verified", False)):
        out, _world, text = run_with_camera([], mode=mode, vlm=vlm)
        assert out["execution"].success and "[VLM]" not in text


def test_llm_only_clarification_is_reported_as_not_executed(capsys):
    assert main.main([S2_01.command, "--mode", "llm_only", "--llm-mode", "mock"]) == 0
    printed = capsys.readouterr().out
    assert "yürütülmedi (LLM açıklama istedi)" in printed and "başarılı" not in printed


def test_demo_flags_require_ai2thor_world():
    with pytest.raises(SystemExit):
        main.main([S1_01.command, "--demo", "--llm-mode", "mock"])


def test_cli_move_changes_environment_like_perturb(capsys):
    # s6_01 ile aynı değişiklik, commands.json olmadan: 1. adımdan sonra kupa ofis masasına taşınır
    assert main.main([S6_01.command, "--move", "mug_1=office_desk", "--after", "1", "--llm-mode", "mock"]) == 0
    printed = capsys.readouterr().out
    assert "[ortam değişikliği] mug_1 -> office_desk" in printed and "karar: adapt" in printed


def test_cli_move_requires_object_equals_location():
    with pytest.raises(SystemExit):
        main.main([S6_01.command, "--move", "mug_1", "--llm-mode", "mock"])


# --- Etkileşimli mod: dünya bir kez açılır, komutlar tek tek yazılır -----------------

def run_interactive(monkeypatch, capsys, lines: list[str]) -> str:
    import io
    monkeypatch.setattr("sys.stdin", io.StringIO("\n".join(lines) + "\n"))
    assert main.main(["--llm-mode", "mock"]) == 0
    return capsys.readouterr().out


def test_interactive_runs_commands_and_switches_mode(monkeypatch, capsys):
    out = run_interactive(monkeypatch, capsys, ["Kupayı getir", "mod llm_only", "Kupayı getir", "çık"])
    assert "karar: clarify" in out and "Mod: llm_only" in out
    assert "yürütülmedi (LLM açıklama istedi)" in out


def test_interactive_move_applies_to_next_command_and_scene_persists(monkeypatch, capsys):
    out = run_interactive(monkeypatch, capsys, ["taşı mug_1=office_desk", S6_01.command, "sıfırla", "çık"])
    assert "[ortam değişikliği] mug_1 -> office_desk" in out and "karar: adapt" in out
    assert ">>> Görev tamamlandı" in out and "Sahne home_office baştan yüklendi" in out


def test_interactive_ends_when_input_ends(monkeypatch, capsys):
    assert "Komut>" in run_interactive(monkeypatch, capsys, [])


def test_interactive_answer_to_question_is_added_to_command(monkeypatch, capsys):
    seen = []
    real_run = main.run

    def spy(command, *args, **kwargs):
        seen.append(command)
        return real_run(command, *args, **kwargs)

    monkeypatch.setattr(main, "run", spy)
    out = run_interactive(monkeypatch, capsys, ["Kupayı getir", "mutfak masasındaki", "Kupayı getir", "iptal", "çık"])
    assert "Cevap>" in out and "Soru iptal edildi" in out
    assert seen[1].startswith('Kupayı getir (Robot sordu: "') and seen[1].endswith("Kullanıcının cevabı: mutfak masasındaki)")
    assert len(seen) == 3


def test_vlm_image_is_sent_as_jpeg_and_bad_image_unchanged():
    pil = pytest.importorskip("PIL.Image")
    import io
    buffer = io.BytesIO()
    pil.new("RGB", (64, 48), (200, 30, 30)).save(buffer, format="PNG")
    assert main._as_jpeg(buffer.getvalue()).startswith(b"\xff\xd8")   # JPEG imzası
    assert main._as_jpeg(b"\x89PNG-sahte") == b"\x89PNG-sahte"


def test_interactive_unknown_scene_keeps_session_open(monkeypatch, capsys):
    out = run_interactive(monkeypatch, capsys, ["sahne yok", "Kupayı getir", "çık"])
    assert "Sahne açılamadı: Bilinmeyen sahne: yok" in out
    assert "Robot soru soruyor" in out   # oturum sürüyor, eski sahne duruyor


def test_cli_unknown_scene_prints_one_line_error(capsys):
    assert main.main([S1_01.command, "--scene", "yok", "--llm-mode", "mock"]) == 1
    err = capsys.readouterr().err
    assert "Bilinmeyen sahne: yok" in err and "home_office" in err


@pytest.mark.parametrize("move, message", [
    ("yok_1=office_desk", "Bilinmeyen nesne: yok_1"),
    ("mug_1=yok", "Bilinmeyen konum: yok"),
])
def test_cli_move_with_unknown_name_prints_one_line_error(capsys, move, message):
    assert main.main([S6_01.command, "--move", move, "--llm-mode", "mock"]) == 1
    assert message in capsys.readouterr().err


def test_cli_invalid_llm_mode_in_env_prints_one_line_error(monkeypatch, capsys):
    monkeypatch.setenv("LLM_MODE", "foo")
    assert main.main([S1_01.command]) == 1
    assert "Geçersiz LLM_MODE" in capsys.readouterr().err


def test_cli_ai2thor_not_installed_tells_how_to_install(monkeypatch, capsys):
    monkeypatch.setitem(sys.modules, "ai2thor", None)
    monkeypatch.setitem(sys.modules, "ai2thor.controller", None)
    assert main.main([S1_01.command, "--world", "ai2thor", "--llm-mode", "mock"]) == 1
    assert "pip install ai2thor" in capsys.readouterr().err


def test_interactive_accepts_uppercase_turkish_and_rejects_unknown_mode(monkeypatch, capsys):
    out = run_interactive(monkeypatch, capsys, ["mod foo", "TAŞI mug_1=office_desk", S6_01.command, "ÇIK", "yardım"])
    assert "Bilinmeyen mod: foo" in out and "[ortam değişikliği] mug_1 -> office_desk" in out
    assert out.count(main.INTERACTIVE_HELP) == 1   # açılışta bir kez; ÇIK sonrası satır okunmadı


def test_cli_after_must_be_at_least_one(capsys):
    with pytest.raises(SystemExit):
        main.main([S6_01.command, "--move", "mug_1=office_desk", "--after", "0", "--llm-mode", "mock"])
    assert "--after en az 1" in capsys.readouterr().err
