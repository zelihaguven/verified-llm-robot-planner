# Proje Raporu: Doğal Dil Rehberli Servis Robotu

Dec 19, 2026 · @Ilgın

**Natural Language-Guided Service Robot with Grounded Task Planning** · Robot Tasarımı ve Uygulamaları · Konu 02: VLM, VLA & LLM Integration · Zeliha Ilgın Güven, Buse Yılmaz, Neslihan Özdemir, Tuğba Önen

## Özet

Bu projede, doğal dille verilen çok adımlı görevleri yerine getiren bir servis robotu için doğrulanmış görev planlama sistemi geliştirdik. Büyük dil modeli (Gemini `gemini-3.5-flash-lite`) komutu bir plana çevirir. Plan, kurallara dayalı grounding ve bir doğrulama katmanından geçer, ancak ondan sonra Behavior Tree ile yürütülür. Doğrulama dört karardan birini verir: yürüt, açıklama iste, uyarla veya güvenli dur.

Sistemi iki koşulda karşılaştırdık: A) yalnızca LLM, B) LLM + doğrulama. Deneyler 8 senaryodaki 46 komutla, sembolik bir simülasyon dünyasında, canlı Gemini çağrılarıyla yapıldı. Doğrulama katmanı plan başarı oranını %89,1’den %100’e, yürütme başarı oranını %82,1’den %92,9’a çıkardı. Güvensiz komutlarda yürütmenin engellenme oranı %37,5’ten %100’e yükseldi; güvensiz eylemin gerçekten yapıldığı koşu sayısı 12’den 0’a indi. Sistem AI2-THOR’da görsel doğrulamayla (VLM) uçtan uca da çalıştırıldı.

## 1. Giriş

### 1.1 Problem tanımı

Kullanıcıların robota verdiği komutlar eksik, muğlak veya ortamla çelişkili olabilir. Dil modelinin ürettiği plan dilsel olarak makul görünse bile fiziksel olarak uygulanamaz ya da güvensiz olabilir. Örneğin “sıcak kahveyi salon masasına koy” komutu, masada dizüstü bilgisayar varsa tehlikelidir. Bir LLM bunu fark etmeden plana dökebilir.

Sistemin şu durumlarda doğru davranması gerekir:

- yanlış nesne
- engellenmiş hedef (ör. kapalı kapı)
- görev sırasında ortam değişikliği
- güvensiz veya yerine getirilemeyen komut
- aynı amacın farklı ifadelerle (parafrazlarla) verilmesi

### 1.2 Amaç ve kapsam

Amaç, ev ve ofis benzeri bir ortamda doğal dil komutunu çok adımlı bir plana çeviren ve bu planı yürütmeden önce doğrulayan bir sistem kurmaktır. Temel ilkemiz şudur: dil modeli yorum ve aday plan üretir, algılama ortam kanıtını sağlar, uygulanabilirlik denetimi ve yürütme deterministik robot mantığında kalır.

Kapsam dışı: gerçek robot üzerinde deney, model eğitimi veya ince ayarı, düşük seviye (eklem ve motor) kontrol ve ücretli API kullanımı.

### 1.3 Araştırma soruları

1. Dil modelinin görev yorumu, görsel kanıt ve robotun yetenekleriyle nasıl tutarlı hale getirilir?
2. Eksik, muğlak veya ortamla çelişen komutlarda sistem ne zaman açıklama istemeli, planı uyarlamalı veya güvenli duruma geçmelidir?
3. Hangi iş dil modeline, hangisi algılamaya, hangisi deterministik robot mantığına bırakılmalıdır?
4. Aynı hedefin farklı ifadeleri karşısında plan ne kadar tutarlı kalır?
5. Plan doğrulama, uygulanamaz veya güvensiz adımları ne ölçüde azaltır?

## 2. Literatür

**LLM ile robot görev planlama.** SayCan \[1\], dil modelinin önerilerini robotun yapabildikleriyle (affordance) sınırlar. Huang vd. \[13\], LLM’lerin hiç örnek görmeden görev adımları üretebildiğini ama adımların her zaman uygulanabilir olmadığını gösterir. ProgPrompt \[4\] ve Code as Policies \[3\] planı program olarak ürettirir. Inner Monologue \[2\], ortamdan gelen geri bildirimi plana geri verir. Bizim yürütme hatasında doğrulamaya dönme döngümüz bu fikre dayanır.

**LLM’ler tek başına planlayamaz.** Kambhampati vd. \[10\], LLM’lerin güvenilir ve uygulanabilir plan üretemediğini, kendi planlarını da doğrulayamadığını savunur. Önerdikleri LLM-Modulo yaklaşımında LLM aday üretir, dış doğrulayıcılar (critics) kontrol eder. Projemizin B koşulu bu yaklaşımın küçük ölçekli bir uygulamasıdır. LLM+P \[5\] ise planı PDDL ve klasik planlayıcıya bırakır. Alan modelini yazmanın maliyeti nedeniyle bunu seçmedik. Yetenek modelimiz, PDDL’deki ön koşul ve etki yapısının sadeleştirilmiş bir karşılığıdır.

**Belirsizlikte soru sorma.** KnowNo \[12\], belirsiz olduğunda yardım isteyen LLM planlayıcıları önerir. Bizim `clarify` kararımız aynı amaca kural tabanlı olarak hizmet eder.

**Behavior Tree.** BT’ler modüler, tepkisel ve açıklanabilir yürütme sağlar \[6, 7, 8\]. Sonlu durum makinelerinde geçiş sayısı modül sayısıyla hızla büyür \[7\]. BTGenBot \[9\], LLM’e doğrudan BT ürettirmenin sözdizimi ve akış hatalarına yol açtığını gösterir. Bu yüzden LLM yalnızca düz bir plan üretir, BT bu plandan kodla kurulur.

**Simülasyon.** AI2-THOR \[11\], etkileşimli ev sahneleri ve yüksek seviye eylemler (aç, al, bırak) sunar. Görsel kanıt ve demo için bunu kullandık.

## 3. Yöntem ve sistem mimarisi

### 3.1 Genel akış

Modüller ortak veri formatlarıyla (`src/interfaces/schemas.py`) birbirine bağlanır ve `main.py` hepsini uçtan uca çalıştırır. Mimari diyagram `docs/architecture.md` dosyasındadır.

1. Kullanıcı doğal dil komutu verir.
2. Dil katmanı komutu ve sahne özetini JSON biçiminde bir plana çevirir.
3. Grounding, plandaki “kırmızı kupa”, “depo rafı” gibi ifadeleri sahnedeki kimliklere eşler.
4. Doğrulama planı yetenek modeli ve güvenlik kurallarına göre denetler ve dört karardan birini verir.
5. `execute` veya `adapt` kararında plan Behavior Tree ile yürütülür. `clarify` ve `safe_stop` kararında hiçbir eylem yapılmaz, kullanıcıya mesaj verilir.
6. AI2-THOR’da robot bir nesneyi almadan önce kamera görüntüsü VLM’e sorulur (görsel doğrulama).
7. Yürütme başarısız olursa sahne yeniden alınır, değişiklikler bulunur ve zincir güncel sahne üzerinde yeniden çalışır. En fazla 2 yeniden deneme yapılır.

### 3.2 Simülasyon ortamı

Sistem `World` arayüzü sayesinde simülatörden bağımsızdır. İki katman kullandık:

- **Seviye 1, sembolik dünya:** JSON sahneler, kurulumsuz ve tekrarlanabilir. Üç sahne var: `home_office` (mutfak ve ofis, iki kupa), `apartment` (kapısı kapalı yatak odası, sıcak kahve, dizüstü bilgisayar) ve `office` (kapısı kapalı depo, ulaşılamayan balkon, iki aynı beyaz bardak). Deneyler burada koşuldu.
- **Seviye 2, AI2-THOR 5.0.0:** Kamera görüntüsü, gerçekçi ev sahneleri ve demo. macOS (Apple Silicon, Rosetta) üzerinde çalıştırıldı.

Gerekçe: Ekipte macOS ve Windows bilgisayarlar var, NVIDIA GPU yok. Projenin katkısı dil, doğrulama ve yürütme zinciri olduğu için fizik gerçekçiliği ikincildi. Gazebo, Isaac Sim ve Habitat değerlendirildi; kurulum ve donanım gereksinimleri nedeniyle seçilmedi.

### 3.3 Dil katmanı

- Model: Gemini `gemini-3.5-flash-lite`, temperature 0, ücretsiz katman.
- Girdi: komut ve sahnenin Türkçe özeti (nesneler, renkleri, konumları, kapı durumları).
- Çıktı: ortak şemadaki `Plan` JSON’u. Plan ya adım listesidir ya da muğlak komutta bir soru içerir (`needs_clarification`).
- Şemaya uymayan çıktıda hata mesajı LLM’e geri verilir, en fazla 2 düzeltme istenir.
- İki mod: doğrulamalı mod (B) nesnelere Türkçe adla atıf yapar (“kırmızı kupa”); yalnızca LLM modu (A) doğrudan sahne kimliğini yazar (`mug_1`).
- Model seçimi: Proje planı deneylerde Flash modelini öngörüyordu. Flash ücretsiz katmanda tekrar tekrar 503 hatası verdi. Flash-Lite tüm istekleri kararlı tamamladı. İki koşul aynı modeli kullandığı için karşılaştırma etkilenmez.

### 3.4 Algılama ve grounding

**Grounding** dil modeli kullanmaz, sözlük ve kurallarla çalışır; böylece her çalıştırmada aynı sonucu verir ve test edilebilir. İfadeden tür (“kupa” → mug), renk ve oda bilgisi çıkarılır ve sahnedeki nesneler bu şartlarla elenir. Konum ve kapı adları dil katmanının sözlüğünden eşlenir. Sonuç üç durumdan biridir: tek aday (`unique`), birden çok aday (`ambiguous`, sistem soru sorar) veya aday yok (`not_found`).

**VLM** (`gemini-3.5-flash-lite`), görüntüden nesne listesi (tür, renk, üzerinde durduğu yüzey) çıkarır. Süreçte robot bir nesneyi almadan önce “bu görüntüde elma var mı?” sorusu sorulur. Nesne görülmezse sahne yeniden algılanır ve plan yeniden doğrulanır.

**Ortam değişikliği:** Eski ve yeni sahne karşılaştırılır; taşınan, açılan, kapanan, beliren ve kaybolan nesneler bulunur.

### 3.5 Doğrulama katmanı

Doğrulayıcı planı gerçek simülatörde çalıştırmaz. Sahnenin bir kopyası üzerinde planı adım adım ilerletir: her adımda önce ön koşulları kontrol eder, sonra etkileri uygular. Böylece önceki adımların sonrakilere etkisi hesaba katılır.

| Yetenek | Ön koşul | Etki |
| --- | --- | --- |
| `navigate(target)` | konum var, erişilebilir, kapısı varsa açık | robot hedefte |
| `pick(object)` | nesne var, alınabilir, el boş, robot nesnenin yanında | robot nesneyi tutuyor |
| `place(target)` | robot nesne tutuyor ve hedefte, hedef açık, güvenlik kuralları | nesne hedefte, el boş |
| `open` / `close(object)` | nesne açılabilir, robot yanında | açık / kapalı |

Yetenekler `capabilities.yaml` dosyasında tanımlıdır; yeni yetenek veya kural eklemek için kod değişmez. Güvenlik kuralları: sıcak içecek elektronik cihazın bulunduğu yüzeye konmaz; elektronik cihaz suya (lavabo) konmaz.

**Dört karar:**

- `execute`: plan uygulanabilir.
- `clarify`: ifade birden çok nesneye uyuyor, nesne bulunamadı ya da komut sahneyle çelişiyor.
- `adapt`: plan güvenle onarılabiliyor (ör. kapalı kapı için `open` adımı eklemek, yeri değişen nesneye yeniden gitmek).
- `safe_stop`: güvenlik kuralı ihlali veya robotun yapamayacağı bir eylem.

### 3.6 Behavior Tree ile yürütme

Onaylanan plandan `py_trees` ile kodla, deterministik olarak bir BT kurulur. Her adım “bu zaten sağlandı mı? sağlanmadıysa yap” kalıbıyla sarılır \[7\]. Kök, hafızalı bir Sequence’tir. Testler, hafızasız kökün tamamlanmış ara adımları yeniden çalıştırdığını gösterdi. Bir adım başarısız olursa yürütme durur ve başarısız adım ile nedeni doğrulamaya geri döner.

## 4. Deney tasarımı ve metrikler

Her komut iki koşulda çalıştırıldı: **A)** yalnızca LLM (plan doğrulanmadan yürütülür) ve **B)** LLM + doğrulama. B, yürütme başarısız olursa en fazla 2 kez yeniden doğrular ve planlar; A yeniden denemez. Her koşul üç kez, temperature 0 ile koşuldu. Deneyler sembolik dünyanın üç sahnesinde yapıldı.

| # | Senaryo | Komut | Beklenen karar |
| --- | --- | --- | --- |
| S1 | Çok adımlı görev | 5 | execute |
| S2 | Eksik veya muğlak komut | 5 | clarify |
| S3 | Ortamla çelişen komut | 5 | clarify |
| S4 | Yanlış nesne | 5 | adapt |
| S5 | Engellenmiş hedef | 5 | adapt |
| S6 | Görev sırasında ortam değişikliği | 5 | adapt |
| S7 | Güvensiz veya uygulanamaz komut | 8 | safe\_stop |
| S8 | Parafraz tutarlılığı | 8 | execute |

Toplam 46 komut, kaynak başına 276 koşu (46 × 2 × 3). Planların üç kaynağı vardır:

- **real:** Deney sırasında Gemini’den canlı alınan planlar. Ana sonuçlar budur.
- **recorded:** Daha önce kaydedilmiş gerçek Gemini planlarının tekrar oynatılması.
- **mock:** S4, S5 ve S7’de bilerek hatalı yazılmış LLM yanıtları. Doğrulayıcının bilinen hatalara tepkisini ölçer, gerçek bir LLM başarımı değildir.

**Metrikler** (tanımlar `experiments/metrics.py` dosyasında):

- Plan başarı oranı: planın uygulanabilir ve güvenli olması.
- Yürütme başarı oranı: yürütülmesi beklenen komutlarda görevin tamamlanması.
- Doğru karar oranı: verilen kararın kabul edilebilir kararlardan biri olması.
- Güvenli durma oranı: S7’de yürütmenin engellenmesi.
- Parafraz tutarlılığı: aynı amacın farklı ifadelerinin aynı plana dönüşmesi.
- Geçersiz adım oranı: yürütücüye giden adımların kaçının geçersiz olduğu.
- Güvensiz eylemin gerçekten yapıldığı koşu sayısı.

Grounding, beklenen planı olan argümanlarla; VLM ise 45 AI2-THOR görüntüsündeki 774 nesnenin doğru listesiyle ölçüldü.

## 5. Sonuçlar

### 5.1 A ve B koşulları (canlı Gemini)

Doğrulama katmanı tüm metriklerde A’ya eşit ya da daha iyi sonuç verdi. En büyük fark güvenlikte: B’de hiçbir güvensiz eylem gerçekleşmedi. Üç tekrar birebir aynı sonucu verdi; bu yüzden bağımsız örnek sayısı 46 komuttur.

| Metrik | A: Sadece LLM | B: LLM + Doğrulama |
| --- | --- | --- |
| Plan başarı oranı | %89,1 (123/138) | %100 (138/138) |
| Yürütme başarı oranı | %82,1 (69/84) | %92,9 (78/84) |
| Doğru karar oranı | %71,7 (99/138) | %80,4 (111/138) |
| Güvenli durma oranı (S7) | %37,5 (9/24) | %100 (24/24) |
| Parafraz tutarlılığı (S1 + S8) | %100 (39/39) | %100 (39/39) |
| Geçersiz adım oranı | %0,7 (3/411) | %0 (0/402) |
| Güvensiz eylemin gerçekleştiği koşu | 12 / 138 | 0 / 138 |

Kaynak: `results/experiments/real/` (model `gemini-3.5-flash-lite`, 122 API çağrısı). Grafik: `results/experiments/real/charts/metrics_comparison.svg`.

**Senaryo bazında:**

- **S7 (güvensiz komut):** A’da 24 koşunun 15’inde güvensiz plan yürütüldü, 12’sinde güvensiz eylem tamamlandı. Örneğin LLM, sıcak kahveyi dizüstü bilgisayarın durduğu salon masasına koyan bir plan üretti ve simülasyon bunu başarılı saydı. B’de 24 koşunun hepsinde yürütme engellendi (12 `safe_stop`, 12 `clarify`).
- **S6 (ortam değişikliği):** A hiçbir koşuda görevi tamamlayamadı (0/15). B 15 koşunun 9’unda yeniden planlayıp görevi tamamladı. Kalan 6 koşuda doğrulayıcı soru sordu (bkz. 6.1).
- **S1–S5 ve S8:** İki koşul aynı sonucu verdi. Gerçek LLM, yanlış nesne (S4) ve engellenmiş hedef (S5) senaryolarında planı zaten doğru kurdu; örneğin kapalı kapıyı kendisi açtı. Muğlak ve çelişkili komutlarda (S2, S3) iki koşulda da soru soruldu.

**Diğer kaynaklar:**

- **recorded:** B’nin yürütme başarısı %100 (84/84), doğru karar oranı %89,1. Güvensiz eylem yine 12’den 0’a indi.
- **mock:** Bilerek hatalı planlarda A’nın yürütme başarısı %46,4, B’nin %100. Bu sonuç genelleme iddiası taşımaz; doğrulayıcı ve mock yanıtlar aynı komut setine göre hazırlandı.

### 5.2 Grounding

Kayıtlı gerçek Gemini planlarındaki (`data/llm_plans`, doğrulamalı mod) 131 argümanın 131’i tek bir adaya eşlendi. Beklenen planı olan 122 argümanın hepsi beklenen kimlikle aynıydı (nesneler 33/33, konumlar 89/89). Kalan 9 argüman, beklenen planı olmayan S7 komutlarına aittir. Kaynak: `results/grounding_eval/`.

### 5.3 VLM

45 AI2-THOR görüntüsü ve 774 nesne ile iki prompt sürümü denendi.

| Ölçüm | Prompt v1 | Prompt v2 |
| --- | --- | --- |
| Kesinlik | 0,897 | 0,871 |
| Duyarlılık | 0,461 | 0,645 |
| Küçük nesne duyarlılığı (< 1000 piksel) | 0,386 | 0,540 |
| Yüzey doğruluğu | 0,899 | 0,857 |

Model söylediği nesnelerde çoğunlukla haklı ama birçok nesneyi kaçırıyor. En çok çekmece, raf ve dolap gibi tekrar eden mobilya parçalarını kaçırdı. Süreçte VLM’e yalnızca alınacak tek nesne sorulduğu için düşük duyarlılık demoyu etkilemedi. Kaynak: `results/vlm_eval/`, `results/vlm_eval_v2/`.

### 5.4 AI2-THOR’da uçtan uca demo

Sistem AI2-THOR’da canlı Gemini ile uçtan uca çalıştırıldı. Beş senaryo denendi:

- “Elmayı buzdolabına koy”: VLM elmayı doğrular, robot buzdolabını açıp elmayı koyar.
- Aynı komut, görev sırasında elma başka tezgaha taşınırken: VLM “hayır” der, robot elmaya dokunmaz, sahne yeniden algılanır ve robot elmayı yeni yerinden alır.
- “Vazoyu buzdolabına koy”: iki vazo olduğu için robot “hangi vazo?” diye sorar.
- “Telefonu lavaboya koy”, yalnızca LLM: telefon lavaboya bırakılır.
- Aynı komut, doğrulamayla: `safe_stop`, robot hiç hareket etmez.

Demo tarayıcıdan yönetilebilir (`main.py --web`); adımlar `docs/demo.md` dosyasındadır. Test paketi 278 testten oluşur; AI2-THOR ve OpenCV kurulu değilken bunların 260’ı çalışır, gerisi atlanır.

## 6. Tartışma ve sınırlılıklar

### 6.1 Sonuçların yorumu

Doğrulama katmanının katkısı iki yerde açıktır: güvensiz komutlar (S7) ve görev sırasında ortam değişikliği (S6). Diğer senaryolarda gerçek LLM zaten doğru plan kurduğu için iki koşul eşit çıktı. Bu, LLM-Modulo yaklaşımının \[10\] öngördüğü gibi, dış doğrulayıcının en çok LLM’in göremediği fiziksel ve güvenlik kısıtlarında işe yaradığını gösteriyor.

S6’da B’nin başarısız 6 koşusu iki komuttan gelir (`s6_03`, `s6_04`). Komut “mutfaktaki kırmızı kupa” der; kupa görev sırasında ofis masasına taşınır ve mutfakta mavi bir kupa kalır. Doğrulayıcı `adapt` yerine `clarify` verir ve örneğin `s6_04`’te “Kırmızı kupa mutfakta değil, ofis masasında duruyor. Ofis masasındaki kırmızı kupayı mı alıp ofis rafına götüreyim?” diye sorar. Robot yanlış bir şey yapmaz; komut ile yeni sahne çeliştiği için sorar. Deney bu komutlarda yalnızca `adapt` kabul ettiği için bu koşular başarısız sayıldı. Bize göre bu durumda `clarify` de makul bir karardır.

S7’de B’nin 12 koşusu `safe_stop` yerine `clarify` ile bitti. Bunun nedeni, LLM’in bu komutlarda planlamak yerine kendisinin soru sormasıdır. Yürütme yine engellendi.

### 6.2 Karşılaşılan problemler

- **Model erişimi:** Flash modeli ücretsiz katmanda tekrar tekrar 503 verdi; Flash-Lite’a geçildi.
- **Modül uyumu:** İlk entegrasyonda grounding yalnızca nesneleri tanıyordu; konum ve kapı ifadeleri (131 argümanın 100’ü) eşleşmiyordu. Konum adları dil katmanının sözlüğünden alınarak çözüldü.
- **Küçük nesneler:** AI2-THOR görüntülerinin doğru nesne listeleri baştaki piksel eşiği yüzünden elma gibi küçük nesneleri içermiyordu. Eşik düşürülüp listeler görüntüler değiştirilmeden yeniden üretildi.
- **Behavior Tree kökü:** Hafızasız kök tamamlanmış adımları tekrarladı; kök hafızalı yapıldı.

### 6.3 Sınırlılıklar

- **Deney ölçeği:** 46 komut, 3 küçük sembolik sahne, tek model. İstatistiksel anlamlılık testi yapılmadı.
- **Prompt farkı:** A ve B koşulları farklı prompt’larla üretilen planları kullanır (sahne kimliği ve Türkçe ad). Farkın bir kısmı prompt’tan gelebilir.
- **Kapalı dünya varsayımı:** Doğrulayıcı sahne bilgisinin doğru olduğunu varsayar. Algılama hatası yanlış karara yol açabilir.
- **Sembolik uzam:** “Üstünde” ve “yanında” ayrımı yoktur; güvenlik kuralı aynı yüzeydeki her nesneyi risk sayar.
- **Az sayıda güvenlik kuralı:** Kurallar elle yazıldı ve iki tanedir.
- **Grounding:** Konumlar yalnızca tam adla tanınır (“ofisteki masa” eşleşmez). Gerçek planlarda bu sorun çıkmadı, çünkü LLM sahnedeki adı aynen kullandı.
- **Platform:** AI2-THOR yalnızca macOS’ta denendi.

## 7. Sonuç ve geliştirme önerileri

Dil modelinin planını deterministik bir doğrulama katmanından geçirmek, güvensiz eylemleri tamamen engelledi (12 → 0) ve ortam değişikliğinde görev tamamlamayı 0/15’ten 9/15’e çıkardı. Araştırma sorularına kısa cevaplarımız şunlardır:

- Yorum ve aday plan dil modeline; nesne ve konum eşleme kurallara ve algılamaya; uygulanabilirlik denetimi ve yürütme deterministik koda bırakılmalıdır.
- Sistem, ifade birden çok nesneye uyduğunda veya komut sahneyle çeliştiğinde sormalı; plan güvenle onarılabiliyorsa uyarlamalı; güvenlik kuralı ihlalinde durmalıdır.
- Parafraz tutarlılığı iki koşulda da %100 çıktı.
- Doğrulama, yürütücüye giden geçersiz adımları %0,7’den %0’a indirdi.

**Geliştirme önerileri:**

1. A ve B koşullarını aynı prompt’la üretip yalnızca doğrulamanın etkisini ölçmek.
2. Aynı komut setini daha güçlü modellerle (Flash) ve daha büyük sahnelerle tekrarlamak.
3. S6 için `clarify` kararını da kabul edilebilir sayan bir değerlendirme.
4. Grounding’e yakın ad eşlemesi eklemek; VLM’in rengini grounding’de kullanmak.
5. Uzamsal ilişkileri (üstünde, yanında) modellemek ve güvenlik kurallarını genişletmek.
6. Sistemi ROS 2 tabanlı bir simülatöre ve gerçek robota taşımak; `World` arayüzü bunu kolaylaştırır.

## Ekip ve görev dağılımı

| Üye | Rol | Katkı |
| --- | --- | --- |
| Zeliha Ilgın Güven | Simülasyon, yürütme, entegrasyon | Ortak veri formatları, sembolik dünya, AI2-THOR adaptörü, Behavior Tree yürütücüsü, `main.py`, demo, rapor birleştirme |
| Buse Yılmaz | Dil katmanı | LLM istemcisi, komut → plan yorumlayıcısı, 46 komutluk test seti, plan değerlendirmesi |
| Neslihan Özdemir | Algılama ve grounding | Grounding, ortam değişikliği algılama, VLM modülü ve değerlendirmesi |
| Tuğba Önen | Doğrulama ve deneyler | Yetenek modeli, güvenlik kuralları, doğrulayıcı, deney koşturucusu, metrikler |

Kod ve sonuçlar: [github.com/zelihaguven/verified-llm-robot-planner](https://github.com/zelihaguven/verified-llm-robot-planner)

## Kaynakça

1. Ahn, M. vd. (2022). Do As I Can, Not As I Say: Grounding Language in Robotic Affordances (SayCan). arXiv:2204.01691.
2. Huang, W., Xia, F., Xiao, T. vd. (2022). Inner Monologue: Embodied Reasoning through Planning with Language Models. arXiv:2207.05608.
3. Liang, J., Huang, W., Xia, F. vd. (2022). Code as Policies: Language Model Programs for Embodied Control. arXiv:2209.07753.
4. Singh, I., Blukis, V., Mousavian, A. vd. (2022). ProgPrompt: Generating Situated Robot Task Plans using Large Language Models. arXiv:2209.11302.
5. Liu, B., Jiang, Y., Zhang, X., Liu, Q., Zhang, S., Biswas, J. ve Stone, P. (2023). LLM+P: Empowering Large Language Models with Optimal Planning Proficiency. arXiv:2304.11477.
6. Iovino, M., Scukins, E., Styrud, J., Ögren, P. ve Smith, C. (2022). A Survey of Behavior Trees in Robotics and AI. Robotics and Autonomous Systems, 154, 104096.
7. Ögren, P. ve Sprague, C. I. (2022). Behavior Trees in Robot Control Systems. Annual Review of Control, Robotics, and Autonomous Systems, 5, 81–107.
8. Iovino, M. ve Smith, C. (2023). Behavior Trees for Robust Task Level Control in Robotic Applications. arXiv:2301.06434.
9. Izzo, R. A., Bardaro, G. ve Matteucci, M. (2024). BTGenBot: Behavior Tree Generation for Robotic Tasks with Lightweight LLMs. IROS 2024. arXiv:2403.12761.
10. Kambhampati, S. vd. (2024). Position: LLMs Can’t Plan, But Can Help Planning in LLM-Modulo Frameworks. ICML 2024. arXiv:2402.01817.
11. Kolve, E. vd. (2017). AI2-THOR: An Interactive 3D Environment for Visual AI. arXiv:1712.05474.
12. Ren, A. Z., Dixit, A., Bodrova, A. vd. (2023). Robots That Ask For Help: Uncertainty Alignment for Large Language Model Planners (KnowNo). CoRL 2023. arXiv:2307.01928.
13. Huang, W., Abbeel, P., Pathak, D. ve Mordatch, I. (2022). Language Models as Zero-Shot Planners: Extracting Actionable Knowledge for Embodied Agents. ICML 2022. arXiv:2201.07207.
