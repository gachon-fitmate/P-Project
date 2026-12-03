"""The door camera on the Raspberry Pi 5: its camera (IMX662 through picamera2, or a USB camera) -> camweb.py on the server PC,
in place of the browser page. Same /ws and frame header (live.HEAD) as camweb.html, so the server needs no change, and the
judging (models, DB) stays on the server: the Pi only takes pictures.
  python3 pi_cam.py <server address> <key> [--side right] [--model name] [--cam 0 | video file] [--no-rec] [--port 8000]
                    [--door 18 [--tail 1]]
<key>: the key= of the address camweb.py prints (camweb_key.txt on the server). Stop with Ctrl+C.
--door: the GPIO of the reed switch on the closet door (other wire to GND): the camera is on only while the door is open.
On the Pi (Raspberry Pi OS bookworm):  sudo apt install -y python3-picamera2 python3-opencv python3-websockets"""
import argparse
import asyncio
import json
import ssl
import struct
import time
import urllib.parse
import urllib.request

import cv2
import websockets

HEAD = b"SEQ1"  # live.HEAD: "SEQ1", uint32 frame number, float64 ms taken (this Pi's clock), then the JPEG
LONG = 960      # long side sent, as the page does: >= every size the judge looks at


class Door:
    """the magnet switch on the closet door -> whether the camera should be on. shut(): True while the magnet is near
    (door closed). A change counts once it has held `debounce` s (the switch bounces ~0.1 s); after the door closes the
    camera keeps going `tail` s, so the last move through the door is seen to its end"""

    def __init__(self, shut, debounce=.2, tail=1.):
        self.shut, self.debounce, self.tail = shut, debounce, tail
        self.closed = self.since = self.closed_at = None

    def __call__(self, t):
        c = bool(self.shut())
        if self.closed is None:  # the first reading: taken as it is, with no tail
            self.closed, self.closed_at = c, t - self.tail
        if c == self.closed:
            self.since = None
        elif self.since is None:
            self.since = t
        elif t - self.since >= self.debounce:
            self.closed, self.since, self.closed_at = c, None, t
        return not self.closed or t - self.closed_at < self.tail


def magnet(pin):
    """-> shut(): the reed switch between GPIO <pin> and GND, the Pi's pull-up on: magnet near = pin low = door closed"""
    from gpiozero import Button
    b = Button(pin, pull_up=True, bounce_time=None)
    return lambda: b.is_pressed


def camera(src):
    """-> (grab(): (the newest BGR frame, when it was taken), close()). src None: the Pi camera (picamera2), else a USB
    camera number or a video file. close() lets the camera go (off); calling camera() again turns it back on"""
    if src is None:
        from picamera2 import Picamera2
        cam = Picamera2()
        # IMX662: 1920x1080; picamera2's "RGB888" is B, G, R in memory, what OpenCV wants
        cam.configure(cam.create_video_configuration(main={"size": (1920, 1080), "format": "RGB888"}))
        cam.start()
        return lambda: (cam.capture_array(), time.time()), lambda: (cam.stop(), cam.close())
    cap = cv2.VideoCapture(int(src) if src.isdigit() else src)
    if not cap.isOpened():
        raise SystemExit(f"카메라를 열 수 없습니다: {src}")
    if src.isdigit():
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1920)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 1080)
        return lambda: (cap.read()[1], time.time()), cap.release
    t0, due = time.time(), [0.0]

    def from_file():  # a recording (trying this without a Pi): every 0.1 s of it, stamped with its own time
        while (ok := cap.grab()) and cap.get(cv2.CAP_PROP_POS_MSEC) < due[0] * 1000:
            pass
        f = cap.retrieve()[1] if ok else None
        if f is None:
            raise SystemExit("영상 끝")
        due[0] += .1
        return f, t0 + cap.get(cv2.CAP_PROP_POS_MSEC) / 1000
    return from_file, None  # a file is not turned off: it just waits while the door is shut


def packet(n, taken, bgr):
    k = LONG / max(bgr.shape[:2])
    if k < 1:
        bgr = cv2.resize(bgr, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
    return HEAD + struct.pack("<Id", n, taken * 1000) + cv2.imencode(".jpg", bgr, [cv2.IMWRITE_JPEG_QUALITY, 85])[1].tobytes()


async def run(a):
    ctx = ssl.create_default_context()
    if a.cert:
        ctx.load_verify_locations(a.cert)  # camweb_cert/cert.pem from the server: checks it is that server
        ctx.check_hostname = False         # the certificate names no address
    else:
        ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE  # what "advanced -> proceed" does in the browser
    base = f"{a.server}:{a.port}"
    door = Door(magnet(a.door), tail=a.tail) if a.door is not None else None
    grab = close = None
    n, said, on, wait = 0, set(), None, 2
    while True:  # Wi-Fi drops, the server restarts: dial again (2 s, then longer up to 30 s) and go on
        try:
            model = a.model
            if not model:  # the first one the page offers: the model in use
                with urllib.request.urlopen(f"https://{base}/api/models?key={urllib.parse.quote(a.key)}", context=ctx, timeout=10) as r:
                    model = json.load(r)["models"][0]["name"]
            q = urllib.parse.urlencode({"key": a.key, "model": model, "side": a.side, "size": 640, "rec": 0 if a.no_rec else 1})
            print(f"모델: {model}  옷장 쪽: {a.side}  녹화: {'끔' if a.no_rec else '켬'}"
                  + (f"  문 센서: GPIO{a.door}" if door else ""), flush=True)
            # one server session per connection: while the door is shut the camera is off and nothing is sent, the frame
            # numbers just go on when it opens again (no gap counted), and the server's clock sees the pause as a pause.
            # A new connection is a new server session (its own folder; garments seen before it are not carried over)
            async with websockets.connect(f"wss://{base}/ws?{q}", ssl=ctx, max_size=None) as ws:
                wait, first = 2, True
                while True:
                    want = door is None or door(time.time())
                    if want != on and door:
                        print(f"{time.strftime('%H:%M:%S')} 문 {'열림: 카메라 켬' if want else '닫힘: 카메라 끔'}", flush=True)
                    on = want
                    if not want:
                        if close:
                            close()
                            grab = close = None
                        await asyncio.sleep(.02)  # keeps the connection's pings answered while waiting
                        continue
                    if grab is None:
                        grab, close = camera(a.cam)
                    bgr, taken = grab()
                    n += 1
                    await ws.send(packet(n, taken, bgr))
                    # no answer in 20 s: the link is gone even if no error came. The first frame of a session waits
                    # longer: a server just started loads its models then (~30 s), and dialing again would load them twice
                    while "folder" in (m := json.loads(await asyncio.wait_for(ws.recv(), 120 if first else 20))):
                        print(f"서버 기록 폴더: doorcam_web/{m['folder']}", flush=True)  # once per session
                    first = False
                    if "error" in m:
                        raise SystemExit("멈춤: " + m["error"])
                    for line in reversed(m["moves"]):  # the last 6 calls, newest first: print each once
                        if line not in said:
                            said.add(line)
                            print(line, flush=True)
                    if n % 50 == 1:
                        print(f"#{n} {m['head']}  {m['ms']} ms", flush=True)
        except (OSError, websockets.ConnectionClosed, websockets.InvalidStatus) as e:  # TimeoutError is an OSError
            print(f"{time.strftime('%H:%M:%S')} 서버 연결 끊김({type(e).__name__}), {wait}초 뒤 다시", flush=True)
            await asyncio.sleep(wait)
            wait = min(wait * 2, 30)


def main():
    p = argparse.ArgumentParser(description="라즈베리파이 문 카메라 -> camweb 서버")
    p.add_argument("server", help="서버 PC 주소, 예: 192.168.0.83")
    p.add_argument("key", help="camweb 주소의 key=")
    p.add_argument("--port", type=int, default=8000)
    p.add_argument("--side", choices=("left", "right"), default="right", help="화면에서 옷장 쪽")
    p.add_argument("--model", default="", help="camweb 모델 이름(기본: 현재 사용)")
    p.add_argument("--cam", default=None, help="USB 카메라 번호나 영상 파일(기본: 파이 카메라)")
    p.add_argument("--cert", default="", help="서버의 camweb_cert/cert.pem 사본: 서버 확인")
    p.add_argument("--no-rec", action="store_true", help="서버에 받은 화면 저장 안 함(기본은 저장)")
    p.add_argument("--door", type=int, default=None, help="문 자석 센서의 GPIO 번호(예: 18): 문이 열려 있을 때만 카메라를 켬")
    p.add_argument("--tail", type=float, default=1., help="문이 닫힌 뒤 카메라를 더 켜 두는 초")
    try:
        asyncio.run(run(p.parse_args()))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
