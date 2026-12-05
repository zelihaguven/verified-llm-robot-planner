"""
Kullanım:
    result = ground_mention("kırmızı kupa", scene_graph)
    # -> GroundingResult(mention="kırmızı kupa", status="unique", candidates=["mug_1"])
"""
from src.interfaces import GroundingResult, SceneGraph, SceneObject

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


def normalize(text: str) -> str:
    
    return text.replace("I", "ı").replace("İ", "i").lower().strip()


def find_word(text: str, words: dict[str, str]) -> str | None:
    
    for turkish in sorted(words, key=len, reverse=True):
        if turkish in text:
            return words[turkish]
    return None


def room_of(obj: SceneObject, scene: SceneGraph) -> str | None:
    """Nesnenin bulunduğu odayı döndürür."""
    for location in scene.locations:
        if location.id == obj.location:
            return location.room
    return None


def ground_mention(mention: str, scene: SceneGraph) -> GroundingResult:
    """Bir ifadeyi sahnedeki nesnelerle eşleştirir."""
    text = normalize(mention)
    wanted_type = find_word(text, TYPE_WORDS)
    wanted_color = find_word(text, COLOR_WORDS)
    wanted_room = find_word(text, ROOM_WORDS)

    # Türü anlayamadıysak hiçbir nesneyle eşleştiremeyiz
    if wanted_type is None:
        return GroundingResult(mention=mention, status="not_found", candidates=[])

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

    if len(candidates) == 1:
        status = "unique"
    elif len(candidates) > 1:
        status = "ambiguous"
    else:
        status = "not_found"

    return GroundingResult(mention=mention, status=status, candidates=candidates)