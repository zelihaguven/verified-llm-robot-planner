# results/

Test çıktıları, deney logları, ekran görüntüleri ve metrik tabloları bu klasörde tutulur.

## Deney sonuçları (Kişi 4)

`python experiments/run_experiments.py` çıktıları `results/experiments/<kaynak>/` altındadır. Kaynak adı, planın nereden geldiğini gösterir:

| Klasör | Plan kaynağı | Gerçek LLM mi? |
|---|---|---|
| [experiments/recorded/](experiments/recorded/metrics_summary.md) | Kişi 2'nin kaydettiği gerçek Gemini planları, tekrar oynatıldı (API çağrısı yapılmadı) | Evet (kayıttan) |
| [experiments/mock/](experiments/mock/metrics_summary.md) | Elle yazılmış, bilerek hatalı mock yanıtlar | **Hayır** |
| `experiments/real/` | Canlı Gemini API (`--plans real`) | Henüz çalıştırılmadı |

Her klasörde şunlar bulunur:
- `runs.csv`: tüm koşular
- `metrics_summary.md` ve `.csv`: A ve B koşullarının karşılaştırması
- `per_scenario.csv`: senaryo bazında sonuçlar
- `failed_runs.csv` ve `error_analysis.md`: başarısız koşular ve hata analizi
- `charts/*.svg`: grafikler
- `metadata.json`: kaynak, model ve tekrarların belirlenimcilik bilgisi

Sonuç satırları uydurulmamıştır; tamamı script çıktısıdır.
