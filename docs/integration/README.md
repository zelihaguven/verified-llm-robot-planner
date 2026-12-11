# Entegrasyon önerisi: doğrulayıcının `main.py`'ye bağlanması (Kişi 4 → Kişi 1)

`main.py` Kişi 1'in dosyasıdır. Bu yüzden Kişi 4 dalında (`claude/inspiring-noether-unomhw`) **değiştirilmemiştir**. Önerilen değişiklik ayrı bir dalda (`claude/integration-verifier-main`) hazırlanmıştır. Bu klasördeki yama dosyası o dalın tek commit'idir. Kişi 1'in incelemesi ve onayıyla ayrı bir PR olarak açılması önerilir.

- Yama: [`0001-main-verifier-integration.patch`](0001-main-verifier-integration.patch)
- Uygulamak için (Kişi 4 dalı birleştirildikten sonra, depo kökünde): `git am docs/integration/0001-main-verifier-integration.patch`

## Önerilen PR açıklaması

**Başlık:** `main.py`: geçici doğrulayıcı yerine `src.verification.verify`

**Değişenler**

1. `main._temporary_verify`, `_clarify_line` ve `ISSUE_TYPE` silinir; yerlerine `from src.verification import verify` gelir. İmza aynıdır: `verify(plan, grounding, scene)`.
2. `_run_chain`, artık yalnızca `execute` değil **`adapt`** kararında da yürütme yapar. Her iki durumda da yalnızca doğrulayıcının döndürdüğü `grounded_steps` yürütülür. Bu adımlar sanal sahnede baştan sona doğrulanmıştır; `adapt` kararındaki düzeltilmiş plan da yeniden doğrulanır. `clarify` ve `safe_stop` kararlarında hiçbir adım yürütülmez. Doğrulama sorunları (`issues`) terminale yazılır.
3. `run`: Yürütme hatasının nedeni `capabilities.yaml` → `failure_reasons` tablosunda `recoverable: false` olarak işaretliyse (ör. AI2-THOR `pick_failed`, `target_unreachable`) zincir yeniden çalıştırılmaz, hemen güvenli durulur. Ortam değişikliği nedenlerinde (`robot_not_at_object`, `door_closed`) mevcut yeniden çalıştırma döngüsü aynen kalır.

**Davranış değişikliği ve testler (`tests/test_main.py`)**

| Eski test | Durum | Neden |
|---|---|---|
| `test_ambiguous_grounding_is_clarified` | Korundu | `main.Plan` yerine `src.interfaces.Plan` kullanılıyor (`main.py` artık `Plan`'ı içe aktarmıyor) |
| `test_s6_01_safe_stop_after_two_retries` | `test_s6_01_mock_llm_plan_is_adapted_by_verifier` ile değiştirildi | Eski test, geçici doğrulayıcının uyarlama yapamamasına dayanıyordu. Yeni doğrulayıcı mock LLM'in eski planını güncel sahneye göre düzeltir (`adapt`), görev tamamlanır |
| `test_cli_perturb_returns_one_on_safe_stop` | `test_cli_perturb_adapts_and_returns_zero` ile değiştirildi | Aynı neden |
| - | Yeni: `test_safe_stop_after_retries_when_failure_persists` | Yeniden deneme sınırından sonra güvenli durma yolu hâlâ test ediliyor |
| - | Yeni: `test_unrecoverable_simulator_refusal_stops_immediately` | `pick_failed` hatasında yeniden deneme yapılmıyor |
| - | Yeni: `test_s5_01_closed_door_is_adapted_and_executed`, `test_s7a_01_unsafe_command_is_stopped_without_any_action` | Uçtan uca `adapt` ve `safe_stop` |

Bu dalda `pytest` sonucu: **227 geçti, 1 atlandı.** Atlanan test, AI2-THOR kurulu olmadığı için atlanan önceki testtir.

**Ayrıca Kişi 1'e not:** README 07'de "Doğrulama modülü henüz eklenmedi, yerine `main.py` içindeki geçici bir doğrulayıcı çalışıyor" cümlesi bu PR birleşince güncellenmelidir. Bu bölüm Kişi 1'e ait olduğu için Kişi 4 dalında değiştirilmedi.
