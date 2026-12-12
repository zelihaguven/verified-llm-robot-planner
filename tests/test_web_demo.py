"""Tarayıcı demosu: sunucu, sayfa ve komut kuyruğu (AI2-THOR açılmaz, sahte dünya)."""
import json
import threading
import time
import urllib.error
import urllib.request

import numpy as np
import pytest

pytest.importorskip("cv2")  # demo yalnızca OpenCV ile; kurulu değilse atlanır

import main
from simulation.ai2thor import demo_view, web_demo


class FakeWorld:
    """Demo görüntüleyicinin dünyadan istedikleri: iki görüntü, robot konumu, üstten kamera."""
    def __init__(self):
        self.map_camera = {"orthographicSize": 3.0, "position": {"x": 0.0, "z": 0.0}}

    def enable_demo(self, on_frame) -> None:
        self.on_frame = on_frame

    def frames(self):
        image = np.zeros((480, 640, 3), dtype=np.uint8)
        return image, image

    def agent_pose(self):
        return 0.0, 0.0, 90.0

    def position_of(self, object_id):
        return None


@pytest.fixture
def viewer(monkeypatch):
    for name in ("STAGE_PAUSE", "LINE_PAUSE", "STEP_PAUSE", "WALK_PAUSE"):
        monkeypatch.setattr(demo_view, name, 0)
    v = web_demo.WebViewer(FakeWorld(), port=0, open_browser=False)
    yield v
    if v.is_open():
        v.close()


def get(viewer, path: str):
    with urllib.request.urlopen(viewer.url + path, timeout=5) as res:
        return res.status, res.headers.get("Content-Type"), res.read()


def post(viewer, text) -> tuple[int, dict]:
    request = urllib.request.Request(viewer.url + "/command", data=json.dumps({"text": text}).encode(),
                                     headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=5) as res:
            return res.status, json.loads(res.read())
    except urllib.error.HTTPError as err:
        return err.code, json.loads(err.read())


def test_page_and_state_are_served(viewer):
    status, content_type, body = get(viewer, "/")
    assert status == 200 and content_type.startswith("text/html") and "Çalıştır".encode() in body
    viewer.log("Komut: Elmayı buzdolabına koy\n[1] Plan (dil katmanı) - durum: ok")
    viewer.idle("komut bekleniyor", "Hazır", scene="FloorPlan1", mode="verified")
    state = json.loads(get(viewer, "/state")[2])
    assert state["scene"] == "FloorPlan1" and state["mode"] == "verified"
    assert state["lines"] == ["Komut: Elmayı buzdolabına koy", "[1] Plan (dil katmanı) - durum: ok"]


def test_command_from_page_reaches_ask_and_busy_rejects_another(viewer):
    answer = {}
    thread = threading.Thread(target=lambda: answer.update(line=viewer.ask("Komut")))
    thread.start()
    while viewer.snapshot()["busy"]:   # ask() komut beklemeye başlayınca busy False olur
        time.sleep(0.01)
    assert post(viewer, "  Elmayı   buzdolabına koy ") == (200, {"ok": True, "message": "Alındı"})
    thread.join(timeout=5)
    assert answer["line"] == "Elmayı buzdolabına koy"
    status, data = post(viewer, "Kitabı rafa koy")   # robot hâlâ çalışıyor
    assert status == 409 and not data["ok"]


def test_empty_or_bad_command_is_rejected(viewer):
    assert post(viewer, "   ")[0] == 409
    assert post(viewer, 42)[0] == 400


def test_safety_alert_and_unknown_path(viewer):
    viewer.log("   ⚠ GÜVENLİK UYARISI: Elektronik cihaz su kaynağına (lavabo, küvet) bırakılmaz.")
    state = viewer.snapshot()
    assert state["alert"].startswith("GÜVENLİK UYARISI") and "(!)" in state["lines"][-1]
    with pytest.raises(urllib.error.HTTPError):
        get(viewer, "/yok")


def test_close_stops_server(viewer):
    url = viewer.url
    viewer.close()
    assert not viewer.is_open() and viewer.ask("Komut") is None
    with pytest.raises(urllib.error.URLError):
        urllib.request.urlopen(url + "/state", timeout=2)


def test_interactive_session_driven_from_page(viewer, monkeypatch):
    # Sayfadaki düğme ve kutuların gönderdiği satırlar, sembolik dünyada uçtan uca çalışır.
    from simulation.symbolic.world import SymbolicWorld
    from src.common.llm_client import LLMClient

    lines = iter(["mod llm_only", "Kupayı getir", "çık"])
    monkeypatch.setattr(viewer, "ask", lambda label: next(lines))
    args = main.argparse.Namespace(scene="home_office", world="symbolic", mode="verified", no_vlm=False)
    assert main._interactive(args, SymbolicWorld("home_office"), viewer, LLMClient(mode="mock"),
                             viewer.log, ask=viewer.ask) == 0
    state = viewer.snapshot()
    assert state["mode"] == "llm_only" and state["caption"].startswith("Yürütülmedi, LLM soru soruyor")


def test_web_flag_needs_ai2thor_and_no_command():
    with pytest.raises(SystemExit):
        main.main(["--web"])                                   # symbolic
    with pytest.raises(SystemExit):
        main.main(["Kupayı getir", "--world", "ai2thor", "--web"])


def test_answered_command_has_short_caption(viewer):
    viewer.log('Komut: Kitabı rafa koy (Robot sordu: "Hangi rafa koyayım?" Kullanıcının cevabı: Shelf 1)')
    assert viewer.snapshot()["caption"] == "Komut: Kitabı rafa koy  →  cevap: Shelf 1"


def test_terminal_color_codes_are_removed_from_page_log(viewer):
    viewer.log("       [o] Adım 4. place target=GarbageCan [\x1b[32m✓\x1b[0m]")
    assert viewer.snapshot()["lines"][-1] == "       [o] Adım 4. place target=GarbageCan [✓]"
