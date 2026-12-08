# src/perception/

Algılama ve grounding katmanı (Kişi 3). Plandaki doğal dil ifadelerini ("kırmızı kupa", "depo rafı") sahnedeki gerçek nesne ve konum kimliklerine bağlar.

## Dosyalar

| Dosya | Ne yapar | Durum |
| --- | --- | --- |
| `grounding.py` | Plandaki nesne (`ground_mention`) ve konum (`ground_location`) ifadelerini sahnedeki kimliklere eşler; `ground_plan(plan, sahne)` planın tüm argümanlarını eşler | Hazır |
| `scene_update.py` | Görev sırasında ortam değişikliğini algılar ve scene graph'ı günceller (senaryo 6) | Hazır |
| `vlm.py` | Görüntüden nesne listesi (tür, renk, konum) çıkaran VLM modülü | Yapılacak |
| Değerlendirme scripti | VLM çıktısını `data/images/` altındaki doğru nesne listeleriyle karşılaştırır, sonucu `results/` altına yazar | Yapılacak |

## Grounding nasıl çalışır

1. İfade Türkçe kurallarına göre küçük harfe çevrilir ("I" → "ı", "İ" → "i", "â" → "a").
2. Sözlüklerle ifadeden üç bilgi çıkarılır: tür ("kupa" → `mug`), renk ("kırmızı" → `red`), oda ("mutfak" → `kitchen`). Kelime içinde arama yapıldığı için ekler sorun olmaz ("kupayı", "mutfaktaki").
3. Sahnedeki nesneler bu üç şarta göre elenir.
4. Kalan aday sayısına göre karar verilir:
   - 1 aday → `unique`
   - birden çok aday → `ambiguous` (sistem kullanıcıya soru sorar)
   - aday yok → `not_found`

Rengi bilinmeyen nesneler (ör. AI2-THOR'da renk bilgisi yoktur) renk yüzünden elenmez; renk VLM'den gelecektir.

Grounding bilinçli olarak dil modeliyle değil, sözlük ve kurallarla yapılır: her çalıştırmada aynı sonucu verir ve test edilebilir.

## Konumlar ve kapılar

Plan adımında `target` argümanı konum, `object` argümanı nesne olarak eşlenir (`ground_argument`).

- Konum adları dil katmanının sözlüğünden gelir (`src/language/lexicon.py`, `LOCATION_TR`): "depo rafı" → `storage_shelf`, "ofis masasına" → `office_desk`.
- Kapı gibi özel adlı nesneler aynı sözlüğün `OBJECT_NAME_OVERRIDES` kısmından eşlenir: "depo kapısı" → `door_storage`.
- Zaten kimlik olarak verilen değerler ("mug_1", "storage_shelf") olduğu gibi kabul edilir.

Dil katmanının gerçek planlarında (`data/llm_plans/verified`, gemini-3.5-flash-lite) 131 argümanın 131'i tek adaya eşleniyor ve hepsi komut setindeki beklenen kimliklerle aynı. Bu, `tests/test_grounding.py` içinde test olarak da kontrol ediliyor.

## Örnek

```python
import json
from pathlib import Path

from src.interfaces import Plan, SceneGraph
from src.perception.grounding import ground_location, ground_mention, ground_plan

path = Path("simulation/symbolic/scenes/office.json")
scene = SceneGraph.model_validate(json.loads(path.read_text(encoding="utf-8")))

print(ground_mention("kırmızı zımba", scene))
# mention='kırmızı zımba' status='unique' candidates=['stapler_1']

print(ground_mention("beyaz bardak", scene))
# mention='beyaz bardak' status='ambiguous' candidates=['cup_1', 'cup_2']

print(ground_location("depo rafı", scene))
# mention='depo rafı' status='unique' candidates=['storage_shelf']

plan = Plan.model_validate({
    "command": "Depodaki kırmızı zımbayı getir",
    "status": "ok",
    "steps": [
        {"id": 1, "action": "open", "args": {"object": "depo kapısı"}},
        {"id": 2, "action": "navigate", "args": {"target": "depo rafı"}},
    ],
})
print(ground_plan(plan, scene))
# {1: {'object': ... candidates=['door_storage']}, 2: {'target': ... candidates=['storage_shelf']}}
```

## Ortam değişikliği (senaryo 6)

`scene_update.py`, robotun bildiği eski sahneyi yeniden algılanan sahneyle karşılaştırır:

```python
from src.perception.scene_update import update_scene_graph, move_object

belief = world.get_scene_graph()                              # görev başında
yeni = move_object(belief, "mug_1", "office_desk")           # biri kupayı taşıdı (canlandırma)
belief, changes = update_scene_graph(belief, yeni)
# changes -> [SceneChange(object_id='mug_1', kind='moved', old='kitchen_table', new='office_desk')]
```

Değişiklik türleri: `moved`, `opened`, `closed`, `appeared`, `disappeared`. Robotun elinde taşıdığı nesnenin yer değiştirmesi ortam değişikliği sayılmaz.

## Yeni kelime eklemek

- Nesne türü, renk veya oda: `grounding.py` başındaki `TYPE_WORDS`, `COLOR_WORDS` veya `ROOM_WORDS` sözlüğüne bir satır eklenir, ör. `"tabak": "plate"`.
- Konum veya özel adlı nesne (kapı): `src/language/lexicon.py` içindeki `LOCATION_TR` veya `OBJECT_NAME_OVERRIDES` sözlüğüne eklenir.

## Testler

- `tests/test_grounding.py`: üç durum (unique, ambiguous, not_found), oda bilgisiyle belirsizliğin giderilmesi, ekler ve büyük harfler, konumlar ve kapılar, dil katmanının gerçek planlarının tamamı.
- `tests/test_scene_update.py`: taşınan, açılan/kapanan, eklenen/kaybolan nesneler; robotun taşıdığı nesne; senaryo 6 baştan sona.

```bash
pytest tests/test_grounding.py tests/test_scene_update.py -v
```

## Bilinen sınırlar

- Yeni bir sahne veya konum eklenirse Türkçe adı `src/language/lexicon.py` içine de eklenmelidir; yoksa konum adı İngilizce kalır ve eşleşmez.
- Konumlar ad ile eşlenir; "ofisteki masa" gibi farklı söylenişler henüz tanınmaz.
- AI2-THOR'da her sahne tek bir odadır, bu yüzden orada oda bilgisi belirsizliği gidermez; adaylar renk (VLM'den) ile ayırt edilecek.