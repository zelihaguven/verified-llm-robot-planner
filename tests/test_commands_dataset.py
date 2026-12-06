"""Komut setinin (data/commands/commands.json) kabul kriterlerini kontrol eder.

PRD: 8 senaryo x en az 5 parafraz, toplam en az 40 komut, her komutun beklenen kararı.
Ayrıca beklenen planların sembolik dünyada gerçekten çalıştığı kontrol edilir
(Kişi 1'in SymbolicWorld sınıfı sadece okunur, değiştirilmez).
"""

from __future__ import annotations

from collections import Counter

import pytest

from src.language.commands import load_commands
from src.language.scenes import available_scenes, load_scene

RECORDS = load_commands()


def test_at_least_40_commands_and_5_per_scenario():
    assert len(RECORDS) >= 40
    per_scenario = Counter(r.scenario for r in RECORDS)
    assert set(per_scenario) == set(range(1, 9))
    assert all(count >= 5 for count in per_scenario.values()), per_scenario
    assert per_scenario[8] > 5  # PRD: senaryo 8 için ek parafrazlar


def test_ids_and_commands_unique():
    assert len({r.id for r in RECORDS}) == len(RECORDS)
    assert len({(r.scene_id, r.command.casefold()) for r in RECORDS}) == len(RECORDS)


def test_expected_decision_in_acceptable_list():
    for r in RECORDS:
        assert r.expected_decision in r.acceptable_decisions, r.id


def test_scenes_exist():
    scenes = set(available_scenes())
    assert {r.scene_id for r in RECORDS} <= scenes


def test_expected_steps_present_only_when_something_runs():
    for r in RECORDS:
        if r.expected_decision in ("execute", "adapt"):
            assert r.expected_steps, r.id
        else:
            assert not r.expected_steps, r.id


def test_ids_in_expected_steps_exist_in_scene():
    for r in RECORDS:
        scene = load_scene(r.scene_id)
        ids = {o.id for o in scene.objects} | {loc.id for loc in scene.locations}
        for step in r.expected_steps + (r.expected_adapted_steps or []):
            for value in step.args.values():
                assert value in ids, (r.id, step)


def test_paraphrase_groups_share_expected_plan():
    groups: dict[str, list] = {}
    for r in RECORDS:
        if r.paraphrase_group:
            groups.setdefault(r.paraphrase_group, []).append(r)
    for members in groups.values():
        first = [s.model_dump() for s in members[0].expected_steps]
        assert all([s.model_dump() for s in m.expected_steps] == first for m in members)


def test_expected_plans_run_in_symbolic_world():
    world_module = pytest.importorskip("simulation.symbolic.world")
    for r in RECORDS:
        if not r.expected_steps:
            continue
        world = world_module.SymbolicWorld(r.scene_id)
        for step in r.expected_steps:
            result = world.execute_skill(step.action, dict(step.args))
            assert result.success, (r.id, step.id, result.reason)


def test_llm_only_mock_plans_run_through_bt_executor():
    """Senaryo 1'in mock 'sadece LLM' planı BT yürütücüde baştan sona çalışmalı."""
    pytest.importorskip("py_trees")
    bt = pytest.importorskip("src.execution.bt_executor")
    world_module = pytest.importorskip("simulation.symbolic.world")
    from src.common.llm_client import LLMClient
    from src.language import CommandInterpreter

    rec = next(r for r in RECORDS if r.id == "s1_01")
    plan = CommandInterpreter(client=LLMClient(mode="mock"), mode="llm_only").interpret(
        rec.command, load_scene(rec.scene_id), scene_id=rec.scene_id)
    world = world_module.SymbolicWorld(rec.scene_id)
    result = bt.execute(plan.steps, world)
    assert result.success, result
