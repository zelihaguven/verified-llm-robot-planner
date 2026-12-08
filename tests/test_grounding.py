import json
from pathlib import Path

from src.interfaces import SceneGraph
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