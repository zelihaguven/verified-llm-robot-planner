# src/perception/

Algılama ve grounding katmanı (Kişi 3). Plandaki doğal dil ifadelerini ("kırmızı kupa") sahnedeki gerçek nesne kimliklerine bağlar.

## Dosyalar

| Dosya | Ne yapar | Durum |
| --- | --- | --- |
| `grounding.py` | `ground_mention(ifade, sahne)` ifadeyi sahnedeki nesnelerle eşler ve `GroundingResult` döndürür | Hazır |
| `vlm.py` | Görüntüden nesne listesi (tür, renk, konum) çıkaran VLM modülü | Yapılacak |
| Değerlendirme scripti | VLM çıktısını `data/images/` altındaki doğru nesne listeleriyle karşılaştırır, sonucu `results/` altına yazar | Yapılacak |

## Grounding nasıl çalışır

1. İfade Türkçe kurallarına göre küçük harfe çevrilir ("I" → "ı", "İ" → "i").
2. Sözlüklerle ifadeden üç bilgi çıkarılır: tür ("kupa" → `mug`), renk ("kırmızı" → `red`), oda ("mutfak" → `kitchen`). Kelime içinde arama yapıldığı için ekler sorun olmaz ("kupayı", "mutfaktaki").
3. Sahnedeki nesneler bu üç şarta göre elenir.
4. Kalan aday sayısına göre karar verilir:
   - 1 aday → `unique`
   - birden çok aday → `ambiguous` (sistem kullanıcıya soru sorar)
   - aday yok → `not_found`

Rengi bilinmeyen nesneler (ör. AI2-THOR'da renk bilgisi yoktur) renk yüzünden elenmez; renk VLM'den gelecektir.

Grounding bilinçli olarak dil modeliyle değil, sözlük ve kurallarla yapılır: her çalıştırmada aynı sonucu verir ve test edilebilir.

## Örnek

```python
import json
from pathlib import Path

from src.interfaces import SceneGraph
from src.perception.grounding import ground_mention

path = Path("simulation/symbolic/scenes/home_office.json")
scene = SceneGraph.model_validate(json.loads(path.read_text(encoding="utf-8")))

print(ground_mention("kırmızı kupa", scene))
# mention='kırmızı kupa' status='unique' candidates=['mug_1']

print(ground_mention("kupa", scene))
# mention='kupa' status='ambiguous' candidates=['mug_1', 'mug_2']
```

## Yeni kelime eklemek

`grounding.py` başındaki `TYPE_WORDS`, `COLOR_WORDS` veya `ROOM_WORDS` sözlüğüne bir satır eklenir, ör. `"tabak": "plate"`.

## Testler

`tests/test_grounding.py`: üç durum (unique, ambiguous, not_found), oda bilgisiyle belirsizliğin giderilmesi, ekler ve büyük harfler, iki farklı sahne.

```bash
pytest tests/test_grounding.py -v
```

## Bilinen sınırlar

- Sözlük, dil katmanının (Kişi 2) planlarda kullandığı nesne kelimelerini içermelidir; komut seti hazır olunca güncellenecek.
- Yalnızca nesneler eşlenir; konum eşlemesi ("mutfak masası" → `kitchen_table`) yoktur.
- AI2-THOR sahnelerinde oda bilgisiyle eşleme henüz denenmedi.
