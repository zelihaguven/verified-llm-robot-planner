# src/verification/ (Kişi 4: Doğrulama)

LLM'in ürettiği `Plan`, Behavior Tree'ye gitmeden önce burada denetlenir ve PRD Bölüm 6'daki `VerificationResult` döner. Plan gerçek simülatörde çalıştırılmaz. Doğrulayıcı sahnenin bir kopyası üzerinde planı adım adım sanal olarak ilerletir.

| Dosya | Ne yapar |
|---|---|
| `capabilities.yaml` | Yetenek modeli: `navigate`, `pick`, `place`, `open` ve `close` için ön koşullar, etkiler, güvenli onarım stratejileri; güvenlik kuralları; simülatör hata nedenlerinin (`SkillResult.reason`) issue türüne eşlenmesi |
| `capabilities.py` | YAML'ı Pydantic modellerine çevirip şemasını kontrol eder (`load_capabilities()`) |
| `safety.py` | Güvenlik kuralları. Nesne adına değil, sahnedeki `type` ve `properties` alanlarına bakar |
| `verifier.py` | `verify(plan, grounding, scene)` ve `verify_after_failure(plan, scene, execution_result, ...)` |

## Kullanım

```python
from src.perception.grounding import ground_plan
from src.verification import verify, verify_after_failure

result = verify(plan, ground_plan(plan, scene), scene)   # main.py'deki geçici doğrulayıcıyla aynı imza
if result.decision in ("execute", "adapt"):
    outcome = execute(result.grounded_steps, world)      # YALNIZCA grounded_steps yürütülür
    if not outcome.success:
        result = verify_after_failure(new_plan, world.get_scene_graph(), outcome, ground=ground_plan)
```

## Kararlar

| Durum | issue türü | Karar | `grounded_steps` |
|---|---|---|---|
| Her adım uygulanabilir ve güvenli | - | `execute` | Planın adımları, kimliklerle (adım numaraları korunur) |
| LLM soru sordu / atıf birden çok nesneye uyuyor | `ambiguous_reference` | `clarify` | boş |
| Nesne veya konum sahnede yok, komut sahnede olmayan bir nesne istiyor | `object_not_found` | `clarify` | boş |
| Kapı kapalı, nesne taşınmış, robot yanlış yerde, plan komutla çelişen nesneyi seçmiş | `precondition_failed` (onarıldı) | `adapt` | Düzeltilmiş plan (1'den yeniden numaralanır). **Baştan tekrar doğrulanmıştır** |
| El doluyken alma, eli boşken bırakma gibi güvenli onarımı olmayan ön koşul hatası | `precondition_failed` | `safe_stop` | boş |
| Yetenek dışı eylem, alınamaz nesne, bir konumu alma, erişilemeyen hedef | `not_capable` | `safe_stop` | boş |
| Güvenlik kuralı ihlali (ör. sıcak kahve dizüstü bilgisayara) | `unsafe` | `safe_stop` | boş |

Karar önceliği: `unsafe` ve `not_capable` > düzeltilemeyen ön koşul > `clarify` gerektiren sorunlar > `adapt` > `execute`. Güvensiz bir adım planın neresinde olursa olsun yakalanır; önceki bir adım çözülemese bile ayrı bir statik güvenlik taraması yapılır.

## Ayrıntılar

- **Grounding:** Kişi 3'ün `GroundingResult` sonuçları kullanılır. Bir argümanın sonucu eksikse veya o argümanın ifadesine ait değilse yeniden hesaplanır. Aday kimlik güncel sahnede yoksa `object_not_found` döner. AI2-THOR'un `Mug|-01.76|+00.90|-00.62` gibi kimlikleri olduğu gibi korunur, yeni kimlik üretilmez.
- **Güvenli onarımlar** (`capabilities.yaml` → `repair`):
  - `open_door_first`: Kapalı kapıdan önce `navigate(kapının konumu)` ve `open(kapı)` adımları eklenir.
  - `navigate_to_object`: Nesne başka yerdeyse önceki `navigate` adımının hedefi güncellenir; önceki adım `navigate` değilse yeni bir `navigate` eklenir.
  - `navigate_to_target`: Bırakmadan önce hedefe gitme adımı eklenir.
  - `open_receptacle_first`: AI2-THOR'da kapalı bir taşıyıcı (buzdolabı vb.) varsa önce açılır.
  
  Her onarımdan sonra plan baştan tekrar simüle edilir; aynı onarım iki kez gerekirse plan düzeltilemez sayılır.
- **Yanlış nesne (senaryo 4):** Komutta "mavi kitap" geçiyor ama plan kırmızı kitabı seçmişse ve sahnede tek bir mavi kitap varsa ona geçilir. Birden çok aday varsa `clarify`, hiç aday yoksa `object_not_found` döner. Türkçe ünsüz yumuşaması ("kitap" → "kitabı") hesaba katılır.
- **Yürütme sonrası:** `verify_after_failure` hata nedenini `failure_reasons` tablosuna göre yorumlar:
  - Simülatör ön koşullar sağlandığı hâlde eylemi reddettiyse (AI2-THOR'un `pick_failed`, `place_failed`, `open_failed`, `close_failed` nedenleri) ya da hata yetenek dışıysa (`target_unreachable` vb.): `safe_stop`. Aynı adım körü körüne tekrarlanmaz.
  - Ortam değişikliğinde (`robot_not_at_object`, `door_closed`, `object_not_found`): plan güncel sahneyle yeniden doğrulanır.

Testler: `tests/test_verification.py`, `tests/test_capabilities.py`, `tests/test_mock_plans.py`. Mock planlar: `data/mock/plans/`.
