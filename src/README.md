# src/

Sistemin kaynak kodu. Modüller birbirine `interfaces/` içindeki ortak veri formatlarıyla bağlanır; `main.py` hepsini uçtan uca çalıştırır (bkz. [docs/architecture.md](../docs/architecture.md)).

- [interfaces/](interfaces/): ortak şemalar (`schemas.py`) ve `World` arayüzü (`world.py`)
- [common/](common/): `llm_client.py`, Gemini çağrıları, önbellek, yeniden deneme ve mock mod
- [language/](language/): doğal dil komutu → plan (LLM görev yorumu)
- [perception/](perception/): grounding, ortam değişikliği algılama ve VLM
- [verification/](verification/): yetenek modeli, güvenlik kuralları ve plan doğrulayıcı
- [execution/](execution/): Behavior Tree ile deterministik yürütme
