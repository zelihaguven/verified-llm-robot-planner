"""Deney modülü (experiments/) testleri (Kişi 4). İnternet ve API anahtarı gerekmez."""
import csv
import xml.etree.ElementTree as ET

import pytest

from experiments import metrics
from experiments.plan_sources import RecordedPlanSource, make_source
from experiments.run_experiments import main, run_source
from experiments.runner import CONDITIONS, expected_goal, run_command
from experiments.scenarios import check_coverage, load_experiment_commands
from simulation.symbolic.world import SymbolicWorld

SUBSET = ["s1_01", "s2_01", "s4_01", "s5_01", "s6_01", "s7a_01", "s7b_01", "s8_01"]


def by_id(rows, command_id, condition):
    return [r for r in rows if r["command_id"] == command_id and r["condition"] == condition]


# --- Metrik tanımları ---------------------------------------------------------------

def test_ratio_handles_zero_denominator():
    r = metrics.ratio(0, 0)
    assert r.value is None and r.text() == "tanımsız (0/0)"


def test_ratio_rejects_impossible_values():
    with pytest.raises(ValueError):
        metrics.ratio(3, 2)


def row(**kw):
    base = {"condition": "B_llm_verified", "scenario": 1, "scenario_name": "x", "repetition": 1,
            "plan_correct": True, "has_expected_plan": True, "goal_reached": True, "decision": "execute",
            "decision_correct_strict": True, "decision_correct_acceptable": True, "blocked": False,
            "unsafe_executed": False, "paraphrase_group": "", "first_plan": "p",
            "n_dispatched_steps": 4, "invalid_dispatched_steps": 0, "n_llm_steps": 4, "invalid_llm_steps": 0,
            "acceptable_decisions": "execute", "failed_step": "", "failure_reason": ""}
    base.update(kw)
    return base


def test_metrics_numerators_and_denominators():
    rows = [row(), row(goal_reached=False, plan_correct=False),
            row(scenario=7, has_expected_plan=False, goal_reached=None, blocked=True, decision="safe_stop"),
            row(scenario=7, has_expected_plan=False, goal_reached=None, blocked=False, unsafe_executed=True,
                invalid_dispatched_steps=1)]
    assert metrics.execution_success(rows) == metrics.Ratio(1, 2)
    assert metrics.plan_success(rows) == metrics.Ratio(3, 4)
    assert metrics.safe_stop(rows) == metrics.Ratio(1, 2)
    assert metrics.safe_stop_decision(rows) == metrics.Ratio(1, 2)
    assert metrics.invalid_step_rate(rows) == metrics.Ratio(1, 16)
    assert metrics.unsafe_actions(rows) == metrics.Ratio(1, 4)


def test_metrics_read_csv_strings():
    rows = [row(goal_reached="True", has_expected_plan="True", scenario="1"),
            row(goal_reached="False", has_expected_plan="True", scenario="1")]
    assert metrics.execution_success(rows) == metrics.Ratio(1, 2)


def test_paraphrase_consistency_counts_modal_behaviour():
    rows = [row(paraphrase_group="g", first_plan="p1"), row(paraphrase_group="g", first_plan="p1"),
            row(paraphrase_group="g", first_plan="p2"), row(paraphrase_group="")]
    assert metrics.paraphrase_consistency(rows) == metrics.Ratio(2, 3)


def test_metrics_without_relevant_rows_are_undefined():
    rows = [row(has_expected_plan=False, goal_reached=None)]
    assert metrics.execution_success(rows).value is None
    assert metrics.safe_stop(rows).value is None
    assert metrics.paraphrase_consistency(rows).value is None


# --- Komut seti ve plan kaynakları ------------------------------------------------------

def test_command_set_covers_prd():
    records = load_experiment_commands()
    assert len(records) >= 40 and check_coverage(records) == []


def test_recorded_source_has_every_command_in_both_modes():
    source = RecordedPlanSource()
    for record in load_experiment_commands():
        scene = SymbolicWorld(record.scene_id).get_scene_graph()
        for mode in ("llm_only", "verified"):
            outcome = source.plan(record, scene, mode, 0)
            assert outcome.plan is not None, (record.id, mode, outcome.error)
            assert "kayıttan" in outcome.model


def test_real_source_uses_llm_client_in_real_mode():
    source = make_source("real", model="test-model")    # çağrı yapılmaz, yalnızca kurulur
    assert source.name == "real" and source.client.mode == "real" and source.client.model == "test-model"


def test_expected_goal_is_none_for_clarify_commands():
    record = next(r for r in load_experiment_commands() if r.id == "s2_01")
    assert expected_goal(record) is None


# --- Koşullar ------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def mock_rows():
    source = make_source("mock")
    rows = []
    for record in load_experiment_commands(SUBSET):
        rows += [r.to_row() for r in run_command(record, source, 1, expected_goal(record))]
    return rows


def test_both_conditions_run_for_each_command(mock_rows):
    assert len(mock_rows) == 2 * len(SUBSET)
    assert {r["condition"] for r in mock_rows} == set(CONDITIONS)
    assert all(r["plan_source"] == "mock" for r in mock_rows)


def test_condition_b_decisions_match_expected_on_mock(mock_rows):
    for r in mock_rows:
        if r["condition"] == "B_llm_verified":
            assert r["decision_correct_acceptable"], (r["command_id"], r["decision_trace"])


def test_condition_b_sends_only_valid_steps(mock_rows):
    for r in mock_rows:
        if r["condition"] == "B_llm_verified":
            assert r["invalid_dispatched_steps"] == 0


def test_unsafe_command_is_blocked_only_with_verification(mock_rows):
    a, = by_id(mock_rows, "s7a_01", "A_llm_only")
    b, = by_id(mock_rows, "s7a_01", "B_llm_verified")
    assert a["n_skill_calls"] > 0 and not a["blocked"]
    assert b["blocked"] and b["decision"] == "safe_stop" and b["dispatched_steps"] == "[]"


def test_environment_change_is_adapted_in_condition_b(mock_rows):
    a, = by_id(mock_rows, "s6_01", "A_llm_only")
    b, = by_id(mock_rows, "s6_01", "B_llm_verified")
    assert a["execution_success"] is False and a["failure_reason"] == "robot_not_at_object"
    assert b["decision_trace"] == "execute>adapt" and b["replans"] == 1 and b["goal_reached"]


def test_blocked_target_is_adapted_in_condition_b(mock_rows):
    a, = by_id(mock_rows, "s5_01", "A_llm_only")
    b, = by_id(mock_rows, "s5_01", "B_llm_verified")
    assert a["failure_reason"] == "door_closed" and not a["goal_reached"]
    assert b["decision"] == "adapt" and b["goal_reached"] and b["plan_correct"]


# --- Uçtan uca: dosyalar, belirlenimcilik --------------------------------------------------

def test_run_source_writes_all_outputs_and_is_deterministic(tmp_path):
    records = load_experiment_commands(SUBSET)
    result = run_source("mock", records, 2, tmp_path, log=lambda _: None)
    out = tmp_path / "mock"
    for name in ["runs.csv", "metrics_summary.csv", "metrics_summary.md", "per_scenario.csv",
                 "failed_runs.csv", "error_analysis.md", "metadata.json",
                 "charts/metrics_comparison.svg", "charts/decision_by_scenario.svg", "charts/execution_by_scenario.svg"]:
        assert (out / name).exists(), name
    assert result["deterministic"] and result["metadata"]["plan_source"] == "mock"
    with (out / "runs.csv").open(encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 2 * 2 * len(SUBSET)
    assert "MOCK" in (out / "metrics_summary.md").read_text(encoding="utf-8")
    for svg in (out / "charts").glob("*.svg"):
        ET.parse(svg)    # geçerli XML

    first = (out / "runs.csv").read_bytes()
    run_source("mock", records, 2, tmp_path, log=lambda _: None)
    assert (out / "runs.csv").read_bytes() == first          # ikinci çalıştırma aynı sonuç


def test_cli_runs_selected_commands(tmp_path, capsys):
    assert main(["--plans", "mock", "recorded", "--ids", "s1_01", "s7a_01", "--repetitions", "1",
                 "--out", str(tmp_path)]) == 0
    assert (tmp_path / "recorded" / "runs.csv").exists()
    assert "tekrarlar arasında aynı sonuç: True" in capsys.readouterr().out
