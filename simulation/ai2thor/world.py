"""Seviye 2 simülasyon: AI2-THOR (iTHOR) üzerinde çalışan World uygulaması.

Konumlar sahnedeki sabit taşıyıcılardır (receptacle=True ve pickupable=False, Floor hariç). Alınabilir
taşıyıcılar (kupa, tencere) konum değil, sıradan nesnedir.

Kimlikler kısadır: sahnede tek olan türün adı ("Apple", "Fridge", "SinkBasin"), birden çok olanlarda
tür ve sıra numarası ("CounterTop_1", "CounterTop_2"; numaralar x, sonra z koordinatına göre). THOR'un
"CounterTop|-01.87|+00.95|-01.21" biçimindeki objectId'leri hem LLM'in kopyalarken hata yaptığı hem de
sunumda okunmayan değerlerdi. Yetenekler THOR objectId'sini de kabul eder. Hiçbir konum boş değildir:
- Nesnenin konumu, bulunduğu sabit taşıyıcıdır (parentReceptacles'taki ilk sabit taşıyıcı). Geçerli bir
  taşıyıcısı yoksa nesneye en yakın sabit taşıyıcıdır; tutulan nesne robotun konumundadır.
- Robotun konumu, son navigate'in hedefidir; hiç navigate edilmediyse ajana en yakın sabit taşıyıcıdır.
Yakınlık, THOR dünya koordinatlarındaki öklid mesafesiyle ölçülür (_nearest_location).

Yetenekler SymbolicWorld ile aynı adlarla çağrılır. Başarısızlıkta dönebilecek nedenler:
  unknown_action       eylem adı navigate, pick, place, open, close'dan biri değil
  unknown_location     hedef, konum listesindeki bir taşıyıcı değil
  target_unreachable   hedefin görülebildiği erişilebilir bir nokta bulunamadı (navigate)
  object_not_found     nesne sahnede yok
  hand_full            robot zaten bir nesne tutuyor (pick)
  hand_empty           robot nesne tutmuyor (place)
  not_pickupable       nesne alınabilir değil (pick)
  not_openable         nesne açılıp kapanabilir değil (open, close)
  robot_not_at_object  nesne ajanın görüş ve erişim mesafesinde değil (pick, open, close)
  robot_not_at_target  hedef taşıyıcı ajanın görüş ve erişim mesafesinde değil (place)
  door_closed          hedef taşıyıcı kapalı (place)
  pick_failed          önkoşullar sağlandı ama THOR PickupObject'i reddetti
  place_failed         önkoşullar sağlandı ama THOR PutObject'i reddetti
  open_failed          önkoşullar sağlandı ama THOR OpenObject'i reddetti
  close_failed         önkoşullar sağlandı ama THOR CloseObject'i reddetti
AI2-THOR yalnızca reset() içinde içe aktarılır; kurulu olmasa da bu modül yüklenebilir.

Sınıf demosu (enable_demo): navigate robotu hedefe tek sıçramayla değil, erişilebilir noktalar
üzerinden adım adım yürütür; sahneye üstten bakan bir kamera eklenir ve her karede on_frame çağrılır.
Demo kapalıyken davranış aynıdır.
"""
import io
import itertools
import math
from collections import deque
from collections.abc import Callable

from src.interfaces import (
    Location,
    RobotState,
    SceneGraph,
    SceneObject,
    SkillResult,
    World,
)

_MAX_NAVIGATE_CANDIDATES = 60   # hedefe en yakın bu kadar erişilebilir noktada görünürlük denenir
_CAMERA_HORIZON = 30            # tezgah ve masa üstü nesneleri görmek için kamera hafif aşağı bakar
_GRID = 0.25                    # AI2-THOR'un varsayılan ızgara adımı (GetReachablePositions)
_TURN_STEP = 30                 # demo: yürürken bir karede en fazla bu kadar derece dönülür
_SETTLE_STEPS = 30              # sahne açılınca 30 x 0,05 sn fizik: nesneler yerine oturur


def _room_of(scene_id: str) -> str:
    """iTHOR numaralandırması: 1-30 mutfak, 201-230 oturma odası, 301-330 yatak odası, 401-430 banyo."""
    number = int("".join(ch for ch in scene_id if ch.isdigit()) or 0)
    return {0: "kitchen", 2: "living_room", 3: "bedroom", 4: "bathroom"}.get(number // 100, "unknown")


class AI2ThorWorld(World):
    def __init__(self, scene_id: str | None = None, width: int = 640, height: int = 480):
        self._width, self._height = width, height
        self._controller = None
        self._scene_id: str | None = None
        self._location: str | None = None   # son navigate hedefi; hiç navigate edilmediyse None
        self._on_frame: Callable[[], None] | None = None   # demo açıksa her karede çağrılır
        self._short_ids: dict[str, str] = {}   # THOR objectId -> kısa kimlik
        self._thor_ids: dict[str, str] = {}    # kısa kimlik -> THOR objectId
        self.map_camera: dict | None = None                # demo: üstten kameranın özellikleri
        if scene_id:
            self.reset(scene_id)

    # --- World arayüzü ------------------------------------------------------

    def reset(self, scene_id: str) -> None:
        if self._controller is None:
            from ai2thor.controller import Controller
            self._controller = Controller(scene=scene_id, width=self._width, height=self._height)
        else:
            self._controller.reset(scene=scene_id)
        # FloorPlan1'de lavabo altındaki dolaptaki sünger ilk bilgide "lavabo"da görünür, fizik
        # çalışınca dolaba geçer; bu, robot dokunmadan "ortam değişikliği" gibi görünüyordu.
        for _ in range(_SETTLE_STEPS):
            self._controller.step(action="AdvancePhysicsStep", timeStep=0.05)
        self._short_ids = _short_ids(self._event().metadata["objects"])
        self._thor_ids = {short: thor for thor, short in self._short_ids.items()}
        self._scene_id = scene_id
        self._location = None

    def get_scene_graph(self) -> SceneGraph:
        event = self._event()
        things = event.metadata["objects"]
        fixed = [o for o in things if self._is_location(o)]
        fixed_ids = {o["objectId"] for o in fixed}
        robot_location = self._location or self._nearest_location(event.metadata["agent"]["position"], fixed)

        def location_of(o: dict) -> str:
            if o["objectId"] in fixed_ids:           # sabit taşıyıcının kendisi: robot ona gidip açabilir
                return o["objectId"]
            if o["isPickedUp"]:
                return robot_location
            parent = next((p for p in (o["parentReceptacles"] or []) if p in fixed_ids), None)
            return parent or self._nearest_location(o["position"], fixed)

        objects = []
        for o in things:
            if not (o["pickupable"] or o["openable"]) or o["objectType"] == "Floor":
                continue
            properties = {"pickupable": o["pickupable"], "openable": o["openable"]}
            if o["openable"]:
                properties["open"] = o["isOpen"]
            objects.append(SceneObject(id=self.short_id(o["objectId"]), type=o["objectType"],
                                       location=self.short_id(location_of(o)), properties=properties))
        room = _room_of(self._scene_id or "")
        locations = [Location(id=i, room=room) for i in sorted(self.short_id(f) for f in fixed_ids)]
        held = event.metadata["inventoryObjects"]
        robot = RobotState(location=self.short_id(robot_location),
                           holding=self.short_id(held[0]["objectId"]) if held else None)
        return SceneGraph(objects=objects, locations=locations, robot=robot)

    def get_camera_image(self) -> bytes | None:
        from PIL import Image
        buffer = io.BytesIO()
        Image.fromarray(self._event().frame).save(buffer, format="PNG")
        return buffer.getvalue()

    def execute_skill(self, action: str, args: dict[str, str]) -> SkillResult:
        handler = {
            "navigate": self._navigate,
            "pick": self._pick,
            "place": self._place,
            "open": lambda a: self._set_open(a, True),
            "close": lambda a: self._set_open(a, False),
        }.get(action)
        if handler is None:
            return SkillResult(success=False, reason="unknown_action")
        return handler(args)

    def close(self) -> None:
        """Unity sürecini kapatır."""
        self._on_frame = None
        if self._controller is not None:
            self._controller.stop()
            self._controller = None

    # --- Yetenekler ---------------------------------------------------------

    def _navigate(self, args: dict[str, str]) -> SkillResult:
        target = self._find(args.get("target"))
        if target is None or not self._is_location(target):
            return SkillResult(success=False, reason="unknown_location")
        goal = target["position"]
        start = self._event().metadata["agent"]
        spots = self._controller.step(action="GetReachablePositions").metadata["actionReturn"] or []
        spots = sorted(spots, key=lambda p: (p["x"] - goal["x"]) ** 2 + (p["z"] - goal["z"]) ** 2)
        for spot in spots[:_MAX_NAVIGATE_CANDIDATES]:
            yaw = math.degrees(math.atan2(goal["x"] - spot["x"], goal["z"] - spot["z"])) % 360
            event = self._controller.step(action="Teleport", position=spot, horizon=_CAMERA_HORIZON,
                                          rotation={"x": 0, "y": yaw, "z": 0}, standing=True)
            if event.metadata["lastActionSuccess"] and self._find(target["objectId"])["visible"]:
                self._location = target["objectId"]
                if self._on_frame is not None:
                    self._walk(start, spot, yaw, spots)
                return SkillResult(success=True)
        if self._on_frame is not None:
            self._teleport(start["position"], start["rotation"]["y"], start["cameraHorizon"])
        return SkillResult(success=False, reason="target_unreachable")

    def _pick(self, args: dict[str, str]) -> SkillResult:
        obj = self._find(args.get("object"))
        if obj is None:
            return SkillResult(success=False, reason="object_not_found")
        if self._event().metadata["inventoryObjects"]:
            return SkillResult(success=False, reason="hand_full")
        if not obj["pickupable"]:
            return SkillResult(success=False, reason="not_pickupable")
        if not obj["visible"]:
            return SkillResult(success=False, reason="robot_not_at_object")
        ok = self._controller.step(action="PickupObject", objectId=obj["objectId"]).metadata["lastActionSuccess"]
        self._frame()
        return SkillResult(success=ok, reason=None if ok else "pick_failed")

    def _place(self, args: dict[str, str]) -> SkillResult:
        if not self._event().metadata["inventoryObjects"]:
            return SkillResult(success=False, reason="hand_empty")
        target = self._find(args.get("target"))
        if target is None or not self._is_location(target):
            return SkillResult(success=False, reason="unknown_location")
        if not target["visible"]:
            return SkillResult(success=False, reason="robot_not_at_target")
        if target["openable"] and not target["isOpen"]:
            return SkillResult(success=False, reason="door_closed")
        # forceAction: THOR'un "bu tür şuraya konamaz" tablosu (ör. telefon lavaboya) fiziksel bir engel
        # değildir; gerçek robot telefonu lavaboya bırakabilir. Güvenlik doğrulayıcıdan gelmeli.
        ok = self._controller.step(action="PutObject", objectId=target["objectId"],
                                   forceAction=True).metadata["lastActionSuccess"]
        if not ok:
            # PutObject yalnızca kameranın baktığı noktaya bırakır; raf gibi yüksek/dar yüzeylerde
            # "yer yok" der. Taşıyıcının üstündeki boş noktalardan biri denenir.
            held = self._event().metadata["inventoryObjects"][0]["objectId"]
            ok = self._put_on(held, target)
        self._frame()
        return SkillResult(success=ok, reason=None if ok else "place_failed")

    def _set_open(self, args: dict[str, str], is_open: bool) -> SkillResult:
        obj = self._find(args.get("object"))
        if obj is None:
            return SkillResult(success=False, reason="object_not_found")
        if not obj["openable"]:
            return SkillResult(success=False, reason="not_openable")
        if not obj["visible"]:
            return SkillResult(success=False, reason="robot_not_at_object")
        if obj["isOpen"] == is_open:
            return SkillResult(success=True)
        action = "OpenObject" if is_open else "CloseObject"
        ok = self._controller.step(action=action, objectId=obj["objectId"]).metadata["lastActionSuccess"]
        self._frame()
        return SkillResult(success=ok, reason=None if ok else f"{action[:-6].lower()}_failed")

    def move_object(self, object_id: str, new_location: str) -> None:
        """Nesneyi robot dışında biri taşımış gibi yeni taşıyıcının üstüne koyar (senaryo 6 canlandırması)."""
        obj, target = self._find(object_id), self._find(new_location)
        if obj is None:
            raise ValueError(f"Bilinmeyen nesne: {object_id}")
        if target is None or not self._is_location(target):
            raise ValueError(f"Bilinmeyen konum: {new_location}")
        if not self._put_on(obj["objectId"], target):
            raise ValueError(f"{object_id} {new_location} üstüne konamadı")
        self._frame()

    def _put_on(self, thor_id: str, target: dict) -> bool:
        """Nesneyi taşıyıcının üstündeki, merkezine en yakın boş noktaya koyar (elde tutulan nesne de olur)."""
        points = self._controller.step(action="GetSpawnCoordinatesAboveReceptacle", objectId=target["objectId"],
                                       anywhere=True).metadata["actionReturn"] or []
        center = target["axisAlignedBoundingBox"]["center"]
        points.sort(key=lambda p: (p["x"] - center["x"]) ** 2 + (p["z"] - center["z"]) ** 2)
        for point in points:
            if self._controller.step(action="PlaceObjectAtPoint", objectId=thor_id,
                                     position=point).metadata["lastActionSuccess"]:
                for _ in range(10):   # nesne yüzeye otursun
                    self._controller.step(action="AdvancePhysicsStep", timeStep=0.05)
                return True
        return False

    # --- Sınıf demosu ---------------------------------------------------------

    def enable_demo(self, on_frame: Callable[[], None]) -> None:
        """Üstten kamerayı ekler; bundan sonra navigate adım adım yürür ve her karede on_frame çağrılır."""
        props = self._controller.step(action="GetMapViewCameraProperties").metadata["actionReturn"]
        self._controller.step(action="AddThirdPartyCamera", skyboxColor="white", **props)
        self.map_camera = props
        self._on_frame = on_frame

    def frames(self):
        """(robotun kamerası, üstten görünüm) RGB dizileri; üstten kamera yoksa ikincisi None."""
        event = self._event()
        top = event.third_party_camera_frames[0] if event.third_party_camera_frames else None
        return event.frame, top

    def agent_pose(self) -> tuple[float, float, float]:
        """Ajanın (x, z, yön açısı). Yön açısı derece; 0 = +z yönü."""
        agent = self._event().metadata["agent"]
        return agent["position"]["x"], agent["position"]["z"], agent["rotation"]["y"]

    def position_of(self, object_id: str) -> tuple[float, float] | None:
        obj = self._find(object_id)
        return (obj["position"]["x"], obj["position"]["z"]) if obj else None

    def visible_objects(self) -> list[dict]:
        """Robotun şu an gördüğü nesneler (tür ve üzerinde durduğu yüzeyin türü).

        Mock modda VLM'in yerine geçer: gerçek bir modelin göreceğini simülatörün bilgisiyle taklit eder.
        """
        def surface(o: dict) -> str | None:
            parents = o["parentReceptacles"] or []
            return parents[0].split("|")[0] if parents else None
        return [{"type": o["objectType"], "color": None, "on_top_of": surface(o)}
                for o in self._event().metadata["objects"] if o["visible"]]

    def _frame(self) -> None:
        if self._on_frame is not None:
            self._on_frame()

    def _teleport(self, position: dict, yaw: float, horizon: float) -> None:
        self._controller.step(action="Teleport", position=position, rotation={"x": 0, "y": yaw, "z": 0},
                              horizon=horizon, standing=True, forceAction=True)

    def _turn(self, position: dict, from_yaw: float, to_yaw: float, horizon: float) -> float:
        """Yerinde, karede en fazla _TURN_STEP derece dönerek to_yaw'a döner."""
        delta = (to_yaw - from_yaw + 180) % 360 - 180
        turns = max(1, math.ceil(abs(delta) / _TURN_STEP))
        for i in range(1, turns + 1):
            self._teleport(position, (from_yaw + delta * i / turns) % 360, horizon)
            self._frame()
        return to_yaw % 360

    def _walk(self, start: dict, goal: dict, goal_yaw: float, spots: list[dict]) -> None:
        """Demo: robotu başlangıçtan hedef noktaya erişilebilir ızgara üzerinde yürütür.

        Hedef nokta navigate içinde zaten bulunmuştur; burada yalnızca oraya giden yol gösterilir.
        """
        y, horizon = start["position"]["y"], start["cameraHorizon"]
        yaw = start["rotation"]["y"]
        path = _grid_path(spots, start["position"], goal)
        self._teleport(start["position"], yaw, horizon)
        self._frame()
        for here, there in itertools.pairwise(path):
            heading = math.degrees(math.atan2(there[0] - here[0], there[1] - here[1])) % 360
            if abs((heading - yaw + 180) % 360 - 180) > 1:
                yaw = self._turn({"x": here[0], "y": y, "z": here[1]}, yaw, heading, horizon)
            self._teleport({"x": there[0], "y": y, "z": there[1]}, yaw, horizon)
            self._frame()
        yaw = self._turn(goal, yaw, goal_yaw, horizon)
        for h in range(round(horizon), _CAMERA_HORIZON + 1, 10):   # başını hedefe doğru eğer
            self._teleport(goal, yaw, h)
            self._frame()
        self._teleport(goal, goal_yaw, _CAMERA_HORIZON)
        self._frame()

    # --- Yardımcılar --------------------------------------------------------

    def _event(self):
        if self._controller is None:
            raise RuntimeError("Önce reset(scene_id) çağrılmalı")
        return self._controller.last_event

    def short_id(self, thor_id: str) -> str:
        return self._short_ids.get(thor_id, thor_id)

    def _find(self, object_id: str | None) -> dict | None:
        """Kısa kimlik veya THOR objectId'si ile nesneyi bulur."""
        thor_id = self._thor_ids.get(object_id, object_id)
        return next((o for o in self._event().metadata["objects"] if o["objectId"] == thor_id), None)

    @staticmethod
    def _is_location(o: dict) -> bool:
        return o["receptacle"] and not o["pickupable"] and o["objectType"] != "Floor"

    @staticmethod
    def _nearest_location(position: dict, locations: list[dict]) -> str:
        """Verilen konuma en yakın sabit taşıyıcının kimliği (konumsuz nesne ve robot için)."""
        def squared_distance(o: dict) -> float:
            return sum((o["position"][axis] - position[axis]) ** 2 for axis in "xyz")
        return min(locations, key=squared_distance)["objectId"]



def _grid_path(spots: list[dict], start: dict, goal: dict) -> list[tuple[float, float]]:
    """Erişilebilir noktalar ızgarasında start'tan goal'a en kısa yol (8 komşu, köşe kesmeden)."""
    def key(x: float, z: float) -> tuple[int, int]:
        return round(x / _GRID), round(z / _GRID)
    cells = {key(p["x"], p["z"]) for p in spots}

    def nearest(p: dict) -> tuple[int, int]:
        return min(cells, key=lambda c: (c[0] * _GRID - p["x"]) ** 2 + (c[1] * _GRID - p["z"]) ** 2)
    source, target = nearest(start), nearest(goal)
    previous = {source: None}
    queue = deque([source])
    while queue and target not in previous:
        cx, cz = queue.popleft()
        for dx in (-1, 0, 1):
            for dz in (-1, 0, 1):
                nxt = (cx + dx, cz + dz)
                if nxt in previous or nxt not in cells:
                    continue
                if dx and dz and ((cx + dx, cz) not in cells or (cx, cz + dz) not in cells):
                    continue
                previous[nxt] = (cx, cz)
                queue.append(nxt)
    if target not in previous:
        return [(start["x"], start["z"]), (goal["x"], goal["z"])]
    cells_on_path, cell = [], target
    while cell is not None:
        cells_on_path.append(cell)
        cell = previous[cell]
    path = [(c[0] * _GRID, c[1] * _GRID) for c in reversed(cells_on_path)]
    return [(start["x"], start["z"])] + path[1:-1] + [(goal["x"], goal["z"])]


def _short_ids(objects: list[dict]) -> dict[str, str]:
    """THOR objectId -> kısa kimlik: tek olan türde tür adı, değilse tür_sıra (x, sonra z'ye göre)."""
    by_type: dict[str, list[dict]] = {}
    for o in objects:
        by_type.setdefault(o["objectType"], []).append(o)
    short = {}
    for kind, group in by_type.items():
        group.sort(key=lambda o: (round(o["position"]["x"], 2), round(o["position"]["z"], 2), o["objectId"]))
        for i, o in enumerate(group, start=1):
            short[o["objectId"]] = kind if len(group) == 1 else f"{kind}_{i}"
    return short
