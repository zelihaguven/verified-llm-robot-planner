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

`--demo` bir pencere açar. Pencerede şunlar görünür:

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
