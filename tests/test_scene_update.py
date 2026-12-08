import json
from pathlib import Path

import pytest

from simulation.symbolic.world import SymbolicWorld
from src.interfaces import SceneGraph
from src.perception.grounding import ground_mention
from src.perception.scene_update import (
    detect_changes, move_object, update_scene_graph,
)

SCENES = Path(__file__).resolve().parents[1] / "simulation" / "symbolic" / "scenes"


def load_scene(name: str) -> SceneGraph:
    path = SCENES / f"{name}.json"
    return SceneGraph.model_validate(json.loads(path.read_text(encoding="utf-8")))


def test_no_change_gives_empty_list():
    scene = load_scene("home_office")
    assert detect_changes(scene, scene) == []


def test_moved_object_is_detected():
    old = load_scene("home_office")
    new = move_object(old, "mug_1", "office_desk")
    changes = detect_changes(old, new)
    assert len(changes) == 1
    assert changes[0].object_id == "mug_1"
    assert changes[0].kind == "moved"
    assert changes[0].old == "kitchen_table"
    assert changes[0].new == "office_desk"


def test_move_object_does_not_change_original():
    old = load_scene("home_office")
    move_object(old, "mug_1", "office_desk")
    assert next(o for o in old.objects if o.id == "mug_1").location == "kitchen_table"


def test_move_object_rejects_unknown_ids():
    scene = load_scene("home_office")
    with pytest.raises(ValueError):
        move_object(scene, "mug_1", "moon")
    with pytest.raises(ValueError):
        move_object(scene, "unicorn_1", "office_desk")


def test_closed_door_is_detected():
    old = load_scene("apartment")
    new = old.model_copy(deep=True)
    door = next(o for o in new.objects if o.id == "door_bedroom")
    door.properties["open"] = True
    assert [c.kind for c in detect_changes(old, new)] == ["opened"]
    assert [c.kind for c in detect_changes(new, old)] == ["closed"]


def test_object_carried_by_robot_is_not_a_change():
    world = SymbolicWorld("home_office")
    belief = world.get_scene_graph()
    world.execute_skill("navigate", {"target": "kitchen_table"})
    world.execute_skill("pick", {"object": "mug_1"})
    world.execute_skill("navigate", {"target": "office_desk"})
    assert detect_changes(belief, world.get_scene_graph()) == []


def test_appeared_and_disappeared():
    old = load_scene("home_office")
    new = old.model_copy(deep=True)
    new.objects = [o for o in new.objects if o.id != "book_1"]
    assert [c.kind for c in detect_changes(old, new)] == ["disappeared"]
    assert [c.kind for c in detect_changes(new, old)] == ["appeared"]


def test_scenario_6_grounding_follows_moved_mug():
    # Görev başında kırmızı kupa mutfakta
    belief = load_scene("home_office")
    assert ground_mention("mutfaktaki kırmızı kupa", belief).candidates == ["mug_1"]

    # Robot yoldayken biri kupayı ofis masasına taşıyor; robot yeniden algılıyor
    observation = move_object(belief, "mug_1", "office_desk")
    belief, changes = update_scene_graph(belief, observation)

    assert changes[0].kind == "moved"
    assert ground_mention("mutfaktaki kırmızı kupa", belief).status == "not_found"
    assert ground_mention("kırmızı kupa", belief).candidates == ["mug_1"]
    assert next(o for o in belief.objects if o.id == "mug_1").location == "office_desk"