"""15 farklı görüş açısından kamera görüntüsü ve o görüntüde görünen nesnelerin listesini kaydeder.

Kullanım (depo kökünden, ai2thor kurulu olmalı):
    python -m simulation.ai2thor.capture_images                 # varsayılan sahneler
    python -m simulation.ai2thor.capture_images FloorPlan1 FloorPlan301
    python -m simulation.ai2thor.capture_images --relabel       # yalnızca nesne listelerini yenile

--relabel: data/images/*.json dosyalarındaki kameraya geri gidip yalnızca visible_objects listesini
yeniden yazar; PNG dosyalarına dokunmaz. Her görüşte yeniden render edilen kare kayıtlı PNG ile
karşılaştırılır; biri tutmazsa kamera konumu yanlıştır, hiçbir JSON yazılmadan durulur.

Çıktı: her sahne için data/images/<sahne>_view_01.png ve aynı adlı <sahne>_view_01.json (01..15).
JSON'daki nesne listesi görüntünün kendisinden gelir: AI2-THOR'un instance segmentation
çıktısında en az MIN_PIXELS piksel kaplayan nesneler.
Görüş açıları rastgele değil, "en uzak nokta" yöntemiyle seçilir: her yeni görüntü, seçilmiş
olanlara konum ve bakış yönü bakımından en uzak olanıdır. Böylece 15 görüntü odanın farklı yerlerini
ve yönlerini kapsar. Sonuç her çalıştırmada aynıdır.
"""
import json
import math
import sys
from pathlib import Path

from PIL import Image

DEFAULT_SCENES = ("FloorPlan1", "FloorPlan201", "FloorPlan301")   # mutfak, oturma odası, yatak odası
NUM_VIEWS = 15
MIN_VISIBLE_OBJECTS = 4      # çok boş görüntüler atlanır
# Bundan küçük parçalar "görünür" sayılmaz. 50 piksel, 640x480 karede kabaca 7x7'lik bir alan.
# Kayıtlı görüşlerde elmalar 77-253, domatesler 43-306 piksel kaplıyor. 50'nin altında kalanlar
# çoğunlukla başka nesnenin arkasından görünen birkaç piksellik kırıntılar (tuzluk, bıçak ucu: 3-36).
MIN_PIXELS = 50
FRAME_MAX_MEAN_DIFF = 1.0    # --relabel: PNG ile yeniden render arasındaki ortalama fark (0-255)
FRAME_MAX_CHANGED = 0.005    # --relabel: 8'den fazla farklı piksellerin oranı (kenar yumuşatma payı)
YAW_WEIGHT = 1.0             # 90 derecelik yön farkı, 1 metrelik konum farkı kadar sayılır
HORIZONS = (0, 30)           # kamera eğimi
YAWS = (0, 90, 180, 270)
OUT_DIR = Path(__file__).resolve().parents[2] / "data" / "images"


def visible_objects(event) -> list[dict]:
    by_id = {o["objectId"]: o for o in event.metadata["objects"]}
    found = []
    for object_id, mask in event.instance_masks.items():
        pixels = int(mask.sum())
        if pixels < MIN_PIXELS or object_id not in by_id:
            continue
        o = by_id[object_id]
        found.append({"objectId": object_id, "objectType": o["objectType"], "pixels": pixels,
                      "pickupable": o["pickupable"], "openable": o["openable"], "isOpen": o["isOpen"],
                      "parentReceptacles": o["parentReceptacles"] or []})
    return sorted(found, key=lambda x: -x["pixels"])


def _view_distance(a: tuple, b: tuple) -> float:
    """İki görüş arasındaki uzaklık: konum (metre) ve bakış yönü farkı (90 derece = YAW_WEIGHT)."""
    (sa, ya), (sb, yb) = a[:2], b[:2]
    yaw_diff = min(abs(ya - yb), 360 - abs(ya - yb))
    return math.hypot(sa["x"] - sb["x"], sa["z"] - sb["z"]) + YAW_WEIGHT * yaw_diff / 90


def _pick_diverse(views: list[tuple], count: int) -> list[tuple]:
    """En çok nesne gören görüşten başlar, sonra her adımda seçilenlere en uzak olanı ekler."""
    chosen = [max(views, key=lambda v: len(v[3]))]
    while len(chosen) < min(count, len(views)):
        chosen.append(max((v for v in views if v not in chosen),
                          key=lambda v: min(_view_distance(v, c) for c in chosen)))
    return chosen


def _look(controller, spot: dict, yaw: int, horizon: int):
    return controller.step(action="TeleportFull", position=spot, horizon=horizon, standing=True,
                           rotation={"x": 0, "y": yaw, "z": 0})


def capture_scene(controller, scene: str) -> int:
    """Sahnede NUM_VIEWS farklı görüş seçip kaydeder; kaydedilen sayıyı döndürür."""
    controller.reset(scene=scene)

    def look(spot: dict, yaw: int, horizon: int):
        return _look(controller, spot, yaw, horizon)

    spots = controller.step(action="GetReachablePositions").metadata["actionReturn"]
    views = []                                           # (konum, yaw, eğim, görünen nesneler)
    for spot in spots:
        for yaw in YAWS:
            for horizon in HORIZONS:
                event = look(spot, yaw, horizon)
                objects = visible_objects(event) if event.metadata["lastActionSuccess"] else []
                if len(objects) >= MIN_VISIBLE_OBJECTS:
                    views.append((spot, yaw, horizon, objects))
    chosen = _pick_diverse(views, NUM_VIEWS)
    for number, (spot, yaw, horizon, objects) in enumerate(chosen, start=1):
        name = f"{scene}_view_{number:02d}"
        Image.fromarray(look(spot, yaw, horizon).frame).save(OUT_DIR / f"{name}.png")
        record = {"image": f"{name}.png", "scene": scene,
                  "agent": {"position": spot, "rotation_y": yaw, "camera_horizon": horizon},
                  "visible_objects": objects}
        (OUT_DIR / f"{name}.json").write_text(json.dumps(record, indent=2, ensure_ascii=False),
                                              encoding="utf-8")
    return len(chosen)


def relabel(controller) -> int:
    """Kayıtlı her görüşün nesne listesini yeniden hesaplar; PNG'lere dokunmaz.

    Önce tüm görüşler doğrulanır, sonra JSON'lar yazılır: bir kare kayıtlı PNG'yi tutmazsa
    hiçbir dosya değişmeden SystemExit ile durulur.
    """
    import numpy as np

    updates = []
    current_scene = None
    for path in sorted(OUT_DIR.glob("*.json")):
        record = json.loads(path.read_text(encoding="utf-8"))
        if record["scene"] != current_scene:
            controller.reset(scene=record["scene"])
            current_scene = record["scene"]
        agent = record["agent"]
        event = _look(controller, agent["position"], agent["rotation_y"], agent["camera_horizon"])
        saved = np.asarray(Image.open(OUT_DIR / record["image"]).convert("RGB"), dtype=np.int16)
        diff = np.abs(saved - event.frame.astype(np.int16)) if saved.shape == event.frame.shape else None
        mean_diff = float(diff.mean()) if diff is not None else float("inf")
        changed = float((diff.max(axis=2) > 8).mean()) if diff is not None else 1.0
        if (not event.metadata["lastActionSuccess"] or mean_diff > FRAME_MAX_MEAN_DIFF
                or changed > FRAME_MAX_CHANGED):
            raise SystemExit(f"{record['image']}: yeniden render edilen kare kayıtlı PNG'yi tutmuyor "
                             f"(ortalama fark {mean_diff:.3f}, farklı piksel oranı {changed:.5f}, "
                             f"teleport {'başarılı' if event.metadata['lastActionSuccess'] else 'başarısız'}). "
                             "Kamera konumu yanlış olabilir; hiçbir JSON yazılmadı.")
        updates.append((path, {**record, "visible_objects": visible_objects(event)}))
    for path, record in updates:
        path.write_text(json.dumps(record, indent=2, ensure_ascii=False), encoding="utf-8")
    return len(updates)


def main(scenes: tuple[str, ...] = DEFAULT_SCENES, relabel_only: bool = False) -> None:
    from ai2thor.controller import Controller

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    controller = Controller(scene=scenes[0], width=640, height=480, renderInstanceSegmentation=True)
    try:
        if relabel_only:
            print(f"{relabel(controller)} JSON yeniden etiketlendi: {OUT_DIR}")
            return
        for scene in scenes:
            print(f"{scene}: {capture_scene(controller, scene)} görüntü kaydedildi: {OUT_DIR}")
    finally:
        controller.stop()


if __name__ == "__main__":
    args = sys.argv[1:]
    relabel_only = "--relabel" in args
    main(tuple(a for a in args if a != "--relabel") or DEFAULT_SCENES, relabel_only=relabel_only)
