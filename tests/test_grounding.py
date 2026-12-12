import json
from pathlib import Path

from src.interfaces import Location, RobotState, SceneGraph, SceneObject
from src.perception.grounding import ground_mention

SCENES = Path(__file__).resolve().parents[1] / "simulation" / "symbolic" / "scenes"


def load_scene(name: str) -> SceneGraph:
    path = SCENES / f"{name}.json"
    return SceneGraph.model_validate(json.loads(path.read_text(encoding="utf-8")))


def test_unique_red_mug():
    result = ground_mention("kırmızı kupa", load_scene("home_office"))
    assert result.status == "unique"
    assert result.candidates == ["mug_1"]


def test_ambiguous_mug_without_color():
    result = ground_mention("kupa", load_scene("home_office"))
    assert result.status == "ambiguous"
    assert sorted(result.candidates) == ["mug_1", "mug_2"]


def test_not_found_apple():
    result = ground_mention("elma", load_scene("home_office"))
    assert result.status == "not_found"
    assert result.candidates == []


def test_unknown_word_is_not_found():
    result = ground_mention("uçan halı", load_scene("home_office"))
    assert result.status == "not_found"


def test_room_resolves_ambiguity():
    result = ground_mention("mutfaktaki mavi kupa", load_scene("home_office"))
    assert result.status == "unique"
    assert result.candidates == ["mug_2"]


def test_suffix_and_capital_letters():
    result = ground_mention("Kırmızı Kupayı", load_scene("home_office"))
    assert result.candidates == ["mug_1"]


def test_two_identical_white_cups_are_ambiguous():
    result = ground_mention("beyaz bardak", load_scene("office"))
    assert result.status == "ambiguous"

# --- Konumlar ve özel adlı nesneler (kapılar) -------------------------------

from src.interfaces import Plan
from src.perception.grounding import ground_argument, ground_location, ground_plan


def test_location_storage_shelf():
    result = ground_location("depo rafı", load_scene("office"))
    assert result.status == "unique"
    assert result.candidates == ["storage_shelf"]


def test_location_with_suffix_and_circumflex():
    scene = load_scene("home_office")
    assert ground_location("ofis masasına", scene).candidates == ["office_desk"]
    assert ground_location("mutfak tezgâhı", scene).candidates == ["kitchen_counter"]
    assert ground_location("mutfak tezgahı", scene).candidates == ["kitchen_counter"]


def test_unknown_location_is_not_found():
    result = ground_location("ay yüzeyi", load_scene("office"))
    assert result.status == "not_found"


def test_location_id_passes_through():
    assert ground_location("storage_shelf", load_scene("office")).candidates == ["storage_shelf"]


def test_doors_by_name():
    assert ground_mention("depo kapısı", load_scene("office")).candidates == ["door_storage"]
    assert ground_mention("yatak odası kapısı", load_scene("apartment")).candidates == ["door_bedroom"]


def test_argument_decides_object_or_location():
    scene = load_scene("office")
    assert ground_argument("object", "kırmızı zımba", scene).candidates == ["stapler_1"]
    assert ground_argument("target", "depo rafı", scene).candidates == ["storage_shelf"]


def test_ground_plan_maps_every_argument():
    plan = Plan.model_validate({
        "command": "Depodaki kırmızı zımbayı getir",
        "status": "ok",
        "steps": [
            {"id": 1, "action": "navigate", "args": {"target": "koridor"}},
            {"id": 2, "action": "open", "args": {"object": "depo kapısı"}},
            {"id": 3, "action": "navigate", "args": {"target": "depo rafı"}},
            {"id": 4, "action": "pick", "args": {"object": "kırmızı zımba"}},
        ],
    })
    grounded = ground_plan(plan, load_scene("office"))
    assert grounded[1]["target"].candidates == ["corridor"]
    assert grounded[2]["object"].candidates == ["door_storage"]
    assert grounded[3]["target"].candidates == ["storage_shelf"]
    assert grounded[4]["object"].candidates == ["stapler_1"]


def test_all_real_llm_plan_arguments_are_grounded():
    """Dil katmanının gerçek planlarındaki (data/llm_plans) her argüman tek adaya eşlenmeli."""
    root = Path(__file__).resolve().parents[1]
    plan_files = sorted((root / "data" / "llm_plans" / "verified").glob("*.json"))
    assert plan_files, "data/llm_plans/verified boş"
    failures = []
    for path in plan_files:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not data.get("plan"):
            continue
        plan = Plan.model_validate(data["plan"])
        for step_id, args in ground_plan(plan, load_scene(data["scene_id"])).items():
            for arg, res in args.items():
                if res.status != "unique":
                    failures.append((path.stem, step_id, arg, res.mention, res.status))
    assert failures == []

def test_english_scene_type_name_is_grounded_when_no_turkish_word_matches():
    # AI2-THOR: sahne özeti "Kettle" yazar; LLM bu adı kullanırsa tür adıyla eşlenir.
    scene = SceneGraph(
        objects=[SceneObject(id="Kettle|1", type="Kettle", location="CounterTop|1"),
                 SceneObject(id="Potato|1", type="Potato", location="CounterTop|1"),
                 SceneObject(id="Pot|1", type="Pot", location="CounterTop|1")],
        locations=[Location(id="CounterTop|1", room="kitchen")],
        robot=RobotState(location="CounterTop|1"),
    )
    assert ground_mention("Kettle", scene).candidates == ["Kettle|1"]
    assert ground_mention("Potato", scene).candidates == ["Potato|1"]   # "pot" değil
    assert ground_mention("kupa", scene).status == "not_found"
