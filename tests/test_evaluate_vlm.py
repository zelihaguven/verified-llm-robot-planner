"""VLM değerlendirme testleri: internete çıkmaz (sahte backend)."""
import json
from pathlib import Path

from src.common.llm_client import LLMClient
from src.perception.evaluate_vlm import compare, evaluate, scene_inventory, scene_of, surface_type
from src.perception.vlm import DetectedObject

TRUTH = [
    {"objectId": "Stool|1", "objectType": "Stool", "pixels": 8000, "parentReceptacles": ["Floor|0"]},
    {"objectId": "Stool|2", "objectType": "Stool", "pixels": 3000, "parentReceptacles": ["Floor|0"]},
    {"objectId": "Kettle|1", "objectType": "Kettle", "pixels": 2800,
     "parentReceptacles": ["CounterTop|+00.69|+00.95|-02.48"]},
    {"objectId": "Apple|1", "objectType": "Apple", "pixels": 300, "parentReceptacles": ["CounterTop|x"]},
]


def test_surface_type_strips_coordinates():
    assert surface_type(TRUTH[2]) == "CounterTop"
    assert surface_type({"parentReceptacles": []}) is None


def test_compare_counts_found_missed_and_extra():
    predicted = [
        DetectedObject(type="Stool", on_top_of="Floor"),
        DetectedObject(type="kettle", on_top_of="CounterTop"),   # küçük harf de sayılır
        DetectedObject(type="Toaster", on_top_of="CounterTop"),  # listede yok
    ]
    score = compare("x.png", TRUTH, predicted)
    assert score.true_positive == 2          # 1 tabure + 1 su ısıtıcısı
    assert score.ground_truth == 4
    assert score.predicted == 3
    assert score.missed == {"stool": 1, "apple": 1}
    assert score.extra == {"toaster": 1}
    assert round(score.precision, 2) == 0.67
    assert score.recall == 0.5
    assert (score.small_found, score.small_total) == (0, 1)   # elma küçük ve kaçırıldı
    assert (score.surface_correct, score.surface_checked) == (2, 2)


def test_evaluate_writes_csv_and_summary(tmp_path):
    images = tmp_path / "images"
    images.mkdir()
    (images / "a_view_01.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 16)
    (images / "a_view_01.json").write_text(json.dumps({"visible_objects": TRUTH}), encoding="utf-8")

    def fake_backend(_request):
        return '[{"type": "Stool", "color": "black", "on_top_of": "Floor"}]'

    client = LLMClient(mode="real", cache_dir=tmp_path / "cache", backend=fake_backend,
                       sleep=lambda _s: None)
    out = tmp_path / "out"
    summary = evaluate(images, out, client=client)

    assert summary["images"] == 1
    assert summary["prompt_version"] == "v1"
    assert summary["true_positive"] == 1
    assert summary["precision"] == 1.0
    assert summary["recall"] == 0.25
    assert (out / "per_image.csv").exists()
    assert json.loads((out / "summary.json").read_text(encoding="utf-8"))["recall"] == 0.25


def test_extra_objects_split_by_scene_inventory():
    predicted = [DetectedObject(type="Stool"), DetectedObject(type="Toaster"),
                 DetectedObject(type="Unicorn")]
    score = compare("FloorPlan1_view_01.png", TRUTH, predicted,
                    scene_types={"stool", "toaster", "apple"})
    assert score.extra_in_scene == {"toaster": 1}       # sahnede var, uzakta olabilir
    assert score.extra_not_in_scene == {"unicorn": 1}   # sahnede hiç yok


def test_scene_inventory_merges_all_views(tmp_path):
    for name, types in [("S1_view_01", ["Stool"]), ("S1_view_02", ["Apple"]), ("S2_view_01", ["Bed"])]:
        objs = [{"objectType": t, "pixels": 100, "parentReceptacles": []} for t in types]
        (tmp_path / f"{name}.json").write_text(json.dumps({"visible_objects": objs}), encoding="utf-8")
    assert scene_of("S1_view_02.png") == "S1"
    assert scene_inventory(tmp_path) == {"S1": {"stool", "apple"}, "S2": {"bed"}}

def test_overcount_of_a_type_in_the_image_is_not_counted_as_in_scene():
    # TRUTH'ta 2 tabure var; VLM 3 dedi. Fazla olan 1 tabure "sahnede var" sayılmamalı,
    # yoksa precision_lenient fazla saymayı ödüllendirir.
    predicted = [DetectedObject(type="Stool")] * 3
    score = compare("FloorPlan1_view_01.png", TRUTH, predicted, scene_types={"stool", "apple"})
    assert score.extra_overcount == {"stool": 1}
    assert score.extra_in_scene == {}
    assert score.extra_not_in_scene == {}
