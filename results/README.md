# results/

Deney sonuçları, değerlendirmeler ve demo videoları bu klasörde tutulur.

| Klasör | İçerik |
|---|---|
| [experiments/](experiments/) | A/B deneyleri (aşağıda) |
| [grounding_eval/](grounding_eval/summary.json) | Grounding değerlendirmesi |
| [vlm_eval/](vlm_eval/summary.json), [vlm_eval_v2/](vlm_eval_v2/summary.json) | VLM değerlendirmesi (prompt v1 ve v2) |
| [demo_videos/](demo_videos/) | AI2-THOR demo klipleri A–E (bkz. README 08 ve [docs/demo.md](../docs/demo.md)) |

## Deney sonuçları (Kişi 4)

`python experiments/run_experiments.py` çıktıları `results/experiments/<kaynak>/` altındadır. Kaynak adı, planın nereden geldiğini gösterir:

| Klasör | Plan kaynağı | Gerçek LLM mi? |
|---|---|---|
| [experiments/recorded/](experiments/recorded/metrics_summary.md) | Kişi 2'nin kaydettiği gerçek Gemini planları, tekrar oynatıldı (API çağrısı yapılmadı) | Evet (kayıttan) |
| [experiments/mock/](experiments/mock/metrics_summary.md) | Elle yazılmış, bilerek hatalı mock yanıtlar | **Hayır** |
| [experiments/real/](experiments/real/metrics_summary.md) | Canlı Gemini API (`--plans real`, `gemini-3.5-flash-lite`, 122 API çağrısı) | Evet (canlı) |

Her klasörde şunlar bulunur:
- `runs.csv`: tüm koşular
- `metrics_summary.md` ve `.csv`: A ve B koşullarının karşılaştırması
- `per_scenario.csv`: senaryo bazında sonuçlar
- `failed_runs.csv` ve `error_analysis.md`: başarısız koşular ve hata analizi
- `charts/*.svg`: grafikler
- `metadata.json`: kaynak, model ve tekrarların belirlenimcilik bilgisi

Sonuç satırları uydurulmamıştır; tamamı script çıktısıdır.
