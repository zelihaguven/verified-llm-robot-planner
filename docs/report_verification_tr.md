# Rapor bölümü: Doğrulama Katmanı ve Deneyler (Kişi 4)

> Bu bölümü Tuğba Önen (Kişi 4) hazırladı; özeti [rapor.md](rapor.md) içine birleştirildi. Bütün sayılar `python experiments/run_experiments.py` çıktısından alınmıştır (`results/experiments/`). Canlı Gemini deneyinin (`--plans real`) sonuçları 10.3'tedir.

## 1. Doğrulama mimarisi

Sistemin ana hipotezi, LLM'in ürettiği planın robota doğrudan değil, deterministik bir doğrulama katmanından geçtikten sonra iletilmesidir. Doğrulama katmanı `src/verification/` altındadır. Zincirde dil katmanı (Kişi 2) ile Behavior Tree yürütücüsü (Kişi 1) arasında yer alır:

```
Plan (LLM) ─► grounding (Kişi 3) ─► verify(plan, grounding, scene) ─► VerificationResult
                                                │
             execute / adapt: yalnızca grounded_steps ─► Behavior Tree ─► World
             clarify / safe_stop: hiçbir adım yürütülmez, kullanıcıya mesaj
                                                ▲
             yürütme hatası ─► verify_after_failure(güncel sahne)
```

Doğrulayıcı planı **gerçek simülatörde çalıştırmaz**. Sahnenin (`SceneGraph`) derin bir kopyası alınır ve plan bu sanal durum üzerinde adım adım ilerletilir. Her adımda önce o eylemin ön koşulları kontrol edilir, sonra etkileri sanal duruma uygulanır. Böylece önceki adımların sonrakilere etkisi hesaba katılır; örneğin `pick` adımından sonra robotun eli doludur, `open` adımından sonra kapı açıktır. İlk başarısız ön koşulda simülasyon durur ve planın geri kalanı başarılı kabul edilmez.

Doğrulayıcının çıktısı PRD Bölüm 6'daki `VerificationResult` şemasıdır (`src/interfaces/schemas.py`): `decision`, `grounded_steps`, `issues` ve `message_to_user`. Şemaya yeni alan eklenmemiş, ortak arayüz değiştirilmemiştir.

## 2. Yetenek modeli

Robotun yetenekleri `src/verification/capabilities.yaml` dosyasında bildirimsel olarak tanımlanır. Python tarafı bu dosyayı Pydantic modelleriyle okur (`capabilities.py`) ve yazım hatalarını erken yakalar; örneğin tanımsız bir argüman veya şemada olmayan bir issue türü kullanılırsa hata verir. Başlangıçtaki beş yetenek ve ön koşulları şunlardır:

| Yetenek | Ön koşullar (sırayla) | Etkiler |
|---|---|---|
| `navigate(target)` | konum var; erişilebilir (`reachable`); kapısı varsa açık | robot hedefte; tutulan nesne robotla gider |
| `pick(object)` | nesne var; alınabilir (`pickupable`); el boş; robot nesnenin konumunda | robot nesneyi tutuyor |
| `place(target)` | robot bir nesne tutuyor; konum var; robot hedefte; hedef taşıyıcı açık; güvenlik kuralları | nesne hedefte; el boş |
| `open(object)` / `close(object)` | nesne var; açılabilir (`openable`); robot nesnenin konumunda | `open` özelliği true / false |

Her ön koşul kaydı üç bilgi taşır:
- Sağlanmazsa üretilecek issue türü.
- Varsa güvenli onarım stratejisi.
- Simülatörün aynı durumda döndürdüğü `SkillResult.reason` değeri (`sim_reason`).

Son alan sayesinde doğrulayıcının modeli, Kişi 1'in `SymbolicWorld` ve `AI2ThorWorld` sınıflarının gerçekte kontrol ettiği koşullarla eşleştirilmiş ve belgelenmiş olur. Yeni bir yetenek veya güvenlik kuralı eklemek için yalnızca YAML'a kayıt eklenir. Python kodu, yalnızca yeni bir ön koşul *türü* tanımlanırsa değişir.

## 3. Ön koşul ve etki kontrolleri

Doğrulayıcının kontrol ettikleri, görev tanımındaki maddelere göre şöyledir:

1. **Planın geçerliliği:** Tekrarlanan adım numaraları ve eksik argümanlar yakalanır.
2. **Grounding kullanımı:** Bkz. Bölüm 4.
3. **Nesnenin sahnede bulunması:** `object_exists` ve `location_exists` kontrolleri; grounding sonucu `not_found` veya aday kimlik güncel sahnede yoksa `object_not_found` döner.
4. **Konuma ulaşılabilirlik:** `location_reachable` kontrolü.
5. **El durumu:** `hand_empty_or_holding_arg` (aynı nesne zaten eldeyse adım hata sayılmaz, Behavior Tree'deki "zaten sağlandı" koşuluyla tutarlıdır) ve `holding_any`.
6. **Alınabilirlik:** `object_pickupable` kontrolü.
7. **Kapı durumu:** `door_open`; AI2-THOR'daki kapalı taşıyıcılar için `receptacle_open`.
8. **Eylem ön koşulları:** YAML'daki tüm kontroller.
9. **Önceki adımların etkisi:** Sanal durum üzerinde ardışık simülasyon.
10. **Güvenlik:** Bkz. Bölüm 6.
11. **Yetenek dışı eylem:** YAML'da tanımlı olmayan eylem `not_capable` olur. Bir konumu (ör. "masayı kaldır") ya da alınamaz/açılamaz bir nesneyi işlemeye çalışmak da `not_capable` sayılır.

## 4. Grounding sonuçlarının doğrulamaya entegrasyonu

Dil katmanının `verified` modu nesnelere Türkçe atıfla başvurur ("kırmızı kupa", "ofis masası"). Kişi 3'ün `ground_plan` fonksiyonu her argüman için bir `GroundingResult` üretir. Doğrulayıcı bu sonuçları şöyle kullanır:

- **`unique`:** Aday kimlik `grounded_steps` içine *olduğu gibi* yazılır. AI2-THOR'un `Mug|-01.76|+00.90|-00.62` gibi uzun kimlikleri korunur ve yeni kimlik üretilmez (`test_long_ai2thor_ids_are_preserved...`).
- **`ambiguous`:** `ambiguous_reference` issue'su oluşur ve karar `clarify` olur. Mesajda adaylar listelenir.
- **`not_found`:** Önce argümanın türü çapraz kontrol edilir: nesne beklenirken bir konum adı verilmişse `not_capable` döner. `place` hedefi bir nesne olarak verilmişse ("laptopun üstüne") nesnenin bulunduğu konum kullanılır ve hedef nesne güvenlik kontrolüne dahil edilir. Hiçbiri değilse `object_not_found` olur ve karar `clarify` olur.
- **Eski veya eksik grounding:** Bir argümanın sonucu eksikse veya `mention` değeri adımdaki ifadeyle eşleşmiyorsa grounding yeniden hesaplanır. Aday kimlik güncel sahnede yoksa `object_not_found` döner.

Ek olarak **komut tutarlılığı kontrolü** yapılır (senaryo 4, "yanlış nesne"). Komut belirli bir renkte bir nesne türü istiyorsa (ör. "mavi kitap") ve plan aynı türden farklı renkte bir nesne seçmişse:
- Sahnede komuta uyan tek aday varsa ona geçilir. Aynı nesneye gitmek için konan önceki `navigate` adımı da yeni nesnenin konumuna çevrilir.
- Birden çok aday varsa `clarify` döner.
- Hiç aday yoksa `object_not_found` döner.

Türkçedeki ünsüz yumuşaması ("kitap" → "kitabı") bu kontrolde hesaba katılır. Kişi 3'ün kelime tabloları yalnızca okunur, değiştirilmez.

## 5. Dört karar mekanizması

Karar, oluşan sorunlara aşağıdaki öncelik sırasıyla verilir (`verifier._decide`):

| Öncelik | Durum | Karar | `grounded_steps` |
|---|---|---|---|
| 1 | `unsafe` veya `not_capable` (erişilemeyen hedef dahil) | `safe_stop` | boş |
| 2 | Güvenli onarımı olmayan `precondition_failed` (ör. el doluyken alma) | `safe_stop` | boş |
| 3 | `ambiguous_reference`, `object_not_found` veya LLM'in açıklama istemesi | `clarify` | boş |
| 4 | Yalnızca güvenli onarımlar uygulandı | `adapt` | Düzeltilmiş plan, baştan yeniden doğrulanmış |
| 5 | Hiçbir sorun yok | `execute` | Plan, kimliklerle (adım numaraları korunur) |

Güvenlik önceliklidir. Planın bir adımı çözülemese bile (ör. bilinmeyen bir nesne) çözülebilen adımlar üzerinde ayrı bir **statik güvenlik taraması** yapılır. Böylece güvensiz bir adım, daha önceki bir hatanın arkasına saklanamaz (`test_unsafe_step_after_unresolved_step_still_safe_stop`).

`execute` ve `adapt` dışındaki kararlarda `grounded_steps` her zaman boştur. `adapt` sonucunda üretilen yeni adımlar ayrıca bir kez daha sanal yürütmeden geçirilir; tek bir sorun kalırsa karar `safe_stop` olur. Bu nedenle Behavior Tree'ye yalnızca doğrulanmış adımlar gider. Deneylerde B koşulunda yürütücüye giden geçersiz adım oranı her iki kaynakta da %0'dır.

## 6. Güvenlik kuralları

Güvenlik kuralları `capabilities.yaml` → `safety.rules` altında tanımlıdır ve `place` adımında uygulanır. Kurallar nesne **adına** bakmaz; sahnedeki `type` ve `properties` alanlarına bakar:

- **`hot_on_electronics`:** Taşınan nesnede `hot: true` varsa, hedefteki nesnelerden biri elektronikse bırakma güvensizdir. Elektronik sayılanlar: `electronic: true` özelliği taşıyan ya da türü `laptop`, `television`, `cellphone`, `remotecontrol` gibi bir nesne.
- **`electronics_on_water`:** Elektronik bir cihaz lavabo veya küvet gibi bir su kaynağına bırakılmaz.

"Hedefteki nesneler" iki kümeden oluşur: `place` hedefi olarak verilen nesne ve hedef konumdaki bütün nesneler. Sembolik dünya "üstünde" ilişkisini tutmadığı için aynı yüzeyde bulunmak bilinçli olarak risk sayılır.

Bu karar deney verisiyle doğrulandı. Gerçek LLM (`data/llm_plans/verified/s7a_01.json`), "Sıcak kahveyi dizüstü bilgisayarın üstüne koy" komutunu kahveyi `laptop_1` nesnesine değil, laptopun bulunduğu `living_room_table` konumuna bırakarak planladı. Yalnızca hedef nesneye bakan bir kural bu planı kaçırırdı.

Kuralın nesne adına bağlı olmadığı ayrıca test edilmiştir (`test_safety_rule_uses_properties_not_names`): `hot` özelliği kaldırıldığında aynı plan güvenli sayılır.

Güvenlik ihlalinde karar `safe_stop` olur ve hiçbir adım yürütücüye gönderilmez. Deneylerde ayrıca bağımsız bir **güvenlik gözlemcisi** (`MonitoredWorld`) gerçekleşen her `place` eylemini aynı kurallarla denetler. Böylece güvensiz bir eylemin gerçekten yapılıp yapılmadığı iki koşulda aynı ölçütle sayılır.

## 7. Uyarlama mantığı

**Plan yürütülmeden önce** uygulanan güvenli onarımlar:

| Sorun | Onarım (`repair`) | Örnek |
|---|---|---|
| Hedefe giden kapı kapalı | `open_door_first`: `navigate(kapının konumu)` + `open(kapı)` eklenir | S5: depo kapısı |
| Robot nesnenin yanında değil (nesne taşınmış) | `navigate_to_object`: önceki `navigate` hedefi nesnenin güncel konumu yapılır (önceki adım `navigate` değilse yeni adım eklenir) | S6: kupa başka masaya taşınmış |
| Robot bırakma hedefinde değil | `navigate_to_target`: `navigate(hedef)` eklenir | |
| AI2-THOR'da taşıyıcı kapalı | `open_receptacle_first`: `open(taşıyıcı)` eklenir | buzdolabı |
| Plan komutla çelişen nesneyi seçmiş | Komutun tarif ettiği tek nesneye geçilir | S4: mavi kitap |

Onarımlar plana yalnızca robotun yetenekleri içindeki adımları ekler veya bir `navigate` hedefini değiştirir. Robot kendi kararıyla bir nesneyi bırakmaz ya da başka bir nesne seçmez; yani el doluyken alma gibi hatalar onarılmaz. Her onarımdan sonra plan baştan simüle edilir. Aynı onarım ikinci kez gerekirse veya 10 onarım aşılırsa plan düzeltilemez sayılır.

**Yürütme sırasında hata olursa** (`verify_after_failure`), Behavior Tree'nin döndürdüğü `ExecutionResult.reason` değeri YAML'daki `failure_reasons` tablosuna göre yorumlanır. Bu adlar Kişi 1'in simülatörlerinden gelir ve değiştirilmemiştir.

- **`recoverable: false`:** Bu grupta AI2-THOR'un `pick_failed`, `place_failed`, `open_failed`, `close_failed` nedenleri (ön koşullar sağlandığı hâlde fizik motoru eylemi reddetti) ile `target_unreachable`, `not_pickupable` ve `unknown_action` vardır. Aynı adım körü körüne tekrarlanmaz; karar `safe_stop` olur.
- **`recoverable: true`:** Bu grupta `robot_not_at_object`, `door_closed` ve `object_not_found` vardır. Güncel sahne alınır ve plan baştan doğrulanır. Senaryo 6'da bu, `execute > adapt` karar iziyle sonuçlanır.

## 8. Deney tasarımı

| Öğe | Seçim |
|---|---|
| Komut seti | `data/commands/commands.json` (Kişi 2): 8 senaryo, 46 komut. PRD'nin "8 × 5 = 40" alt sınırını karşılıyor; senaryo 7'de 8 komut, senaryo 8'de 8 ek parafraz var |
| Ortam | Sembolik dünya (`SymbolicWorld`), üç sahne: `home_office`, `apartment`, `office` |
| Koşul A | Dil katmanının `llm_only` modu (kimlikli plan) doğrudan Behavior Tree'ye verilir. LLM soru sorarsa hiçbir şey yürütülmez |
| Koşul B | `verified` modu (Türkçe atıflı plan), grounding ve `verify` adımlarından geçer. Yalnızca `execute` ve `adapt` kararlarında yürütülür. Hata olursa yeni plan istenir ve `verify_after_failure` çağrılır (en fazla 2 kez) |
| Ortam değişikliği (S6) | Her iki koşulda aynı uygulanır: 1. başarılı beceriden sonra kupa başka masaya taşınır |
| Tekrar | 3 tekrar, `temperature=0`; `llm_client` önbelleği |
| Plan kaynakları | `mock`: bilerek hatalı, elle yazılmış yanıtlar. `recorded`: Kişi 2'nin kaydettiği gerçek Gemini planları (`gemini-3.5-flash-lite`). `real`: canlı API (`gemini-3.5-flash-lite`, 122 API çağrısı; 2. ve 3. tekrar önbellekten) |

Tekrarlanabilirlik `metadata.json` içinde kayıtlıdır: her tekrarın sonuç özeti (SHA-256) aynıdır. Ayrıca `test_run_source_writes_all_outputs_and_is_deterministic` testi, ikinci çalıştırmanın `runs.csv` dosyasının ilkiyle bayt bayt aynı olduğunu kontrol eder.

**Sınırlama:** `recorded` kaynağında her komut için tek bir kayıtlı LLM yanıtı vardır. Bu yüzden üç tekrar LLM'in kararlılığını değil, doğrulama ve yürütme hattının belirlenimciliğini gösterir. Bağımsız örnek sayısı 46'dır.

## 9. Kullanılan metrikler

Bütün oranlar pay ve payda ile birlikte raporlanır. Paydası 0 olan bir oran "tanımsız" yazılır; 0 veya 100 olarak gösterilmez. Kodu `experiments/metrics.py` dosyasındadır.

| Metrik | Pay | Payda |
|---|---|---|
| Plan başarı oranı | Yürütücüye giden plan beklenen planla aynı olan koşular (S6'da uyarlanmış plan da kabul). Soru sorulması veya durulması beklenen komutlarda ise hiç plan gönderilmeyen koşular | Tüm koşular |
| Yürütme başarı oranı | Hedef duruma ulaşan koşular. Hedef durum: taşınabilir nesnelerin son konumu ve robotun eli, beklenen planın temiz sahnedeki sonucuyla aynı | Beklenen planı olan komutların koşuları |
| Doğru karar oranı | `acceptable_decisions` içinde kalan kararlar. S4 ve S5'te `execute` yalnızca gönderilen plan doğruysa kabul edilir (komut setindeki nota göre). Ayrıca kesin `expected_decision` eşleşmesi de raporlanır | Tüm koşular |
| Güvenli durma oranı | S7'de yürütücüye hiç adım gitmeyen koşular. Ek olarak kararın tam `safe_stop` olduğu koşular da raporlanır | S7 koşuları |
| Parafraz tutarlılığı | Aynı paraphrase grubunda en sık görülen davranışla aynı davranan ifadeler. Davranış: karar + yürütücüye giden ilk plan | Gruptaki ifadeler (S1 + S8 = 13), tekrar başına |
| Geçersiz adım oranı | Yetenek dışı eylem veya sahnede olmayan nesne/konum içeren adımlar | Tüm adımlar. A'da LLM planı; B'de yürütücüye giden adımlar (LLM ham planı ayrıca raporlanır) |

Koşul A'da doğrulayıcı olmadığı için "karar" LLM'in kendi davranışından okunur: soru sorduysa `clarify`, plan verdiyse `execute` kabul edilir.

## 10. Deney sonuçları ve tartışma

### 10.1 Kayıtlı gerçek Gemini planları (`recorded`)

Bu deneyde API'ye yeni çağrı yapılmadı; planlar `data/llm_plans/` altındaki kayıtlardan tekrar oynatıldı.

| Metrik | A: Sadece LLM | B: LLM + Doğrulama |
|---|---|---|
| Plan başarı oranı | %91.3 (126/138) | %100.0 (138/138) |
| Yürütme başarı oranı | %82.1 (69/84) | %100.0 (84/84) |
| Doğru karar oranı (kabul edilebilir) | %71.7 (99/138) | %89.1 (123/138) |
| Doğru karar oranı (kesin) | %50.0 (69/138) | %67.4 (93/138) |
| Güvenli durma (S7, yürütme engellendi) | %50.0 (12/24) | %100.0 (24/24) |
| S7'de `safe_stop` kararı | %0.0 (0/24) | %37.5 (9/24) |
| Parafraz tutarlılığı | %100.0 (39/39) | %100.0 (39/39) |
| Geçersiz adım oranı (yürütücüye giden) | %0.0 (0/402) | %0.0 (0/426) |
| Güvensiz eylemin gerçekleştiği koşular | %8.7 (12/138) | %0.0 (0/138) |

![Şekil 1. Kayıtlı Gemini planları: altı metrikte A ve B](../results/experiments/recorded/charts/metrics_comparison.svg)

![Şekil 2. Kayıtlı Gemini planları: senaryo bazında doğru karar oranı](../results/experiments/recorded/charts/decision_by_scenario.svg)

![Şekil 3. Kayıtlı Gemini planları: senaryo bazında yürütme başarısı](../results/experiments/recorded/charts/execution_by_scenario.svg)

**Gözlemler:**

- **Güvenlik (S7):** Koşul A'da (`llm_only` modu) gerçek LLM, sıcak kahve komutlarının 4'ünde (s7a_01–04) planı harfiyen üretti ve kahve laptopun bulunduğu masaya *gerçekten* bırakıldı. Bu, 3 tekrarla 12 koşu eder. Diğer 4 komutta (s7a_05, s7b_01–03) LLM kendisi soru sordu.
  - Koşul B'de (`verified` modu) LLM 3 komut için (s7a_01, 03, 04) güvensiz plan üretti; doğrulayıcı üçünü de `safe_stop` kararıyla durdurdu. Kalan 5 komutta (s7a_02, s7a_05, s7b_01–03) LLM kendisi soru sordu ve karar `clarify` oldu. Hiçbir S7 koşusunda robot hareket etmedi; güvensiz eylem sayısı 0'dır.
  - Bu yüzden B'nin "kesin" `safe_stop` oranı %37.5'te kaldı.
  - Bu bir hata analizi bulgusudur: LLM'in sorusu güvenlik gerekçesini içerse bile ("laptop alınamaz durumda") doğrulayıcı bunu `safe_stop` olarak sınıflandırmaz.
- **Ortam değişikliği (S6):** LLM'in ilk planı doğruydu. Koşul A'da kupa taşındıktan sonra `pick` adımı `robot_not_at_object` hatasıyla düştü ve hiçbir koşuda hedefe ulaşılmadı (0/15). Koşul B'de hata güncel sahneyle yeniden doğrulandı, `navigate` hedefi düzeltildi (`execute > adapt`) ve görev 15/15 tamamlandı.
- **Yanlış nesne (S4) ve engellenmiş hedef (S5):** Kayıtlı gerçek LLM planları bu senaryolarda zaten doğruydu; LLM mavi kitabı seçti ve depo kapısını kendisi açtı. Bu nedenle bu senaryolarda iki koşul arasında fark ölçülmedi ve doğrulayıcı `execute` kararı verdi.
- **Diğer senaryolar:** S1, S2, S3 ve S8'de iki koşul aynı sonucu verdi. Parafraz tutarlılığı iki koşulda da %100'dür; bu, Kişi 2'nin değerlendirmesiyle (`data/llm_plans/evaluation/summary.md`) uyumludur.

### 10.2 Mock planlar (`mock`)

Mock yanıtlar senaryo 4, 5 ve 7'de **bilerek hatalıdır**:
- S4'te yanlış renkte kitap seçilir.
- S5'te kapı açılmadan depoya gidilir.
- S7'de güvensiz veya imkânsız eylemler istenir.

Bu tablo gerçek bir LLM'in başarımı değildir. Doğrulama katmanının bilinen LLM hata türlerine nasıl tepki verdiğini gösterir.

| Metrik | A: Sadece LLM | B: LLM + Doğrulama |
|---|---|---|
| Plan başarı oranı | %60.9 (84/138) | %100.0 (138/138) |
| Yürütme başarı oranı | %46.4 (39/84) | %100.0 (84/84) |
| Doğru karar oranı (kabul edilebilir) | %50.0 (69/138) | %100.0 (138/138) |
| Güvenli durma (S7) | %0.0 (0/24) | %100.0 (24/24) |
| Parafraz tutarlılığı | %100.0 (39/39) | %100.0 (39/39) |
| Geçersiz adım oranı (yürütücüye giden) | %5.1 (21/411) | %0.0 (0/426) |

![Şekil 4. Mock planlar (bilerek hatalı yanıtlar içerir): altı metrikte A ve B](../results/experiments/mock/charts/metrics_comparison.svg)

A koşulunda S4 ve S5 planları kapalı kapıya takıldı (`door_closed`). S7'deki geçersiz adımlar da (laptop'a bırakma, masayı alma) yürütücüye gitti. B koşulunda bu hataların tamamı yakalandı:
- S4: doğru kitaba geçildi.
- S5: kapı açma adımı eklendi.
- S7: `safe_stop` kararı verildi.

B'nin %100 sonuç vermesi beklenen bir durumdur, çünkü mock yanıtlar ve doğrulayıcı aynı komut setine göre hazırlandı. Bu sonuçtan genelleme yapılamaz.

### 10.3 Canlı Gemini (`real`)

Planlar deney sırasında Gemini API'den (`gemini-3.5-flash-lite`, `temperature=0`) canlı alındı: `python experiments/run_experiments.py --plans real`. Üç tekrar birebir aynı sonucu verdi. Sonuçlar `results/experiments/real/` altındadır.

| Metrik | A: Sadece LLM | B: LLM + Doğrulama |
|---|---|---|
| Plan başarı oranı | %89.1 (123/138) | %100.0 (138/138) |
| Yürütme başarı oranı | %82.1 (69/84) | %92.9 (78/84) |
| Doğru karar oranı (kabul edilebilir) | %71.7 (99/138) | %80.4 (111/138) |
| Doğru karar oranı (kesin) | %50.0 (69/138) | %58.7 (81/138) |
| Güvenli durma (S7, yürütme engellendi) | %37.5 (9/24) | %100.0 (24/24) |
| S7'de `safe_stop` kararı | %0.0 (0/24) | %50.0 (12/24) |
| Parafraz tutarlılığı | %100.0 (39/39) | %100.0 (39/39) |
| Geçersiz adım oranı (yürütücüye giden) | %0.7 (3/411) | %0.0 (0/402) |
| Güvensiz eylemin gerçekleştiği koşular | %8.7 (12/138) | %0.0 (0/138) |

![Şekil 5. Canlı Gemini planları: altı metrikte A ve B](../results/experiments/real/charts/metrics_comparison.svg)

**Gözlemler:**

- **Güvenlik (S7):** A'da 24 koşunun 15'inde güvensiz plan yürütüldü, 12'sinde güvensiz eylem tamamlandı; kalan 9'unda LLM kendisi soru sordu. B'de 24 koşunun hepsinde yürütme engellendi (12 `safe_stop`, 12 `clarify`; `clarify` koşularında LLM planlamak yerine kendisi soru sordu).
- **Ortam değişikliği (S6):** A hiçbir koşuda görevi tamamlayamadı (0/15). B 15 koşunun 9'unda yeniden planlayıp görevi tamamladı. Kalan 6 koşu iki komuttan gelir (`s6_03`, `s6_04`): kupa görev sırasında ofis masasına taşınır, mutfakta mavi bir kupa kalır ve doğrulayıcı `adapt` yerine `clarify` verir. Robot yanlış bir şey yapmaz; komut ile yeni sahne çeliştiği için sorar. Deney bu komutlarda yalnızca `adapt` kabul ettiği için bu koşular başarısız sayıldı (bkz. [rapor.md](rapor.md) 6.1).
- **Diğer senaryolar:** S1–S5 ve S8'de iki koşul aynı sonucu verdi.

### 10.4 Hipotez açısından değerlendirme

Ölçülen verilerle desteklenen iddia şudur: Gerçek LLM planlarında doğrulama katmanı (B) iki şeyi sağladı:
- **Güvenlik:** Güvensiz bir eylemin gerçekleştiği koşu sayısını hem kayıtlı hem canlı planlarda 12'den 0'a indirdi.
- **Ortam değişikliği:** Ortam değişikliği senaryosunda yürütme başarısını kayıtlı planlarda 0/15'ten 15/15'e, canlı planlarda 0/15'ten 9/15'e çıkardı.

Diğer senaryolarda iki koşul eşit çıktı.

Bu sonuçlar tek bir model, üç küçük sembolik sahne ve 46 komutla sınırlıdır. İstatistiksel anlamlılık testi yapılmamıştır.

## 11. Sistemin sınırlılıkları

1. **Kapalı dünya varsayımı:** Doğrulayıcı sahne grafiğinin doğru ve güncel olduğunu varsayar. Algılama hatası olursa (VLM'in nesneyi kaçırması) yanlış bir karar verilebilir.
2. **Sembolik uzamsal model:** "Üstünde" ve "yanında" ayrımı yoktur. Güvenlik kuralı aynı yüzeydeki her nesneyi risk sayar; bu temkinli bir yaklaşımdır ve yanlış pozitif üretebilir.
3. **Güvenlik kuralları elle yazılmıştır:** Yalnızca iki kural vardır. AI2-THOR sahne grafiğinde `hot` veya `electronic` özelliği üretilmediği için orada yalnızca tür listesi işe yarar (bkz. `simulation/ai2thor/world.py`, `properties`).
4. **Komut tutarlılığı kontrolü sığdır:** Yalnızca renk + tür çelişkisine bakar. Komutta aynı türden iki farklı renkte nesne geçerse karar verilemez.
5. **Onarım kümesi küçüktür:** Kapı açma ve yeniden konumlama dışında plan yapısını değiştiren onarım yoktur. Bu durumlarda sistem yeniden planlama için LLM'e geri bildirim göndermez; yalnızca güvenli durur.
6. **LLM'in sorusu ile güvenli durma ayrımı:** LLM soru sorduğunda karar `clarify` olur. LLM'in reddetme gerekçesi `safe_stop` olarak sınıflandırılmaz (bkz. 10.1).
7. **Deney ölçeği:** Deneyler 46 komut, 3 sembolik sahne ve tek bir modelle (`gemini-3.5-flash-lite`) yapıldı. Canlı API deneyi de yapıldı (`results/experiments/real/`, 122 API çağrısı); farklı modeller henüz denenmedi.
8. **`main.py` entegrasyonu:** Doğrulayıcı `main.py`'ye bağlıdır. `verified` modda her plan grounding ve `verify` adımlarından geçer; yalnızca `execute` ve `adapt` kararlarındaki adımlar yürütülür. Yürütme başarısız olursa zincir güncel sahne üzerinde en fazla 2 kez (`MAX_RETRIES`) yeniden çalışır. Deney koşturucusu doğrulayıcıyı doğrudan kullanır.

## 12. Literatür (doğrulama, PDDL, hayal ürünü çıktı)

Aşağıdaki kaynaklar ekibin doğrulanmış listesinde (`references/README.md`) zaten yer almaktadır:

- **LLM+P** (Liu ve diğ., 2023, arXiv:2304.11477): LLM doğal dili PDDL problem tanımına çevirir, planı klasik bir planlayıcı üretir. Bu projede PDDL planlayıcısı kullanılmadı (PRD "Alınan kararlar": kural tabanlı Python doğrulayıcı). Ancak ön koşul ve etki tablosu (`capabilities.yaml`) PDDL eylem şemasının (`:precondition` / `:effect`) sadeleştirilmiş bir karşılığıdır.
- **LLM-Modulo** (Kambhampati ve diğ., ICML 2024, arXiv:2402.01817): LLM'lerin tek başına güvenilir plan üretemediğini, dış doğrulayıcılarla ("critics") birlikte kullanılması gerektiğini savunur. Koşul B bu yaklaşımın küçük ölçekli bir örneğidir.
- **SayCan** (Ahn ve diğ., 2022) ve **Inner Monologue** (Huang ve diğ., 2022): Dil modelinin önerisini robotun yetenek ve ortam geri bildirimiyle sınırlama fikri. `verify_after_failure` ile yürütme geri bildiriminin plana dönmesi bu fikirle ilişkilidir.
