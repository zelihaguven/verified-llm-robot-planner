"""data/mock/plans: 5 doğru + 5 hatalı plan, beklenen kararlarıyla (Kişi 4)."""
import json
from pathlib import Path

import pytest

from simulation.symbolic.world import SymbolicWorld
from src.execution.bt_executor import execute
from src.interfaces import Plan
from src.perception.grounding import ground_plan
from src.verification import verify

PLANS_DIR = Path(__file__).resolve().parents[1] / "data" / "mock" / "plans"
EXPECTED = json.loads((PLANS_DIR / "expected.json").read_text(encoding="utf-8"))["plans"]


def _load(entry: dict) -> Plan:
    return Plan.model_validate_json((PLANS_DIR / entry["file"]).read_text(encoding="utf-8"))


def test_five_valid_and_five_invalid_plans():
    kinds = [e["kind"] for e in EXPECTED]
    assert kinds.count("valid") == 5 and kinds.count("invalid") == 5
    assert {p.name for p in PLANS_DIR.glob("*.json")} - {"expected.json"} == {e["file"] for e in EXPECTED}


@pytest.mark.parametrize("entry", EXPECTED, ids=[e["file"] for e in EXPECTED])
def test_mock_plan_gets_expected_decision(entry):
    plan = _load(entry)
    scene = SymbolicWorld(entry["scene_id"]).get_scene_graph()
    result = verify(plan, ground_plan(plan, scene), scene)
    assert result.decision == entry["expected_decision"]
    assert set(entry["expected_issue_types"]) <= {i.type for i in result.issues}
    if result.decision in ("clarify", "safe_stop"):
        assert result.grounded_steps == [] and result.message_to_user


@pytest.mark.parametrize("entry", [e for e in EXPECTED if e["expected_decision"] in ("execute", "adapt")],
                         ids=lambda e: e["file"])
def test_verified_steps_execute_successfully_in_symbolic_world(entry):
    plan = _load(entry)
    world = SymbolicWorld(entry["scene_id"])
    scene = world.get_scene_graph()
    result = verify(plan, ground_plan(plan, scene), scene)
    outcome = execute(result.grounded_steps, world)
    assert outcome.success, outcome
