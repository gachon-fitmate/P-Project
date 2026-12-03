"""The door camera on the Pi as an MJPEG stream, for live.py on any PC (no camweb, no server PC to set up):
  Pi:  python3 pi_stream.py [--cam 2] [--port 8090]       prints the address to give live.py
  PC:  python live.py --url "http://fitmate-pi.local:8090/stream?key=..." --side right
live.py judges as with its own camera (models from match/, events.jsonl, the team DB when its env is set) and dials the
stream again when Wi-Fi drops. The key (pi_stream_key.txt next to this file, made on the first run) keeps the camera
off-limits to the rest of the network. Several PCs may watch at once; the camera is read once."""
import argparse
import secrets
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import cv2

KEY_FILE = Path(__file__).resolve().with_name("pi_stream_key.txt")
LONG = 960  # long side sent, as pi_cam.py: >= every size the judge looks at


class Grab(threading.Thread):
    """reads the camera all the time; every viewer gets the newest JPEG"""

    def __init__(self, src):
        super().__init__(daemon=True)
        self.cap = cv2.VideoCapture(int(src) if src.isdigit() else src)
        self.cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
        self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1920)
        self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 1080)
        if not self.cap.isOpened():
            raise SystemExit(f"카메라를 열 수 없습니다: {src}")
        self.jpg, self.n, self.new = None, 0, threading.Condition()
        self.start()

    def run(self):
        while True:
            ok, f = self.cap.read()
            if not ok:
                time.sleep(.5)
                continue
            if (k := LONG / max(f.shape[:2])) < 1:
                f = cv2.resize(f, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
            jpg = cv2.imencode(".jpg", f, [cv2.IMWRITE_JPEG_QUALITY, 85])[1].tobytes()
            with self.new:
                self.jpg, self.n = jpg, self.n + 1
                self.new.notify_all()


def handler(grab, key):
    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            u = urlparse(self.path)
            if u.path != "/stream" or not secrets.compare_digest(parse_qs(u.query).get("key", [""])[0], key):
                self.send_error(403 if u.path == "/stream" else 404)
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
    a = p.parse_args()
    if not KEY_FILE.exists():
        KEY_FILE.write_text(secrets.token_urlsafe(12))
        KEY_FILE.chmod(0o600)
    key = KEY_FILE.read_text().strip()
    grab = Grab(a.cam)
    host = socket.gethostname()
    print(f"PC에서: python live.py --url \"http://{host}.local:{a.port}/stream?key={key}\" --side right", flush=True)
    try:
        ThreadingHTTPServer(("0.0.0.0", a.port), handler(grab, key)).serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
