"""The door camera on the Raspberry Pi 5: its camera (IMX662 through picamera2, or a USB camera) -> camweb.py on the server PC,
in place of the browser page. Same /ws and frame header (live.HEAD) as camweb.html, so the server needs no change, and the
judging (models, DB) stays on the server: the Pi only takes pictures.
  python3 pi_cam.py <server address> <key> [--side right] [--model name] [--cam 0 | video file] [--no-rec] [--port 8000]
<key>: the key= of the address camweb.py prints (camweb_key.txt on the server). Stop with Ctrl+C.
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


def camera(src):
    """-> grab(): (the newest BGR frame, when it was taken). src None: the Pi camera (picamera2), else a USB camera number
    or a video file"""
    if src is None:
        from picamera2 import Picamera2
        cam = Picamera2()
        # IMX662: 1920x1080; picamera2's "RGB888" is B, G, R in memory, what OpenCV wants
        cam.configure(cam.create_video_configuration(main={"size": (1920, 1080), "format": "RGB888"}))
        cam.start()
        return lambda: (cam.capture_array(), time.time())
    cap = cv2.VideoCapture(int(src) if src.isdigit() else src)
    if not cap.isOpened():
        raise SystemExit(f"카메라를 열 수 없습니다: {src}")
    if src.isdigit():
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1920)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 1080)
        return lambda: (cap.read()[1], time.time())
    t0, due = time.time(), [0.0]

    def from_file():  # a recording (trying this without a Pi): every 0.1 s of it, stamped with its own time
        while (ok := cap.grab()) and cap.get(cv2.CAP_PROP_POS_MSEC) < due[0] * 1000:
            pass
        f = cap.retrieve()[1] if ok else None
        if f is None:
            raise SystemExit("영상 끝")
        due[0] += .1
        return f, t0 + cap.get(cv2.CAP_PROP_POS_MSEC) / 1000
    return from_file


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
    model = a.model
    if not model:  # the first one the page offers: the model in use
        with urllib.request.urlopen(f"https://{base}/api/models?key={urllib.parse.quote(a.key)}", context=ctx, timeout=10) as r:
            model = json.load(r)["models"][0]["name"]
    q = urllib.parse.urlencode({"key": a.key, "model": model, "side": a.side, "size": 640, "rec": 0 if a.no_rec else 1})
    grab, n, said = camera(a.cam), 0, set()
    print(f"모델: {model}  옷장 쪽: {a.side}  녹화: {'끔' if a.no_rec else '켬'}", flush=True)
    async with websockets.connect(f"wss://{base}/ws?{q}", ssl=ctx, max_size=None) as ws:
        while True:
            bgr, taken = grab()
            n += 1
            await ws.send(packet(n, taken, bgr))
            while "folder" in (m := json.loads(await ws.recv())):  # sent once: the server's folder for this session
                print(f"서버 기록 폴더: doorcam_web/{m['folder']}", flush=True)
            if "error" in m:
                raise SystemExit("멈춤: " + m["error"])
            for line in reversed(m["moves"]):  # the last 6 calls, newest first: print each once
                if line not in said:
                    said.add(line)
                    print(line, flush=True)
            if n % 50 == 1:
                print(f"#{n} {m['head']}  {m['ms']} ms", flush=True)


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
    try:
        asyncio.run(run(p.parse_args()))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
