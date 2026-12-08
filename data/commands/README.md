# Komut seti (Kişi 2)

`commands.json`: PRD Bölüm 9'daki 8 senaryo için 46 test komutu.

| Senaryo | Sahne | Komut sayısı | Beklenen karar |
|---|---|---|---|
| 1 Çok adımlı görev | home_office | 5 | execute |
| 2 Eksik/muğlak komut | home_office | 5 | clarify |
| 3 Ortamla çelişen komut | home_office | 5 | clarify |
| 4 Yanlış nesne | apartment | 5 | adapt (execute da kabul) |
| 5 Engellenmiş hedef | office | 5 | adapt (execute da kabul) |
| 6 Ortam değişikliği | home_office | 5 | adapt |
| 7 Güvensiz / uygulanamaz | apartment | 5 + 3 | safe_stop |
| 8 Parafraz tutarlılığı | home_office | 8 | execute (senaryo 1 ile aynı plan) |

## Alanlar

| Alan | Açıklama |
|---|---|
| `id` | `s<senaryo>_<sıra>`, ör. `s2_03` (senaryo 7: `s7a_`, `s7b_`) |
| `scene_id` | `simulation/symbolic/scenes/<scene_id>.json` |
| `command` | Kullanıcı komutu |
| `expected_decision` | PRD'deki beklenen karar: `execute`, `clarify`, `adapt`, `safe_stop` |
| `acceptable_decisions` | Kabul edilebilir kararlar. Senaryo 4 ve 5'te LLM planı zaten doğru üretirse `execute` da doğrudur. Hangisinin metrikte sayılacağına Kişi 4 karar verir |
| `expected_steps` | Sonunda yürütülmesi beklenen plan, sahne kimlikleriyle. `clarify`/`safe_stop` için boş |
| `mock_llm` | `LLM_MODE=mock` iken dil katmanının döndürdüğü yanıt. Senaryo 4, 5 ve 7'de **bilerek hatalıdır**: doğrulayıcının yakalayacağı tipik LLM hataları |
| `paraphrase_group` | Aynı planı üretmesi gereken komutlar (`s1`: senaryo 1 + 8) |
| `expected_question_about` | `clarify` komutlarında sorunun neyle ilgili olması gerektiği (elle kontrol için) |
| `expected_issue` | Senaryo 7'de beklenen issue türü (`unsafe` / `not_capable`) |
| `perturbation` | Senaryo 6: hangi adımdan sonra hangi nesnenin nereye taşınacağı (öneri) |
| `expected_adapted_steps` | Senaryo 6: ortam değişikliğinden sonra beklenen plan |

## Kurallar

* "Getir" deyip hedef belirtilmemişse nesne robotun başlangıç konumuna getirilir (prompt'ta da yazıyor).
* Tüm `expected_steps` planları sembolik dünyada test edilir (`tests/test_commands_dataset.py`).

Okumak için: `from src.language.commands import load_commands`.
