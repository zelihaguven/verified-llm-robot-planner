"""Sahne kimliklerinin (id) Türkçe adları.

LLM nesnelere doğal dille atıf yapar ("kırmızı kupa", "mutfak masası"). Sahne özetini
Türkçe yazmak ve mock modda doğal dilli plan üretmek için bu sözlük kullanılır.
Kişi 3 de grounding'de aynı sözlüğü kullanırsa iki taraf aynı adları konuşur.

Sözlükte olmayan bir değer gelirse ``_`` boşluğa çevrilerek olduğu gibi kullanılır,
yani yeni bir sahne eklemek kodu bozmaz; sadece Türkçe ad İngilizce kalır.
"""

from __future__ import annotations

from src.interfaces.schemas import SceneGraph, SceneObject

TYPE_TR: dict[str, str] = {
    "mug": "kupa",
    "cup": "bardak",
    "book": "kitap",
    "laptop": "dizüstü bilgisayar",
    "drawer": "çekmece",
    "door": "kapı",
    "coffee": "kahve",
    "remote": "kumanda",
    "stapler": "zımba",
    "plant": "bitki",
    "apple": "elma",
    "fridge": "buzdolabı",
    "table": "masa",
}

COLOR_TR: dict[str, str] = {
    "red": "kırmızı",
    "blue": "mavi",
    "gray": "gri",
    "grey": "gri",
    "white": "beyaz",
    "black": "siyah",
    "green": "yeşil",
    "yellow": "sarı",
    "brown": "kahverengi",
}

ROOM_TR: dict[str, str] = {
    "kitchen": "mutfak",
    "office": "ofis",
    "living_room": "salon",
    "hallway": "koridor",
    "bedroom": "yatak odası",
    "reception": "resepsiyon",
    "meeting_room": "toplantı odası",
    "corridor": "koridor",
    "storage": "depo",
    "balcony": "balkon",
}

LOCATION_TR: dict[str, str] = {
    "kitchen_table": "mutfak masası",
    "kitchen_counter": "mutfak tezgâhı",
    "office_desk": "ofis masası",
    "office_shelf": "ofis rafı",
    "living_room_table": "salon masası",
    "hallway": "koridor",
    "bedroom_nightstand": "yatak odası komodini",
    "reception_desk": "resepsiyon masası",
    "meeting_table": "toplantı masası",
    "corridor": "koridor",
    "storage_shelf": "depo rafı",
    "balcony": "balkon",
}

# Renk + tür adı yetmeyen nesneler (ör. kapılar) için özel adlar.
OBJECT_NAME_OVERRIDES: dict[str, str] = {
    "door_bedroom": "yatak odası kapısı",
    "door_storage": "depo kapısı",
}

PROPERTY_TR: dict[str, str] = {
    "pickupable": "alınabilir",
    "openable": "açılabilir",
    "hot": "sıcak",
}


def _fallback(value: str) -> str:
    return value.replace("_", " ")


def type_name(obj_type: str) -> str:
    return TYPE_TR.get(obj_type, _fallback(obj_type))


def color_name(color: str | None) -> str | None:
    if not color:
        return None
    return COLOR_TR.get(color, _fallback(color))


def room_name(room: str) -> str:
    return ROOM_TR.get(room, _fallback(room))


def location_name(location_id: str) -> str:
    return LOCATION_TR.get(location_id, _fallback(location_id))


def object_name(obj: SceneObject) -> str:
    """Nesnenin Türkçe tanımlayıcı adı, ör. ``kırmızı kupa``."""
    if obj.id in OBJECT_NAME_OVERRIDES:
        return OBJECT_NAME_OVERRIDES[obj.id]
    color = color_name(obj.color)
    base = type_name(obj.type)
    name = f"{color} {base}" if color else base
    return f"sıcak {name}" if obj.properties.get("hot") else name


def id_to_mention(identifier: str, scene: SceneGraph) -> str:
    """Bir nesne/konum kimliğini plandaki doğal dil atfına çevirir (mock planlar için)."""
    for obj in scene.objects:
        if obj.id == identifier:
            return object_name(obj)
    for loc in scene.locations:
        if loc.id == identifier:
            return location_name(loc.id)
    return _fallback(identifier)
