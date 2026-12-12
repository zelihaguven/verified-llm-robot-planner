"""VLM değerlendirmesi: data/images altındaki tüm görüntüleri VLM'e gönderir ve
bulduklarını her görüntünün yanındaki doğru nesne listesiyle (JSON) karşılaştırır.

Çalıştırma (gerçek Gemini için LLM_MODE=real gerekir):
    python -m src.perception.evaluate_vlm
    python -m src.perception.evaluate_vlm --limit 3      # sadece ilk 3 görüntü (deneme)
    python -m src.perception.evaluate_vlm --prompt v2    # prompt v2, sonuçlar vlm_eval_v2/

Çıktılar (v1: results/vlm_eval/, v2: results/vlm_eval_v2/):
    per_image.csv   her görüntü için doğru / kaçırılan / fazladan nesneler
    summary.json    toplam kesinlik (precision), duyarlılık (recall), en çok kaçırılan
                    ve en çok fazladan söylenen türler

Ölçüm: nesneler TÜRE göre sayılır. Görüntüde 2 tabure varsa ve VLM 1 tabure
dediyse 1 doğru, 1 kaçırılan sayılır.
- precision = doğru / VLM'in söylediği nesne sayısı   (ne kadar uydurmadan söylüyor)
- recall    = doğru / görüntüdeki gerçek nesne sayısı (ne kadarını görüyor)

Eksik doğru listeler: görüntü JSON'ları yalnızca en az 50 pikselle görünen nesneleri
içerir (capture_images.MIN_PIXELS); daha küçük görünen gerçek nesneler listede yoktur. Bu
yüzden VLM'in "fazladan" söylediği nesneler üçe ayrılır:
- extra_overcount: tür bu görüntünün listesinde var ama VLM fazla saydı -> yanlış
- extra_in_scene: tür bu görüntüde yok, aynı sahnenin başka bir görüntüsünde var ->
  büyük ihtimalle listeye girmeyen gerçek bir nesne
- extra_not_in_scene: tür sahnenin hiçbir görüntüsünde yok -> büyük ihtimalle uydurma
precision_lenient yalnızca extra_in_scene nesnelerini doğru sayar. Gerçek değer
precision ile precision_lenient arasındadır.
"""
from __future__ import annotations

import argparse
import csv
import json
import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from src.common.llm_client import LLMClient, get_client
from src.perception.vlm import DetectedObject, detect_objects

REPO_ROOT = Path(__file__).resolve().parents[2]
IMAGES_DIR = REPO_ROOT / "data" / "images"
OUT_DIR = REPO_ROOT / "results" / "vlm_eval"

# Bu piksel sayısının altındaki nesneler "küçük" sayılır (ayrı recall hesaplanır)
SMALL_PIXELS = 1000


@dataclass
class ImageScore:
    image: str
    true_positive: int
    ground_truth: int
    predicted: int
    missed: Counter = field(default_factory=Counter)   # görüntüde var, VLM görmedi
    extra: Counter = field(default_factory=Counter)    # VLM dedi, listede yok
    extra_overcount: Counter = field(default_factory=Counter)     # tür bu görüntüde var, fazla sayıldı
    extra_in_scene: Counter = field(default_factory=Counter)      # tür yalnızca başka görüntülerde var
    extra_not_in_scene: Counter = field(default_factory=Counter)  # sahnede hiç yok (uydurma?)
    small_found: int = 0
    small_total: int = 0
    surface_correct: int = 0                           # "neyin üstünde" doğru mu
    surface_checked: int = 0

    @property
    def precision(self) -> float:
        return self.true_positive / self.predicted if self.predicted else 0.0

    @property
    def recall(self) -> float:
        return self.true_positive / self.ground_truth if self.ground_truth else 0.0


def load_ground_truth(json_path: Path) -> list[dict]:
    """Görüntünün yanındaki JSON'dan görünen nesneleri okur."""
    data = json.loads(json_path.read_text(encoding="utf-8"))
    return data["visible_objects"]


def surface_type(obj: dict) -> str | None:
    """Nesnenin üzerinde durduğu yüzeyin türü: "CounterTop|+00.69|..." -> "CounterTop"."""
    parents = obj.get("parentReceptacles") or []
    return parents[0].split("|")[0] if parents else None


def scene_of(image_name: str) -> str:
    """ "FloorPlan1_view_03.png" -> "FloorPlan1" """
    return image_name.split("_view")[0]


def scene_inventory(images_dir: Path) -> dict[str, set[str]]:
    """Her sahne için, sahnenin tüm görüntülerinde geçen nesne türleri (küçük harf)."""
    inventory: dict[str, set[str]] = {}
    for json_path in sorted(images_dir.glob("*.json")):
        types = {obj["objectType"].lower() for obj in load_ground_truth(json_path)}
        inventory.setdefault(scene_of(json_path.name), set()).update(types)
    return inventory


def compare(image: str, truth: list[dict], predicted: list[DetectedObject],
            scene_types: set[str] | None = None) -> ImageScore:
    """Gerçek nesneleri VLM'in bulduklarıyla türe göre karşılaştırır.

    scene_types: aynı sahnenin tüm görüntülerinde geçen türler (fazladan nesneleri
    "sahnede var" / "sahnede yok" diye ayırmak için).
    """
    truth_types = Counter(obj["objectType"].lower() for obj in truth)
    pred_types = Counter(obj.type.strip().lower() for obj in predicted)

    true_positive = sum(min(truth_types[t], pred_types[t]) for t in truth_types)
    missed = truth_types - pred_types
    extra = pred_types - truth_types

    # Küçük nesnelerde ne kadar başarılı? (aynı türün bulunan kısmı kadar sayılır)
    small = Counter(obj["objectType"].lower() for obj in truth
                    if obj.get("pixels", 0) < SMALL_PIXELS)
    small_found = sum(min(count, pred_types[t]) for t, count in small.items())

    # "Neyin üstünde": VLM'in söylediği yüzey, o türdeki gerçek nesnelerden birinin
    # yüzeyiyle aynı mı?
    surface_correct = surface_checked = 0
    for obj in predicted:
        t = obj.type.strip().lower()
        real_surfaces = {surface_type(o) for o in truth if o["objectType"].lower() == t}
        real_surfaces.discard(None)
        if not real_surfaces or not obj.on_top_of:
            continue
        surface_checked += 1
        if obj.on_top_of.strip().lower() in {s.lower() for s in real_surfaces}:
            surface_correct += 1

    scene_types = scene_types or set()
    # Görüntünün kendi türleri de sahne kümesindedir; fazla sayım "sahnede var" sayılmamalı.
    extra_overcount = Counter({t: n for t, n in extra.items() if t in truth_types})
    extra_in_scene = Counter({t: n for t, n in extra.items()
                              if t in scene_types and t not in truth_types})
    extra_not_in_scene = extra - extra_overcount - extra_in_scene

    return ImageScore(
        image=image,
        true_positive=true_positive,
        ground_truth=sum(truth_types.values()),
        predicted=sum(pred_types.values()),
        missed=missed,
        extra=extra,
        extra_overcount=extra_overcount,
        extra_in_scene=extra_in_scene,
        extra_not_in_scene=extra_not_in_scene,
        small_found=small_found,
        small_total=sum(small.values()),
        surface_correct=surface_correct,
        surface_checked=surface_checked,
    )


def summarize(scores: list[ImageScore], model: str, prompt_version: str = "v1") -> dict:
    """Tüm görüntülerin sonuçlarını tek bir özette toplar."""
    tp = sum(s.true_positive for s in scores)
    gt = sum(s.ground_truth for s in scores)
    pred = sum(s.predicted for s in scores)
    small_found = sum(s.small_found for s in scores)
    small_total = sum(s.small_total for s in scores)
    surf_ok = sum(s.surface_correct for s in scores)
    surf_n = sum(s.surface_checked for s in scores)
    missed = sum((s.missed for s in scores), Counter())
    extra = sum((s.extra for s in scores), Counter())
    overcount = sum((s.extra_overcount for s in scores), Counter())
    in_scene = sum((s.extra_in_scene for s in scores), Counter())
    not_in_scene = sum((s.extra_not_in_scene for s in scores), Counter())

    def ratio(a: int, b: int) -> float | None:
        return round(a / b, 3) if b else None

    return {
        "date": date.today().isoformat(),
        "model": model,
        "prompt_version": prompt_version,
        "images": len(scores),
        "ground_truth_objects": gt,
        "predicted_objects": pred,
        "true_positive": tp,
        "precision": ratio(tp, pred),
        "precision_lenient": ratio(tp + sum(in_scene.values()), pred),
        "extra_overcount": sum(overcount.values()),
        "extra_in_scene": sum(in_scene.values()),
        "extra_not_in_scene": sum(not_in_scene.values()),
        "recall": ratio(tp, gt),
        "recall_small_objects": ratio(small_found, small_total),
        "small_object_threshold_pixels": SMALL_PIXELS,
        "surface_accuracy": ratio(surf_ok, surf_n),
        "most_missed": missed.most_common(10),
        "most_extra": extra.most_common(10),
        "most_extra_not_in_scene": not_in_scene.most_common(10),
    }


def write_outputs(scores: list[ImageScore], summary: dict, out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    with (out_dir / "per_image.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["image", "ground_truth", "predicted", "true_positive",
                         "precision", "recall", "missed",
                         "extra_in_scene", "extra_not_in_scene", "extra_overcount"])
        for s in scores:
            writer.writerow([
                s.image, s.ground_truth, s.predicted, s.true_positive,
                round(s.precision, 3), round(s.recall, 3),
                "; ".join(f"{t} x{n}" for t, n in sorted(s.missed.items())),
                "; ".join(f"{t} x{n}" for t, n in sorted(s.extra_in_scene.items())),
                "; ".join(f"{t} x{n}" for t, n in sorted(s.extra_not_in_scene.items())),
                "; ".join(f"{t} x{n}" for t, n in sorted(s.extra_overcount.items())),
            ])
    (out_dir / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")


def evaluate(images_dir: Path = IMAGES_DIR, out_dir: Path = OUT_DIR, *,
             client: LLMClient | None = None, limit: int | None = None,
             delay: float = 0.0, prompt_version: str = "v1") -> dict:
    """Tüm görüntüleri değerlendirir, sonuçları yazar ve özeti döndürür."""
    client = client or get_client()
    image_paths = sorted(images_dir.glob("*.png"))
    inventory = scene_inventory(images_dir)
    if limit:
        image_paths = image_paths[:limit]

    scores = []
    for i, image_path in enumerate(image_paths, start=1):
        truth_path = image_path.with_suffix(".json")
        if not truth_path.exists():
            continue
        predicted = detect_objects(image_path, client=client, prompt_version=prompt_version)
        score = compare(image_path.name, load_ground_truth(truth_path), predicted,
                        inventory.get(scene_of(image_path.name), set()))
        scores.append(score)
        print(f"[{i}/{len(image_paths)}] {image_path.name}: "
              f"precision={score.precision:.2f} recall={score.recall:.2f}")
        if delay:
            time.sleep(delay)

    summary = summarize(scores, model=client.model if client.mode != "mock" else "mock",
                        prompt_version=prompt_version)
    write_outputs(scores, summary, out_dir)
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m src.perception.evaluate_vlm")
    parser.add_argument("--limit", type=int, help="Sadece ilk N görüntü")
    parser.add_argument("--delay", type=float, default=0.0,
                        help="Her görüntüden sonra beklenecek saniye (kota için)")
    parser.add_argument("--prompt", choices=["v1", "v2"], default="v1",
                        help="Prompt sürümü (v2 sonuçları ayrı klasöre yazılır)")
    args = parser.parse_args()
    out_dir = OUT_DIR if args.prompt == "v1" else OUT_DIR.with_name(f"vlm_eval_{args.prompt}")
    summary = evaluate(out_dir=out_dir, limit=args.limit, delay=args.delay,
                       prompt_version=args.prompt)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()