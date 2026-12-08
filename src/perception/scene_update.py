"""Ortam değişikliğini algılama (senaryo 6).
Kullanım:
    belief = world.get_scene_graph()            # görev başında
    ...                                          # görev sürerken ortam değişir
    belief, changes = update_scene_graph(belief, world.get_scene_graph())
    # changes -> [SceneChange(object_id="mug_1", kind="moved",
    #                         old="kitchen_table", new="office_desk")]
"""
from typing import Literal

from pydantic import BaseModel

from src.interfaces import SceneGraph

ChangeKind = Literal["moved", "opened", "closed", "appeared", "disappeared"]


class SceneChange(BaseModel):
    object_id: str
    kind: ChangeKind
    old: str | None = None    # eski konum veya durum
    new: str | None = None    # yeni konum veya durum


def detect_changes(old: SceneGraph, new: SceneGraph) -> list[SceneChange]:
    """İki sahne arasındaki nesne değişikliklerini bulur.

    Robotun elinde tuttuğu nesnenin yer değiştirmesi, robotun kendi hareketidir;
    ortam değişikliği sayılmaz.
    """
    old_objects = {obj.id: obj for obj in old.objects}
    new_objects = {obj.id: obj for obj in new.objects}
    held = {old.robot.holding, new.robot.holding}

    changes: list[SceneChange] = []

    for obj_id, old_obj in old_objects.items():
        new_obj = new_objects.get(obj_id)

        # Nesne artık sahnede yok
        if new_obj is None:
            changes.append(SceneChange(object_id=obj_id, kind="disappeared",
                                       old=old_obj.location))
            continue

        # Nesne başka bir yere taşınmış (robot taşımıyorsa)
        if old_obj.location != new_obj.location and obj_id not in held:
            changes.append(SceneChange(object_id=obj_id, kind="moved",
                                       old=old_obj.location, new=new_obj.location))

        # Kapı veya çekmece açılmış ya da kapanmış
        was_open = old_obj.properties.get("open")
        is_open = new_obj.properties.get("open")
        if was_open is not None and is_open is not None and was_open != is_open:
            changes.append(SceneChange(object_id=obj_id,
                                       kind="opened" if is_open else "closed"))

    # Sahneye yeni gelen nesneler
    for obj_id, new_obj in new_objects.items():
        if obj_id not in old_objects:
            changes.append(SceneChange(object_id=obj_id, kind="appeared",
                                       new=new_obj.location))

    return changes


def update_scene_graph(belief: SceneGraph,
                       observation: SceneGraph) -> tuple[SceneGraph, list[SceneChange]]:
    """Robotun bildiği sahneyi yeni algılanan sahneyle günceller.

    Dönen değer: (güncel sahne, değişiklik listesi). Liste boşsa ortam değişmemiştir.
    """
    changes = detect_changes(belief, observation)
    return observation.model_copy(deep=True), changes


def move_object(scene: SceneGraph, object_id: str, new_location: str) -> SceneGraph:
    """Bir nesneyi başka konuma taşınmış gibi gösteren yeni bir sahne döndürür.

    Testlerde ve senaryo 6'da "biri kupayı başka masaya koydu" durumunu
    canlandırmak için kullanılır. Orijinal sahne değişmez.
    """
    location_ids = {loc.id for loc in scene.locations}
    if new_location not in location_ids:
        raise ValueError(f"Bilinmeyen konum: {new_location}")

    new_scene = scene.model_copy(deep=True)
    for obj in new_scene.objects:
        if obj.id == object_id:
            obj.location = new_location
            return new_scene
    raise ValueError(f"Bilinmeyen nesne: {object_id}")