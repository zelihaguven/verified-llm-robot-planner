"""Tarayıcı demosu: AI2-THOR görüntüsü ve komut kutusu aynı sayfada.

    python main.py --world ai2thor --llm-mode real --web

Unity bir kez açılır, sonra tarayıcıda http://127.0.0.1:8765 sayfası açılır. Komut sayfadaki kutuya
yazılır; robotun kamerası, üstten görünüm ve sürecin adımları (plan, doğrulama, VLM, yürütme) aynı
sayfada canlı görünür. Mod, sahne, sıfırlama ve kapatma sayfadaki düğmelerle yapılır.

Çizim simulation/ai2thor/demo_view.DemoViewer ile aynıdır; burada yalnızca görüntü pencere yerine
tarayıcıya akar ve komutlar terminal yerine sayfadan gelir. Sunucu yalnızca bu bilgisayardan
(127.0.0.1) erişilebilir; ek paket gerekmez (http.server).
"""
from __future__ import annotations

import json
import queue
import threading
import time
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import cv2
import numpy as np

from simulation.ai2thor.demo_view import VIEW_H, DemoViewer, clean

PAGE = Path(__file__).with_name("web_demo.html")
MAX_COMMAND = 300        # karakter
MAX_LOG_LINES = 400      # sayfaya gönderilen süreç satırı (son komutunki)
STREAM_INTERVAL = 0.05   # görüntü akışında kareler arası en az süre (sn)


class WebViewer(DemoViewer):
    """DemoViewer'ın tarayıcı sürümü: görüntü MJPEG akışıyla, durum JSON ile, komutlar POST ile."""

    def __init__(self, world, record: Path | None = None, port: int = 8765, open_browser: bool = True):
        self._frame_lock = threading.Condition()
        self._jpeg: bytes | None = None
        self._frame_id = 0
        self._commands: queue.Queue[str] = queue.Queue()
        self._history: list[str] = []
        self._state = {"label": "Komut", "busy": True, "scene": "", "mode": "", "closed": False}
        self._closed = threading.Event()
        super().__init__(world, record)
        self._server = ThreadingHTTPServer(("127.0.0.1", port), _handler(self))
        self._server.daemon_threads = True
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self._server.server_address[1]}"   # port=0: boş bir port
        print(f"\nTarayıcı demosu: {self.url}  (kapatmak için sayfadaki 'Kapat' düğmesi veya burada Ctrl+C)")
        if open_browser:
            webbrowser.open(self.url)

    # --- DemoViewer görüntüleme kancaları -------------------------------------

    def _open_window(self) -> None:
        pass   # pencere yok; görüntü tarayıcıya akar

    def _display(self, image: np.ndarray) -> None:
        ok, jpeg = cv2.imencode(".jpg", image[:VIEW_H], [cv2.IMWRITE_JPEG_QUALITY, 85])
        if ok:
            with self._frame_lock:
                self._jpeg, self._frame_id = jpeg.tobytes(), self._frame_id + 1
                self._frame_lock.notify_all()

    def show(self) -> None:
        # Sayfa uyarıyı görüntünün altında kendi şeridiyle gösterir; video kaydında uyarı görüntüde kalır.
        image = self._compose()
        self._last_image = image
        self._display(self._compose(alert=False) if self._alert else image)
        self._write(image)

    def _tick(self, ms: int) -> int:
        time.sleep(ms / 1000)
        return -1

    def is_open(self) -> bool:
        return not self._closed.is_set()

    # --- main.py'nin çağırdıkları -------------------------------------------

    def log(self, text: str) -> None:
        for line in clean(text).splitlines():
            if line.startswith("Komut:"):
                self._history = []
            if line.strip():
                self._history = (self._history + [line.rstrip().replace("⚠", "(!)")])[-MAX_LOG_LINES:]
        super().log(text)

    def idle(self, status: str, caption: str | None = None, **session) -> None:
        self._state.update({k: v for k, v in session.items() if k in ("scene", "mode")})
        super().idle(status, caption)

    def ask(self, label: str) -> str | None:
        """Sayfadan gelen sıradaki satır; sayfa 'Kapat' derse veya sunucu kapanırsa None."""
        self._state.update(label=label, busy=False)
        while not self._closed.is_set():
            try:
                line = self._commands.get(timeout=0.2)
            except queue.Empty:
                continue
            self._state["busy"] = True
            return line
        return None

    def hold(self, summary: str = "Bitti") -> None:
        self.idle(summary, summary)

    def close(self) -> Path | None:
        self._state.update(closed=True, busy=True)
        self._caption, self._status = "Demo kapatıldı", ""
        self.show()
        time.sleep(0.5)   # sayfa son durumu alsın
        self._closed.set()
        self._server.shutdown()
        self._server.server_close()
        return super().close()

    # --- Sunucunun okudukları --------------------------------------------------

    def submit(self, text: str) -> tuple[bool, str]:
        text = " ".join(text.split())[:MAX_COMMAND]
        if not text:
            return False, "Boş komut"
        if self._state["busy"] or not self._commands.empty():
            return False, "Robot şu an meşgul; komut bitince tekrar deneyin"
        self._state["busy"] = True
        self._commands.put(text)
        return True, "Alındı"

    def snapshot(self) -> dict:
        return {**self._state, "caption": self._caption, "status": self._status, "alert": self._alert,
                "lines": list(self._history)}

    def frames_forever(self):
        """MJPEG akışı için kareler (yeni kare gelince veya 1 sn'de bir)."""
        last = -1
        while not self._closed.is_set():
            with self._frame_lock:
                if self._frame_id == last:
                    self._frame_lock.wait(timeout=1.0)
                jpeg, last = self._jpeg, self._frame_id
            if jpeg is not None:
                yield jpeg
            time.sleep(STREAM_INTERVAL)


def _handler(viewer: WebViewer) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args) -> None:   # terminali istek satırlarıyla doldurma
            pass

        def _send(self, status: int, body: bytes, content_type: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, status: int, data: dict) -> None:
            self._send(status, json.dumps(data, ensure_ascii=False).encode("utf-8"),
                       "application/json; charset=utf-8")

        def do_GET(self) -> None:
            path = self.path.split("?", 1)[0]
            if path == "/":
                self._send(HTTPStatus.OK, PAGE.read_bytes(), "text/html; charset=utf-8")
            elif path == "/state":
                self._json(HTTPStatus.OK, viewer.snapshot())
            elif path == "/stream":
                self._stream()
            else:
                self._send(HTTPStatus.NOT_FOUND, b"not found", "text/plain")

        def do_POST(self) -> None:
            if self.path != "/command":
                self._send(HTTPStatus.NOT_FOUND, b"not found", "text/plain")
                return
            try:
                length = min(int(self.headers.get("Content-Length", 0)), 4096)
                text = json.loads(self.rfile.read(length) or b"{}").get("text", "")
            except (ValueError, AttributeError):
                self._json(HTTPStatus.BAD_REQUEST, {"ok": False, "message": "Geçersiz istek"})
                return
            if not isinstance(text, str):
                self._json(HTTPStatus.BAD_REQUEST, {"ok": False, "message": "Geçersiz istek"})
                return
            ok, message = viewer.submit(text)
            self._json(HTTPStatus.OK if ok else HTTPStatus.CONFLICT, {"ok": ok, "message": message})

        def _stream(self) -> None:
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            try:
                for jpeg in viewer.frames_forever():
                    self.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: "
                                     + str(len(jpeg)).encode() + b"\r\n\r\n" + jpeg + b"\r\n")
            except (BrokenPipeError, ConnectionResetError):
                pass   # sayfa kapatıldı veya yenilendi
    return Handler
