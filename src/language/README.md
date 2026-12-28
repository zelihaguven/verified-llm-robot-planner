# Dil katmanı (Kişi 2)

Doğal dil komutu + sahne özeti → `Plan` JSON'u (PRD Bölüm 6).

```python
from src.language import CommandInterpreter
from src.language.scenes import load_scene

scene = load_scene("home_office")
plan = CommandInterpreter(mode="verified").interpret("Mutfaktaki kırmızı kupayı ofisteki masaya götür", scene)
```

## Modlar

| Mod | args değerleri | Kim kullanır |
|---|---|---|
| `verified` (varsayılan) | Türkçe atıf: `"kırmızı kupa"`, `"mutfak masası"` | Önerilen sistem: grounding (Kişi 3) → doğrulama (Kişi 4) → BT |
| `llm_only` | Sahne kimliği: `"mug_1"`, `"kitchen_table"` | "Sadece LLM" deney koşulu: plan doğrudan BT'ye gider |

İki modda da LLM aynı bilgiyi görür (renk, konum, özellikler, kapı durumu); sadece atıf biçimi değişir.

## Dosyalar

| Dosya | Görev |
|---|---|
| `interpreter.py` | `CommandInterpreter`: prompt → LLM → ayrıştır → hata varsa düzelttir (en fazla 2 kez) |
| `plan_parser.py` | JSON çıkarma, şema + biçim kontrolü. Bilinmeyen eylemler bilerek reddedilmez (doğrulayıcı `not_capable` der) |
| `scene_summary.py` | SceneGraph → Türkçe sahne özeti |
| `lexicon.py` | Kimlik ↔ Türkçe ad sözlüğü (Kişi 3 grounding için de kullanabilir) |
| `prompts/*.txt` | Sistem, kullanıcı ve düzeltme prompt'ları |
| `mock_planner.py` | `LLM_MODE=mock` iken komut setindeki `mock_llm` yanıtları |
| `commands.py` | `data/commands/commands.json` okuyucu |
| `scenes.py` | Sahne JSON'unu `SceneGraph` olarak okur |
| `analysis.py` | Parafraz tutarlılığı metriği |
| `generate_plans.py` | Komut setini toplu plana çevirir → `data/llm_plans/` (mock ve ollama: `data/llm_plans/<mod>/`) |

## Komut satırı

```bash
python -m src.language "Kupayı getir" --scene home_office --show-scene
python -m src.language "Kupayı getir" --scene home_office --mode llm_only --llm-mode real --trace
python -m src.language.generate_plans --llm-mode real --limit 10
```
