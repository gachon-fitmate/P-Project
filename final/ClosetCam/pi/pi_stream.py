"""The door camera on the Pi as an MJPEG stream, for live.py on any PC (no camweb, no server PC to set up):
  Pi:  python3 pi_stream.py [--cam 2] [--port 8090] [--door 18] [--still 60]   prints the address to give live.py
  PC:  python live.py --url "http://fitmate-pi.local:8090/stream?key=..." --side right
live.py judges as with its own camera (models from match/, events.jsonl, the team DB when its env is set) and dials the
stream again when Wi-Fi drops. The key (pi_stream_key.txt next to this file, made on the first run) keeps the camera
off-limits to the rest of the network. Several PCs may watch at once; the camera is read once.
--door: the reed switch on the closet door (GPIO, other wire to GND), as pi_cam.py: pictures go out only while it is open.
With the door open the pictures always go out (12-08: no standby, it was slow to wake). --still N brings it back:
a door left open (forgotten, or the switch come loose) goes quiet once nothing has moved in view for N s,
and wakes at the next movement; the log says every 10 min how long it has been open. While quiet, one black frame a
second goes out: viewers keep their connection, and live.py sees the garment gone and closes its last move.
GET /incam?key=...&after=<unix time>: the inside camera's hanger events since then (incam_events.py via run_all.sh, its
log) with this Pi's clock now, so live.py pairs them with its moves on its own clock (pair.py).
GET /incam/snap?key=...&name=<an event's "photo">: that photo of the rail, taken SNAP s (incam_events.py, 7) after the door shut (jpg).
GET /incam/now?key=...: the inside camera's newest frame (incam_events.py keeps it, ~2 a second while the door is open),
X-Taken: when (unix time), for a person to watch. GET /incam/look?key=...: what the hanger models saw in the frame last
looked at (~2 a second while the door is open: slots, hook boxes, each slot's status; incam_events.judged).
ws://<pi>:8091/live?key=... (--ws-port): all of that for a person watching, pushed as it comes over one connection (a
viewer that dials again when Wi-Fi drops, instead of an MJPEG <img> that just stops): binary b"D"+JPEG (the door, at most
WS_FPS a second), b"I"+float64 when taken+JPEG (the inside camera), text the inside models' last look (JSON), and text
{"door": "open"/"closed"} at the start and on every change (the switch, as this file goes by it).
&only=door: those door lines alone (ClosetLight/: the phone on the closet ceiling that lights it while the door is open).
"closed" only once the switch has stayed shut LIGHT_OFF s, so the inside camera's photo after the door shuts
(incam_events.py SNAP) is taken with the light on; opened again before that, the light never goes off.
&only=door&now=1: the switch as it settles (~0.2 s), for the server PC (hub.py: the tablet's door warnings)."""
import argparse
import json
import re
import secrets
import os
import socket
import struct
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import cv2
import numpy as np

sys.path.append(str(Path(__file__).resolve().parent.parent))  # pi_cam.py: next to this file on the Pi, one up in the repo
from pi_cam import Door, magnet  # noqa: E402

KEY_FILE = Path(__file__).resolve().with_name("pi_stream_key.txt")
INCAM_LOG = Path(__file__).resolve().parent / "logs" / "incam.log"
INCAM_NOW = (Path("/dev/shm") if Path("/dev/shm").is_dir() else INCAM_LOG.parent) / "fitmate_incam_now.jpg"  # incam_events.NOW
PAGES = ("/stream", "/incam", "/incam/snap", "/incam/now", "/incam/look")
LONG = 960  # long side sent, as pi_cam.py: >= every size the judge looks at
BLACK = cv2.imencode(".jpg", np.zeros((540, LONG, 3), np.uint8))[1].tobytes()  # sent once a second while quiet
OPEN_SAY = 600  # s: "the door has been open N min" this often
LOST = 5.  # s without a frame: the camera is gone (17:07 12-09 both were unplugged and came back as other numbers)
WS_FPS = 15  # door frames a second to a watching person (live.py takes the full /stream): half the Wi-Fi
LIGHT_OFF = 8.  # s the ceiling light stays on after the door shuts (the inside photo is taken at 7 s)


class Gate:
    """door switch + movement in view. shut(t): the door is shut (nothing goes out). Else gate(t, small) -> "send"
    (something moved within `still` s) or "still" (nothing moving: left open). Movement: over `share` of a small grey
    picture changed by more than 25 levels against the one half a second before (a slow hand counts, sensor noise not)"""

    def __init__(self, door=None, still=0., share=.005):  # still 0: never quiet with the door open
        self.door, self.still, self.share = door, still, share
        self.ref = self.ref_t = None
        self.moved = self.opened = time.time()

    def shut(self, t):
        if self.door is None or self.door(t):
            return False
        self.ref, self.moved, self.opened = None, t, t  # opening counts as a movement: the full stream at once
        return True

    def __call__(self, t, small):
        """-> "send" or "still" (the door open; small: this frame as small grey). While still, every frame is held against
        the picture it went still on, not the one half a second before: a slow hand adds up and wakes it at once (against
        a rolling half second it can stay under 25 levels the whole way in: 12-08, ~20 s to wake)"""
        if not self.still:
            return "send"
        if self.ref is not None and t - self.moved >= self.still:
            if np.mean(cv2.absdiff(small, self.ref) > 25) > self.share:
                self.moved, self.ref, self.ref_t = t, small, t
        elif self.ref is None or t - self.ref_t >= .5:
            if self.ref is not None and np.mean(cv2.absdiff(small, self.ref) > 25) > self.share:
                self.moved = t
            self.ref, self.ref_t = small, t
        return "send" if t - self.moved < self.still else "still"


def small(f):
    return cv2.GaussianBlur(cv2.cvtColor(cv2.resize(f, (160, 90), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY), (5, 5), 0)


class NoCamera:
    """--cam none, in place of cv2.VideoCapture: black frames, so the door switch still goes out (ClosetLight) while the door
    camera is unplugged (12-10: only the phone light was used, no camera on the Pi)"""
    black = np.zeros((540, 960, 3), np.uint8)

    def set(self, *_):
        return True

    isOpened = set

    def grab(self):
        time.sleep(1 / 15)
        return True

    def read(self):
        return self.grab(), self.black


class Grab(threading.Thread):
    """reads the camera all the time; every viewer gets the newest JPEG"""

    def __init__(self, src, gate):
        super().__init__(daemon=True)
        self.gate = gate
        self.cap = NoCamera() if src == "none" else cv2.VideoCapture(int(src) if src.isdigit() else src)
        self.cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
        self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1920)
        self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 1080)
        if not self.cap.isOpened():
            raise SystemExit(f"카메라를 열 수 없습니다: {src}")
        self.jpg, self.n, self.new = None, 0, threading.Condition()
        self.state = None  # "closed" / "send" / "still", as the log says it
        self.start()

    def run(self):
        state, black_at, said, lost = None, 0, 0, None
        while True:
            t = time.time()
            # the camera keeps running while the door is shut (no warm-up lost when it opens), only not decoded
            shut = self.gate.shut(t)
            ok, f = (self.cap.grab(), None) if shut else self.cap.read()
            if not ok:
                lost = lost or t
                if t - lost >= LOST:  # unplugged: it comes back under another /dev/video number, which run_here.sh looks up again
                    print(f"{time.strftime('%H:%M:%S')} 카메라를 {LOST:.0f}초째 읽지 못함: 끝냄(run_here.sh가 다시 켬)", flush=True)
                    os._exit(3)
                time.sleep(.5)
                continue
            lost = None
            now = "closed" if shut else self.gate(t, small(f)) if self.gate.still else "send"
            if now != state:
                print(f"{time.strftime('%H:%M:%S', time.localtime(t))}.{int(t % 1 * 1000):03d} " + {"closed": "문 닫힘: 보내기 멈춤",
                      "send": "움직임: 다시 보냄" if state == "still" else "문 열림: 보냄",
                      "still": f"문 열린 채 {self.gate.still:.0f}초 움직임 없음: 보내기 멈춤(움직이면 다시)"}[now], flush=True)
                state = self.state = now
            m = 0 if shut or self.gate.door is None else int((t - self.gate.opened) // OPEN_SAY)
            if m > said:
                print(f"{time.strftime('%H:%M:%S')} 문이 {m * OPEN_SAY // 60}분째 열려 있음", flush=True)
            said = m
            if now == "send":
                if (k := LONG / max(f.shape[:2])) < 1:
                    f = cv2.resize(f, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
                jpg = cv2.imencode(".jpg", f, [cv2.IMWRITE_JPEG_QUALITY, 85])[1].tobytes()
            elif t - black_at >= 1:
                jpg, black_at = BLACK, t
            else:
                continue
            with self.new:
                self.jpg, self.n = jpg, self.n + 1
                self.new.notify_all()


def hangers(log, after):
    """the inside camera's events after unix time `after`, from the end of its log (run_all.sh puts a time in front of each)"""
    try:
        with open(log, "rb") as f:
            f.seek(max(0, f.seek(0, 2) - 262144))  # ponytail: the last 256 KB, thousands of events; a PC away longer misses older ones
            lines = f.read().decode("utf-8", "replace").splitlines()
    except FileNotFoundError:
        return []
    out = []
    for l in lines:
        try:
            e = json.loads(l[l.index("{"):])
        except ValueError:  # hanger_pi's messages, a line cut by the seek
            continue
        if isinstance(e, dict) and isinstance(e.get("t"), (int, float)) and e["t"] > after:
            out.append(e)
    return out


def handler(grab, key, log=INCAM_LOG, now=INCAM_NOW):
    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            u = urlparse(self.path)
            q = parse_qs(u.query)
            if u.path not in PAGES or not secrets.compare_digest(q.get("key", [""])[0], key):
                self.send_error(403 if u.path in PAGES else 404)
                return
            if u.path in ("/incam/snap", "/incam/now", "/incam/look"):
                n = q.get("name", [""])[0]
                f = {"/incam/now": now, "/incam/look": now.with_suffix(".json")}.get(u.path, log.parent / "snap" / n)
                if u.path == "/incam/snap" and not re.fullmatch(r"\d{8}-\d{6}\.jpg", n):  # a bare name only: no other file
                    f = None
                try:
                    taken, b = f.stat().st_mtime, f.read_bytes()
                except (AttributeError, OSError):
                    self.send_error(404)
                    return
                self.send_response(200)
                self.send_header("Content-Type", "application/json" if u.path == "/incam/look" else "image/jpeg")
                self.send_header("X-Taken", f"{taken:.3f}")
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)
                return
            if u.path == "/incam":
                try:
                    after = float(q.get("after", ["0"])[0])
                except ValueError:
                    after = 0.
                b = json.dumps({"now": time.time(), "events": hangers(log, after)}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)
                return
            self.send_response(200)
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            print(f"{time.strftime('%H:%M:%S')} 보기 시작: {self.client_address[0]}", flush=True)
            n = 0
            try:
                while True:
                    with grab.new:
                        grab.new.wait_for(lambda: grab.n != n, 5)
                        jpg, n = grab.jpg, grab.n
                    if jpg is None:
                        continue
                    self.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: %d\r\n\r\n" % len(jpg) + jpg + b"\r\n")
            except (BrokenPipeError, ConnectionResetError, TimeoutError):
                print(f"{time.strftime('%H:%M:%S')} 보기 끝: {self.client_address[0]}", flush=True)

        def log_message(self, *_):  # one line per viewer above, not one per request
            pass
    return H


def push(grab, key, port, now=INCAM_NOW, fps=WS_FPS):
    """a thread serving ws://0.0.0.0:<port>/live?key=... (see the top). Each viewer gets the newest of each, never a queue:
    a slow link skips frames instead of falling behind"""
    import asyncio
    from websockets.asyncio.server import serve
    from websockets.exceptions import ConnectionClosed
    look = now.with_suffix(".json")

    def changed(p, was):
        try:
            m = p.stat().st_mtime_ns
            return (m, p.read_bytes()) if m != was else (was, None)
        except OSError:
            return was, None

    def switch():
        """the door switch itself (Door.closed: debounced, no tail), None without one or before its first reading"""
        return getattr(getattr(getattr(grab, "gate", None), "door", None), "closed", None)

    async def viewer(ws):
        q = parse_qs(urlparse(ws.request.path).query)
        if not secrets.compare_digest(q.get("key", [""])[0], key):
            return await ws.close(1008, "key")
        only_door = q.get("only") == ["door"]  # ClosetLight app: the door alone, no pictures over its Wi-Fi
        at_once = q.get("now") == ["1"]  # hub.py: no LIGHT_OFF wait
        who = ws.remote_address[0]
        print(f"{time.strftime('%H:%M:%S')} 실시간 보기 시작(ws): {who}", flush=True)
        n, sent, im, lm, door, shut_at = None, 0., None, None, None, None
        try:
            while True:
                d = grab.state and ("closed" if grab.state == "closed" else "open")
                if only_door and switch() is not None:  # the switch itself, not the --tail the pictures go on for
                    if not switch():
                        d, shut_at = "open", None
                    else:
                        if shut_at is None:  # shut before this viewer heard "open": closed already, no wait
                            shut_at = time.monotonic() - (0 if door == "open" else LIGHT_OFF)
                        d = "closed" if at_once or time.monotonic() - shut_at >= LIGHT_OFF else "open"
                if d and d != door:
                    door = d
                    await ws.send(json.dumps({"door": d}))
                if only_door:
                    await asyncio.sleep(.02)
                    continue
                if grab.n != n and grab.jpg is not None and time.monotonic() - sent >= 1 / fps:
                    n, sent = grab.n, time.monotonic()
                    await ws.send(b"D" + grab.jpg)
                im, b = changed(now, im)
                if b:
                    await ws.send(b"I" + struct.pack("<d", im / 1e9) + b)
                lm, b = changed(look, lm)
                if b:
                    await ws.send(b.decode())
                await asyncio.sleep(.02)
        except ConnectionClosed:
            pass
        print(f"{time.strftime('%H:%M:%S')} 실시간 보기 끝(ws): {who}", flush=True)

    async def main():
        async with serve(viewer, "0.0.0.0", port, compression=None, max_size=2 ** 16):
            await asyncio.Future()
    threading.Thread(target=lambda: asyncio.run(main()), daemon=True).start()


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--cam", default="2", help="USB 카메라 번호(파이의 문 카메라: 2)나 영상 파일. none: 카메라 없이 문 신호만(화면은 검정)")
    p.add_argument("--port", type=int, default=8090)
    p.add_argument("--door", type=int, default=None, help="문 자석 센서의 GPIO 번호(예: 18): 문이 열려 있을 때만 보냄")
    p.add_argument("--tail", type=float, default=1., help="문이 닫힌 뒤 더 보내는 초")
    p.add_argument("--still", type=float, default=0., help="문이 열린 채 이만큼(초) 움직임이 없으면 멈춤(움직이면 다시). 0(기본): 대기 없음")
    p.add_argument("--move", type=float, default=.005, help="움직임으로 볼 바뀐 화면 비율(조명 깜빡임에 켜지면 올림)")
    p.add_argument("--ws-port", type=int, default=8091, help="사람이 보는 실시간 화면(웹소켓) 포트, 0: 끔")
    a = p.parse_args()
    if not KEY_FILE.exists():
        KEY_FILE.write_text(secrets.token_urlsafe(12))
        KEY_FILE.chmod(0o600)
    key = KEY_FILE.read_text().strip()
    grab = Grab(a.cam, Gate(Door(magnet(a.door), tail=a.tail) if a.door is not None else None, a.still, a.move))
    if a.ws_port:
        push(grab, key, a.ws_port)
    host = socket.gethostname()
    print(f"PC에서: python live.py --url \"http://{host}.local:{a.port}/stream?key={key}\" --side right", flush=True)
    try:
        ThreadingHTTPServer(("0.0.0.0", a.port), handler(grab, key)).serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
