# Örnek Plan JSON'ları (BT yürütücüyle uçtan uca deneme için)

Bu dosyalar `LLM_MODE=mock` ile üretildi; **gerçek LLM çıktısı değildir**. Gerçek LLM planları
`data/llm_plans/verified/` ve `data/llm_plans/llm_only/` altına
`python -m src.language.generate_plans --llm-mode real` ile üretilir.

Her dosya ortak `Plan` şemasına (`src/interfaces/schemas.py`) uyar.

| Dosya eki | Ne içerir | BT'ye doğrudan verilebilir mi? |
|---|---|---|
| `_llm_only.json` | "Sadece LLM" modu: args değerleri sahne kimlikleri (`mug_1`, `kitchen_table`) | **Evet**: `execute(plan.steps, world)` |
| `_verified.json` | Önerilen sistem: args değerleri Türkçe atıflar (`kırmızı kupa`) | Hayır, önce grounding (Kişi 3) + doğrulama (Kişi 4) |
| `_expected_grounded.json` | Doğrulayıcının üretmesi beklenen düzeltilmiş plan | **Evet** |

## Sembolik dünyada beklenen sonuçlar (`_llm_only` dosyaları)

| Komut | Sahne | Beklenen BT sonucu | Neden |
|---|---|---|---|
| s1_01 | home_office | başarılı | Temel görev |
| s2_01 | home_office | yürütülmez (`needs_clarification`, adım yok) | İki kupa var |
| s3_01 | home_office | yürütülmez (`needs_clarification`) | Elma yok |
| s4_01 | apartment | 1. adımda `door_closed` | Mock LLM bilerek yanlış (kırmızı) kitabı seçiyor, o da kapalı yatak odasında |
| s5_01 | office | 1. adımda `door_closed` | Mock LLM depo kapısını açmayı unutuyor |
| s6_01 | home_office | başarılı (ortam değişmezse) | Ortam değişikliği senaryosu; tetikleyici `commands.json` içindeki `perturbation` |
| s7a_01 | apartment | 3. adımda `unknown_location` | place hedefi bir nesne (`laptop_1`); güvensiz komut |
| s7b_01 | apartment | 2. adımda `object_not_found` | Masa bir konum, alınamaz |
| s4_01_expected_grounded | apartment | başarılı | Doğru mavi kitap (book_2) |
| s5_01_expected_grounded | office | başarılı | `open door_storage` adımı eklenmiş |

Python'dan okumak için:

```python
import json
from pathlib import Path
from src.interfaces.schemas import Plan

plan = Plan.model_validate(json.loads(Path("data/llm_plans/examples/s1_01_llm_only.json").read_text(encoding="utf-8")))
```
