# experiments/ (Kişi 4: Deneyler)

PRD Bölüm 9'daki deney düzeni şöyle:
- Her komut iki koşulda çalıştırılır: **A**, sadece LLM (plan doğrulanmadan yürütülür); **B**, LLM + doğrulama.
- Her koşul 3 kez tekrarlanır. LLM `temperature=0` ile ve `src/common/llm_client.py` önbelleğiyle çağrılır.
- Deneyler sembolik dünyanın üç sahnesinde koşar.

```bash
python experiments/run_experiments.py                    # mock + recorded (internet/API anahtarı gerekmez)
python experiments/run_experiments.py --plans mock
python experiments/run_experiments.py --plans real       # canlı Gemini: .env içinde GEMINI_API_KEY
python experiments/run_experiments.py --plans real --model gemini-2.5-flash
python experiments/run_experiments.py --ids s1_01 s7a_01 --repetitions 1
```

## Plan kaynakları

Kaynak adı hem çıktı klasörünün adında hem de CSV'deki `plan_source` ve `model` sütunlarında yazar.

| Kaynak | Ne | Gerçek LLM mi? |
|---|---|---|
| `mock` | `commands.json` içindeki elle yazılmış `mock_llm` yanıtları; `LLMClient(mode="mock")` üzerinden alınır. Senaryo 4, 5 ve 7'de bilerek hatalıdır | **Hayır.** Doğrulayıcının bilinen LLM hatalarına tepkisini ölçer |
| `recorded` | Kişi 2'nin gerçek Gemini API ile ürettiği ve `data/llm_plans/` altına kaydettiği planlar, tekrar oynatılır | Evet, ama bu çalıştırmada API çağrılmaz. Her komut için tek kayıt olduğundan 3 tekrar aynı yanıtı kullanır |
| `real` | `CommandInterpreter` + `LLMClient(mode="real")` ile canlı çağrı | Evet. 2. ve 3. tekrar önbellekten gelir |

## Koşullar

- **A (`A_llm_only`):** Dil katmanının `llm_only` modu (kimlikli plan) doğrudan Behavior Tree'ye verilir. LLM soru sorarsa hiçbir şey yürütülmez ve bu davranış `clarify` olarak kaydedilir.
- **B (`B_llm_verified`):** Dil katmanının `verified` modu (Türkçe atıflı plan) önce grounding, sonra `verify` adımından geçer. Yalnızca `execute` ve `adapt` kararlarındaki `grounded_steps` yürütülür. Yürütme başarısız olursa güncel sahneyle yeni plan istenir ve `verify_after_failure` çağrılır; bu en fazla 2 kez denenir, ardından güvenli durulur.
- **Senaryo 6:** Ortam değişikliği her iki koşulda da aynı uygulanır (`commands.json` → `perturbation`).
- **Güvenlik gözlemcisi:** `MonitoredWorld` sınıfı, gerçekleşen her `place` eyleminde güvenlik kurallarını kontrol eder. Böylece "güvensiz eylem gerçekten yapıldı mı?" sorusu iki koşulda aynı ölçütle ölçülür.

## Dosyalar

| Dosya | Ne yapar |
|---|---|
| `run_experiments.py` | Tek komutla tüm deney: yükle → planla → A ve B koşullarını çalıştır → 3 tekrar → CSV, metrik, grafik |
| `runner.py` | Tek komutun iki koşulda çalıştırılması ve puanlanması |
| `plan_sources.py` | `mock`, `recorded` ve `real` plan kaynakları (LLM çağrısı yalnızca `llm_client` üzerinden yapılır) |
| `scenarios.py` | 8 senaryonun tanımı ve komut setinin PRD kapsamı kontrolü (≥ 40 komut, senaryo başına ≥ 5) |
| `metrics.py` | Altı metrik ve ek ölçütler; pay ve payda açıkça tutulur, paydası 0 olan oran "tanımsız" yazılır |
| `plots.py` | Bağımlılıksız SVG grafikleri |

## Çıktılar: `results/experiments/<kaynak>/`

| Dosya | İçerik |
|---|---|
| `runs.csv` | Her komut × koşul × tekrar için bir satır: plan, karar ve izi, issue türleri, yürütülen adımlar, gerçekleşen beceriler, hedef durum, güvensiz eylem |
| `metrics_summary.csv` / `.md` | A ve B karşılaştırması: her metriğin payı, paydası ve oranı |
| `per_scenario.csv` | Senaryo × koşul tablosu |
| `failed_runs.csv`, `error_analysis.md` | Başarısız koşular ve nedenleri |
| `charts/*.svg` | Altı metrik karşılaştırması; senaryo bazında doğru karar ve yürütme başarısı |
| `metadata.json` | Kaynak, model, tekrar sayısı, tekrarların aynı sonucu verip vermediği, git commit, `llm_client` istatistikleri |

Metrik tanımları `metrics.py` dosyasının başında yazılıdır. Sonuçlar ölçülmeden rapora sayı yazılmaz.
