"""Sınıf demosu penceresi: AI2-THOR'da komutun uçtan uca çalışmasını tek ekranda gösterir.

    python main.py "Elmayı buzdolabına koy" --world ai2thor --demo
    python main.py "Elmayı buzdolabına koy" --world ai2thor --demo --record demo.mp4

Pencere üç bölümdür:
- sol: robotun kamerası (VLM'e giden görüntü),
- sağ: sahneye üstten bakış; robotun izi, yönü ve o an kullanılan nesne/konum işaretlenir,
- alt: süreç; plan, grounding, doğrulama kararı, VLM kontrolü ve yürütülen adım.

Aşama başlıklarında ([1] Plan, [3] Doğrulama ...) kısa bir bekleme vardır ki izleyen okuyabilsin.
İş bitince pencere açık kalır; bir tuşa basınca (veya pencere kapatılınca) Unity de kapanır.
--record verilirse aynı görüntü bir video dosyasına yazılır (demo videosu için).
"""
from __future__ import annotations

import re
import time
from collections import deque
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

WINDOW = "Dogal dil -> dogrulanmis plan -> robot"
VIEW_W, VIEW_H = 640, 480
PANEL_H = 300
FPS = 20
STAGE_PAUSE = 1.6     # aşama başlığında bekleme (sn)
LINE_PAUSE = 0.12     # her süreç satırında bekleme (sn)
STEP_PAUSE = 0.7      # her beceriden sonra bekleme (sn)
WALK_PAUSE = 0.07     # yürürken kare başına bekleme (sn)
PANEL_LINES = 11

_FONT_PATHS = [
    "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
    "/Library/Fonts/Arial Unicode.ttf",
    "/System/Library/Fonts/Supplemental/Arial.ttf",
    "C:/Windows/Fonts/arial.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
]
_STAGE = re.compile(r"^(\[\d\]|\[GÜVENLİ|=== Deneme)")
# main._with_answer: soruya verilen cevap komuta eklenir; başlıkta kısa gösterilir
_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")   # Behavior Tree çıktısındaki terminal renk kodları


def clean(text: str) -> str:
    """Terminal renk kodlarını siler (pencerede ve sayfada kutucuk olarak görünürler)."""
    return _ANSI.sub("", text)


_ANSWERED = re.compile(r'^Komut: (.*) \(Robot sordu: ".*" Kullanıcının cevabı: (.*)\)$', re.DOTALL)


def _font(size: int) -> ImageFont.ImageFont:
    for path in _FONT_PATHS:
        if Path(path).exists():
            return ImageFont.truetype(path, size)
    return ImageFont.load_default(size=size)


class DemoViewer:
    def __init__(self, world, record: Path | None = None):
        self._world = world
        self._lines: deque[str] = deque(maxlen=PANEL_LINES)
        self._caption = ""
        self._alert = ""   # güvenlik uyarısı (kırmızı şerit); yeni komutta silinir
        self._status = ""  # etkileşimli mod: sahne, mod ve "komut bekleniyor" (küçük, sağ üstte)
        self._highlight: str | None = None
        self._trail: list[tuple[float, float]] = []
        self._small, self._big = _font(17), _font(24)
        self._writer = None
        self._record = record
        self._last_write = time.monotonic()
        self._last_image: np.ndarray | None = None
        self._open_window()
        world.enable_demo(self._on_frame)
        self.show()

    # --- Görüntüleme (web_demo.WebViewer bu üç yöntemi tarayıcı için değiştirir) ---

    def _open_window(self) -> None:
        cv2.namedWindow(WINDOW, cv2.WINDOW_NORMAL)
        cv2.resizeWindow(WINDOW, 2 * VIEW_W, VIEW_H + PANEL_H)

    def _display(self, image: np.ndarray) -> None:
        cv2.imshow(WINDOW, image)
        cv2.waitKey(1)

    def _tick(self, ms: int) -> int:
        """Pencereyi canlı tutarak ``ms`` kadar bekler; basılan tuşu (yoksa -1) döndürür."""
        return cv2.waitKey(ms)

    # --- main.py'nin çağırdıkları -------------------------------------------

    def log(self, text: str) -> None:
        """main.py'nin log satırlarını alt panele yazar; aşama başlıklarında bekler."""
        for raw in clean(text).splitlines():
            line = raw.rstrip()
            if not line.strip():
                continue
            if line.startswith("Komut:"):
                answered = _ANSWERED.match(line)
                caption = f"Komut: {answered[1]}  →  cevap: {answered[2]}" if answered else line
                self._caption, self._alert, self._highlight = caption, "", None
                self._trail = self._trail[-1:]
            if line.strip().startswith("[VLM] soru:"):   # Gemini yanıtı birkaç saniye sürebilir
                self._caption = "VLM'e soruluyor: " + line.split("soru:", 1)[1].strip() + "  (yanıt bekleniyor…)"
            if "⚠" in line:   # yazı tipinde bu işaret yok: şeritte üçgen çizilir, panelde (!) yazılır
                self._alert = line.replace("⚠", "").strip()
                line = line.replace("⚠", "(!)")
            self._status = ""
            self._lines.append(line)
            self.wait(STAGE_PAUSE if _STAGE.match(line.strip()) else LINE_PAUSE)

    def skill_started(self, action: str, args: dict[str, str]) -> None:
        self._highlight = args.get("object") or args.get("target")
        self._caption = f"Şimdi: {action} " + " ".join(args.values())
        self.wait(STEP_PAUSE)

    def skill_finished(self, action: str, success: bool, reason: str | None) -> None:
        self._caption = f"{action}: " + ("başarılı ✓" if success else f"başarısız ✕ ({reason})")
        self.wait(STEP_PAUSE)

    def idle(self, status: str, caption: str | None = None, **session) -> None:
        """Etkileşimli mod: komut beklenirken durum satırı (ve isteğe bağlı başlık, ör. son sonuç)."""
        self._status = status
        if caption is not None:
            self._caption = caption
        self.show()

    def pump(self) -> bool:
        """Komut beklenirken pencereyi canlı tutar; Esc veya q basılırsa False (kapat)."""
        key = self._tick(30)
        self._write(self._last_image)
        return key not in (27, ord("q"))

    def is_open(self) -> bool:
        return cv2.getWindowProperty(WINDOW, cv2.WND_PROP_VISIBLE) >= 1

    def scene_changed(self) -> None:
        """Sahne yeniden yüklendi: üstten kamerayı yeniden kurar, izi ve paneli temizler."""
        self._world.enable_demo(self._on_frame)
        self._trail, self._alert, self._highlight = [], "", None
        self._lines.clear()
        self.show()

    def wait(self, seconds: float) -> None:
        """Pencereyi canlı tutarak bekler."""
        end = time.monotonic() + seconds
        self.show()
        while time.monotonic() < end:
            self._tick(30)
            self._write(self._last_image)

    def hold(self, summary: str = "Bitti") -> None:
        """Sonucu başlıkta gösterip pencereyi açık tutar; bir tuşa basılınca veya pencere kapatılınca döner."""
        self._caption = f"{summary}   (kapatmak için bir tuşa basın)"
        self._highlight = None
        self.show()
        while self.is_open():
            if cv2.waitKey(100) != -1:
                break
            self._write(self._last_image)

    def close(self) -> Path | None:
        if self._writer is not None:
            for _ in range(FPS):   # son görüntü (sonuç başlığı) videoda 1 sn kalsın
                self._writer.write(self._compose())
            self._writer.release()
        cv2.destroyAllWindows()
        cv2.waitKey(1)
        return self._record

    # --- Çizim ---------------------------------------------------------------

    def _on_frame(self) -> None:
        x, z, _ = self._world.agent_pose()
        if not self._trail or self._trail[-1] != (x, z):
            self._trail.append((x, z))
        self.show()
        end = time.monotonic() + WALK_PAUSE
        while time.monotonic() < end:
            self._tick(10)

    def show(self) -> None:
        image = self._compose()
        self._last_image = image
        self._display(image)
        self._write(image)

    def _compose(self, alert: bool = True) -> np.ndarray:
        first_person, top = self._world.frames()
        canvas = Image.new("RGB", (2 * VIEW_W, VIEW_H + PANEL_H), (24, 26, 30))
        canvas.paste(Image.fromarray(first_person).resize((VIEW_W, VIEW_H)), (0, 0))
        if top is not None:
            canvas.paste(self._draw_map(Image.fromarray(top).resize((VIEW_W, VIEW_H))), (VIEW_W, 0))
        draw = ImageDraw.Draw(canvas)
        for x, label in ((0, "Robotun kamerası (VLM bu görüntüye bakar)"), (VIEW_W, "Üstten görünüm")):
            draw.rectangle([x, 0, x + VIEW_W, 30], fill=(0, 0, 0))
            draw.text((x + 10, 5), label, font=self._small, fill=(255, 255, 255))
        if self._alert and alert:
            draw.rectangle([0, VIEW_H - 64, 2 * VIEW_W, VIEW_H], fill=(200, 30, 30))
            draw.polygon([(16, VIEW_H - 14), (40, VIEW_H - 54), (64, VIEW_H - 14)], fill=(255, 255, 255))
            draw.text((36, VIEW_H - 44), "!", font=self._big, fill=(200, 30, 30))
            draw.text((80, VIEW_H - 50), self._alert[:105], font=self._big, fill=(255, 255, 255))
        top_y = VIEW_H + 10
        if self._status:
            width = draw.textlength(self._status, font=self._small)
            draw.text((2 * VIEW_W - width - 16, top_y + 6), self._status, font=self._small, fill=(150, 220, 150))
        draw.text((16, top_y), self._caption, font=self._big, fill=(255, 214, 102))
        for i, line in enumerate(self._lines):
            color = (140, 200, 255) if _STAGE.match(line.strip()) else (225, 225, 225)
            draw.text((16, top_y + 40 + i * 22), line[:150], font=self._small, fill=color)
        return cv2.cvtColor(np.asarray(canvas), cv2.COLOR_RGB2BGR)

    def _to_pixel(self, x: float, z: float) -> tuple[float, float]:
        cam = self._world.map_camera
        size = cam["orthographicSize"]
        return (VIEW_W / 2 + (x - cam["position"]["x"]) / size * VIEW_H / 2,
                VIEW_H / 2 - (z - cam["position"]["z"]) / size * VIEW_H / 2)

    def _draw_map(self, image: Image.Image) -> Image.Image:
        draw = ImageDraw.Draw(image)
        if len(self._trail) > 1:
            draw.line([self._to_pixel(x, z) for x, z in self._trail], fill=(40, 120, 255), width=4)
        if self._highlight and (pos := self._world.position_of(self._highlight)):
            u, v = self._to_pixel(*pos)
            draw.ellipse([u - 14, v - 14, u + 14, v + 14], outline=(255, 60, 60), width=4)
            draw.text((u + 16, v - 10), self._highlight, font=self._small, fill=(255, 60, 60),
                      stroke_width=2, stroke_fill=(255, 255, 255))
        x, z, yaw = self._world.agent_pose()
        u, v = self._to_pixel(x, z)
        tip = (u + 22 * np.sin(np.radians(yaw)), v - 22 * np.cos(np.radians(yaw)))
        draw.line([(u, v), tip], fill=(0, 60, 200), width=5)
        draw.ellipse([u - 10, v - 10, u + 10, v + 10], fill=(40, 120, 255), outline=(255, 255, 255), width=2)
        return image

    def _write(self, image: np.ndarray | None) -> None:
        if self._record is None or image is None:
            return
        if self._writer is None:
            self._record.parent.mkdir(parents=True, exist_ok=True)
            h, w = image.shape[:2]
            for codec in ("avc1", "mp4v"):
                writer = cv2.VideoWriter(str(self._record), cv2.VideoWriter_fourcc(*codec), FPS, (w, h))
                if writer.isOpened():
                    self._writer = writer
                    break
            if self._writer is None:
                raise RuntimeError(f"Video yazılamıyor: {self._record}")
            self._last_write = time.monotonic() - 1 / FPS
        now = time.monotonic()
        # Uzun LLM beklemeleri videoda en fazla 2 sn tutar
        for _ in range(min(int((now - self._last_write) * FPS), 2 * FPS)):
            self._writer.write(image)
        self._last_write += int((now - self._last_write) * FPS) / FPS
