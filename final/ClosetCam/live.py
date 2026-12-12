"""Closet door, live: a garment is carried in or out -> which way it went, registered / unregistered / unsure, when (track.py).
Any camera whose picture has the closet on its left or right edge and the user on the other, e.g. a laptop's own camera.
  python live.py --add 이름 앞.jpg 뒤.jpg 옆.jpg   register a garment (3 photos)
  python live.py --side right                      run with the laptop camera; the closet is on the right of the picture (q: quit)
  python live.py --url "http://fitmate-pi.local:8090/stream?key=..."   the Pi's door camera (pi/pi_stream.py), no camweb
  python live.py --state                           what is in the closet, what is out, and since when
  python live.py --resolve U2 이름|미등록            settle an unsure garment"""
import argparse, json, os, queue, shutil, struct, sys, threading, time, urllib.request
from datetime import datetime
from functools import lru_cache
from pathlib import Path
import cv2
import numpy as np
import db
import match
import pair
from track import NEW, REGISTERED, UNSURE, Track

ROOT = Path(__file__).resolve().parent
OUT, MINE, UPLOADS, HELD, POSE = ROOT / "doorcam", ROOT / "registered", ROOT / "uploads", ROOT / "models" / "held.pt", ROOT / "match" / "pose.pt"
NAMES = ("옷", "팔", "옷걸이")  # the 26's classes
EVENTS = ROOT / "events.jsonl"  # every call the camera makes, all sessions, for the other parts of Fitmate (camweb /api/events)
_events = threading.Lock()
if not HELD.exists():  # models/held.pt: this PC's own 26 (fine-tuned on its closet scenes, never on GitHub); else the public one
    HELD = ROOT / "match" / "held.pt"
VIEWS = ("front", "back", "side")
SEE_EVERY = .1     # s between looked-at frames
# ponytail: set on one 45 s video; check on the mounted camera
CONF = .35         # a held garment in one frame
STRONG = .7        # ...and at least one frame as sure as this
MIN_SEEN = 5       # frames
GAP = .7           # s without it: it has gone
GARMENT_SHARE = .5 # share of a move's crops the garment gate (match.is_garment) must pass, or it is dropped
MOVED = .12        # how far it must have gone (share of the frame) to count as in or out
LOWER = .6         # weight of up / down against towards / away from the closet: garments come in from below and leave downwards


def iou(a, b):
    i = max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))
    return i / ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - i + 1e-9)


def dist(a, b):
    return np.hypot((a[0] + a[2] - b[0] - b[2]) / 2, (a[1] + a[3] - b[1] - b[3]) / 2)


def best(k, n=5):
    """the clearest, fullest view in each fifth of the move"""
    good = lambda x: x[1] * min(1, (x[2][2] - x[2][0]) * (x[2][3] - x[2][1]) / .15) ** .5
    return [max(p, key=good)[3] for i in np.array_split(np.arange(len(k)), min(n, len(k))) if (p := [k[j] for j in i if k[j][3].size])]


class Still:
    """garment boxes that do not move: a TV or a picture the 26 takes for a garment (12-09: the dark TV left of the door,
    0.84-0.96, ~2000 frames in 15 min; a garment carried past it could be joined to its track). A box seen again where it
    first was (IoU >= same with that first box, not the last one: a slow garment drifts off it) for `after` s is furniture
    from then on, until it has not been seen for `forget` s. Seen without a break over `gap` s, or the time starts again: a
    garment taken out and put back past the same place 4 s later is not furniture (12-08 22:16). A garment held still that
    long drops out too and comes back the moment it moves. __call__(t, boxes [(conf, box)]) -> [True for each box that is still]"""

    def __init__(self, after=3., forget=20., same=.8, gap=1.5):
        self.after, self.forget, self.same, self.gap, self.kept = after, forget, same, gap, []  # [first box, since, last seen]

    def __call__(self, t, boxes):
        self.kept = [k for k in self.kept if t - k[2] < self.forget]
        out = []
        for _, b in boxes:
            k = max(self.kept, key=lambda k: iou(k[0], b), default=None)
            if k is None or iou(k[0], b) < self.same:
                self.kept.append([b, t, t])
                out.append(False)
            else:
                if t - k[2] > self.gap:
                    k[1] = t
                k[2] = t
                out.append(t - k[1] >= self.after)
        return out


class Events:
    """boxes of held garments, frame by frame -> finished moves (action, start, end, [crops])"""
    def __init__(self, side):
        self.sign, self.tracks = 1 if side == "right" else -1, []
        self.dt, self.last = SEE_EVERY, None  # s between the frames looked at, as they come (a slow CPU: ~0.4)

    def pace(self):
        """-> (GAP, MIN_SEEN) for the frames as they come: tuned at SEE_EVERY (10 a second), on a PC that looks at ~2.5 a
        second 5 frames is 2 s in view and 0.7 s is under two frames, so a garment taken out in a second was never a move
        (12-08 laptop: 0 of the session's moves; held to time, as at 10 a second: 6)"""
        return max(GAP, 3 * self.dt), max(2, min(MIN_SEEN, round(MIN_SEEN * SEE_EVERY / self.dt)))

    def reach(self):
        """how far a garment may be from its last box and still be that one: .3 of the frame at 10 a second (it moves
        ~.03 a frame); at ~0.4 s a frame a hand carrying it in goes ~.3 between looks (12-08: .28 -> .59 split one
        put-in into two short tracks, neither far enough to be a move)"""
        return min(.6, .3 * max(1, self.dt / .2))

    def step(self, t, boxes, bgr):
        """boxes: [(conf, (x0, y0, x1, y1) as a share of the frame)]"""
        if self.last is not None and 0 < t - self.last < 5:  # a pause (door shut, stream down) is not the pace
            self.dt += (t - self.last - self.dt) * .1
        self.last = t
        gap = self.pace()[0]
        done = [k for k in self.tracks if t - k[-1][0] > gap]
        self.tracks = [k for k in self.tracks if t - k[-1][0] <= gap]
        for conf, b in sorted((q for q in boxes if q[0] >= CONF), reverse=True):  # a weak box (worn clothes) on a track bends its path
            near = [k for k in self.tracks if k[-1][0] < t and (iou(k[-1][2], b) > .2 or dist(k[-1][2], b) < self.reach())]
            k = max(near, key=lambda k: iou(k[-1][2], b), default=None)
            if k is None:
                k = []
                self.tracks.append(k)
            h, w = bgr.shape[:2]
            x0, y0, x1, y1 = int(b[0] * w), int(b[1] * h), int(np.ceil(b[2] * w)), int(np.ceil(b[3] * h))
            k.append((t, conf, b, bgr[y0:y1, x0:x1].copy()))
            if len(k) > 300:  # ponytail: a garment in view for 30 s keeps only its first and last frames
                del k[10:110]
        return [m for k in done if (m := self.move(k))]

    def flush(self):
        done, self.tracks = self.tracks, []
        return [m for k in done if (m := self.move(k))]

    def move(self, k):
        if len(k) < self.pace()[1] or max(c for _, c, _, _ in k) < STRONG:
            return None
        n = max(2, len(k) // 10)  # where it was first and last, the surer boxes counting more
        a, z = (np.average([b for _, _, b, _ in q], 0, [c * c for _, c, _, _ in q]) for q in (k[:n], k[-n:]))
        towards = self.sign * ((z[0] + z[2]) - (a[0] + a[2])) / 2 - LOWER * (z[1] - a[1])
        if abs(towards) < MOVED:  # held up and put back, or nothing that moved
            return None
        return ("in" if towards > 0 else "out"), k[0][0], k[-1][0], best(k)


HEAD = b"SEQ1"  # a frame as the sender (camweb page now, the Pi later) sends it: HEAD, uint32 frame number, float64 ms taken, JPEG


def unpack(b):
    """-> (frame number or None, seconds taken or None, JPEG bytes); a bare JPEG (old page) has neither"""
    if b[:4] != HEAD or len(b) < 16:
        return None, None, b
    n, ms = struct.unpack("<Id", b[4:16])
    return n, ms / 1000, b[16:]


class Clock:
    """the sender's 'taken' times on this PC's clock: their spacing as taken, shifted by how far apart the clocks were at the
    first frame (a phone's clock can be seconds off). Never goes back. No sender time: the time it arrived."""
    def __init__(self):
        self.shift, self.last = None, 0.

    def __call__(self, sent, got):
        if sent is not None and self.shift is None:
            self.shift = got - sent
        t = got if sent is None else sent + self.shift
        self.last = t = max(t, self.last + 1e-3)
        return t


def imread(p):  # cv2.imread fails silently on Korean paths
    return cv2.imdecode(np.fromfile(str(p), np.uint8), cv2.IMREAD_COLOR)


def photos(d):
    """registration photos of one garment, front / back / side"""
    return [p for v in VIEWS for p in sorted(d.glob(f"{v}.*"))[:1]]


def stamp(t):
    return datetime.fromtimestamp(t).astimezone().isoformat(timespec="milliseconds")


def event(out, held, action, start, end, crop, e=None, **more):
    """one call as the other parts read it (README: 판정 로그). e: the move from Track.move (None: not a garment)"""
    v = {"time": stamp(end), "start": stamp(start), "session": Path(out).name, "model": Path(held).stem, "action": action,
         "result": "옷 아님", "garment": None, "db_id": None, "p": None, "candidates": [], "twin": None,
         "crop": served(out, crop), "compare": [], **more}
    if e:
        ids = db.ids()
        v.update(result=e["kind"], garment=e["item"], db_id=ids.get(e["item"]), p=e["p"], candidates=e["candidates"], twin=e["twin"],
                 compare=[{**x, "db_ids": [ids.get(k) for k in x["alike"]]} for x in e.get("compare", [])])
    return log(v)


def served(out, crop):
    """a crop's path as /api/crop takes it"""
    c = Path(out) / crop
    return (c.relative_to(ROOT) if c.is_relative_to(ROOT) else c).as_posix()


def log(v):
    """-> events.jsonl (camweb /api/events)"""
    with _events, EVENTS.open("a", encoding="utf-8") as f:
        f.write(json.dumps(v, ensure_ascii=False) + "\n")
    return v


def garments(cid=None):
    """{key: folder}: registered here with --add, the user's garments in the team DB (db.py, last pull) and the garments of one
    closet of the Fitmate server"""
    g = {d.name: d for d in sorted(MINE.glob("*")) if d.is_dir() and photos(d)}
    g.update({k: d for k, d in db.garments(g).items() if photos(d)})
    for m in sorted(UPLOADS.glob("*/*/meta.json")) if cid else []:
        meta = json.loads(m.read_text(encoding="utf-8"))
        if meta.get("closet") == cid and meta.get("in_closet"):
            g[f"{m.parent.parent.name}/{m.parent.name}"] = m.parent
    return g


def inside(cid=None):
    """{key: in the closet} where the team DB's garments start (its storage_location); the others start in the closet"""
    g, i = garments(cid), db.ids()
    return {k: v for k, v in db.inside().items() if g.get(k) == db.CACHE / i[k]}  # not a local garment of the same name


REG_BG = {"rembg": ("emb", "cut_out"), "seg": ("emb_seg", "seg_out")}  # how the registration photos lose their background


def registered(cid=None, bg="rembg"):
    """{key: embeddings of its photos}; kept in doorcam/emb (emb_seg for bg="seg") until a photo changes"""
    out, (folder, cut) = {}, REG_BG[bg]
    for key, d in garments(cid).items():
        ps, f = photos(d), OUT / folder / (key.replace("/", "__") + ".npz")
        if not f.exists() or f.stat().st_mtime < max(p.stat().st_mtime for p in [*ps, *(match.W / f"match_{m}.pt" for m in match.MODELS)]):  # new photos or a new matcher
            print(f"등록 사진 읽는 중: {key} ({len(ps)}장)", flush=True)
            f.parent.mkdir(parents=True, exist_ok=True)
            np.savez(f, *match.embed([getattr(match, cut)(imread(p)) for p in ps]))
        with np.load(f) as z:
            out[key] = [z[k] for k in z.files]
    return out


def refresh(t, cid=None, bg="rembg"):
    """the team DB's garments as they are now, before a move is compared (12-09: a garment registered on the tablet page
    stayed unknown until live.py started again). Nothing changed: one REST call (db.pull fetches only new or changed photos);
    a new garment's photos are embedded once (registered(), kept in doorcam/emb). Garments already known keep their in/out as
    the move log says (live.py writes it to the DB itself); a new one starts as the DB says. DB off or unreachable: the list
    as it was. -> (keys added, keys gone)"""
    if not db.on():
        return set(), set()
    try:
        db.pull([d.name for d in MINE.glob("*")])
    except Exception as x:  # the cache stays as it was
        print("DB 다시 받기 실패, 지금 목록으로 판정:", type(x).__name__, str(x)[:120], flush=True)
        return set(), set()
    now, known = registered(cid, bg), set(t.registered)
    added, gone = now.keys() - known, t.registered.keys() - now.keys()
    t.registered = now  # a photo changed in the DB: its embeddings too
    if added or gone:
        t.same0, t.inside0 = match.twins(now), inside(cid)
        print(f"DB 옷 바뀜: 새로 {', '.join(sorted(added)) or '-'} / 빠짐 {', '.join(sorted(gone)) or '-'} (지금 {len(now)}벌)", flush=True)
    told = claimed(t)
    if told:
        late(t, told, [])
    if added := added - {k for _, k, _ in told}:
        late(t, *t.recheck(added, time.time() - RECHECK))
    return now.keys() - known, gone


def claimed(t):
    """in the site's list the user said which registered garment an unregistered one is, or registered it, maybe days after it
    was carried in (recheck only looks back RECHECK, and only at new garments): <out>/claims.jsonl {"garment": "U1", "db_id"}, written by the site (ClosetVoice/hub.py) -> that U is that garment,
    settled once. A garment not pulled yet waits for the next time. -> [(item, key, 1.)] for late()"""
    f, key, told = t.out / "claims.jsonl", {i: k for k, i in db.ids().items()}, []
    open_ = {e["item"] for e in t.log if e.get("new")} - {e["resolve"] for e in t.log if "resolve" in e}
    for l in f.read_text(encoding="utf-8").splitlines() if f.exists() else []:
        v = json.loads(l)
        if v["garment"] in open_ and key.get(v["db_id"]) in t.registered:
            t.resolve(v["garment"], key[v["db_id"]])
            open_.discard(v["garment"])
            told.append((v["garment"], key[v["db_id"]], 1.))
    return told


RECHECK = 30 * 60  # s: unregistered moves this recent are compared again with a garment that has just appeared in the DB
REFRESH = 60.  # s: the DB is looked at this often between moves too, so a late registration settles without the next move


def slot_of(out, item):
    """the rail slot pairs.jsonl last hung `item` on, None if it was not paired or was taken out after"""
    f, slot = Path(out) / "pairs.jsonl", None
    for l in f.read_text(encoding="utf-8").splitlines() if f.exists() else []:
        v = json.loads(l)
        if v.get("garment") == item:
            slot = v.get("slot") if v.get("action") == "in" else None
    return slot


def late(t, sure, maybe):
    """Track.recheck's results -> the screen, events.jsonl and the DB: an unregistered garment that turned out to be one just
    registered gets that garment's in/out (its last move) and slot (pairs.jsonl) written as if it had been known then"""
    for item, key, p in sure:
        e = next(e for e in t.moves()[::-1] if e["item"] == key)
        slot = slot_of(t.out, item) if e["action"] == "in" else None
        print(f"정정: {item} → {key} ({p:.2f}, 나중에 등록된 옷) · {'입고' if e['action'] == 'in' else '출고'}"
              + (f" · {9 - int(slot)}번 칸" if slot else ""), flush=True)
        cols = []
        if db.on():
            try:
                cols = db.push(e) + (db.place(key, slot) if slot else [])
            except Exception as x:  # it is in track.jsonl anyway
                print("DB 기록 실패:", type(x).__name__, x, flush=True)
        log({"time": stamp(time.time()), "type": "정정", "was": item, "result": REGISTERED, "garment": key, "db_id": db.ids().get(key),
             "p": p, "action": e["action"], "move_time": e["to"], "slot": slot, "crop": served(t.out, e["crop"]) if e.get("crop") else None, "db": cols})
    for item, keys in maybe:
        print(f"정정: {item} 는 {', '.join(keys)} 일 수 있음 (나중에 등록된 옷)", flush=True)
        log({"time": stamp(time.time()), "type": "정정", "was": item, "result": UNSURE, "garment": item, "candidates": keys,
             "db_ids": [db.ids().get(k) for k in keys]})


def add(name, files):
    ims = [imread(f) for f in files if Path(f).exists()]
    if len(ims) != 3 or any(i is None for i in ims):
        raise SystemExit("사진 3장(앞, 뒤, 옆)을 읽을 수 없습니다: " + " ".join(files))
    if not name.strip() or any(c in name for c in '\\/:*?"<>|.') or (name[0] == "U" and name[1:].isdigit()) or name == NEW:
        raise SystemExit("쓸 수 없는 이름입니다: " + name)
    d = MINE / name
    if d.exists():
        raise SystemExit("이미 등록된 이름입니다: " + name)
    d.mkdir(parents=True)
    for v, f in zip(VIEWS, files):
        shutil.copy(f, d / (v + Path(f).suffix.lower()))
    for p in photos(d):  # newer than any embedding kept under the same name
        p.touch()
    registered()
    print("등록 완료:", name)


@lru_cache(None)
def yolo(f=None):
    from ultralytics import YOLO
    return YOLO(str(f or HELD))


OV = ROOT / "models" / "openvino"  # OpenVINO copies of held/pose, one per input shape (made on this PC, never on GitHub)


def shape(h, w, size, stride=32):
    """the input ultralytics gives an h x w frame at imgsz `size` (letterbox, sides rounded up to the stride): 720p -> 384x640"""
    r = size / max(h, w)
    return tuple(int(-(-round(v * r) // stride) * stride) for v in (h, w))


@lru_cache(None)
def fast(f, hw):
    """f (a .pt) -> (its OpenVINO copy for input hw, device), made the first time it is asked for (~5 s), or None: the .pt
    then (FITMATE_OV=0, no openvino, or it failed). 12-08, i5-10210U, 720p: held 163 ms (torch) -> 50 ms on the CPU's own
    Intel GPU (143 on its CPU), pose 100 -> 37, the same boxes. FITMATE_OV=cpu: not the GPU. The GPU compiles each one the
    first time (~40 s), then reads it from models/openvino/cache (~4 s)"""
    want = os.environ.get("FITMATE_OV", "")
    if want == "0":
        return None
    try:
        import openvino
        from ultralytics import YOLO
        f, d = Path(f), OV / f"{hw[0]}x{hw[1]}"
        m = d / f"{f.stem}_openvino_model"
        if not (m / "metadata.yaml").exists() or (m / "metadata.yaml").stat().st_mtime < f.stat().st_mtime:  # none yet, or a newer .pt
            print(f"OpenVINO로 바꾸는 중: {f.name} ({hw[0]}x{hw[1]})", flush=True)
            d.mkdir(parents=True, exist_ok=True)
            shutil.copy(f, d / f.name)  # export writes next to the weights: here, not in match/
            YOLO(str(d / f.name)).export(format="openvino", imgsz=list(hw), verbose=False)
            (d / f.name).unlink()
        if not getattr(openvino.Core, "cached", False):  # ultralytics compiles without OpenVINO's cache: ~40 s a model on the
            init = openvino.Core.__init__                  # Intel GPU at every start; with it ~4 s after the first time

            def cached(self, *a, **k):
                init(self, *a, **k)
                self.set_property({"CACHE_DIR": str(OV / "cache")})
            openvino.Core.__init__, openvino.Core.cached = cached, True
        c = openvino.Core()  # OpenVINO also lists an AMD card as "GPU", and crashes the process on it (12-11, RX 500 series)
        intel = any(d.startswith("GPU") and "Intel" in c.get_property(d, "FULL_DEVICE_NAME") for d in c.available_devices)
        dev = "xpu" if want != "cpu" and intel else "cpu"  # ultralytics: xpu = Intel GPU
        y = YOLO(str(m), task=yolo(f).task)
        y(np.zeros((*hw, 3), np.uint8), imgsz=list(hw), verbose=False, device=dev)  # the GPU compiles it now, not mid-move
        print(f"OpenVINO 사용: {f.name} {hw[0]}x{hw[1]} {dev}", flush=True)
        return y, dev
    except Exception as e:
        print(f"OpenVINO 안 씀 ({f.name}은 .pt로):", type(e).__name__, str(e)[:200], flush=True)
        return None


def detect(f, bgr, size, conf):
    """yolo(f) on one frame, through its OpenVINO copy when there is one"""
    hw = shape(*bgr.shape[:2], size)
    o = fast(str(f), hw)
    if o is None:
        return yolo(f)(bgr, imgsz=size, conf=conf, verbose=False)[0]
    return o[0](bgr, imgsz=list(hw), conf=conf, verbose=False, device=o[1])[0]


def is_person(b, faces):
    """a box around a face is the user, not a garment; a wide one may be a garment held up beside the face.
    faces: per person, the (x, y) of the nose, eyes and ears that were seen"""
    return b[2] - b[0] < .6 and any(sum(b[0] <= x <= b[2] and b[1] <= y <= b[3] for x, y in f) >= 2 for f in faces)


SEEING = threading.Lock()  # ponytail: one frame at a time for every viewer of camweb.py; a GPU or a second process if it lags


def see(bgr, size, held=None):
    """-> [(class, conf, box as a share of the frame)]; classes 0 held garment, 1 arm, 2 hanger"""
    with SEEING:
        return _see(bgr, size, held)


def _see(bgr, size, held):
    h, w = bgr.shape[:2]
    b = detect(held or HELD, bgr, size, .2).boxes
    out = [(int(c), float(s), (x[0] / w, x[1] / h, x[2] / w, x[3] / h)) for c, s, x in zip(b.cls, b.conf, b.xyxy.tolist())]
    if any(c == 0 for c, _, _ in out):
        r = detect(POSE, bgr, 640, .25)
        faces = [[(x / w, y / h) for (x, y), k in zip(xy[:5], cf[:5]) if k > .5] for xy, cf in zip(r.keypoints.xy.tolist(), r.keypoints.conf.tolist())] if len(r.boxes) else []
        out = [d for d in out if d[0] != 0 or not is_person(d[2], faces)]
    return out


class Camera(threading.Thread):
    """the newest frame only, so that a slow detector never lags behind. index: a camera number, or a stream address
    (http://.../stream from pi/pi_stream.py): that one is dialed again when it drops (Wi-Fi), not given up"""
    def __init__(self, index, size=(1280, 720)):
        super().__init__(daemon=True)
        self.url = index if isinstance(index, str) else None
        if self.url:
            self.cap = cv2.VideoCapture(self.url)
            if not self.cap.read()[0]:
                raise SystemExit(f"스트림을 열 수 없습니다: {self.url.split('?')[0]} (파이에서 pi_stream.py가 도는지, 주소·key 확인)")
            print(f"스트림: {self.url.split('?')[0]}", flush=True)
        for i in [] if self.url else [index] + [j for j in range(4) if j != index]:
            self.cap = cv2.VideoCapture(i, cv2.CAP_DSHOW if sys.platform == "win32" else cv2.CAP_ANY)
            self.cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
            self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, size[0])
            self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, size[1])
            if self.cap.isOpened() and self.cap.read()[0]:
                print(f"카메라 {i}번: {int(self.cap.get(3))}x{int(self.cap.get(4))}", flush=True)
                break
            self.cap.release()
        else:
            if not self.url:
                raise SystemExit("카메라를 열 수 없습니다. 다른 프로그램(줌 등)이 쓰고 있지 않은지, Windows 설정 > 개인 정보 > 카메라가 켜져 있는지 확인하세요.")
        self.now, self.stop = None, False
        self.start()

    def run(self):
        while not self.stop:
            ok, f = self.cap.read()
            if not ok and self.url:  # the Pi's stream dropped: dial it again every 2 s, the run goes on
                print(f"{time.strftime('%H:%M:%S')} 스트림 끊김, 다시 연결 중", flush=True)
                self.cap.release()
                time.sleep(2)
                self.cap = cv2.VideoCapture(self.url)
                continue
            if not ok:
                self.now = ()  # unplugged
                break
            self.now = (time.time(), f)
        self.cap.release()

    def frames(self):
        last = 0
        try:
            while True:
                now = self.now
                if now == ():
                    raise RuntimeError("카메라 연결이 끊겼습니다.")
                if now is None or now[0] - last < SEE_EVERY:
                    time.sleep(.005)
                    continue
                last = now[0]
                yield now
        finally:
            self.stop = True
            self.join(2)


def inside_camera(url, p, said, stop, seen=None):
    """the Pi's inside camera (pi/pi_stream.py /incam: hangers on/off rail slots 1-8) -> p (pair.Pair), each event's time
    turned into this PC's clock (the Pi says its own time with every answer); every second p settles -> said(move, hanger).
    Its photo 3 s after the door shut -> seen(jpg, time, name)"""
    after, off, down = None, None, False
    while not stop.wait(1):
        try:
            t0 = time.time()
            with urllib.request.urlopen(f"{url}&after={after if after is not None else 1e12}", timeout=5) as r:
                d = json.load(r)
            t1 = time.time()
            if off is None:
                print(f"내부 카메라 연결 (파이 시계 {(t0 + t1) / 2 - d['now']:+.2f}초 차이 맞춤)", flush=True)
            off = (t0 + t1) / 2 - d["now"]  # this PC's clock minus the Pi's
            if after is None:
                after = d["now"]  # from now on: a hanger from before this run has no move here to pair with
            for e in d["events"]:
                if e["dir"] != "snap":
                    p.hanger(e["t"] + off, e["slot"], e["dir"], e.get("state"), e.get("was"))
                elif seen:
                    with urllib.request.urlopen(url.replace("/incam?", "/incam/snap?", 1) + f"&name={e['photo']}", timeout=10) as r:
                        jpg = r.read()
                    try:
                        seen(jpg, e["t"] + off, e["photo"])
                    except Exception as x:  # the photo is kept; the pairing goes on
                        print("옷장 사진 분석 실패:", type(x).__name__, x, flush=True)
                after = max(after, e["t"])
            if down:
                print(f"{time.strftime('%H:%M:%S')} 내부 카메라 다시 연결", flush=True)
            down = False
        except (OSError, ValueError, KeyError) as x:  # Wi-Fi, the Pi restarting: what it saw meanwhile comes with the next answer
            if not down:
                print(f"{time.strftime('%H:%M:%S')} 내부 카메라 연결 끊김({type(x).__name__}), 다시 시도 중", flush=True)
            down = True
        try:
            said(*p.settle(time.time()))
        except Exception as x:  # one bad event must not end the pairing for the rest of the run
            print("짝맞추기 실패:", type(x).__name__, x, flush=True)


RAIL = ROOT / "models" / "incam"  # the inside camera's models and slots, as on the Pi (README: 내부 카메라 사진)
RAIL_SAY = {"with_clothes": "옷", "empty_hanger": "빈 옷걸이", "no_hook_detected": "없음", "unknown": "?"}


@lru_cache(1)
def rail_models():
    """-> look(frame): [{"slot_id", "state", "score", "reason"}] for slots 1-8, jy_incam's models (check_hanger_state.py)"""
    from contextlib import redirect_stdout
    sys.path.insert(0, str(RAIL))
    from hanger_runtime import HangerModels, analyze_slots, read_config, read_model_options
    with redirect_stdout(sys.stderr):
        m = HangerModels(**read_model_options(read_config(RAIL / "hanger_pi.json"), RAIL))
    return lambda f: analyze_slots(m, f)[0]


def rail(out, look=None):
    """-> seen(jpg, t, name): the inside camera's photo after the door shut -> <out>/snap/, all 8 slots -> events.jsonl"""
    def seen(jpg, t, name):
        d = Path(out) / "snap"
        d.mkdir(parents=True, exist_ok=True)
        (d / name).write_bytes(jpg)
        slots = (look or rail_models())(cv2.imdecode(np.frombuffer(jpg, np.uint8), cv2.IMREAD_COLOR))
        print(f"옷장 사진 {time.strftime('%H:%M:%S', time.localtime(t))}: "
              + ", ".join(f"{x['slot_id']} {RAIL_SAY.get(x['state'], x['state'])}" for x in slots), flush=True)
        return log({"time": stamp(time.time()), "type": "칸 전체", "photo_time": stamp(t), "photo": served(out, f"snap/{name}"),
                    "slots": slots})
    return seen


def paired(out, real=lambda item: item, last=lambda item: None):
    """-> said(done, gone): prints pair.Pair's results, keeps them in <out>/pairs.jsonl, a hung DB garment's slot -> the DB.
    real: Track.real, for a U settled as a garment registered later (recheck) before its pairing came. last: Track.last, the
    end of the garment's newest move: taken out again before this 입고 was paired, its slot must not go over the 출고's null"""
    word = {"in": "입고", "out": "출고"}

    def said(done, gone):
        for m, h in done:
            if real(m["item"]) != m["item"]:
                m = {**m, "item": real(m["item"]), "kind": REGISTERED}
            ref = m["end"] if m["action"] == "in" else m["start"]
            if h:
                print(f"짝: {word[m['action']]} · {m['item']} ↔ {9 - h['slot']}번 칸 ({h['t'] - ref:+.0f}초)", flush=True)
            else:
                print(f"짝 없음: {word[m['action']]} · {m['item']} ({'옷이 걸린' if m['action'] == 'in' else '옷이 빠진'} 칸 없음)", flush=True)
            v = {"time": stamp(ref), "action": m["action"], "result": m.get("kind"), "garment": m["item"], "crop": m["crop"],
                 "slot": h and h["slot"], "hanger_time": h and stamp(h["t"]), "hanger_state": h and h["state"], "db": []}
            if h and m["action"] == "in" and last(m["item"]) in (None, m["end"]) and db.on():
                try:
                    v["db"] = db.place(m["item"], h["slot"])
                except Exception as x:  # it is in pairs.jsonl anyway
                    print("DB 칸 기록 실패:", type(x).__name__, x, flush=True)
            with (Path(out) / "pairs.jsonl").open("a", encoding="utf-8") as f:
                f.write(json.dumps(v, ensure_ascii=False) + "\n")
            # "time" = now, not the move's: a client polling /api/events?since= has passed the move's time already
            log({**v, "time": stamp(time.time()), "type": "칸", "move_time": v["time"], "db_id": db.ids().get(m["item"]),
                 "crop": served(out, m["crop"])})
        for h in gone:
            print(f"옷걸이만: {9 - h['slot']}번 칸 {pair.SAY[h['dir']]} {time.strftime('%H:%M:%S', time.localtime(h['t']))}"
                  f" ({h['state']}, 문 카메라 판정 없음)", flush=True)
            log({"time": stamp(time.time()), "type": "칸", "move_time": None, "action": "in" if h["dir"] in ("in", "on") else "out",
                 "result": None, "garment": None, "db_id": None, "crop": None, "slot": h["slot"], "hanger_time": stamp(h["t"]),
                 "hanger_state": h["state"], "db": []})
    return said


def video(path):
    """a recorded file as if it had just been live, by each frame's own time in the file (a browser's webm says 1000 fps)"""
    cap, last, t0 = cv2.VideoCapture(str(path)), -9, time.time()
    while True:
        ok, f = cap.read()
        if not ok:
            return
        s = cap.get(cv2.CAP_PROP_POS_MSEC) / 1000
        if s - last >= SEE_EVERY - 1e-6:
            last = s
            yield t0 + s, f


@lru_cache(None)
def font(px):
    from PIL import ImageFont
    for f in ("malgun.ttf", "AppleGothic.ttf", "NanumGothic.ttf"):
        try:
            return ImageFont.truetype(f, px)
        except OSError:
            pass
    return ImageFont.load_default(px)


def draw(bgr, dets, lines):
    from PIL import Image, ImageDraw
    im = cv2.resize(bgr, (960, round(960 * bgr.shape[0] / bgr.shape[1])))
    h, w = im.shape[:2]
    for c, s, b in dets:
        if s >= CONF:
            cv2.rectangle(im, (int(b[0] * w), int(b[1] * h)), (int(b[2] * w), int(b[3] * h)), ((0, 200, 0), (255, 120, 0), (0, 0, 255))[c], 2)
    im = Image.fromarray(im[..., ::-1])
    d = ImageDraw.Draw(im)
    for i, l in enumerate(lines):
        d.text((10, 8 + 26 * i), l, font=font(20), fill="white", stroke_width=2, stroke_fill="black")
    return np.array(im)[..., ::-1]


def who(e):
    return {REGISTERED: e["item"], NEW: e["item"], UNSURE: f"{e['item']} ({', '.join(e['candidates'])} 일 수 있음)"}[e["kind"]]


def line(e):
    """one move for the screen and the log"""
    return f"{e['to'][11:19]} {'입고' if e['action'] == 'in' else '출고'} · {e['kind']} · {who(e)} · {e['p']:.2f}{' · ' + e['twin'] + '와 같은 옷 한 벌 더' if e['twin'] else ''}"


def run(frames, side, cid=None, size=640, window=True, out=OUT, wait=False, closet=None, held=None, on_frame=None, on_move=None, cut=False, reg_bg="rembg",
        camera="door", incam=None):
    """frames: (unix time, bgr) or (unix time, bgr, frame number from the sender; else counted here). wait: finish each comparison before the next frame (recorded files).
    cut: take the background off the crops too (rembg), as off the registration photos. Off by default: on the door test it
    called more unregistered garments registered (8 -> 20 of 320; README: 조각 전처리와 비교).
    reg_bg: how the registration photos lose their background, "rembg" or "seg" (YOLOE mask, as the team's registration step)
    held: which 26. on_frame(dets, lines, judging): after every frame; on_move(action, start, end): when a move is found (camweb.py)
    incam: the Pi's /incam address: each move is paired with the inside camera's hanger on its rail slot (pair.py)"""
    held = Path(held or HELD)  # read HELD now, not at import: tests swap live.HELD
    for f in (held, POSE, *(match.W / f"match_{m}.pt" for m in match.MODELS), match.W / "decider.npz"):
        if not f.exists() or f.stat().st_size < 10_000:  # a Git LFS pointer, not the file
            raise SystemExit(f"모델 파일이 없습니다: {f.name}  ->  git lfs install 후 git lfs pull 을 실행하세요.")
    print("모델 여는 중...", flush=True)
    for f, at in ((held, size), (POSE, 640)):  # load now, not at the first garment (720p: the door cameras' frames)
        detect(f, np.zeros((720, 1280, 3), np.uint8), at, .2)
    match.nets()
    if db.on() and closet is None:
        try:
            print(f"DB에서 옷 {db.pull([d.name for d in MINE.glob('*')])}벌 받음", flush=True)
        except Exception as x:  # no network: the last pull is used
            print("DB 연결 실패, 마지막으로 받은 목록을 씀:", type(x).__name__, x, flush=True)
    mine = registered(cid, reg_bg) if closet is None else closet
    t = Track(mine, out, match.decide, match.MARGIN, match.twins(mine), inside(cid) if closet is None else None)
    print(f"등록된 옷 {len(t.registered)}벌. 시작합니다.", flush=True)
    hang, said, quit_ = (pair.Pair(), paired(out, t.real, t.last), threading.Event()) if incam else (None, None, None)
    busy = threading.Lock()  # Track is changed by the judging thread and by the DB check between moves
    ev, still, todo, lines = Events(side), Still(), queue.Queue(), [f"등록 {len(t.registered)}벌 · 옷장은 {'오른쪽' if side == 'right' else '왼쪽'} · q: 종료"]

    def judge():
        while (job := todo.get()) is not None:
            action, start, end, crops, seqs = job  # seqs: camera, start_seq, end_seq, gap (frames lost within the move)
            try:
                if cut:
                    crops = [match.cut_out(c) for c in crops]
                name = f"track/{time.strftime('%Y%m%d-%H%M%S', time.localtime(end))}-{int(end % 1 * 1000):03d}.jpg"
                (Path(out) / "track").mkdir(parents=True, exist_ok=True)
                (Path(out) / name).write_bytes(cv2.imencode(".jpg", np.hstack([match.square(c) for c in crops]))[1].tobytes())
                frames = match.embed(crops)
                ok = match.is_garment(frames) >= .5
                if ok.mean() < GARMENT_SHARE:
                    print(f"옷이 아니어서 버림: {name} ({ok.sum()}/{len(ok)}장)", flush=True)
                    event(out, held, action, start, end, name, garment_frames=f"{ok.sum()}/{len(ok)}", cut=cut, reg_bg=reg_bg, **seqs)
                    continue
                with busy:
                    if closet is None:  # garments registered since the start (the tablet page, the app) count from this move on
                        refresh(t, cid, reg_bg)
                    e = t.move(action, [x[ok] for x in frames], start, end, crop=name)
                if e is None:  # the same garment going the same way again: still that move
                    continue
                print(line(e), flush=True)
                event(out, held, action, start, end, name, e, cut=cut, reg_bg=reg_bg, **seqs)
                if hang:
                    hang.move(action, start, end, item=e["item"], kind=e["kind"], crop=name)
                if db.on():
                    try:
                        db.push(e)
                    except Exception as x:  # the move is in track.jsonl anyway
                        print("DB 기록 실패:", type(x).__name__, x, flush=True)
                lines[1:] = [line(e)] + lines[1:6]
            except Exception as x:  # one bad move must not end the watch
                print("판정 실패:", type(x).__name__, x, flush=True)
            finally:
                if hang:  # not a garment, the same move again, or failed: no longer waited for (judged: already filled in)
                    hang.drop(action, start, end)
                todo.task_done()

    def check():  # between moves: a garment registered late settles the U it was called without waiting for the next move
        while not stop.wait(REFRESH):
            try:
                with busy:
                    refresh(t, cid, reg_bg)
            except Exception as x:
                print("DB 확인 실패:", type(x).__name__, x, flush=True)

    w = threading.Thread(target=judge, daemon=True)
    w.start()
    stop = threading.Event()
    if closet is None and db.on():
        threading.Thread(target=check, daemon=True).start()
    if incam:
        Path(out).mkdir(parents=True, exist_ok=True)
        ins = threading.Thread(target=inside_camera, args=(incam, hang, said, quit_, rail(out)), daemon=True)
        ins.start()
    Path(out).mkdir(parents=True, exist_ok=True)
    boxes = (Path(out) / "dets.jsonl").open("a", encoding="utf-8")  # every frame's boxes, for the other parts (camweb /api/detections)
    seq_at, gaps, last = {}, [], 0  # the frame number at each time looked at; numbers that never came (lost on the way)

    def numbered(m):  # a move with the frame numbers it began and ended on, as the matching server orders them
        a, z = seq_at.get(m[1]), seq_at.get(m[2])
        return (*m, {"camera": camera, "start_seq": a, "end_seq": z, "gap": None if a is None or z is None else any(x <= z and y >= a for x, y in gaps)})

    try:
        for f in frames:
            now, bgr = f[:2]
            n = f[2] if len(f) > 2 and f[2] is not None else last + 1
            lost = n - last - 1 if last else 0
            if lost > 0:
                gaps.append((last + 1, n - 1))
            last, seq_at[now] = n, n
            if len(seq_at) > 3000:  # a track keeps at most 300 frames (Events): plenty
                del seq_at[next(iter(seq_at))]
            # pi_stream's black frame (door shut / left open with nothing moving): nothing in view, which closes the last
            # move. Not shown to the detector: on pure black it still finds a garment at .94
            dets = [] if bgr.max() < 16 else see(bgr, size, held)
            held_ = [(i, s, b) for i, (c, s, b) in enumerate(dets) if c == 0]
            fixed = still(now, [(s, b) for _, s, b in held_])  # a TV taken for a garment: no move, no track to join
            boxes.write(json.dumps({"seq": n, "camera": camera, "time": stamp(now), "frame": round(now, 3), **({"lost": lost} if lost > 0 else {}),
                                    "boxes": [[NAMES[c], round(q, 3), *(round(x, 4) for x in b)] for c, q, b in dets],
                                    **({"still": [i for (i, _, _), f in zip(held_, fixed) if f]} if any(fixed) else {})},
                                   ensure_ascii=False) + "\n")
            boxes.flush()
            for m in ev.step(now, [(s, b) for (_, s, b), f in zip(held_, fixed) if not f], bgr):
                if hang:  # the inside camera's events in its window wait while it is judged
                    hang.seen(*m[:3])
                todo.put(numbered(m))
                if on_move:
                    on_move(*m[:3])
            if wait:
                todo.join()
            if on_frame:
                on_frame(dets, list(lines), todo.unfinished_tasks > 0)
            if window:
                cv2.imshow("closet", draw(bgr, dets, lines + (["판정 중..."] if todo.unfinished_tasks else [])))
                if cv2.waitKey(1) in (ord("q"), 27) or cv2.getWindowProperty("closet", cv2.WND_PROP_VISIBLE) < 1:
                    break
    except KeyboardInterrupt:
        pass
    finally:
        boxes.close()
        frames.close()
        for m in ev.flush():
            if hang:
                hang.seen(*m[:3])
            todo.put(numbered(m))
        todo.put(None)
        w.join()
        stop.set()
        if incam:  # what is still waiting pairs with what has come so far
            quit_.set()
            ins.join(6)
            said(*hang.settle(float("inf")))
        if window:
            cv2.destroyAllWindows()
    return t


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--side", choices=("left", "right"), default="right", help="which side of the picture the closet is on")
    ap.add_argument("--cam", type=int, default=0, help="0 = the laptop's own camera")
    ap.add_argument("--url", help="the Pi's door camera stream (pi/pi_stream.py prints it) instead of a camera here")
    ap.add_argument("--video", help="a recorded file instead of the camera")
    ap.add_argument("--imgsz", type=int, default=640, help="what the detector looks at; 640 scored best")
    ap.add_argument("--closet", help="also the garments of this closet of the Fitmate server (uploads/)")
    ap.add_argument("--no-window", action="store_true")
    ap.add_argument("--add", nargs=4, metavar=("이름", "앞", "뒤", "옆"))
    ap.add_argument("--state", action="store_true")
    ap.add_argument("--resolve", nargs=2, metavar=("U번호", "이름"))
    a = ap.parse_args()
    db.dotenv()  # the repo's .env -> the team DB on any PC (FITMATE_NO_DB=1: off)
    if a.add:
        return add(a.add[0], a.add[1:])
    if a.state or a.resolve:
        t = Track({k: None for k in garments(a.closet)}, OUT, None, 0, inside=inside(a.closet))
        if a.resolve:
            try:
                t.resolve(*a.resolve)
            except AssertionError as x:
                raise SystemExit(f"없는 이름입니다: {x}")
        for k, s in t.items().items():
            print(f"{'안' if s['inside'] else '밖'}  {s['kind']}  {k}  {s['since'] or ''}  {('후보: ' + ', '.join(s['maybe'])) if s['maybe'] else ''}")
        return
    run(video(a.video) if a.video else Camera(a.url or a.cam).frames(), a.side, a.closet, a.imgsz, not a.no_window, wait=bool(a.video),
        incam=a.url and a.url.replace("/stream?", "/incam?", 1))  # the Pi's inside camera comes with its door camera


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    main()
