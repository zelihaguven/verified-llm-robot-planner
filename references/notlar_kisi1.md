# Literatür notları: Kişi 1 (Simülasyon ve Yürütme)

Zeliha Ilgın Güven. Alan: Behavior Tree ve simülasyon. Tam künyeler [README.md](README.md) dosyasındadır; numaralar oradaki listeyle aynıdır.

## 6. Iovino vd. (2022), A Survey of Behavior Trees in Robotics and AI

- **Ana fikir:** Robotik ve yapay zekâda Behavior Tree kullanımını tarar. Eylemlere ön ve son koşul eklemek (extended BT) ve ağacın tepkisel olması bu literatürde yerleşik fikirlerdir.
- **Projede:** Doğrulama katmanının yetenek modeli (`src/verification/capabilities.yaml`, her eylem için ön koşul ve etki) bu fikre dayanır. Tepkisellik önerisi hafızasız kök Sequence'tir; bu yaklaşım testlerimizde tamamlanmış ara adımları yeniden çalıştırdığı için kök hafızalı yapıldı (README 04).

## 7. Ögren ve Sprague (2022), Behavior Trees in Robot Control Systems

- **Ana fikir:** BT'lerin robot kontrolündeki yeri; modülerlik ve açıklanabilirlik. Sonlu durum makinelerinde geçiş sayısı modül sayısıyla hızla büyür. "Make sure X" kalıbı: önce koşul sağlanmış mı bakılır, sağlanmadıysa eylem yapılır.
- **Projede:** Yürütücü (`src/execution/`) her plan adımını "zaten sağlandı mı? sağlanmadıysa yap" kalıbıyla sarar. BT'nin FSM'ye tercih edilme gerekçesi bu kaynaktandır (README 04, rapor 2 ve 3.6).

## 8. Iovino ve Smith (2023), Behavior Trees for Robust Task Level Control in Robotic Applications

- **Ana fikir:** Görev seviyesinde dayanıklı kontrol için BT; geri beslemeli yürütme sayesinde başarısız bir adımdan sonra sıradaki adım körü körüne çalışmaz. Davranış önce fiziği hesaba katmayan basit bir simülatörde geliştirilip sonra fizikli simülatörde doğrulanabilir.
- **Projede:** Başarısız adımda yürütme durur, neden doğrulamaya döner (`main.py`, en fazla 2 yeniden deneme). Katmanlı simülasyon kararı (önce sembolik dünya, sonra AI2-THOR) bu yaklaşımla uyumludur (README 06).

## 9. Izzo vd. (2024), BTGenBot: Behavior Tree Generation for Robotic Tasks with Lightweight LLMs

- **Ana fikir:** Hafif LLM'lerle doğrudan BT üretimi. LLM'e BT ürettirmek sözdizimi ve kontrol akışı hatalarına yol açabiliyor; büyük modeller bile her görevde doğru BT üretemiyor.
- **Projede:** Bu yüzden LLM yalnızca düz bir plan (JSON) üretir; BT bu plandan kodla, deterministik olarak kurulur (README 04, rapor 2).

## 11. Kolve vd. (2017), AI2-THOR: An Interactive 3D Environment for Visual AI

- **Ana fikir:** Etkileşimli ev sahneleri, durumu değiştirilebilir nesneler ve yüksek seviye eylemler (aç, al, bırak); her eylemden sonra nesne konum ve durumları döndürülür.
- **Projede:** Seviye 2 simülatör. `simulation/ai2thor/world.py` aynı `World` arayüzünü uygular; kamera görüntüsü VLM görsel doğrulamasına ve demoya (`results/demo_videos/`) girdi olur. AI2-THOR 5.0.0 macOS Apple Silicon'da Rosetta ile çalıştırıldı.
