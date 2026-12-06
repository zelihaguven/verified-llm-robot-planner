"""SceneGraph'ı LLM'e verilecek kısa, okunur bir metne çevirir.

İki biçim vardır:
* ``with_ids=False`` (doğrulamalı sistem): sadece Türkçe adlar. LLM nesnelere doğal dille
  atıf yapar, kimliklere eşleme Kişi 3'ün grounding modülünün işidir (PRD Bölüm 6).
* ``with_ids=True``  ("sadece LLM" koşulu): kimlikler de yazılır; LLM doğrudan kimlik
  kullanır ve plan grounding/doğrulama olmadan Behavior Tree'ye verilebilir.

İki biçim de aynı bilgiyi içerir (renk, konum, özellikler, kapı durumu); böylece iki deney
koşulu arasındaki fark sadece doğrulama katmanından gelir.
"""

from __future__ import annotations

from src.interfaces.schemas import SceneGraph, SceneObject
from src.language import lexicon as lx


def _properties_text(obj: SceneObject) -> str:
    tags: list[str] = []
    props = obj.properties
    tags.append("alınabilir" if props.get("pickupable") else "alınamaz")
    if props.get("openable"):
        tags.append("açık" if props.get("open") else "kapalı")
    for key, value in props.items():
        if key in ("pickupable", "openable", "open") or not value:
            continue
        tags.append(lx.PROPERTY_TR.get(key, key))
    return ", ".join(tags)


def summarize_scene(scene: SceneGraph, with_ids: bool = False) -> str:
    """Sahneyi madde madde Türkçe metne çevirir."""
    objects_by_id = {o.id: o for o in scene.objects}

    def loc_label(location_id: str) -> str:
        name = lx.location_name(location_id)
        return f"{location_id} ({name})" if with_ids else name

    def obj_label(obj: SceneObject) -> str:
        name = lx.object_name(obj)
        return f"{obj.id} ({name})" if with_ids else name

    lines: list[str] = []
    robot = scene.robot
    holding = objects_by_id.get(robot.holding) if robot.holding else None
    lines.append(f"Robotun konumu: {loc_label(robot.location)}")
    lines.append(f"Robotun elinde: {obj_label(holding) if holding else 'hiçbir şey yok'}")

    lines.append("")
    lines.append("Konumlar:")
    for loc in scene.locations:
        extra: list[str] = [f"oda: {lx.room_name(loc.room)}"]
        if not loc.reachable:
            extra.append("ULAŞILAMAZ")
        if loc.door:
            door = objects_by_id.get(loc.door)
            if door is not None:
                state = "açık" if door.properties.get("open") else "kapalı"
                extra.append(
                    f"buraya {obj_label(door)} üzerinden girilir; kapı şu an {state}, "
                    f"kapı {loc_label(door.location)} konumunda"
                )
        lines.append(f"- {loc_label(loc.id)} [{'; '.join(extra)}]")

    lines.append("")
    lines.append("Nesneler:")
    for obj in scene.objects:
        lines.append(f"- {obj_label(obj)} — konum: {loc_label(obj.location)} [{_properties_text(obj)}]")

    return "\n".join(lines)
