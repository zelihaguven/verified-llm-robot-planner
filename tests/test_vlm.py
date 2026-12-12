"""VLM modülü testleri: hiçbiri internete çıkmaz (mock mod veya sahte backend)."""
import json
from pathlib import Path

import pytest

from src.common.llm_client import LLMClient
from src.perception.vlm import (
    MOCK_RESPONSE, PROMPT, PROMPT_V2, DetectedObject, VLMError, detect_objects, parse_response,
)

IMAGE = Path(__file__).resolve().parents[1] / "data" / "images" / "FloorPlan1_view_01.png"


def test_mock_mode_returns_sample_objects(tmp_path):
    client = LLMClient(mode="mock", cache_dir=tmp_path)
    objects = detect_objects(IMAGE, client=client)
    assert len(objects) == len(json.loads(MOCK_RESPONSE))
    assert objects[0] == DetectedObject(type="Kettle", color="silver", on_top_of="CounterTop")


def test_image_and_prompt_are_sent_to_model(tmp_path):
    sent = []

    def fake_backend(request):
        sent.append(request)
        return '[{"type": "Apple", "color": "red", "on_top_of": "CounterTop"}]'

    client = LLMClient(mode="real", cache_dir=tmp_path, backend=fake_backend, sleep=lambda _s: None)
    objects = detect_objects(IMAGE, client=client)

    assert objects == [DetectedObject(type="Apple", color="red", on_top_of="CounterTop")]
    assert sent[0].prompt == PROMPT
    assert sent[0].json_mode is True
    assert sent[0].temperature == 0.0
    assert len(sent[0].images) == 1 and sent[0].images[0][1] == "image/png"


def test_parse_accepts_objects_key_and_code_fence():
    fenced = '```json\n{"objects": [{"type": "Mug", "color": "red", "on_top_of": null}]}\n```'
    assert parse_response(fenced) == [DetectedObject(type="Mug", color="red")]


def test_parse_skips_broken_items():
    text = '[{"type": "Mug"}, {"color": "red"}, "çöp"]'
    assert parse_response(text) == [DetectedObject(type="Mug")]


def test_parse_rejects_non_json():
    with pytest.raises(VLMError):
        parse_response("Görüntüde bir kupa var.")


def test_prompt_v2_is_sent_when_requested(tmp_path):
    sent = []

    def fake_backend(request):
        sent.append(request.prompt)
        return "[]"

    client = LLMClient(mode="real", cache_dir=tmp_path, backend=fake_backend, sleep=lambda _s: None)
    detect_objects(IMAGE, client=client)
    detect_objects(IMAGE, client=client, prompt_version="v2")
    assert sent == [PROMPT, PROMPT_V2]
    assert "6 drawers" in PROMPT_V2


def test_unknown_prompt_version_raises(tmp_path):
    client = LLMClient(mode="mock", cache_dir=tmp_path)
    with pytest.raises(ValueError):
        detect_objects(IMAGE, client=client, prompt_version="v9")

def test_confirm_object_asks_for_one_type_and_parses_answer(tmp_path):
    from src.perception.vlm import confirm_object, readable
    client = LLMClient(mode="mock", cache_dir=tmp_path)
    check = confirm_object(b"png", "CellPhone", client=client,
                           mock_response='{"visible": true, "color": "black", "on_top_of": "CounterTop"}')
    assert check.visible and check.color == "black" and readable("CellPhone") == "cell phone"
    assert not confirm_object(b"png", "Mug", client=client).visible   # varsayılan mock: görünmüyor
