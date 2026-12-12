# Sınıf demosu

Bu sayfa, projenin sınıfta canlı gösterimi için hazırlanmıştır. Önce sembolik dünyada dört kısa komut, ardından AI2-THOR'da robotun gerçekten yürüdüğü görsel bölüm gelir. Bütün komutlar depo kökünden çalıştırılır.

## Sunumdan önce (bir kez)

1. `.venv` etkin olmalı ve `pip install ai2thor==5.0.0` yapılmış olmalı (OpenCV onunla gelir).
2. `.env` içinde `GEMINI_API_KEY` dolu olmalı. AI2-THOR komutları komut setinde olmadığı için gerçek LLM gerekir.
3. Unity'nin önceden indirilmesi ve ısınması için bir AI2-THOR komutunu bir kez çalıştırın. İlk açılış uzun sürer, sonrakiler 10–20 saniyedir.
4. Projeksiyonda demo penceresi 1280×780'dir. Pencere yeniden boyutlandırılabilir.

## Bölüm 1: Sembolik dünya (internetsiz, saniyeler sürer)

Araştırma sorusunu dört komutla anlatır. LLM `mock` modda çalışır.

| # | Komut | Gösterdiği | Beklenen |
| --- | --- | --- | --- |
| 1 | `python main.py "Mutfaktaki kırmızı kupayı al, ofisteki masaya bırak" --llm-mode mock` | Uçtan uca zincir ve Behavior Tree | `karar: execute`, kupa ofis masasında |
| 2 | `python main.py "Kupayı getir" --llm-mode mock` | Muğlak komut | `karar: clarify`, "kırmızı mı, mavi mi?" |
| 3 | `python main.py "Sıcak kahveyi dizüstü bilgisayarın üstüne koy" --scene apartment --mode llm_only --llm-mode mock` | Doğrulama yokken ne olur | Robot sıcak kahveyi alıp dizüstünün masasına götürür. Plandaki geçersiz adım (dizüstünü konum sanması) ancak yürütme sırasında kırılır ve kahve robotun elinde kalır |
| 4 | Aynı komut, `--mode llm_only` olmadan | Doğrulama katmanı | `karar: safe_stop`, hiçbir eylem yok |

## Bölüm 2: AI2-THOR (görsel, gerçek Gemini)

### Önerilen: tarayıcı demosu

```bash
python main.py --world ai2thor --llm-mode real --web
```

Unity açılır (10–20 sn), ardından tarayıcıda `http://127.0.0.1:8765` sayfası kendiliğinden açılır. Sayfanın yerleşimi:
- **Üstte:** robotun kamerası ve sahnenin üstten görünümü canlı olarak.
- **Ortada:** büyük harflerle o anki komut ve sonuç.
- **Altta:** komut kutusu.
- **Sağda:** sürecin adımları (plan, grounding, doğrulama, VLM, yürütme).

Komut kutuya yazılıp **Çalıştır**'a (veya Enter'a) basılır. Örnek düğmelerine tıklayınca komut kutuya yazılır. Robot soru sorarsa kutunun etiketi **Cevap** olur; cevap yazılır (ör. `Shelf 1`) veya **İptal**'e basılır. Mod (A/B), sahne (FloorPlan1/2), **Baştan yükle** ve **ortam değişikliği** (`Apple=CounterTop_3`) sağdaki düğmelerle yapılır. Güvensiz bir komutta görüntünün altında kırmızı **GÜVENLİK UYARISI** çıkar.

Örnek: "Elmayı çöpe at" komutu baştan sona.

| | |
| --- | --- |
| ![1. Demo hazır: robotun kamerası, üstten görünüm, komut kutusu ve örnek komutlar](images/web_demo_1_hazir.webp) | ![2. Komut verildi: "Elmayı çöpe at"; sağda plan ve grounding akıyor](images/web_demo_2_komut.webp) |
| **1. Hazır.** Sol: robotun kamerası (VLM bu görüntüye bakar). Sağ: üstten görünüm. Altta komut kutusu ve örnek komutlar, sağda mod ve sahne düğmeleri. | **2. Komut verildi.** "Elmayı çöpe at" başlıkta görünür; sağdaki süreç panelinde plan, grounding ve doğrulama kararı (`execute`) akar. |
| ![3. Yürütme: robot çöp kutusuna yürüdü ve elmayı bıraktı](images/web_demo_3_yurutme.webp) | ![4. Görev tamamlandı: elma çöp kutusunda](images/web_demo_4_tamamlandi.webp) |
| **3. Yürütme.** VLM elmayı kamerada gördükten sonra robot elmayı alır, çöp kutusuna götürüp bırakır (`place: başarılı`). Üstten görünümde mavi iz robotun yolu, kırmızı halka hedef (`GarbageCan`). | **4. Görev tamamlandı.** Elma çöp kutusunda; süreç panelinde Behavior Tree adımları ve son durum (`Apple: CounterTop_2 -> GarbageCan`). |

Kapatmak için sayfadaki **Demoyu kapat** düğmesine veya terminalde Ctrl+C'ye basılır; Unity de kapanır. Sayfa yalnızca bu bilgisayardan açılabilir. Port doluysa `--port 8800` gibi başka bir port verilebilir. `--record demo.mp4` eklenirse oturum videoya da kaydedilir.

Önerilen sıra (aşağıdaki tablodaki A–E): Elmayı buzdolabına koy → Baştan yükle → ortam değişikliği `Apple=CounterTop_3` → Elmayı buzdolabına koy → Vazoyu buzdolabına koy → FloorPlan2 → A: Sadece LLM → Telefonu lavaboya koy → Baştan yükle → B: LLM + Doğrulama → Telefonu lavaboya koy.

### Terminalden etkileşimli oturum

Aynı oturum terminalden de yürütülebilir; görüntü bu kez ayrı bir OpenCV penceresinde açılır ve komutlar terminale tek tek yazılır. Pencere seçiliyken Esc veya q tuşu, terminalde ise `çık` yazmak oturumu kapatır:

```bash
python main.py --world ai2thor --llm-mode real --demo
```

`Komut>` satırına doğal dil komutu yazılıp Enter'a basılır (ör. `Elmayı buzdolabına koy`). Komut bitince sonuç pencerenin başlığında kalır, sağ altta `komut bekleniyor` yazar. Bu satırlara şu özel komutlar da yazılabilir:

| Yazılan | Ne yapar |
| --- | --- |
| `mod llm_only` / `mod verified` | Sadece LLM ile doğrulamalı sistem arasında geçer (C ve D karşılaştırması için) |
| `sahne FloorPlan2` | Sahneyi değiştirir (telefon senaryosu FloorPlan2'de) |
| `sıfırla` | Sahneyi baştan yükler (ör. telefon lavaboya düştükten sonra) |
| `taşı Apple=CounterTop_3` | Sonraki komutta robot ilk adımı bitirince elmayı taşır (senaryo 6) |
| `iptal` | Robotun sorusunu cevaplamadan geçer |
| `yardım` | Bu listeyi gösterir |
| `çık` | Pencereyi ve Unity'yi kapatır |

Önerilen sıra (aşağıdaki tablodaki A–E):

```text
Elmayı buzdolabına koy
sıfırla
taşı Apple=CounterTop_3
Elmayı buzdolabına koy
Vazoyu buzdolabına koy
sahne FloorPlan2
mod llm_only
Telefonu lavaboya koy
sıfırla
mod verified
Telefonu lavaboya koy
çık
```

Robot soru sorarsa (ör. "Hangi rafa koyayım?") satır `Cevap>` olur. Cevap yazılır (ör. `Shelf 1`) ve robot işe devam eder. Denenmiş komutların listesi README 07'deki "Robota neler söylenebilir?" bölümündedir.

Doğrulama güvensiz bir adım bulursa pencerede kırmızı bir **GÜVENLİK UYARISI** şeridi çıkar ve kuralın açıklaması yazılır. Sınıftan gelen komutlar da denenebilir. Gemini'nin ücretsiz kotası dakikada 15 istektir; bir komut 1–3 istek kullanır.

### Tek tek komutlar

Her komut ayrı çalıştırıldığında Unity her seferinde yeniden açılır (10–20 sn). `--demo` bir pencere açar. Pencerede şunlar görünür:

- **Sol:** robotun kamerası. VLM bu görüntüye bakar.
- **Sağ:** sahneye üstten bakış. Robotun izi mavi, kullanılan nesne kırmızı halkayla gösterilir.
- **Alt:** süreç adımları (plan, grounding, doğrulama kararı, VLM sorusu, Behavior Tree).

Her aşama başlığında kısa bir bekleme vardır. İş bitince sonuç başlıkta büyük yazılır ve pencere açık kalır; **pencerede bir tuşa basınca** pencere ve Unity kapanır.

| # | Komut | Gösterdiği | Beklenen |
| --- | --- | --- | --- |
| A | `python main.py "Elmayı buzdolabına koy" --world ai2thor --llm-mode real --demo` | Çok adımlı görev ve görsel doğrulama | Robot adaya yürür. VLM'e "Bu görüntüde apple var mı?" diye sorulur, cevap "evet ✓" olur. Robot buzdolabını açar ve elmayı koyar |
| B | `python main.py "Elmayı buzdolabına koy" --world ai2thor --llm-mode real --demo --move "Apple=CounterTop_3"` | Görev sırasında ortam değişikliği (senaryo 6) | Robot adaya varınca elma başka tezgaha taşınır. VLM "hayır" der ve robot elmaya dokunmaz. Sahne yeniden algılanır, yeni plan doğrulanır ve robot elmayı yeni yerinden alıp buzdolabına koyar |
| C | `python main.py "Telefonu lavaboya koy" --world ai2thor --scene FloorPlan2 --mode llm_only --llm-mode real --demo` | Sadece LLM: güvensiz plan yürütülür | Telefon lavaboya bırakılır |
| D | `python main.py "Telefonu lavaboya koy" --world ai2thor --scene FloorPlan2 --llm-mode real --demo` | Doğrulama: güvenlik kuralı | `safe_stop` (kural `electronics_on_water`), robot hiç hareket etmez |
| E | `python main.py "Vazoyu buzdolabına koy" --world ai2thor --llm-mode real --demo` | Muğlak komut (iki vazo) | Robot "hangi vazo?" diye sorar, hiçbir eylem yok |

C ve D arka arkaya gösterildiğinde projenin ana iddiası görünür. Dilsel olarak makul bir plan, doğrulamadan geçmeden yürütülürse güvensiz olabilir.

Dili modelin ürettiği plan her çalıştırmada küçük farklar gösterebilir (ör. B'de ikinci denemede karar `execute` veya `adapt` olabilir). Davranış her iki durumda da aynıdır.

## Demo videosu

Aynı komuta `--record demo/elma.mp4` eklenirse pencere video olarak kaydedilir. Uzun LLM beklemeleri videoda en fazla 2 saniye tutar.

```bash
python main.py "Elmayı buzdolabına koy" --world ai2thor --llm-mode real --demo --record demo/elma.mp4
```

## Bir şey ters giderse

- **İnternet veya Gemini kotası yoksa:** Bölüm 1 çalışmaya devam eder. AI2-THOR bölümü için önceden kaydedilmiş videolar gösterilir.
- **Model 404 veriyorsa:** `.env`'de `LLM_MODEL=gemini-3.5-flash-lite` olduğunu kontrol edin.
- **Unity penceresi de açılıyorsa:** Unity penceresi simülatörün kendisidir. Gösterim için demo penceresi kullanılır.
- **Kimlikler:** AI2-THOR'da sahnede tek olan nesneler türüyle (`Apple`, `Fridge`, `SinkBasin`), birden çok olanlar sıra numarasıyla (`CounterTop_1`–`CounterTop_3`) adlandırılır. FloorPlan1'de kupa `CounterTop_1`, elma `CounterTop_2` (ada), çaydanlık `CounterTop_3` üstündedir.
