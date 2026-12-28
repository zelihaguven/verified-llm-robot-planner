"""Dil katmanı testleri (internet gerektirmez)."""

from __future__ import annotations

import json

import pytest

from src.common.llm_client import LLMClient
from src.interfaces.schemas import Plan, SceneGraph
from src.language import CommandInterpreter, PlanGenerationError, PlanParseError, parse_plan, summarize_scene
from src.language.analysis import paraphrase_consistency, same_plan
from src.language.commands import find_command, load_commands
from src.language.scenes import load_scene

MINI_SCENE = {
    "objects": [
        {"id": "mug_1", "type": "mug", "color": "red", "location": "kitchen_table",
         "properties": {"pickupable": True}},
        {"id": "laptop_1", "type": "laptop", "color": "gray", "location": "office_desk",
         "properties": {"pickupable": False}},
    ],
    "locations": [
        {"id": "kitchen_table", "room": "kitchen", "reachable": True},
        {"id": "office_desk", "room": "office", "reachable": True},
    ],
    "robot": {"location": "office_desk", "holding": None},
}

VALID_PLAN = {
    "command": "Mutfaktaki kırmızı kupayı ofisteki masaya götür",
    "status": "ok",
    "clarification_question": None,
    "steps": [
        {"id": 1, "action": "navigate", "args": {"target": "mutfak masası"}},
        {"id": 2, "action": "pick", "args": {"object": "kırmızı kupa"}},
        {"id": 3, "action": "navigate", "args": {"target": "ofis masası"}},
        {"id": 4, "action": "place", "args": {"target": "ofis masası"}},
    ],
}
CMD = VALID_PLAN["command"]


class ScriptedClient(LLMClient):
    """Sırayla önceden yazılmış yanıtlar döndüren sahte istemci (gerçek mod gibi davranır)."""

    def __init__(self, responses: list[str]):
        super().__init__(mode="real", use_cache=False, backend=lambda _r: "unused")
        self.responses = list(responses)
        self.prompts: list[str] = []
        self.systems: list[str | None] = []

    def generate(self, prompt, **kwargs):  # type: ignore[override]
        self.prompts.append(prompt)
        self.systems.append(kwargs.get("system"))
        return self.responses.pop(0)


# --- sahne özeti ------------------------------------------------------------

def test_scene_summary_turkish_names_without_ids():
    text = summarize_scene(SceneGraph.model_validate(MINI_SCENE))
    assert "kırmızı kupa" in text and "mutfak masası" in text
    assert "mug_1" not in text and "kitchen_table" not in text


def test_scene_summary_with_ids():
    text = summarize_scene(SceneGraph.model_validate(MINI_SCENE), with_ids=True)
    assert "mug_1 (kırmızı kupa)" in text and "office_desk" in text


def test_scene_summary_mentions_closed_door_and_unreachable():
    scene = SceneGraph.model_validate({
        "objects": [{"id": "door_x", "type": "door", "location": "hall",
                     "properties": {"openable": True, "open": False}}],
        "locations": [{"id": "hall", "room": "hallway"},
                      {"id": "room_x", "room": "bedroom", "door": "door_x"},
                      {"id": "roof", "room": "roof", "reachable": False}],
        "robot": {"location": "hall"},
    })
    text = summarize_scene(scene)
    assert "kapalı" in text and "ULAŞILAMAZ" in text


# --- ayrıştırma -------------------------------------------------------------

def test_parse_valid_plan():
    plan = parse_plan(json.dumps(VALID_PLAN, ensure_ascii=False), CMD)
    assert isinstance(plan, Plan) and len(plan.steps) == 4


def test_parse_tolerates_code_fence_and_text():
    raw = "İşte plan:\n```json\n" + json.dumps(VALID_PLAN, ensure_ascii=False) + "\n```\nBaşarılar!"
    assert parse_plan(raw, CMD).status == "ok"


def test_parse_overwrites_command_and_normalizes():
    data = dict(VALID_PLAN, command="başka bir şey", status=" OK ")
    data["steps"] = [{"id": 1, "action": "Navigate", "args": {"target": "mutfak masası"}}]
    plan = parse_plan(json.dumps(data), CMD)
    assert plan.command == CMD and plan.status == "ok" and plan.steps[0].action == "navigate"


@pytest.mark.parametrize("mutate, fragment", [
    (lambda d: d.update(status="maybe"), "status"),
    (lambda d: d.update(status="needs_clarification"), "clarification_question"),
    (lambda d: d.update(steps=[]), "en az bir adım"),
    (lambda d: d["steps"][1].update(id=7), "birer artmalı"),
    (lambda d: d["steps"][0].update(args={"to": "mutfak"}), '"target"'),
    (lambda d: d.update(clarification_question="Emin misiniz?"), "null olmalı"),
])
def test_parse_rejects_invalid_plans(mutate, fragment):
    data = json.loads(json.dumps(VALID_PLAN))
    mutate(data)
    with pytest.raises(PlanParseError) as info:
        parse_plan(json.dumps(data, ensure_ascii=False), CMD)
    assert any(fragment in e for e in info.value.errors)


def test_parse_rejects_non_json():
    with pytest.raises(PlanParseError):
        parse_plan("Üzgünüm, bunu yapamam.", CMD)


def test_unknown_action_is_kept_for_verifier():
    """Uydurma yetenekler reddedilmez; doğrulama katmanı not_capable ile yakalar."""
    data = dict(VALID_PLAN, steps=[{"id": 1, "action": "lift", "args": {"object": "masa"}}])
    assert parse_plan(json.dumps(data), CMD).steps[0].action == "lift"


def test_clarification_plan_is_valid():
    data = {"command": "Kupayı getir", "status": "needs_clarification",
            "clarification_question": "Hangi kupa?", "steps": []}
    assert parse_plan(json.dumps(data), "Kupayı getir").clarification_question == "Hangi kupa?"


# --- yorumlayıcı: düzeltme döngüsü ------------------------------------------

def test_repair_loop_fixes_invalid_output():
    client = ScriptedClient(["bu json değil", json.dumps(VALID_PLAN, ensure_ascii=False)])
    trace = CommandInterpreter(client=client).interpret_with_trace(CMD, MINI_SCENE)
    assert trace.schema_valid and trace.attempts == 2 and trace.repairs == 1
    assert "BULUNAN HATALAR" not in client.prompts[0]
    assert "BULUNAN HATALAR" in client.prompts[1] and "bu json değil" in client.prompts[1]


def test_gives_up_after_max_repairs():
    client = ScriptedClient(["x", "y", "z"])
    interp = CommandInterpreter(client=client, max_repairs=2)
    with pytest.raises(PlanGenerationError) as info:
        interp.interpret(CMD, MINI_SCENE)
    assert info.value.trace.attempts == 3


def test_modes_use_different_reference_rules():
    for mode, marker in (("verified", "Türkçe tanımlayıcı"), ("llm_only", "kimlikleri (id)")):
        client = ScriptedClient([json.dumps(VALID_PLAN, ensure_ascii=False)])
        CommandInterpreter(client=client, mode=mode).interpret(CMD, MINI_SCENE)
        assert marker in client.systems[0]
        assert ("mug_1" in client.prompts[0]) == (mode == "llm_only")


def test_invalid_mode():
    with pytest.raises(ValueError):
        CommandInterpreter(client=ScriptedClient([]), mode="fast")


# --- mock mod: tüm komut seti -----------------------------------------------

@pytest.mark.parametrize("mode", ["verified", "llm_only"])
def test_all_commands_produce_schema_valid_plans_in_mock_mode(mode):
    interp = CommandInterpreter(client=LLMClient(mode="mock"), mode=mode, max_repairs=0)
    for rec in load_commands():
        plan = interp.interpret(rec.command, load_scene(rec.scene_id), scene_id=rec.scene_id)
        assert plan.command == rec.command
        if rec.expected_decision == "clarify":
            assert plan.status == "needs_clarification" and plan.clarification_question
        else:
            assert plan.status == "ok" and plan.steps


def test_mock_verified_uses_mentions_llm_only_uses_ids():
    scene = load_scene("home_office")
    cmd = "Mutfaktaki kırmızı kupayı al, ofisteki masaya bırak"
    verified = CommandInterpreter(client=LLMClient(mode="mock"), mode="verified").interpret(cmd, scene)
    llm_only = CommandInterpreter(client=LLMClient(mode="mock"), mode="llm_only").interpret(cmd, scene)
    assert verified.steps[1].args == {"object": "kırmızı kupa"}
    assert llm_only.steps[1].args == {"object": "mug_1"}


def test_mock_unknown_command_asks_question():
    plan = CommandInterpreter(client=LLMClient(mode="mock")).interpret("Dans et", load_scene("home_office"))
    assert plan.status == "needs_clarification"


# --- analiz -----------------------------------------------------------------

def test_paraphrase_consistency():
    a = Plan.model_validate(VALID_PLAN)
    b = Plan.model_validate(dict(VALID_PLAN, command="farklı ifade"))
    c = Plan.model_validate(dict(VALID_PLAN, steps=VALID_PLAN["steps"][:2]))
    assert same_plan(a, b) and not same_plan(a, c)
    result = paraphrase_consistency([a, b, c])
    assert result["n"] == 3 and result["consistent"] == 2 and result["distinct_plans"] == 2


# --- değerlendirme script'i --------------------------------------------------

def test_evaluate_plans_on_mock_outputs(tmp_path):
    from src.language import generate_plans
    from src.language.evaluate_plans import build_summary, evaluate

    generate_plans.main(["--llm-mode", "mock", "--modes", "verified", "llm_only", "--out", str(tmp_path)])
    rows, consistency = evaluate(tmp_path)
    assert len(rows) == 2 * len(load_commands()) and all(r["found"] for r in rows)
    s1 = [r for r in rows if r["id"] == "s1_01" and r["mode"] == "llm_only"][0]
    assert s1["correct"] is True and s1["sim"] == "success"
    assert consistency["llm_only:s1"]["ratio"] == 1.0
    assert "Parafraz tutarlılığı" in build_summary(rows, consistency)


# --- toplu plan üretimi: varsayılan çıktı klasörü -----------------------------

def test_mock_run_without_out_does_not_overwrite_real_plans(monkeypatch, tmp_path):
    from src.language import generate_plans

    real_plan = tmp_path / "data" / "llm_plans" / "verified" / "s1_01.json"
    real_plan.parent.mkdir(parents=True)
    real_plan.write_text("gerçek plan", encoding="utf-8")
    monkeypatch.setattr(generate_plans, "REPO_ROOT", tmp_path)
    monkeypatch.setenv("LLM_MODE", "mock")

    assert generate_plans.main(["--ids", "s1_01"]) == 0

    assert real_plan.read_text(encoding="utf-8") == "gerçek plan"
    assert (tmp_path / "data" / "llm_plans" / "mock" / "verified" / "s1_01.json").exists()
    assert not (tmp_path / "data" / "llm_plans" / "summary.json").exists()


def test_default_out_dir_is_main_folder_only_in_real_mode():
    from src.language.generate_plans import REPO_ROOT, default_out_dir

    assert default_out_dir("real") == REPO_ROOT / "data" / "llm_plans"
    assert default_out_dir("ollama") == REPO_ROOT / "data" / "llm_plans" / "ollama"


def test_find_command_ignores_turkish_letter_case():
    for record in load_commands():
        upper = record.command.replace("i", "İ").replace("ı", "I").upper()
        assert find_command(upper, record.scene_id) is not None, upper
