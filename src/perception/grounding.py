"""Grounding: plandaki doğal dil ifadelerini sahnedeki kimliklere bağlar.

- Nesneler: "kırmızı kupa" -> mug_1, "depo kapısı" -> door_storage
- Konumlar: "depo rafı" -> storage_shelf, "ofis masası" -> office_desk

Kullanım:
    ground_mention("kırmızı kupa", scene)          # nesne
    ground_location("depo rafı", scene)            # konum
    ground_argument("target", "depo rafı", scene)  # plan argümanına göre seçer
    ground_plan(plan, scene)                       # planın tüm argümanları

Konum ve özel nesne adları (kapılar) dil katmanının sözlüğünden
(src/language/lexicon.py) alınır; böylece iki modül aynı adları konuşur.
"""
from src.interfaces import GroundingResult, Plan, SceneGraph, SceneObject
from src.language.lexicon import OBJECT_NAME_OVERRIDES, location_name

# Türkçe kelime -> sahnedeki nesne türü (küçük harf)
TYPE_WORDS = {
    "dizüstü bilgisayar": "laptop",
    "bilgisayar": "laptop",
    "laptop": "laptop",
    "kupa": "mug",
    "fincan": "mug",
    "bardak": "cup",
    "kitap": "book",
    "çekmece": "drawer",
    "kapı": "door",
    "kahve": "coffee",
    "kumanda": "remote",
    "zımba": "stapler",
    "bitki": "plant",
    "saksı": "plant",
    "elma": "apple",
    "kase": "bowl",
    "tava": "pan",
    "ekmek": "bread",
}

# Türkçe renk -> sahnedeki renk
COLOR_WORDS = {
    "kırmızı": "red",
    "mavi": "blue",
    "yeşil": "green",
    "beyaz": "white",
    "siyah": "black",
    "gri": "gray",
    "sarı": "yellow",
}

# Türkçe oda -> sahnedeki oda
ROOM_WORDS = {
    "oturma odası": "living_room",
    "yatak odası": "bedroom",
    "toplantı odası": "meeting_room",
    "salon": "living_room",
    "mutfak": "kitchen",
    "ofis": "office",
    "koridor": "corridor",
    "resepsiyon": "reception",
    "depo": "storage",
    "balkon": "balcony",
}

# Plan adımında hangi argüman neyi gösterir
OBJECT_ARGS = {"object"}
LOCATION_ARGS = {"target"}


def normalize(text: str) -> str:
    """Türkçe'ye uygun küçük harfe çevirir ("I" -> "ı", "İ" -> "i", "â" -> "a")."""
    text = text.replace("I", "ı").replace("İ", "i").lower().strip()
    return text.replace("â", "a").replace("î", "i").replace("û", "u")


def find_word(text: str, words: dict[str, str]) -> str | None:
    """Metinde geçen ilk kelimenin karşılığını döndürür; yoksa None.

    Uzun ifadeler önce denenir ("dizüstü bilgisayar", "bilgisayar"dan önce).
    "in" kullandığımız için ekler sorun olmaz: "kupayı" içinde "kupa" geçer.
    """
    for turkish in sorted(words, key=len, reverse=True):
        if turkish in text:
            return words[turkish]
    return None


def match_names(text: str, names: dict[str, str]) -> list[str]:
    """Adı metinde geçen kimlikleri döndürür (names: kimlik -> Türkçe ad).

    Birden çok ad geçiyorsa en uzun adı olanlar seçilir.
    Ekler sorun olmaz: "ofis masasına" içinde "ofis masası" geçer.
    """
    found = {id_: len(name) for id_, name in names.items() if normalize(name) in text}
    if not found:
        return []
    longest = max(found.values())
    return [id_ for id_, length in found.items() if length == longest]


def room_of(obj: SceneObject, scene: SceneGraph) -> str | None:
    """Nesnenin bulunduğu odayı döndürür."""
    for location in scene.locations:
        if location.id == obj.location:
            return location.room
    return None


def scene_types(scene: SceneGraph) -> set[str]:
    """Sahnedeki nesne türleri (küçük harf)."""
    return {obj.type.lower() for obj in scene.objects}


def make_result(mention: str, candidates: list[str]) -> GroundingResult:
    """Aday sayısına göre unique / ambiguous / not_found sonucu kurar."""
    if len(candidates) == 1:
        status = "unique"
    elif len(candidates) > 1:
        status = "ambiguous"
    else:
        status = "not_found"
    return GroundingResult(mention=mention, status=status, candidates=candidates)


def ground_mention(mention: str, scene: SceneGraph) -> GroundingResult:
    """Bir nesne ifadesini sahnedeki nesnelerle eşleştirir."""
    text = normalize(mention)

    # 1) Zaten bir nesne kimliği verilmişse (ör. "mug_1") olduğu gibi kabul et
    ids = [obj.id for obj in scene.objects if obj.id == mention.strip()]
    if ids:
        return make_result(mention, ids)

    # 2) Özel adı olan nesneler (kapılar): "depo kapısı" -> door_storage
    special = {obj.id: OBJECT_NAME_OVERRIDES[obj.id]
               for obj in scene.objects if obj.id in OBJECT_NAME_OVERRIDES}
    ids = match_names(text, special)
    if ids:
        return make_result(mention, ids)

    # 3) Tür + renk + oda ile eleme
    # AI2-THOR'da sahne özeti Türkçe adı olmayan türleri İngilizce yazar ("Mug", "Kettle");
    # LLM bu adı kullanırsa sahnedeki tür adının kendisiyle eşlenir.
    wanted_type = find_word(text, TYPE_WORDS) or find_word(text, {t: t for t in scene_types(scene)})
    wanted_color = find_word(text, COLOR_WORDS)
    wanted_room = find_word(text, ROOM_WORDS)

    if wanted_type is None:
        return make_result(mention, [])

    candidates = []
    for obj in scene.objects:
        if obj.type.lower() != wanted_type:
            continue
        # Rengi bilinmeyen nesneyi (ör. AI2-THOR) renk yüzünden elemeyiz
        if wanted_color and obj.color and obj.color.lower() != wanted_color:
            continue
        if wanted_room and room_of(obj, scene) != wanted_room:
            continue
        candidates.append(obj.id)

    return make_result(mention, candidates)


def ground_location(mention: str, scene: SceneGraph) -> GroundingResult:
    """Bir konum ifadesini sahnedeki konumlarla eşleştirir: "depo rafı" -> storage_shelf."""
    text = normalize(mention)

    # Zaten bir konum kimliği verilmişse olduğu gibi kabul et
    ids = [loc.id for loc in scene.locations if loc.id == mention.strip()]
    if ids:
        return make_result(mention, ids)

    names = {loc.id: location_name(loc.id) for loc in scene.locations}
    return make_result(mention, match_names(text, names))


def ground_argument(arg: str, mention: str, scene: SceneGraph) -> GroundingResult:
    """Plan adımındaki argümanın türüne göre nesne veya konum grounding'i yapar.

    "object" -> nesne, "target" -> konum. Bilinmeyen argümanlarda önce nesne,
    bulunamazsa konum denenir.
    """
    if arg in OBJECT_ARGS:
        return ground_mention(mention, scene)
    if arg in LOCATION_ARGS:
        return ground_location(mention, scene)
    as_object = ground_mention(mention, scene)
    if as_object.status != "not_found":
        return as_object
    return ground_location(mention, scene)


def ground_plan(plan: Plan, scene: SceneGraph) -> dict[int, dict[str, GroundingResult]]:
    """Planın her adımındaki her argümanı eşler.

    Dönen değer: {adım id: {argüman adı: GroundingResult}}
    """
    return {
        step.id: {arg: ground_argument(arg, value, scene) for arg, value in step.args.items()}
        for step in plan.steps
    }