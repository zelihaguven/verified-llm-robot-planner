"""Sembolik sahne JSON'larını doğrudan okur (simülatör kodunu çalıştırmadan).

Dil katmanı sadece SceneGraph'a ihtiyaç duyar; bu yüzden Kişi 1'in SymbolicWorld sınıfını
import etmek yerine sahne dosyası okunup ortak şemayla doğrulanır.
"""

from __future__ import annotations

import json
from pathlib import Path

from src.interfaces.schemas import SceneGraph

REPO_ROOT = Path(__file__).resolve().parents[2]
SCENES_DIR = REPO_ROOT / "simulation" / "symbolic" / "scenes"


def load_scene(scene_id: str, scenes_dir: str | Path | None = None) -> SceneGraph:
    path = Path(scenes_dir or SCENES_DIR) / f"{scene_id}.json"
    return SceneGraph.model_validate(json.loads(path.read_text(encoding="utf-8")))


def available_scenes(scenes_dir: str | Path | None = None) -> list[str]:
    return sorted(p.stem for p in Path(scenes_dir or SCENES_DIR).glob("*.json"))
