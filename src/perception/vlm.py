"""VLM modülü: görüntüden nesne listesi çıkarır (tür, renk, üzerinde durduğu yüzey).

Gemini'ye yalnızca ortak istemci (src/common/llm_client.py) üzerinden gidilir;
böylece önbellek, 429'da yeniden deneme ve mock mod buradan da çalışır.

Kullanım:
    from src.perception.vlm import detect_objects
    objects = detect_objects(Path("data/images/FloorPlan1_view_01.png"))
    # -> [DetectedObject(type="Kettle", color="silver", on_top_of="CounterTop"), ...]

Komut satırı (gerçek Gemini için .env içinde LLM_MODE=real olmalı):
    python -m src.perception.vlm data/images/FloorPlan1_view_01.png
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from pydantic import BaseModel, ValidationError

from src.common.llm_client import LLMClient, get_client

# AI2-THOR'un nesne türü adları. Modelden bu adları kullanmasını istiyoruz ki
# çıktısı data/images/*.json içindeki doğru listeyle doğrudan karşılaştırılabilsin.
AI2THOR_TYPES = [
    "AlarmClock", "Apple", "ArmChair", "BaseballBat", "BasketBall", "Bed", "Blinds",
    "Book", "Boots", "Bowl", "Box", "Bread", "ButterKnife", "Cabinet", "Chair",
    "CoffeeMachine", "CoffeeTable", "CounterTop", "Curtains", "Desk", "DeskLamp",
    "DiningTable", "DogBed", "Drawer", "Dresser", "Floor", "FloorLamp", "Fridge",
    "GarbageCan", "HousePlant", "Kettle", "Laptop", "Lettuce", "LightSwitch",
    "Microwave", "Mirror", "Mug", "Newspaper", "Painting", "Pan", "PaperTowelRoll",
    "PepperShaker", "Pillow", "Plate", "Pot", "SaltShaker", "Shelf", "ShelvingUnit",
    "SideTable", "Sink", "Sofa", "Spatula", "Statue", "Stool", "StoveBurner",
    "TVStand", "Television", "TissueBox", "Toaster", "Tomato", "Vase", "Window",
]

PROMPT = (
    "You are the perception module of a household robot. "
    "List every object you can see in this image.\n"
    "Return ONLY a JSON array. Each element must have exactly these keys:\n"
    '  "type": the object type, chosen from this list when possible: '
    + ", ".join(AI2THOR_TYPES) + "\n"
    '  "color": one simple English color word (red, white, silver, black, ...)\n'
    '  "on_top_of": the type of the surface the object rests on (e.g. "CounterTop"), '
    'or "Floor", or null for fixed things like windows and cabinets\n'
    "List each instance separately (two stools -> two elements). "
    "Do not invent objects you cannot see."
)

# Prompt v2: v1 sonuçlarında en çok kaçırılanlar (çekmece, raf, dolap, zemin,
# küçük nesneler) için nasıl bakacağını açıkça söyler. v1 değiştirilmedi;
# iki sürümün sonuçları raporda yan yana verilir.
PROMPT_V2 = (
    "You are the perception module of a household robot. "
    "List EVERY object visible in this image.\n"
    "How to look:\n"
    "- Scan the image systematically: left to right, then foreground to background.\n"
    "- Include small objects (fruit, salt shakers, utensils, remote controls).\n"
    "- Include structural parts: Floor, Window, CounterTop, Cabinet, Drawer, Shelf.\n"
    "- Count repeated items one by one: if there are 6 drawers, write 6 separate "
    "Drawer elements; the same for cabinets, shelves, chairs and stools.\n"
    "- Only list what you can actually see. Do not guess hidden objects.\n"
    "Return ONLY a JSON array. Each element must have exactly these keys:\n"
    '  "type": the object type, chosen from this list when possible: '
    + ", ".join(AI2THOR_TYPES) + "\n"
    '  "color": one simple English color word (red, white, silver, black, ...)\n'
    '  "on_top_of": the type of the surface the object rests on (e.g. "CounterTop"), '
    'or "Floor", or null for fixed things like windows and cabinets'
)

PROMPTS = {"v1": PROMPT, "v2": PROMPT_V2}

# Mock modda (internetsiz geliştirme ve pytest) dönen örnek yanıt
MOCK_RESPONSE = json.dumps([
    {"type": "Kettle", "color": "silver", "on_top_of": "CounterTop"},
    {"type": "Bowl", "color": "white", "on_top_of": "CounterTop"},
    {"type": "Stool", "color": "black", "on_top_of": "Floor"},
])


# Görsel doğrulama (main.py): robot bir nesneyi almadan önce tek bir türü sorar. Açık liste
# istemekten daha güvenilirdir: liste prompt'u küçük nesneleri ve listede olmayan türleri
# (ör. CellPhone) atlayabiliyor. Prompt nesnenin haritada olduğunu söylemez (modeli "evet"e itmesin).
CONFIRM_PROMPT = (
    "You are the perception module of a household robot. "
    "Is there a {name} (object type \"{type}\") visible in this image?\n"
    "Return ONLY a JSON object with exactly these keys:\n"
    '  "visible": true or false\n'
    '  "color": one simple English color word, or null if not visible\n'
    '  "on_top_of": the type of the surface it rests on (e.g. "CounterTop"), or null'
)


class ObjectCheck(BaseModel):
    visible: bool
    color: str | None = None
    on_top_of: str | None = None


class DetectedObject(BaseModel):
    type: str
    color: str | None = None
    on_top_of: str | None = None


class VLMError(RuntimeError):
    """Modelin yanıtı beklenen biçimde değilse fırlatılır."""


def parse_response(text: str) -> list[DetectedObject]:
    """Modelin JSON yanıtını DetectedObject listesine çevirir.

    Hem doğrudan dizi ([...]) hem de {"objects": [...]} biçimi kabul edilir.
    """
    cleaned = text.strip()
    # Model bazen yanıtı ```json ... ``` içine koyar
    if cleaned.startswith("```"):
        cleaned = cleaned.strip("`")
        cleaned = cleaned.removeprefix("json").strip()

    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        raise VLMError(f"Yanıt JSON değil: {text[:200]!r}") from exc

    if isinstance(data, dict):
        data = data.get("objects", [])
    if not isinstance(data, list):
        raise VLMError(f"Yanıt bir liste değil: {text[:200]!r}")

    objects = []
    for item in data:
        try:
            objects.append(DetectedObject.model_validate(item))
        except ValidationError:
            continue  # bozuk tek bir kayıt yüzünden tüm sonucu atmıyoruz
    return objects


def detect_objects(image: Path | bytes, *, client: LLMClient | None = None,
                   mock_response: str | None = None,
                   prompt_version: str = "v1") -> list[DetectedObject]:
    """Görüntüdeki nesneleri döndürür.

    image: dosya yolu veya ham görüntü baytları.
    client: kullanılacak istemci (verilmezse .env ayarlarıyla ortak istemci).
    mock_response: LLM_MODE=mock iken dönecek yanıt (verilmezse MOCK_RESPONSE).
    prompt_version: "v1" (varsayılan) veya "v2".
    """
    if prompt_version not in PROMPTS:
        raise ValueError(f"Bilinmeyen prompt sürümü: {prompt_version} (v1 veya v2)")
    client = client or get_client()
    text = client.generate(
        PROMPTS[prompt_version],
        images=[image],
        json_mode=True,
        temperature=0.0,
        mock_response=mock_response if mock_response is not None else MOCK_RESPONSE,
    )
    return parse_response(text)


def readable(object_type: str) -> str:
    """"CellPhone" -> "cell phone" """
    return "".join(f" {c.lower()}" if c.isupper() else c for c in object_type).strip()


def confirm_object(image: Path | bytes, object_type: str, *, client: LLMClient | None = None,
                   mock_response: str | None = None) -> ObjectCheck:
    """Görüntüde ``object_type`` türünde bir nesne görünüyor mu? (görsel doğrulama)"""
    client = client or get_client()
    text = client.generate(
        CONFIRM_PROMPT.format(name=readable(object_type), type=object_type),
        images=[image],
        json_mode=True,
        temperature=0.0,
        mock_response=mock_response if mock_response is not None else '{"visible": false}',
    )
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.strip("`").removeprefix("json").strip()
    try:
        return ObjectCheck.model_validate(json.loads(cleaned))
    except (json.JSONDecodeError, ValidationError) as exc:
        raise VLMError(f"Yanıt beklenen biçimde değil: {text[:200]!r}") from exc


def _main(argv: list[str]) -> int:
    if not argv:
        print("Kullanım: python -m src.perception.vlm <görüntü yolu> [v1|v2]")
        return 1
    version = argv[1] if len(argv) > 1 else "v1"
    for obj in detect_objects(Path(argv[0]), prompt_version=version):
        print(f"{obj.type:15} | {obj.color or '-':10} | {obj.on_top_of or '-'}")
    return 0


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))