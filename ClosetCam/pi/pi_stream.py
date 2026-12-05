"""The door camera on the Pi as an MJPEG stream, for live.py on any PC (no camweb, no server PC to set up):
  Pi:  python3 pi_stream.py [--cam 2] [--port 8090] [--door 18 [--still 60]]   prints the address to give live.py
  PC:  python live.py --url "http://fitmate-pi.local:8090/stream?key=..." --side right
live.py judges as with its own camera (models from match/, events.jsonl, the team DB when its env is set) and dials the
stream again when Wi-Fi drops. The key (pi_stream_key.txt next to this file, made on the first run) keeps the camera
off-limits to the rest of the network. Several PCs may watch at once; the camera is read once.
--door: the reed switch on the closet door (GPIO, other wire to GND), as pi_cam.py: pictures go out only while it is open.
A door left open (forgotten, or the switch come loose) goes quiet too once nothing has moved in view for --still s,
and wakes at the next movement; the log says every 10 min how long it has been open. While quiet, one black frame a
second goes out: viewers keep their connection, and live.py sees the garment gone and closes its last move.
GET /incam?key=...&after=<unix time>: the inside camera's hanger events since then (incam_events.py via run_all.sh, its
log) with this Pi's clock now, so live.py pairs them with its moves on its own clock (pair.py).
GET /incam/snap?key=...&name=<an event's "photo">: that photo of the rail, taken 3 s after the door shut (jpg)."""
import argparse
import json
import re
import secrets
import socket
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
PAGES = ("/stream", "/incam", "/incam/snap")
LONG = 960  # long side sent, as pi_cam.py: >= every size the judge looks at
BLACK = cv2.imencode(".jpg", np.zeros((540, LONG, 3), np.uint8))[1].tobytes()  # sent once a second while quiet
OPEN_SAY = 600  # s: "the door has been open N min" this often


class Gate:
    """door switch + movement in view. shut(t): the door is shut (nothing goes out). Else gate(t, small) -> "send"
    (something moved within `still` s) or "still" (nothing moving: left open). Movement: over `share` of a small grey
    picture changed by more than 25 levels against the one half a second before (a slow hand counts, sensor noise not)"""

    def __init__(self, door=None, still=60., share=.005):
        self.door, self.still, self.share = door, still, share
        self.ref = self.ref_t = None
        self.moved = self.opened = time.time()

    def shut(self, t):
        if self.door is None or self.door(t):
            return False
        self.ref, self.moved, self.opened = None, t, t  # opening counts as a movement: the full stream at once
        return True

    def __call__(self, t, small):
        """-> "send" or "still" (the door open; small: this frame as small grey)"""
        if self.ref is None or t - self.ref_t >= .5:
            if self.ref is not None and np.mean(cv2.absdiff(small, self.ref) > 25) > self.share:
                self.moved = t
            self.ref, self.ref_t = small, t
        return "send" if t - self.moved < self.still else "still"


def small(f):
    return cv2.GaussianBlur(cv2.cvtColor(cv2.resize(f, (160, 90), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY), (5, 5), 0)


class Grab(threading.Thread):
    """reads the camera all the time; every viewer gets the newest JPEG"""

    def __init__(self, src, gate):
        super().__init__(daemon=True)
        self.gate = gate
        self.cap = cv2.VideoCapture(int(src) if src.isdigit() else src)
        self.cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
        self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1920)
        self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 1080)
        if not self.cap.isOpened():
            raise SystemExit(f"카메라를 열 수 없습니다: {src}")
        self.jpg, self.n, self.new = None, 0, threading.Condition()
        self.start()

    def run(self):
        state, black_at, said = None, 0, 0
        while True:
            t = time.time()
            # the camera keeps running while the door is shut (no warm-up lost when it opens), only not decoded
            shut = self.gate.shut(t)
            ok, f = (self.cap.grab(), None) if shut else self.cap.read()
            if not ok:
                time.sleep(.5)
                continue
            now = "closed" if shut else self.gate(t, small(f))
            if now != state:
                print(f"{time.strftime('%H:%M:%S')} " + {"closed": "문 닫힘: 보내기 멈춤",
                      "send": "움직임: 다시 보냄" if state == "still" else "문 열림: 보냄",
                      "still": f"문 열린 채 {self.gate.still:.0f}초 움직임 없음: 보내기 멈춤(움직이면 다시)"}[now], flush=True)
                state = now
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


def handler(grab, key, log=INCAM_LOG):
    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            u = urlparse(self.path)
            q = parse_qs(u.query)
            if u.path not in PAGES or not secrets.compare_digest(q.get("key", [""])[0], key):
                self.send_error(403 if u.path in PAGES else 404)
                return
            if u.path == "/incam/snap":
                n = q.get("name", [""])[0]
                f = log.parent / "snap" / n
                if not re.fullmatch(r"\d{8}-\d{6}\.jpg", n) or not f.is_file():  # a bare name only: no other file
                    self.send_error(404)
                    return
                b = f.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "image/jpeg")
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


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--cam", default="2", help="USB 카메라 번호(파이의 문 카메라: 2)나 영상 파일")
    p.add_argument("--port", type=int, default=8090)
    p.add_argument("--door", type=int, default=None, help="문 자석 센서의 GPIO 번호(예: 18): 문이 열려 있을 때만 보냄")
    p.add_argument("--tail", type=float, default=1., help="문이 닫힌 뒤 더 보내는 초")
    p.add_argument("--still", type=float, default=60., help="문이 열린 채 이만큼(초) 움직임이 없으면 멈춤(움직이면 다시)")
    p.add_argument("--move", type=float, default=.005, help="움직임으로 볼 바뀐 화면 비율(조명 깜빡임에 켜지면 올림)")
    a = p.parse_args()
    if not KEY_FILE.exists():
        KEY_FILE.write_text(secrets.token_urlsafe(12))
        KEY_FILE.chmod(0o600)
    key = KEY_FILE.read_text().strip()
    grab = Grab(a.cam, Gate(Door(magnet(a.door), tail=a.tail) if a.door is not None else None, a.still, a.move))
    host = socket.gethostname()
    print(f"PC에서: python live.py --url \"http://{host}.local:{a.port}/stream?key={key}\" --side right", flush=True)
    try:
        ThreadingHTTPServer(("0.0.0.0", a.port), handler(grab, key)).serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
