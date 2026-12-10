"""Grounding değerlendirmesi: dil katmanının gerçek planlarındaki (data/llm_plans)
her argümanı sahnedeki kimliklere eşler ve sonucu komut setindeki beklenen
kimliklerle (data/commands/commands.json, expected_steps) karşılaştırır.

"""
from __future__ import annotations

import csv
import json
from collections import Counter
from datetime import date
from pathlib import Path

from src.interfaces import Plan, SceneGraph
from src.perception.grounding import LOCATION_ARGS, ground_argument

REPO_ROOT = Path(__file__).resolve().parents[2]
PLANS_DIR = REPO_ROOT / "data" / "llm_plans"
COMMANDS_FILE = REPO_ROOT / "data" / "commands" / "commands.json"
SCENES_DIR = REPO_ROOT / "simulation" / "symbolic" / "scenes"
OUT_DIR = REPO_ROOT / "results" / "grounding_eval"


def load_scene(scene_id: str) -> SceneGraph:
    path = SCENES_DIR / f"{scene_id}.json"
    return SceneGraph.model_validate(json.loads(path.read_text(encoding="utf-8")))


def expected_ids(command: dict) -> set[str]:
    """Komutun beklenen planında geçen tüm kimlikler (nesne ve konum)."""
    return {value for step in command.get("expected_steps", []) for value in step["args"].values()}


def evaluate_mode(mode: str, commands: dict[str, dict]) -> list[dict]:
    """Bir plan klasöründeki (verified / llm_only) tüm argümanları eşler."""
    rows = []
    for path in sorted((PLANS_DIR / mode).glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        if not data.get("plan"):
            continue
        plan = Plan.model_validate(data["plan"])
        scene = load_scene(data["scene_id"])
        expected = expected_ids(commands.get(data["id"], {}))
        for step in plan.steps:
            for arg, mention in step.args.items():
                result = ground_argument(arg, mention, scene)
                found = result.candidates[0] if result.status == "unique" else ""
                if not expected or not found:
                    correct = ""          # beklenen yok (ör. soru sorulan komut) veya eşleşmedi
                else:
                    correct = found in expected
                rows.append({
                    "mode": mode,
                    "command_id": data["id"],
                    "step": step.id,
                    "arg_kind": "location" if arg in LOCATION_ARGS else "object",
                    "mention": mention,
                    "status": result.status,
                    "grounded_id": found,
                    "correct": correct,
                })
    return rows


def summarize(rows: list[dict]) -> dict:
    def block(subset: list[dict]) -> dict:
        statuses = Counter(r["status"] for r in subset)
        checked = [r for r in subset if r["correct"] != ""]
        correct = sum(1 for r in checked if r["correct"] is True)
        total = len(subset)
        return {
            "arguments": total,
            "unique": statuses["unique"],
            "ambiguous": statuses["ambiguous"],
            "not_found": statuses["not_found"],
            "unique_rate": round(statuses["unique"] / total, 3) if total else None,
            "checked_against_expected": len(checked),
            "correct": correct,
            "accuracy": round(correct / len(checked), 3) if checked else None,
        }

    summary = {"date": date.today().isoformat(), "plans_dir": "data/llm_plans"}
    for mode in sorted({r["mode"] for r in rows}):
        mode_rows = [r for r in rows if r["mode"] == mode]
        summary[mode] = {
            "all": block(mode_rows),
            "objects": block([r for r in mode_rows if r["arg_kind"] == "object"]),
            "locations": block([r for r in mode_rows if r["arg_kind"] == "location"]),
        }
    return summary


def write_outputs(rows: list[dict], summary: dict, out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    fields = ["mode", "command_id", "step", "arg_kind", "mention", "status", "grounded_id", "correct"]
    with (out_dir / "per_argument.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    (out_dir / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")


def evaluate(out_dir: Path = OUT_DIR, modes: tuple[str, ...] = ("verified", "llm_only")) -> dict:
    data = json.loads(COMMANDS_FILE.read_text(encoding="utf-8"))
    commands = {c["id"]: c for c in data["commands"]}
    rows = [row for mode in modes if (PLANS_DIR / mode).exists()
            for row in evaluate_mode(mode, commands)]
    summary = summarize(rows)
    write_outputs(rows, summary, out_dir)
    return summary


if __name__ == "__main__":
    print(json.dumps(evaluate(), ensure_ascii=False, indent=2))