import pytest

pytest.importorskip("ai2thor")  # ai2thor kurulu değilse (ör. Windows) bu dosya atlanır

from simulation.ai2thor.world import AI2ThorWorld
from src.execution.bt_executor import execute
from src.interfaces import PlanStep

MUG_SOURCE = "CounterTop_1"   # THOR: CounterTop|-01.87|+00.95|-01.21
MUG_TARGET = "CounterTop_3"   # THOR: CounterTop|+00.69|+00.95|-02.48 (çaydanlıklı tezgah)


@pytest.fixture(scope="module")
def world():
    w = AI2ThorWorld("FloorPlan1")
    yield w
    w.close()


def mug(world):
    return next(o for o in world.get_scene_graph().objects if o.type == "Mug")


def test_scene_graph_has_locations_and_objects(world):
    world.reset("FloorPlan1")
    scene = world.get_scene_graph()
    assert MUG_SOURCE in {loc.id for loc in scene.locations}
    assert all(not loc.id.startswith("Floor") for loc in scene.locations)
    assert mug(world).id == "Mug" and "Fridge" in {loc.id for loc in scene.locations}
    assert mug(world).location == MUG_SOURCE
    assert scene.robot.holding is None


def assert_consistent(scene):
    location_ids = {loc.id for loc in scene.locations}
    assert all(obj.location in location_ids for obj in scene.objects)
    assert scene.robot.location in location_ids


def test_scene_graph_is_consistent_before_and_after_navigate(world):
    # tests/test_interfaces.py'deki sahne tutarlılık kontrolünün AI2ThorWorld karşılığı
    world.reset("FloorPlan1")
    assert_consistent(world.get_scene_graph())          # navigate öncesi
    assert world.execute_skill("navigate", {"target": MUG_TARGET}).success
    scene = world.get_scene_graph()
    assert_consistent(scene)
    assert scene.robot.location == MUG_TARGET
    assert all(loc.id.split("_")[0] not in ("Floor", "Mug", "Pot", "Cup") for loc in scene.locations)


def test_camera_image_is_png(world):
    world.reset("FloorPlan1")
    assert world.get_camera_image().startswith(b"\x89PNG")


def test_move_mug_between_counters(world):
    world.reset("FloorPlan1")
    mug_id = mug(world).id
    plan = [
        PlanStep(id=1, action="navigate", args={"target": MUG_SOURCE}),
        PlanStep(id=2, action="pick", args={"object": mug_id}),
        PlanStep(id=3, action="navigate", args={"target": MUG_TARGET}),
        PlanStep(id=4, action="place", args={"target": MUG_TARGET}),
    ]
    result = execute(plan, world)
    assert result.success and result.failed_step is None
    assert mug(world).location == MUG_TARGET
    assert world.get_scene_graph().robot.holding is None


def test_pick_without_navigating_fails_like_symbolic_world(world):
    world.reset("FloorPlan1")
    plan = [PlanStep(id=1, action="pick", args={"object": mug(world).id})]
    result = execute(plan, world)
    assert not result.success and result.reason == "robot_not_at_object"


def test_skills_accept_thor_object_ids_too(world):
    world.reset("FloorPlan1")
    assert world.execute_skill("navigate", {"target": "CounterTop|-01.87|+00.95|-01.21"}).success
    assert world.get_scene_graph().robot.location == MUG_SOURCE


def test_move_object_puts_it_on_another_counter(world):
    world.reset("FloorPlan1")
    world.move_object("Mug", MUG_TARGET)
    assert mug(world).location == MUG_TARGET
    with pytest.raises(ValueError):
        world.move_object("Mug", "Unicorn")


def test_place_on_shelf_where_put_object_finds_no_spot(world):
    # PutObject rafta "yer yok" der; taşıyıcının üstündeki boş bir noktaya bırakılır.
    world.reset("FloorPlan1")
    for action, args in [("navigate", {"target": "CounterTop_2"}), ("pick", {"object": "Book"}),
                         ("navigate", {"target": "Shelf_1"})]:
        assert world.execute_skill(action, args).success
    assert world.execute_skill("place", {"target": "Shelf_1"}).success
    scene = world.get_scene_graph()
    assert next(o for o in scene.objects if o.id == "Book").location == "Shelf_1"
    assert scene.robot.holding is None
