# Sistem mimarisi

Bu belge `main.py`'deki gerçek akışı gösterir (`verified` mod). Amaç, dil modelinin görev yorumunu, grounding ve doğrulama katmanını, ve deterministik yürütmeyi (Behavior Tree) birbirinden ayırmaktır. Eksik veya muğlak komutta açıklama istenir. Yanlış nesne, engellenmiş hedef veya ortam değişikliğinde plan uyarlanır; güvensiz veya uygulanamaz komutta güvenli duruma geçilir.

```mermaid
flowchart TD
  kullanici["Kullanıcı komutu"]
  sahne["Güncel sahne grafiği"]
  llm["LLM görev yorumu<br/>(şemaya uymazsa en fazla 2 düzeltme)"]
  grounding["Grounding<br/>(ifade → sahne kimliği)"]
  dogrulama["Doğrulama<br/>(yetenek modeli, güvenlik kuralları)"]
  aciklama["clarify: kullanıcıya soru"]
  guvenli["safe_stop: hiçbir eylem yürütülmez"]
  bt["Deterministik yürütme: Behavior Tree"]
  vlm{"Görsel doğrulama (VLM):<br/>nesne görüntüde var mı?"}
  beceri["Robot becerisi"]
  sonuc{"Yürütme başarılı mı?"}
  bitti["Görev tamamlandı"]
  duzeltilebilir{"Hata nedeni<br/>düzeltilebilir mi?"}
  degisim["Ortam değişikliklerini bul"]
  hak{"Yeniden deneme hakkı var mı?<br/>(en fazla 2)"}
  dur["Güvenli durma"]

  kullanici --> llm
  sahne --> llm
  llm --> grounding
  sahne --> grounding
  grounding --> dogrulama
  dogrulama -->|execute / adapt| bt
  dogrulama -->|clarify| aciklama
  aciklama --> kullanici
  dogrulama -->|safe_stop| guvenli
  bt -->|pick, kameralı dünya| vlm
  bt -->|diğer adımlar| beceri
  vlm -->|evet| beceri
  vlm -->|hayır: not_seen_by_vlm| sonuc
  beceri --> sonuc
  sonuc -->|evet| bitti
  sonuc -->|hayır| duzeltilebilir
  duzeltilebilir -->|hayır| dur
  duzeltilebilir -->|evet| degisim
  degisim --> hak
  hak -->|evet: zincir güncel sahnede baştan| sahne
  hak -->|hayır| dur
```

## Katmanlar

- **LLM görev yorumu** (`src/language/`): Doğal dil komutunu ve sahne özetini aday bir plana çevirir. Şemaya uymayan çıktıda hata LLM'e geri verilir, en fazla 2 düzeltme istenir. Bu çıktı tek başına yürütülmez.
- **Grounding** (`src/perception/grounding.py`): Plandaki ifadeleri sahnedeki kimliklere eşler (`unique`, `ambiguous`, `not_found`).
- **Doğrulama** (`src/verification/`): Planı sahnenin kopyası üzerinde adım adım ilerletir, ön koşul ve güvenlik kurallarını denetler ve dört karardan birini verir. Yalnızca `execute` ve `adapt` kararlarındaki adımlar yürütülür.
- **Deterministik yürütme** (`src/execution/`): Onaylanan planı Behavior Tree olarak çalıştırır. Düşük seviye kontrol dil modeline bırakılmaz.
- **Görsel doğrulama (VLM)** (`src/perception/vlm.py`): Kamerası olan dünyada (AI2-THOR) robot bir nesneyi almadan önce kamera görüntüsü VLM'e sorulur. VLM nesneyi görmezse eylem yapılmaz (`not_seen_by_vlm`) ve bu hata düzeltilebilir sayılır.
- **Yeniden planlama döngüsü** (`main.py`, `MAX_RETRIES = 2`): Yürütme düzeltilebilir bir nedenle başarısız olursa ortam değişiklikleri bulunur ve zincir güncel sahne üzerinde baştan çalışır. Düzeltilemeyen bir nedende (ör. `pick_failed`) hemen, 2 yeniden denemeden sonra da hâlâ başarısızsa güvenli durulur. Hangi nedenin düzeltilebilir olduğu `src/verification/capabilities.yaml` içindeki `failure_reasons` listesindedir.

`llm_only` modunda (deneylerdeki A koşulu) grounding, doğrulama, görsel doğrulama ve yeniden planlama yapılmaz; LLM'in planı doğrudan Behavior Tree'ye verilir.
