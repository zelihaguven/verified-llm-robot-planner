"""capabilities.yaml: yetenek modeli, güvenlik kuralları ve simülatör hata nedenleri (Kişi 4)."""
import re
from pathlib import Path

import pytest
import yaml

from src.verification.capabilities import (
    CAPABILITIES_PATH,
    CapabilityModel,
    load_capabilities,
    load_capabilities_from,
)

REPO = Path(__file__).resolve().parents[1]
SIM_FILES = [REPO / "simulation" / "symbolic" / "world.py", REPO / "simulation" / "ai2thor" / "world.py"]


def _simulator_reasons() -> set[str]:
    """Simülatörlerin döndürebildiği tüm SkillResult.reason değerleri (kaynak koddan)."""
    reasons: set[str] = set()
    for path in SIM_FILES:
        text = path.read_text(encoding="utf-8")
        reasons |= set(re.findall(r'reason="([a-z_]+)"', text))
    # AI2-THOR: f"{action[:-6].lower()}_failed" ve docstring'deki liste
    doc = (REPO / "simulation" / "ai2thor" / "world.py").read_text(encoding="utf-8").split('"""')[1]
    reasons |= set(re.findall(r"^\s{2}([a-z_]+)\s{2,}", doc, flags=re.MULTILINE))
    return reasons


def test_five_initial_capabilities_with_preconditions_and_effects():
    caps = load_capabilities()
    assert set(caps.capabilities) == {"navigate", "pick", "place", "open", "close"}
    for name, cap in caps.capabilities.items():
        assert cap.preconditions, name
        assert cap.effects, name


def test_pick_preconditions_match_prd():
    checks = [p.check for p in load_capabilities().capabilities["pick"].preconditions]
    # PRD: robot_at(object.location), hand_empty, object.pickupable
    assert {"robot_at_object", "hand_empty_or_holding_arg", "object_pickupable"} <= set(checks)
    effects = [e.effect for e in load_capabilities().capabilities["pick"].effects]
    assert effects == ["holding"]


def test_all_simulator_failure_reasons_are_mapped():
    reasons = _simulator_reasons()
    assert {"pick_failed", "place_failed", "open_failed", "close_failed"} <= reasons
    mapped = set(load_capabilities().failure_reasons)
    assert reasons <= mapped, reasons - mapped


@pytest.mark.parametrize("reason", ["pick_failed", "place_failed", "open_failed", "close_failed",
                                    "target_unreachable", "not_pickupable", "unknown_action"])
def test_simulator_refusals_are_not_recoverable(reason):
    assert load_capabilities().failure_reasons[reason].recoverable is False


@pytest.mark.parametrize("reason", ["robot_not_at_object", "door_closed", "object_not_found",
                                    "not_seen_by_vlm"])
def test_environment_change_reasons_are_recoverable(reason):
    assert load_capabilities().failure_reasons[reason].recoverable is True


def test_hot_on_electronics_rule_uses_properties_and_types():
    rule = next(r for r in load_capabilities().safety.rules if r.id == "hot_on_electronics")
    assert "hot" in rule.carried.any_property
    assert "laptop" in rule.surface.any_type and "electronic" in rule.surface.any_property


def test_yaml_with_undeclared_argument_is_rejected(tmp_path):
    data = yaml.safe_load(CAPABILITIES_PATH.read_text(encoding="utf-8"))
    data["capabilities"]["pick"]["preconditions"][0]["arg"] = "target"
    path = tmp_path / "caps.yaml"
    path.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    with pytest.raises(ValueError):
        load_capabilities_from(path)


def test_yaml_with_unknown_issue_type_is_rejected():
    data = yaml.safe_load(CAPABILITIES_PATH.read_text(encoding="utf-8"))
    data["capabilities"]["pick"]["preconditions"][0]["issue"] = "oops"
    with pytest.raises(ValueError):
        CapabilityModel.model_validate(data)
