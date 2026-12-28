"""llm_client testleri: hiçbiri internete çıkmaz (sahte backend enjekte edilir)."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.common import llm_client
from src.common.llm_client import LLMClient, LLMError, LLMRequest, cache_key, is_retryable_error, load_image

PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16


class FakeBackend:
    def __init__(self, responses=None, errors=None):
        self.responses = list(responses or ["cevap"])
        self.errors = list(errors or [])
        self.requests: list[LLMRequest] = []

    def __call__(self, request: LLMRequest) -> str:
        self.requests.append(request)
        if self.errors:
            raise self.errors.pop(0)
        return self.responses[min(len(self.requests) - 1, len(self.responses) - 1)]


class QuotaError(Exception):
    code = 429


def make_client(tmp_path: Path, backend: FakeBackend, **kwargs) -> LLMClient:
    return LLMClient(mode="real", cache_dir=tmp_path / "cache", backend=backend,
                     sleep=lambda _s: None, **kwargs)


# --- mock mod ---------------------------------------------------------------

def test_mock_mode_returns_given_response_without_network(monkeypatch, tmp_path):
    def boom(*_a, **_k):
        raise AssertionError("mock modda backend çağrılmamalı")

    monkeypatch.setattr(llm_client, "make_gemini_backend", boom)
    client = LLMClient(mode="mock", cache_dir=tmp_path)
    assert client.generate("merhaba", mock_response='{"a": 1}') == '{"a": 1}'
    assert client.generate("merhaba") == llm_client.MOCK_DEFAULT_RESPONSE
    assert client.stats["api_calls"] == 0
    assert not any(tmp_path.iterdir())  # mock yanıtlar önbelleğe yazılmaz


def test_mode_read_from_env(monkeypatch):
    monkeypatch.setenv("LLM_MODE", "mock")
    assert LLMClient().mode == "mock"
    monkeypatch.setenv("LLM_MODE", "gemini")
    assert LLMClient().mode == "real"


def test_invalid_mode_raises():
    with pytest.raises(ValueError):
        LLMClient(mode="chatgpt")


def test_real_mode_without_key_raises(monkeypatch, tmp_path):
    monkeypatch.setenv("GEMINI_API_KEY", "")
    client = LLMClient(mode="real", cache_dir=tmp_path)
    with pytest.raises(LLMError):
        client.generate("x")


# --- önbellek ---------------------------------------------------------------

def test_cache_prevents_second_api_call(tmp_path):
    backend = FakeBackend(["ilk"])
    client = make_client(tmp_path, backend)
    assert client.generate("aynı istek", system="s") == "ilk"
    assert client.generate("aynı istek", system="s") == "ilk"
    assert len(backend.requests) == 1
    assert client.stats["cache_hits"] == 1

    # Yeni bir istemci (ör. ikinci deney çalıştırması) de diskteki önbelleği kullanır.
    backend2 = FakeBackend(["farklı"])
    client2 = make_client(tmp_path, backend2)
    assert client2.generate("aynı istek", system="s") == "ilk"
    assert backend2.requests == []


def test_cache_distinguishes_prompt_system_model_and_images(tmp_path):
    backend = FakeBackend(["a", "b", "c", "d", "e"])
    client = make_client(tmp_path, backend)
    client.generate("p1")
    client.generate("p2")
    client.generate("p1", system="başka sistem")
    client.generate("p1", model="baska-model")
    client.generate("p1", images=[PNG_BYTES])
    assert len(backend.requests) == 5


def test_cache_can_be_disabled(tmp_path):
    backend = FakeBackend(["x"])
    client = make_client(tmp_path, backend, use_cache=False)
    client.generate("p")
    client.generate("p")
    assert len(backend.requests) == 2


def test_cache_file_is_readable_json(tmp_path):
    client = make_client(tmp_path, FakeBackend(["yanıt"]))
    client.generate("p", system="s")
    files = list((tmp_path / "cache").glob("*.json"))
    assert len(files) == 1
    record = json.loads(files[0].read_text(encoding="utf-8"))
    assert record["response"] == "yanıt" and record["prompt"] == "p"


def test_corrupt_cache_file_is_ignored(tmp_path):
    backend = FakeBackend(["taze"])
    client = make_client(tmp_path, backend)
    req = LLMRequest(model=client.model, prompt="p", system=None, images=(), temperature=0.0, json_mode=False)
    (tmp_path / "cache").mkdir()
    (tmp_path / "cache" / f"{cache_key(req)}.json").write_text("{bozuk", encoding="utf-8")
    assert client.generate("p") == "taze"


# --- 429 yeniden deneme -----------------------------------------------------

def test_retries_on_429_then_succeeds(tmp_path):
    sleeps: list[float] = []
    backend = FakeBackend(["tamam"], errors=[QuotaError("429 RESOURCE_EXHAUSTED"), QuotaError("429")])
    client = LLMClient(mode="real", cache_dir=tmp_path, backend=backend, sleep=sleeps.append,
                       base_delay=1.0)
    assert client.generate("p") == "tamam"
    assert len(backend.requests) == 3
    assert sleeps == [1.0, 2.0]  # üstel bekleme
    assert client.stats["retries"] == 2


def test_gives_up_after_max_retries(tmp_path):
    backend = FakeBackend(errors=[QuotaError("429")] * 10)
    client = make_client(tmp_path, backend, max_retries=3)
    with pytest.raises(LLMError):
        client.generate("p")
    assert len(backend.requests) == 4  # ilk deneme + 3 yeniden deneme


def test_non_retryable_error_is_not_retried(tmp_path):
    backend = FakeBackend(errors=[ValueError("400 INVALID_ARGUMENT")])
    client = make_client(tmp_path, backend)
    with pytest.raises(LLMError):
        client.generate("p")
    assert len(backend.requests) == 1


def test_is_retryable_error():
    assert is_retryable_error(QuotaError())
    assert is_retryable_error(RuntimeError("503 UNAVAILABLE"))
    assert not is_retryable_error(ValueError("400 bad request"))


# --- görüntü ----------------------------------------------------------------

def test_images_are_sent_to_backend(tmp_path):
    image_path = tmp_path / "oda.png"
    image_path.write_bytes(PNG_BYTES)
    backend = FakeBackend(['{"objects": []}'])
    client = make_client(tmp_path, backend)
    client.generate("Görüntüdeki nesneleri listele", images=[image_path, PNG_BYTES], json_mode=True)
    request = backend.requests[0]
    assert len(request.images) == 2
    assert request.images[0] == (PNG_BYTES, "image/png")
    assert request.json_mode is True and request.temperature == 0.0


def test_load_image_detects_jpeg_bytes():
    assert load_image(b"\xff\xd8\xff\xe0rest")[1] == "image/jpeg"


# --- model listesi ----------------------------------------------------------

def test_list_gemini_models_returns_every_text_model(monkeypatch):
    genai = pytest.importorskip("google.genai")
    models = [
        SimpleNamespace(name="models/b-flash", supported_actions=["generateContent"]),
        SimpleNamespace(name="models/a-flash", supported_actions=["generateContent"]),
        SimpleNamespace(name="models/z-embed", supported_actions=["embedContent"]),
    ]
    fake_client = SimpleNamespace(models=SimpleNamespace(list=lambda: models))
    monkeypatch.setattr(genai, "Client", lambda **_kwargs: fake_client)

    assert llm_client.list_gemini_models(api_key="test") == ["a-flash", "b-flash"]


def test_ollama_on_localhost_ignores_the_system_proxy(monkeypatch):
    class Ollama(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"response": "merhaba"}')

        def log_message(self, *args):
            pass

    monkeypatch.setenv("http_proxy", "http://127.0.0.1:9")   # burada dinleyen yok
    for name in ("no_proxy", "NO_PROXY"):
        monkeypatch.delenv(name, raising=False)
    server = HTTPServer(("127.0.0.1", 0), Ollama)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        call = llm_client.make_ollama_backend(f"http://127.0.0.1:{server.server_port}")
        assert call(LLMRequest("m", "selam", None, (), 0.0, False)) == "merhaba"
    finally:
        server.shutdown()
        server.server_close()
