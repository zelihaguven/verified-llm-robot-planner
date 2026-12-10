"""Grounding değerlendirmesi: gerçek planlarla çalışır, internete çıkmaz."""
import json

from src.perception.evaluate_grounding import evaluate


def test_grounding_eval_writes_results_and_all_arguments_match(tmp_path):
    summary = evaluate(out_dir=tmp_path, modes=("verified",))
    verified = summary["verified"]["all"]
    assert verified["arguments"] > 0
    assert verified["unique"] == verified["arguments"]
    assert verified["accuracy"] == 1.0
    assert (tmp_path / "per_argument.csv").exists()
    saved = json.loads((tmp_path / "summary.json").read_text(encoding="utf-8"))
    assert saved["verified"]["all"]["unique"] == verified["unique"]