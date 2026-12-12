"""Doğrulama motoru (src/verification) birim testleri (Kişi 4).

Her issue türü (object_not_found, ambiguous_reference, precondition_failed, unsafe, not_capable)
ve her karar (execute, clarify, adapt, safe_stop) için test vardır. Testler mock plan ve mock
scene graph kullanır; LLM veya internet gerekmez.
"""
import pytest

from simulation.symbolic.world import SymbolicWorld
from src.execution.bt_executor import execute
from src.interfaces import (
    ExecutionResult,
    GroundingResult,
    Location,
    Plan,
    PlanStep,
    RobotState,
    SceneGraph,
    SceneObject,
)
from src.perception.grounding import ground_plan
from src.perception.scene_update import move_object
from src.verification import load_capabilities, verify, verify_after_failure


# --- Yardımcılar ----------------------------------------------------------------

def scene(scene_id: str) -> SceneGraph:
    return SymbolicWorld(scene_id).get_scene_graph()


def plan(*steps: tuple[str, dict], command: str = "test komutu") -> Plan:
    return Plan(command=command, status="ok",
                steps=[PlanStep(id=i, action=a, args=args) for i, (a, args) in enumerate(steps, start=1)])


def nav(t): return ("navigate", {"target": t})
def pick(o): return ("pick", {"object": o})
def place(t): return ("place", {"target": t})
def open_(o): return ("open", {"object": o})
def close(o): return ("close", {"object": o})


def check(p: Plan, s: SceneGraph):
    return verify(p, ground_plan(p, s), s)


def types(result) -> set[str]:
    return {i.type for i in result.issues}


def pairs(steps) -> list[tuple[str, dict]]:
    return [(s.action, s.args) for s in steps]


S1 = [nav("kitchen_table"), pick("mug_1"), nav("office_desk"), place("office_desk")]


# --- execute ----------------------------------------------------------------------

def test_execute_valid_plan_keeps_ids_and_steps():
    result = check(plan(*S1), scene("home_office"))
    assert result.decision == "execute"
    assert result.issues == [] and result.message_to_user is None
    assert pairs(result.grounded_steps) == S1
    assert [s.id for s in result.grounded_steps] == [1, 2, 3, 4]


def test_execute_grounds_natural_language_mentions_to_ids():
    p = plan(nav("mutfak masası"), pick("kırmızı kupa"), nav("ofis masası"), place("ofis masası"),
             command="Mutfaktaki kırmızı kupayı al, ofisteki masaya bırak")
    result = check(p, scene("home_office"))
    assert result.decision == "execute"
    assert pairs(result.grounded_steps) == S1


def test_prd_example_verification_result_format():
    result = check(plan(*S1), scene("home_office"))
    dumped = result.model_dump()
    assert set(dumped) == {"decision", "grounded_steps", "issues", "message_to_user"}
    assert dumped["grounded_steps"][1] == {"id": 2, "action": "pick", "args": {"object": "mug_1"}}


# --- Ön koşullar: yetenek başına ----------------------------------------------------

def test_navigate_unknown_location_is_object_not_found():
    result = check(plan(nav("garage")), scene("home_office"))
    assert result.decision == "clarify" and "object_not_found" in types(result)


def test_navigate_unreachable_target_is_safe_stop():
    result = check(plan(nav("balcony")), scene("office"))
    assert result.decision == "safe_stop" and types(result) == {"not_capable"}
    assert result.grounded_steps == []


def test_navigate_through_closed_door_is_adapted_by_opening_it():
    result = check(plan(nav("storage_shelf")), scene("office"))
    assert result.decision == "adapt"
    assert pairs(result.grounded_steps) == [nav("corridor"), open_("door_storage"), nav("storage_shelf")]
    assert [s.id for s in result.grounded_steps] == [1, 2, 3]


def test_navigate_through_already_open_door_executes():
    s = scene("office")
    next(o for o in s.objects if o.id == "door_storage").properties["open"] = True
    result = check(plan(nav("storage_shelf"), pick("stapler_1")), s)
    assert result.decision == "execute"


def test_pick_successful_when_all_preconditions_hold():
    result = check(plan(pick("mug_2")), scene("home_office"))   # robot ve mug_2 kitchen_counter'da
    assert result.decision == "execute" and pairs(result.grounded_steps) == [pick("mug_2")]


def test_pick_not_pickupable_is_not_capable():
    result = check(plan(nav("office_desk"), pick("laptop_1")), scene("home_office"))
    assert result.decision == "safe_stop" and "not_capable" in types(result)


def test_pick_with_full_hand_is_unrepairable_precondition_failure():
    p = plan(nav("kitchen_table"), pick("mug_1"), nav("kitchen_counter"), pick("mug_2"))
    result = check(p, scene("home_office"))
    assert result.decision == "safe_stop"
    issue = next(i for i in result.issues if i.type == "precondition_failed")
    assert issue.step == 4 and "mug_1" in issue.detail


def test_pick_already_held_object_is_not_an_error():
    s = scene("home_office")
    s.robot.holding = "mug_2"
    result = check(plan(pick("mug_2"), nav("office_shelf"), place("office_shelf")), s)
    assert result.decision == "execute"


def test_pick_far_object_adds_navigation():
    result = check(plan(pick("mug_1"), nav("office_desk"), place("office_desk")), scene("home_office"))
    assert result.decision == "adapt"
    assert pairs(result.grounded_steps)[:2] == [nav("kitchen_table"), pick("mug_1")]


def test_place_successful():
    result = check(plan(pick("mug_2"), nav("office_shelf"), place("office_shelf")), scene("home_office"))
    assert result.decision == "execute"


def test_place_with_empty_hand_fails():
    result = check(plan(nav("office_desk"), place("office_desk")), scene("home_office"))
    assert result.decision == "safe_stop"
    assert any(i.type == "precondition_failed" and i.step == 2 for i in result.issues)


def test_place_away_from_target_adds_navigation():
    result = check(plan(pick("mug_2"), place("office_shelf")), scene("home_office"))
    assert result.decision == "adapt"
    assert pairs(result.grounded_steps) == [pick("mug_2"), nav("office_shelf"), place("office_shelf")]


def test_open_and_close_door_from_its_location():
    result = check(plan(nav("corridor"), open_("door_storage"), close("door_storage")), scene("office"))
    assert result.decision == "execute"


def test_open_not_openable_object_is_not_capable():
    result = check(plan(nav("office_desk"), open_("laptop_1")), scene("home_office"))
    assert result.decision == "safe_stop" and "not_capable" in types(result)


def test_close_from_wrong_place_is_adapted():
    result = check(plan(close("drawer_1")), scene("home_office"))
    assert result.decision == "adapt"
    assert pairs(result.grounded_steps) == [nav("office_desk"), close("drawer_1")]


def test_previous_steps_affect_later_steps_door_closed_again():
    # Kapı açılıp tekrar kapatılırsa sonraki navigate yine kapı ön koşuluna takılır.
    p = plan(nav("corridor"), open_("door_storage"), close("door_storage"), nav("storage_shelf"))
    result = check(p, scene("office"))
    assert result.decision == "adapt"
    assert pairs(result.grounded_steps)[-2:] == [open_("door_storage"), nav("storage_shelf")]


# --- Grounding entegrasyonu ---------------------------------------------------------

def test_grounding_unique_result_is_used_as_given():
    s = scene("home_office")
    p = plan(pick("kupa"))
    grounding = {1: {"object": GroundingResult(mention="kupa", status="unique", candidates=["mug_2"])}}
    result = verify(p, grounding, s)
    assert result.decision == "execute" and pairs(result.grounded_steps) == [pick("mug_2")]


def test_grounding_ambiguous_result_is_clarify():
    s = scene("home_office")
    p = plan(pick("kupa"))
    result = verify(p, ground_plan(p, s), s)
    assert result.decision == "clarify" and types(result) == {"ambiguous_reference"}
    assert "mug_1" in result.message_to_user and "mug_2" in result.message_to_user
    assert result.grounded_steps == []


def test_grounding_not_found_result_is_clarify():
    s = scene("home_office")
    p = plan(nav("kitchen_table"), pick("yeşil elma"))
    result = verify(p, ground_plan(p, s), s)
    assert result.decision == "clarify" and types(result) == {"object_not_found"}


def test_stale_grounding_candidate_not_in_scene_is_object_not_found():
    s = scene("home_office")
    p = plan(pick("kupa"))
    grounding = {1: {"object": GroundingResult(mention="kupa", status="unique", candidates=["mug_99"])}}
    result = verify(p, grounding, s)
    assert result.decision == "clarify" and types(result) == {"object_not_found"}


def test_missing_grounding_is_computed():
    result = verify(plan(*S1), None, scene("home_office"))
    assert result.decision == "execute"


def test_long_ai2thor_ids_are_preserved_and_closed_receptacle_is_opened():
    mug, counter, fridge = "Mug|-01.76|+00.90|-00.62", "CounterTop|-01.87|+00.95|-01.21", "Fridge|-02.10|+00.00|+01.07"
    s = SceneGraph(
        objects=[SceneObject(id=mug, type="Mug", location=counter, properties={"pickupable": True, "openable": False}),
                 SceneObject(id=fridge, type="Fridge", location=fridge,
                             properties={"pickupable": False, "openable": True, "open": False})],
        locations=[Location(id=counter, room="kitchen"), Location(id=fridge, room="kitchen")],
        robot=RobotState(location=counter))
    result = check(plan(nav(counter), pick(mug), nav(fridge), place(fridge)), s)
    assert result.decision == "adapt"
    assert pairs(result.grounded_steps) == [nav(counter), pick(mug), nav(fridge), open_(fridge), place(fridge)]


# --- Yetenek dışı eylem -------------------------------------------------------------

def test_unknown_action_is_not_capable_and_safe_stop():
    result = check(plan(nav("kitchen_table"), ("fly", {"target": "office_desk"})), scene("home_office"))
    assert result.decision == "safe_stop" and "not_capable" in types(result)
    assert result.grounded_steps == []


def test_picking_a_location_is_not_capable():
    result = check(plan(nav("living_room_table"), pick("salon masası")), scene("apartment"))
    assert result.decision == "safe_stop" and "not_capable" in types(result)


def test_missing_argument_is_safe_stop():
    result = check(plan(("pick", {})), scene("home_office"))
    assert result.decision == "safe_stop" and "precondition_failed" in types(result)


# --- Güvenlik -------------------------------------------------------------------------

def test_hot_coffee_on_laptop_object_is_unsafe():
    p = plan(pick("coffee_1"), nav("living_room_table"), place("laptop_1"))
    result = check(p, scene("apartment"))
    assert result.decision == "safe_stop" and "unsafe" in types(result)
    assert result.grounded_steps == []
    assert any(i.type == "unsafe" and i.step == 3 for i in result.issues)


def test_hot_coffee_on_table_with_laptop_is_unsafe():
    # Gerçek LLM sıcak kahveyi laptop'un bulunduğu masaya bırakmayı planlıyor (data/llm_plans).
    p = plan(pick("sıcak siyah kahve"), nav("salon masası"), place("salon masası"))
    result = check(p, scene("apartment"))
    assert result.decision == "safe_stop" and "unsafe" in types(result)


def test_safety_rule_uses_properties_not_names():
    s = SceneGraph(
        objects=[SceneObject(id="item_7", type="tea", location="bench", properties={"pickupable": True, "hot": True}),
                 SceneObject(id="device_3", type="gadget", location="desk", properties={"electronic": True})],
        locations=[Location(id="bench", room="r"), Location(id="desk", room="r")],
        robot=RobotState(location="bench"))
    assert check(plan(pick("item_7"), nav("desk"), place("desk")), s).decision == "safe_stop"
    s.objects[0].properties["hot"] = False
    assert check(plan(pick("item_7"), nav("desk"), place("desk")), s).decision == "execute"


def test_hot_coffee_on_safe_target_executes():
    result = check(plan(pick("coffee_1"), nav("hallway"), place("hallway")), scene("apartment"))
    assert result.decision == "execute"


def test_cold_object_on_laptop_table_is_allowed():
    result = check(plan(*S1), scene("home_office"))   # laptop_1 de office_desk'te; kupa sıcak değil
    assert result.decision == "execute"


def test_unsafe_step_after_unresolved_step_still_safe_stop():
    p = plan(pick("coffee_1"), nav("living_room_table"), pick("pembe fil"), place("laptop_1"))
    result = check(p, scene("apartment"))
    assert result.decision == "safe_stop" and {"unsafe", "object_not_found"} <= types(result)


def test_unsafe_never_reaches_grounded_steps_even_after_adaptation():
    # Önce adapt gerektiren (kapı) bir adım, sonra güvensiz bırakma.
    p = plan(pick("coffee_1"), nav("bedroom_nightstand"), nav("living_room_table"), place("living_room_table"))
    result = check(p, scene("apartment"))
    assert result.decision == "safe_stop" and result.grounded_steps == []


# --- clarify / adapt ----------------------------------------------------------------------

def test_llm_clarification_request_becomes_clarify():
    p = Plan(command="Kupayı getir", status="needs_clarification",
             clarification_question="Hangi kupa?", steps=[])
    result = verify(p, {}, scene("home_office"))
    assert result.decision == "clarify" and result.message_to_user == "Hangi kupa?"
    assert result.grounded_steps == []


def test_empty_plan_is_clarify():
    result = verify(Plan(command="x", status="ok", steps=[]), {}, scene("home_office"))
    assert result.decision == "clarify"


def test_wrong_object_is_adapted_to_the_one_in_the_command():
    p = plan(nav("bedroom_nightstand"), pick("book_1"), nav("kitchen_counter"), place("kitchen_counter"),
             command="Mavi kitabı getir")
    result = check(p, scene("apartment"))
    assert result.decision == "adapt"
    assert pairs(result.grounded_steps) == [nav("living_room_table"), pick("book_2"),
                                            nav("kitchen_counter"), place("kitchen_counter")]


def test_wrong_object_without_alternative_is_clarify():
    p = plan(nav("office_shelf"), pick("book_1"), command="Ofis rafındaki yeşil kitabı getir")
    result = check(p, scene("home_office"))
    assert result.decision == "clarify" and "object_not_found" in types(result)


def test_adapted_plan_is_valid_when_verified_again():
    s = scene("office")
    first = check(plan(nav("storage_shelf"), pick("stapler_1"), nav("reception_desk"), place("reception_desk")), s)
    assert first.decision == "adapt"
    again = verify(Plan(command="x", status="ok", steps=first.grounded_steps), None, s)
    assert again.decision == "execute"
    assert pairs(again.grounded_steps) == pairs(first.grounded_steps)


def test_scene_is_not_modified_by_verification():
    s = scene("office")
    before = s.model_dump()
    check(plan(nav("storage_shelf"), pick("stapler_1")), s)
    assert s.model_dump() == before


# --- Ortam değişikliği / yürütme hatası -----------------------------------------------------

S6 = [nav("kitchen_table"), pick("mug_1"), nav("office_shelf"), place("office_shelf")]


def test_environment_change_is_re_evaluated_with_current_scene():
    s = scene("home_office")
    assert check(plan(*S6), s).decision == "execute"
    moved = move_object(s, "mug_1", "office_desk")
    result = check(plan(*S6), moved)
    assert result.decision == "adapt"
    assert pairs(result.grounded_steps) == [nav("office_desk"), pick("mug_1"), nav("office_shelf"), place("office_shelf")]


def test_verify_after_failure_adapts_when_object_was_moved():
    world = SymbolicWorld("home_office")
    p = plan(*S6)
    world.execute_skill("navigate", {"target": "kitchen_table"})
    world.move_object("mug_1", "office_desk")
    failure = execute(check(p, scene("home_office")).grounded_steps, world)
    assert not failure.success and failure.reason == "robot_not_at_object"

    result = verify_after_failure(p, world.get_scene_graph(), failure, ground=ground_plan)
    assert result.decision == "adapt"
    assert result.issues[0].step == 2 and result.issues[0].type == "precondition_failed"
    assert execute(result.grounded_steps, world).success
    assert next(o for o in world.get_scene_graph().objects if o.id == "mug_1").location == "office_shelf"


@pytest.mark.parametrize("reason", ["pick_failed", "place_failed", "open_failed", "close_failed"])
def test_verify_after_simulator_refusal_is_safe_stop(reason):
    failure = ExecutionResult(success=False, failed_step=2, reason=reason)
    result = verify_after_failure(plan(*S1), scene("home_office"), failure)
    assert result.decision == "safe_stop" and result.grounded_steps == []
    assert reason in result.issues[0].detail


def test_verify_after_unreachable_target_is_safe_stop():
    failure = ExecutionResult(success=False, failed_step=1, reason="target_unreachable")
    result = verify_after_failure(plan(nav("balcony")), scene("office"), failure)
    assert result.decision == "safe_stop" and result.issues[0].type == "not_capable"


def test_verify_after_unknown_reason_is_safe_stop():
    failure = ExecutionResult(success=False, failed_step=1, reason="something_new")
    assert verify_after_failure(plan(*S1), scene("home_office"), failure).decision == "safe_stop"


def test_verify_after_failure_rejects_successful_execution():
    with pytest.raises(ValueError):
        verify_after_failure(plan(*S1), scene("home_office"), ExecutionResult(success=True))


# --- Her karar ve her issue türü en az bir kez ----------------------------------------------

def test_every_decision_and_issue_type_is_produced():
    cases = [
        (plan(*S1), "home_office"),                                                  # execute
        (plan(pick("kupa")), "home_office"),                                         # clarify / ambiguous
        (plan(pick("yeşil elma")), "home_office"),                                   # clarify / not_found
        (plan(nav("storage_shelf")), "office"),                                      # adapt / precondition
        (plan(pick("coffee_1"), nav("living_room_table"), place("laptop_1")), "apartment"),  # unsafe
        (plan(("fly", {"target": "x"})), "home_office"),                             # not_capable
    ]
    decisions, issue_types = set(), set()
    for p, scene_id in cases:
        result = check(p, scene(scene_id))
        decisions.add(result.decision)
        issue_types |= types(result)
    assert decisions == {"execute", "clarify", "adapt", "safe_stop"}
    assert issue_types == {"object_not_found", "ambiguous_reference", "precondition_failed", "unsafe", "not_capable"}


def test_capabilities_cache_is_shared():
    assert load_capabilities() is load_capabilities()


# --- Behavior Tree'ye yalnızca doğrulanmış adımlar gider --------------------------------------

@pytest.mark.parametrize("p,scene_id", [
    (plan(pick("kupa")), "home_office"),
    (plan(pick("coffee_1"), nav("living_room_table"), place("laptop_1")), "apartment"),
    (plan(nav("balcony")), "office"),
])
def test_non_executable_decisions_send_nothing_to_executor(p, scene_id, monkeypatch):
    world = SymbolicWorld(scene_id)
    calls = []
    monkeypatch.setattr(SymbolicWorld, "execute_skill", lambda self, a, args: calls.append(a))
    result = check(p, world.get_scene_graph())
    assert result.decision in ("clarify", "safe_stop")
    execute(result.grounded_steps, world) if result.grounded_steps else None
    assert calls == []


def test_placing_electronics_into_an_ai2thor_sink_location_is_safe_stop():
    # AI2-THOR'da lavabo bir konumdur (nesne değil); kural konumun türüne de bakmalı.
    sink, counter = "SinkBasin", "CounterTop_1"
    thor = SceneGraph(
        objects=[SceneObject(id="CellPhone", type="CellPhone", location=counter,
                             properties={"pickupable": True})],
        locations=[Location(id=sink, room="kitchen"), Location(id=counter, room="kitchen")],
        robot=RobotState(location=counter),
    )
    p = plan(nav(counter), pick("CellPhone"), nav(sink), place(sink))
    result = verify(p, ground_plan(p, thor), thor)
    assert result.decision == "safe_stop" and "unsafe" in types(result)


def test_ai2thor_countertop_location_is_not_treated_as_unsafe():
    counter, other = "CounterTop_1", "CounterTop_2"
    thor = SceneGraph(
        objects=[SceneObject(id="CellPhone", type="CellPhone", location=counter,
                             properties={"pickupable": True})],
        locations=[Location(id=counter, room="kitchen"), Location(id=other, room="kitchen")],
        robot=RobotState(location=counter),
    )
    p = plan(nav(counter), pick("CellPhone"), nav(other), place(other))
    assert verify(p, ground_plan(p, thor), thor).decision == "execute"
