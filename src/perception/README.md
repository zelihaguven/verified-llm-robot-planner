# src/perception/

Algılama ve grounding katmanı (Kişi 3). Plandaki doğal dil ifadelerini ("kırmızı kupa", "depo rafı") sahnedeki gerçek nesne ve konum kimliklerine bağlar, ortam değişikliğini algılar ve görüntülerden nesne listesi çıkarır.

## Dosyalar

| Dosya | Ne yapar | Durum |
| --- | --- | --- |
| `grounding.py` | Plandaki nesne (`ground_mention`) ve konum (`ground_location`) ifadelerini sahnedeki kimliklere eşler; `ground_plan(plan, sahne)` planın tüm argümanlarını eşler | Hazır |
| `scene_update.py` | Görev sırasında ortam değişikliğini algılar ve scene graph'ı günceller (senaryo 6) | Hazır |
| `vlm.py` | Görüntüden nesne listesi (tür, renk, üzerinde durduğu yüzey) çıkaran VLM modülü; `llm_client` üzerinden, prompt v1 ve v2. `confirm_object`: tek bir türü sorar ("bu görüntüde elma var mı?"); `main.py` bunu robot bir nesneyi almadan önce görsel doğrulama için kullanır | Hazır, sürece bağlı |
| `evaluate_vlm.py` | VLM çıktısını `data/images/` altındaki doğru nesne listeleriyle karşılaştırır, sonucu `results/vlm_eval/` altına yazar | Hazır |
| `evaluate_grounding.py` | Dil katmanının gerçek planlarındaki argümanları eşler, beklenen kimliklerle karşılaştırır, sonucu `results/grounding_eval/` altına yazar | Hazır |

## Sonuçlar (10 Aralık 2026)

**Grounding** (`results/grounding_eval/`): Dil katmanının verified planlarında 131 argümanın 131'i tek adaya eşleniyor; beklenen planı olan 122 argümanın hepsi doğru (nesneler 33/33, konumlar 89/89). Kalan 9 argüman, beklenen planı olmayan güvensiz komutlara (senaryo 7) aittir.

**VLM** (45 görüntü, 774 nesne, `gemini-3.5-flash-lite`, `temperature=0`):

| Ölçüm | Prompt v1 (varsayılan) | Prompt v2 (ek analiz) |
| --- | --- | --- |
| Kesinlik (katı / hoşgörülü) | 0,897 / 0,930 | 0,871 / 0,904 |
| Duyarlılık | 0,461 | 0,645 |
| Küçük nesne duyarlılığı (< 1000 piksel) | 0,386 | 0,540 |
| Yüzey doğruluğu | 0,899 | 0,857 |
| Sonuç klasörü | `results/vlm_eval/` | `results/vlm_eval_v2/` |

En çok kaçırılanlar tekrar eden mobilya parçaları (çekmece, raf, dolap). Hoşgörülü kesinlik, modelin "fazladan" söylediği ama bu görüntüde olmayan, sahnenin başka bir görüntüsünde bulunan türleri doğru sayar; gerçek değer iki kesinlik arasındadır. Bir türü görüntüdekinden fazla saymak (6 çekmeceye 8 demek) hoşgörülü kesinlikte de yanlış sayılır (`extra_overcount`). 12 Aralık'tan önceki sürüm bunu doğru sayıyordu (0,962 / 0,960); değerler kayıtlı sonuçlardan, API çağrısı yapmadan yeniden hesaplandı. Rapor için ana ölçüt katı kesinliktir.

## Grounding nasıl çalışır

1. İfade Türkçe kurallarına göre küçük harfe çevrilir ("I" → "ı", "İ" → "i", "â" → "a").
2. Sözlüklerle ifadeden üç bilgi çıkarılır: tür ("kupa" → `mug`), renk ("kırmızı" → `red`), oda ("mutfak" → `kitchen`). Kelime içinde arama yapıldığı için ekler sorun olmaz ("kupayı", "mutfaktaki").
3. Sahnedeki nesneler bu üç şarta göre elenir.
4. Kalan aday sayısına göre karar verilir:
   - 1 aday → `unique`
   - birden çok aday → `ambiguous` (sistem kullanıcıya soru sorar)
   - aday yok → `not_found`

Rengi bilinmeyen nesneler (ör. AI2-THOR'da renk bilgisi yoktur) renk yüzünden elenmez. VLM'in söylediği renk görsel doğrulamada çıktıya yazılır, ama grounding'de henüz kullanılmaz.

AI2-THOR'da sahne özeti Türkçe adı olmayan türleri İngilizce yazar ("Apple", "Kettle"). LLM bu adı kullanırsa ve sözlükte Türkçe karşılık bulunmazsa sahnedeki tür adının kendisiyle eşlenir (en uzun eşleşme: "Potato" "Pot" değildir).

Grounding bilinçli olarak dil modeliyle değil, sözlük ve kurallarla yapılır: her çalıştırmada aynı sonucu verir ve test edilebilir.

## Konumlar ve kapılar

Plan adımında `target` argümanı konum, `object` argümanı nesne olarak eşlenir (`ground_argument`).

- Konum adları dil katmanının sözlüğünden gelir (`src/language/lexicon.py`, `LOCATION_TR`): "depo rafı" → `storage_shelf`, "ofis masasına" → `office_desk`.
- Kapı gibi özel adlı nesneler aynı sözlüğün `OBJECT_NAME_OVERRIDES` kısmından eşlenir: "depo kapısı" → `door_storage`.
- Zaten kimlik olarak verilen değerler ("mug_1", "storage_shelf") olduğu gibi kabul edilir.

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

## VLM modülü

```python
from pathlib import Path
from src.perception.vlm import detect_objects

objects = detect_objects(Path("data/images/FloorPlan1_view_01.png"))
# -> [DetectedObject(type='Kettle', color='silver', on_top_of='CounterTop'), ...]
objects_v2 = detect_objects(Path("data/images/FloorPlan1_view_01.png"), prompt_version="v2")
```

- Gemini'ye `src/common/llm_client.py` üzerinden gidilir: önbellek, 429/503'te yeniden deneme ve mock mod buradan gelir. API anahtarı herkesin kendi `.env` dosyasından okunur.
- Prompt, AI2-THOR'un 62 nesne türü adını listeler; çıktı doğru listelerle doğrudan karşılaştırılabilir.
- v1 varsayılandır. v2 ("nasıl bakılacağı": sistematik tarama, küçük nesneler, yapı parçaları, tekrar edenleri tek tek sayma) ek analiz olarak bir kez çalıştırıldı.
- Yanıt pydantic ile doğrulanır; bozuk tek kayıt atlanır, JSON olmayan yanıtta `VLMError` verilir.

## Değerlendirmeleri çalıştırma

```bash
# Grounding (Gemini'ye gitmez, saniyeler sürer)
python -m src.perception.evaluate_grounding

# VLM (gerçek Gemini; .env içinde GEMINI_API_KEY olmalı)
LLM_MODE=real LLM_MODEL=gemini-3.5-flash-lite python -m src.perception.evaluate_vlm --limit 3      # deneme
LLM_MODE=real LLM_MODEL=gemini-3.5-flash-lite python -m src.perception.evaluate_vlm --delay 5      # 45 görüntü, v1
LLM_MODE=real LLM_MODEL=gemini-3.5-flash-lite python -m src.perception.evaluate_vlm --prompt v2 --delay 5
```

Windows PowerShell'de önce `$env:LLM_MODE="real"` ve `$env:LLM_MODEL="gemini-3.5-flash-lite"` yazılır, sonra `python -m ...` komutları çalıştırılır. Yanıtlar önbelleğe yazıldığı için aynı komutu tekrar çalıştırmak API'ye gitmez ve aynı sonucu verir.

## Yeni kelime eklemek

- Nesne türü, renk veya oda: `grounding.py` başındaki `TYPE_WORDS`, `COLOR_WORDS` veya `ROOM_WORDS` sözlüğüne bir satır eklenir, ör. `"tabak": "plate"`.
- Konum veya özel adlı nesne (kapı): `src/language/lexicon.py` içindeki `LOCATION_TR` veya `OBJECT_NAME_OVERRIDES` sözlüğüne eklenir.

## Testler

Hiçbiri internete çıkmaz (mock mod veya sahte model).

- `tests/test_grounding.py`: üç durum (unique, ambiguous, not_found), oda bilgisiyle belirsizliğin giderilmesi, ekler ve büyük harfler, konumlar ve kapılar, dil katmanının gerçek planlarının tamamı.
- `tests/test_scene_update.py`: taşınan, açılan/kapanan, eklenen/kaybolan nesneler; robotun taşıdığı nesne; senaryo 6 baştan sona.
- `tests/test_vlm.py`: mock mod, görüntünün ve prompt'un modele gönderilmesi, prompt v1/v2 seçimi, farklı yanıt biçimleri.
- `tests/test_evaluate_vlm.py`: doğru / kaçırılan / fazladan sayımı, sahnedeki fazladan nesnelerin ayrılması, çıktı dosyaları.
- `tests/test_evaluate_grounding.py`: gerçek planlarda her argümanın eşleşmesi ve sonuç dosyaları.

```bash
pytest tests/test_grounding.py tests/test_scene_update.py tests/test_vlm.py tests/test_evaluate_vlm.py tests/test_evaluate_grounding.py -v
```

## Bilinen sınırlar

- Yeni bir sahne veya konum eklenirse Türkçe adı `src/language/lexicon.py` içine de eklenmelidir; yoksa konum adı İngilizce kalır ve eşleşmez.
- Konumlar ad ile eşlenir; "ofisteki masa" gibi farklı söylenişler henüz tanınmaz.
- AI2-THOR'da her sahne tek bir odadır, bu yüzden orada oda bilgisi belirsizliği gidermez; adaylar renk (VLM'den) ile ayırt edilir.
- VLM değerlendirmesi nesneleri türe göre sayar; aynı türden iki nesnenin hangisinin bulunduğu ayırt edilmez.
- Doğru nesne listeleri simülatörün görünürlük ölçütüne bağlıdır; kalan eksikler kesinliğin bir aralık olarak verilmesiyle ele alındı.