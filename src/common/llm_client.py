"""Ortak LLM/VLM istemcisi (Kişi 2).

PRD Bölüm 1 ve 5: Projedeki TÜM LLM/VLM çağrıları yalnızca bu modül üzerinden yapılır.

Özellikler
----------
* ``LLM_MODE=mock``  : İnternete ve API anahtarına ihtiyaç duymaz. Çağıran tarafın verdiği
  ``mock_response`` metnini (yoksa sabit bir yer tutucuyu) döndürür. Geliştirme ve pytest
  her zaman bu modda çalışır.
* ``LLM_MODE=real``  : Gemini API (``google-genai`` paketi, ücretsiz katman).
* ``LLM_MODE=ollama``: Kota biterse yerel Ollama sunucusu (son çare, PRD Bölüm 4).
* Önbellek: Aynı istek (model + sistem mesajı + prompt + görüntüler + ayarlar) ikinci kez
  API'ye gönderilmez; yanıt ``cache/`` klasöründen okunur (``cache/`` repoya girmez).
* 429 (kota) ve geçici sunucu hatalarında üstel beklemeyle yeniden dener.
* Görüntü gönderme: ``images=[Path(...)]`` veya ham ``bytes`` (Kişi 3'ün VLM modülü için).

Hızlı kullanım
--------------
>>> from src.common.llm_client import generate
>>> text = generate("Merhaba", mock_response="selam")   # mock modda "selam" döner

Ortam değişkenleri (.env)
-------------------------
GEMINI_API_KEY   Google AI Studio anahtarı (real modda zorunlu)
LLM_MODE         mock | real | ollama            (varsayılan: mock)
LLM_MODEL        Gemini model adı                 (varsayılan: DEFAULT_MODEL)
OLLAMA_MODEL     Ollama model adı                 (varsayılan: llama3.2)
OLLAMA_HOST      Ollama adresi                    (varsayılan: http://localhost:11434)
LLM_CACHE_DIR    Önbellek klasörü                 (varsayılan: <repo>/cache)
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import time
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Sequence, Union
from urllib.parse import urlsplit

try:  # python-dotenv requirements.txt içinde; yine de yoksa çökmesin.
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover
    load_dotenv = None  # type: ignore[assignment]

logger = logging.getLogger(__name__)

REPO_ROOT = Path(__file__).resolve().parents[2]

# Model adları Google tarafında zamanla değişir. Güncel ücretsiz modelleri Google AI Studio'da
# kontrol edip .env içindeki LLM_MODEL ile değiştirin; kod değişikliği gerekmez.
DEFAULT_MODEL = "gemini-3.5-flash-lite"   # geliştirme ve deneyler (README Bölüm 06'daki gerekçeye bakın)
EXPERIMENT_MODEL = "gemini-3.7-flash"     # PRD'deki Flash; ücretsiz katmanda yoğunluk nedeniyle kullanılmadı
DEFAULT_OLLAMA_MODEL = "llama3.2"

MOCK_DEFAULT_RESPONSE = "MOCK_RESPONSE"
VALID_MODES = ("mock", "real", "ollama")
_MODE_ALIASES = {"gemini": "real", "live": "real", "api": "real"}

ImageInput = Union[str, Path, bytes]


class LLMError(RuntimeError):
    """LLM çağrısı tüm denemelere rağmen başarısız olduğunda fırlatılır."""


@dataclass(frozen=True)
class LLMRequest:
    """Bir LLM isteğinin arka uca (backend) giden hali."""

    model: str
    prompt: str
    system: str | None
    images: tuple[tuple[bytes, str], ...]  # (veri, mime_type)
    temperature: float
    json_mode: bool


Backend = Callable[[LLMRequest], str]


# ---------------------------------------------------------------------------
# Yardımcılar
# ---------------------------------------------------------------------------

def _load_env() -> None:
    if load_dotenv is not None:
        load_dotenv(REPO_ROOT / ".env", override=False)


def _normalize_mode(mode: str | None) -> str:
    value = (mode or os.getenv("LLM_MODE") or "mock").strip().lower()
    value = _MODE_ALIASES.get(value, value)
    if value not in VALID_MODES:
        raise ValueError(f"Geçersiz LLM_MODE: {value!r}. Seçenekler: {VALID_MODES}")
    return value


_MIME_BY_SUFFIX = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
}


def _sniff_mime(data: bytes) -> str:
    if data.startswith(b"\x89PNG"):
        return "image/png"
    if data.startswith(b"\xff\xd8"):
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data[:3] == b"GIF":
        return "image/gif"
    return "application/octet-stream"


def load_image(image: ImageInput) -> tuple[bytes, str]:
    """Dosya yolu veya ham bayttan ``(veri, mime_type)`` üretir."""
    if isinstance(image, (bytes, bytearray)):
        data = bytes(image)
        return data, _sniff_mime(data)
    path = Path(image)
    data = path.read_bytes()
    mime = _MIME_BY_SUFFIX.get(path.suffix.lower()) or _sniff_mime(data)
    return data, mime


def is_retryable_error(exc: BaseException) -> bool:
    """429 (kota) ve geçici sunucu hatalarını (500/502/503/504) tanır."""
    code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
    try:
        if int(code) in (429, 500, 502, 503, 504):  # type: ignore[arg-type]
            return True
    except (TypeError, ValueError):
        pass
    text = str(exc).upper()
    return any(token in text for token in ("429", "RESOURCE_EXHAUSTED", "UNAVAILABLE", "503"))


def cache_key(request: LLMRequest) -> str:
    payload = {
        "model": request.model,
        "prompt": request.prompt,
        "system": request.system,
        "images": [hashlib.sha256(data).hexdigest() for data, _ in request.images],
        "temperature": request.temperature,
        "json_mode": request.json_mode,
    }
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# Arka uçlar (backend)
# ---------------------------------------------------------------------------

def make_gemini_backend(api_key: str) -> Backend:
    """google-genai ile Gemini çağrısı yapan fonksiyonu döndürür."""
    try:
        from google import genai
        from google.genai import types
    except ImportError as exc:  # pragma: no cover - paket kurulu değilse
        raise LLMError("google-genai kurulu değil: pip install -r requirements.txt") from exc

    client = genai.Client(api_key=api_key)

    def _call(request: LLMRequest) -> str:
        contents: list = [types.Part.from_bytes(data=data, mime_type=mime) for data, mime in request.images]
        contents.append(request.prompt)
        config = types.GenerateContentConfig(
            temperature=request.temperature,
            system_instruction=request.system,
            response_mime_type="application/json" if request.json_mode else None,
        )
        response = client.models.generate_content(model=request.model, contents=contents, config=config)
        text = response.text
        if not text:
            raise LLMError("Gemini boş yanıt döndürdü (güvenlik filtresi veya kota olabilir).")
        return text

    return _call


def make_ollama_backend(host: str) -> Backend:
    """Ek paket gerektirmeden (urllib) yerel Ollama sunucusunu çağırır."""
    # urllib, sistemde proxy ayarlıysa localhost isteklerini de proxy'ye gönderir.
    name = urlsplit(host).hostname or ""
    local = name in ("localhost", "::1") or name.startswith("127.")
    opener = urllib.request.build_opener(*([urllib.request.ProxyHandler({})] if local else []))

    def _call(request: LLMRequest) -> str:
        body: dict = {
            "model": request.model,
            "prompt": request.prompt,
            "stream": False,
            "options": {"temperature": request.temperature},
        }
        if request.system:
            body["system"] = request.system
        if request.json_mode:
            body["format"] = "json"
        if request.images:
            body["images"] = [base64.b64encode(data).decode("ascii") for data, _ in request.images]
        req = urllib.request.Request(
            host.rstrip("/") + "/api/generate",
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        with opener.open(req, timeout=300) as resp:  # noqa: S310 (yerel adres)
            return json.loads(resp.read().decode("utf-8"))["response"]

    return _call


# ---------------------------------------------------------------------------
# İstemci
# ---------------------------------------------------------------------------

class LLMClient:
    """Tüm ekibin kullandığı LLM/VLM istemcisi.

    Parametreler çoğunlukla ortam değişkenlerinden okunur; testlerde ``backend`` ve ``sleep``
    enjekte edilerek gerçek API olmadan davranış denenebilir.
    """

    def __init__(
        self,
        mode: str | None = None,
        model: str | None = None,
        api_key: str | None = None,
        cache_dir: str | Path | None = None,
        use_cache: bool = True,
        max_retries: int = 5,
        base_delay: float = 2.0,
        max_delay: float = 60.0,
        backend: Backend | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        _load_env()
        self.mode = _normalize_mode(mode)
        if self.mode == "ollama":
            self.model = model or os.getenv("OLLAMA_MODEL") or DEFAULT_OLLAMA_MODEL
        else:
            self.model = model or os.getenv("LLM_MODEL") or DEFAULT_MODEL
        self.cache_dir = Path(cache_dir or os.getenv("LLM_CACHE_DIR") or REPO_ROOT / "cache")
        self.use_cache = use_cache
        self.max_retries = max_retries
        self.base_delay = base_delay
        self.max_delay = max_delay
        self._sleep = sleep
        self._api_key = api_key
        self._backend = backend
        # İstatistik: deneylerde kaç gerçek API çağrısı yapıldığını görmek için.
        self.stats = {"calls": 0, "cache_hits": 0, "api_calls": 0, "retries": 0}

    # -- arka uç seçimi ---------------------------------------------------
    def _get_backend(self) -> Backend:
        if self._backend is None:
            if self.mode == "real":
                key = self._api_key or os.getenv("GEMINI_API_KEY")
                if not key:
                    raise LLMError("GEMINI_API_KEY boş. .env dosyasına kendi anahtarınızı yazın.")
                self._backend = make_gemini_backend(key)
            elif self.mode == "ollama":
                self._backend = make_ollama_backend(os.getenv("OLLAMA_HOST", "http://localhost:11434"))
            else:  # pragma: no cover - mock modda backend kullanılmaz
                raise LLMError("Mock modda backend kullanılmaz.")
        return self._backend

    # -- önbellek ---------------------------------------------------------
    def _cache_path(self, key: str) -> Path:
        return self.cache_dir / f"{key}.json"

    def _read_cache(self, key: str) -> str | None:
        path = self._cache_path(key)
        if not path.exists():
            return None
        try:
            return json.loads(path.read_text(encoding="utf-8"))["response"]
        except (json.JSONDecodeError, KeyError, OSError):
            logger.warning("Bozuk önbellek dosyası yok sayıldı: %s", path)
            return None

    def _write_cache(self, key: str, request: LLMRequest, response: str) -> None:
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        record = {
            "model": request.model,
            "system": request.system,
            "prompt": request.prompt,
            "n_images": len(request.images),
            "temperature": request.temperature,
            "json_mode": request.json_mode,
            "response": response,
        }
        tmp = self._cache_path(key).with_suffix(".tmp")
        tmp.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self._cache_path(key))

    # -- yeniden deneme ---------------------------------------------------
    def _call_with_retry(self, request: LLMRequest) -> str:
        backend = self._get_backend()
        attempt = 0
        while True:
            try:
                self.stats["api_calls"] += 1
                return backend(request)
            except Exception as exc:  # noqa: BLE001 - SDK farklı hata türleri fırlatabilir
                if not is_retryable_error(exc) or attempt >= self.max_retries:
                    raise LLMError(f"LLM çağrısı başarısız: {exc}") from exc
                delay = min(self.base_delay * (2**attempt), self.max_delay)
                attempt += 1
                self.stats["retries"] += 1
                logger.warning("Geçici hata (%s). %.1f sn sonra yeniden deneme %d/%d",
                               exc, delay, attempt, self.max_retries)
                self._sleep(delay)

    # -- ana fonksiyon ----------------------------------------------------
    def generate(
        self,
        prompt: str,
        *,
        system: str | None = None,
        images: Sequence[ImageInput] | None = None,
        temperature: float = 0.0,
        json_mode: bool = False,
        model: str | None = None,
        mock_response: str | None = None,
        use_cache: bool | None = None,
    ) -> str:
        """Modelden metin yanıtı alır.

        Args:
            prompt: Kullanıcı mesajı.
            system: Sistem talimatı (rol, kurallar).
            images: Görüntü dosya yolları veya ham baytlar (VLM için).
            temperature: PRD gereği varsayılan 0.
            json_mode: True ise model JSON döndürmeye zorlanır.
            model: Bu çağrı için model adını geçersiz kılar.
            mock_response: Mock modda döndürülecek metin. Gerçek modda yok sayılır.
            use_cache: Bu çağrı için önbelleği aç/kapat.
        """
        self.stats["calls"] += 1
        if self.mode == "mock":
            return mock_response if mock_response is not None else MOCK_DEFAULT_RESPONSE

        request = LLMRequest(
            model=model or self.model,
            prompt=prompt,
            system=system,
            images=tuple(load_image(img) for img in (images or [])),
            temperature=temperature,
            json_mode=json_mode,
        )
        caching = self.use_cache if use_cache is None else use_cache
        key = cache_key(request)
        if caching:
            cached = self._read_cache(key)
            if cached is not None:
                self.stats["cache_hits"] += 1
                return cached

        response = self._call_with_retry(request)
        if caching:
            self._write_cache(key, request, response)
        return response


# ---------------------------------------------------------------------------
# Modül seviyesinde kolay kullanım
# ---------------------------------------------------------------------------

_default_client: LLMClient | None = None


def get_client() -> LLMClient:
    """Ortam değişkenlerine göre yapılandırılmış paylaşılan istemciyi döndürür."""
    global _default_client
    if _default_client is None:
        _default_client = LLMClient()
    return _default_client


def generate(prompt: str, **kwargs) -> str:
    """``get_client().generate(...)`` kısayolu."""
    return get_client().generate(prompt, **kwargs)


def list_gemini_models(api_key: str | None = None) -> list[str]:
    """Anahtarın erişebildiği ve metin üretebilen Gemini modellerinin adlarını döndürür."""
    _load_env()
    key = api_key or os.getenv("GEMINI_API_KEY")
    if not key:
        raise LLMError("GEMINI_API_KEY boş.")
    from google import genai

    names = []
    client = genai.Client(api_key=key)
    for m in client.models.list():
        actions = getattr(m, "supported_actions", None) or []
        if not actions or "generateContent" in actions:
            names.append(m.name.removeprefix("models/"))
    return sorted(names)


def _main(argv: list[str] | None = None) -> int:
    """Komut satırı: ``python -m src.common.llm_client --list-models`` veya ``--ping``."""
    import argparse

    parser = argparse.ArgumentParser(prog="python -m src.common.llm_client")
    parser.add_argument("--list-models", action="store_true", help="Kullanılabilir Gemini modellerini listele")
    parser.add_argument("--ping", action="store_true", help="Kısa bir test isteği gönder")
    args = parser.parse_args(argv)
    if args.list_models:
        print("\n".join(list_gemini_models()))
    if args.ping:
        client = get_client()
        print(f"mod={client.mode} model={client.model}")
        print(client.generate("Sadece 'tamam' yaz.", mock_response="tamam (mock)", use_cache=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
