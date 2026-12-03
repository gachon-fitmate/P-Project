"""The door camera in a browser: pick any camera of the device viewing the page and any trained 26 on this PC,
then watch the boxes, the in/out moves and the registered / unregistered calls live (live.py does the work).
  python camweb.py [--port 8000] [--http]
https with a self-signed certificate, because browsers give cameras only to https pages (or localhost): the browser warns
once, choose 'advanced -> proceed'. The page needs the key printed at the start (camweb_key.txt), so the open port is not
anyone's CPU. Models: models/held.pt or else match/held.pt (in use) and every 26 in models/, with its note from models/목록.txt.
Ticking "학습용 장면 저장" keeps frames of moves seen with a still camera on this PC (collect.py); /review sorts them.
"녹화" keeps every frame received as doorcam_web/<time>/rec/<unix time>.jpg: feeding them back to live.run in name order
replays the session exactly (for scoring moves). Those are the frames the judge saw (long side 960, as fast as it judges); the camera's
own video (its full size and frame rate, 4 Mb/s) comes too, in 5 s pieces sent after the session stops: doorcam_web/<time>/raw.webm (or .mp4) + raw.json.
A phone stores it its own way up (held sideways, the video lies on its side, with no mark saying so), so raw.json "shape"
keeps, piece by piece, the screen's turn (screen.orientation.angle) and the picture's size as shown: [piece, angle, w, h]."""
import argparse, asyncio, fnmatch, ipaddress, json, queue, re, secrets, socket, tempfile, threading, time
from datetime import datetime, timedelta, timezone
from pathlib import Path
import cv2
import numpy as np
import uvicorn
from fastapi import FastAPI, File, Form, HTTPException, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, HTMLResponse
import collect
import live

ROOT = live.ROOT
MODELS, PAGE, REVIEW, KEY_FILE, CERT, OUT = ROOT / "models", ROOT / "camweb.html", ROOT / "camweb_review.html", ROOT / "camweb_key.txt", ROOT / "camweb_cert", ROOT / "doorcam_web"
NOT_26 = ("포즈", "match_", "held.")
MAX_BYTES = 15 * 1024 * 1024
MAX_RAW = 100 * 1024 * 1024  # one 5 s piece of the camera's own video
KEY = KEY_FILE.read_text().strip() if KEY_FILE.exists() else ""
if not KEY:
    KEY = secrets.token_urlsafe(12)
    KEY_FILE.write_text(KEY)
app = FastAPI()


def models():
    """{name shown: (path, note)}"""
    notes = []
    if (MODELS / "목록.txt").exists():
        for l in (MODELS / "목록.txt").read_text(encoding="utf-8").splitlines():
            if len(p := re.split(r"\s{2,}", l.strip(), maxsplit=1)) == 2:
                notes.append(([n.strip() for n in p[0].split(",")], p[1]))
    note = lambda name: next((t for ns, t in notes if any(fnmatch.fnmatch(name, n) for n in ns)), "")
    out = {f"현재 사용 ({live.HELD.relative_to(ROOT).as_posix()})": (live.HELD, note(live.HELD.name) if live.HELD.parent == MODELS else "6차 (공개판)")}
    for p in sorted(MODELS.glob("*.pt")):
        if not p.name.startswith(NOT_26):
            out[p.stem] = (p, note(p.name))
    return out


def check(key):
    if not secrets.compare_digest(key or "", KEY):
        raise HTTPException(403, "주소의 key가 맞지 않습니다.")


@app.get("/")
def page():
    return FileResponse(PAGE)


@app.get("/api/models")
def api_models(key: str = ""):
    check(key)
    return {"models": [{"name": k, "note": n} for k, (_, n) in models().items()], "registered": list(live.garments()),
            "conf": live.CONF, "pending": len(collect.pending())}


@app.get("/review")
def review():
    return FileResponse(REVIEW)


@app.get("/api/collect")
def api_collect(key: str = ""):
    check(key)
    return {"items": collect.pending(), "approved": collect.approved()}


@app.get("/api/collect/item")
def api_collect_item(key: str = "", id: str = ""):
    check(key)
    try:
        return collect.item(id)[1]
    except KeyError:
        raise HTTPException(404, "없는 장면입니다.")


@app.get("/api/collect/img")
def api_collect_img(key: str = "", id: str = ""):
    check(key)
    try:
        return FileResponse(collect.item(id)[0])
    except KeyError:
        raise HTTPException(404, "없는 장면입니다.")


@app.post("/api/collect/judge")
def api_collect_judge(key: str = Form(""), id: str = Form(...), verdict: str = Form(...), boxes: str = Form("")):
    check(key)
    try:
        collect.judge(id, verdict, json.loads(boxes) if boxes else None)
    except (KeyError, ValueError, TypeError, IndexError):
        raise HTTPException(400, "판정할 수 없습니다.")
    return {"left": len(collect.pending()), "approved": collect.approved()}



@app.get("/api/events")
def api_events(key: str = "", since: str = "", limit: int = 500):
    """the camera's calls (live.EVENTS), oldest first: only those after since (a "time" from an earlier answer), the newest limit"""
    check(key)
    lines = live.EVENTS.read_text(encoding="utf-8").splitlines() if live.EVENTS.exists() else []  # ponytail: whole file, fine to ~100k calls
    ev = [e for e in map(json.loads, filter(str.strip, lines)) if e["time"] > since]
    return {"events": ev[-max(1, min(limit, 5000)):]}



@app.get("/api/detections")
def api_detections(key: str = "", session: str = "", since: str = "", limit: int = 300):
    """every frame's boxes (the 26, live) of one session (default: the newest), oldest first: after since, the newest limit"""
    check(key)
    have = sorted(d.name for d in OUT.glob("*") if (d / "dets.jsonl").exists() and re.fullmatch(r"\d{8}-\d{6}-\d{6}", d.name))
    if session and session not in have:
        raise HTTPException(404, "없는 세션입니다.")
    if not have:
        return {"session": None, "detections": []}
    session = session or have[-1]
    lines = (OUT / session / "dets.jsonl").read_text(encoding="utf-8").splitlines()  # ponytail: whole file, ~10 lines a second
    d = [x for x in map(json.loads, filter(str.strip, lines)) if x["time"] > since]
    return {"session": session, "detections": d[-max(1, min(limit, 5000)):]}

@app.get("/api/crop")
def api_crop(key: str = "", path: str = ""):
    """the crops a call was made on (an event's "crop")"""
    check(key)
    f = (live.ROOT / path).resolve()
    if f.suffix != ".jpg" or not f.is_relative_to(OUT.resolve()) or not f.is_file():
        raise HTTPException(404, "없는 사진입니다.")
    return FileResponse(f)


@app.post("/api/register")
async def api_register(key: str = Form(""), name: str = Form(...), front: UploadFile = File(...), back: UploadFile = File(...),
                       side: UploadFile = File(...)):
    check(key)
    with tempfile.TemporaryDirectory() as d:
        files = []
        for v, f in zip(live.VIEWS, (front, back, side)):
            b = await f.read()
            if len(b) > MAX_BYTES or cv2.imdecode(np.frombuffer(b, np.uint8), cv2.IMREAD_COLOR) is None:
                raise HTTPException(400, f"사진을 읽을 수 없습니다: {v}")
            (p := Path(d) / f"{v}.jpg").write_bytes(b)
            files.append(str(p))
        try:
            await asyncio.to_thread(live.add, name.strip(), files)
        except SystemExit as e:  # live.add says what is wrong this way
            raise HTTPException(400, str(e))
    return {"registered": list(live.garments())}


@app.post("/api/raw")
async def api_raw(key: str = Form(""), folder: str = Form(...), n: int = Form(...), type: str = Form(...), t0: float = Form(...),
                  sent: float = Form(...), angle: int = Form(0), w: int = Form(0), h: int = Form(0), chunk: UploadFile = File(...)):
    """piece n of the camera's own video of one session, appended in order (the page sends them one after another)"""
    check(key)
    d, ext = OUT / folder, "mp4" if type.startswith("video/mp4") else "webm"
    if not re.fullmatch(r"\d{8}-\d{6}-\d{6}", folder) or not (d / "rec").is_dir():
        raise HTTPException(400, "없는 녹화입니다.")
    meta = json.loads((d / "raw.json").read_text()) if (d / "raw.json").exists() else {"pieces": 0}  # one session at a time
    if n < meta["pieces"]:
        return meta  # sent twice (a retry after a lost answer)
    if n != meta["pieces"] or (b := await chunk.read(MAX_RAW + 1)) is None or len(b) > MAX_RAW:
        raise HTTPException(400, f"조각 순서가 맞지 않습니다: {n} (기대 {meta['pieces']})")
    with open(d / f"raw.{ext}", "ab") as f:
        f.write(b)
    if n == 0:  # page and PC clocks differ: rec/<unix time>.jpg lines up with the video through server_got - sent
        meta.update(type=type, file=f"raw.{ext}", page_start_ms=t0, sent_ms=sent, server_got=time.time())
    if not meta.get("shape") or meta["shape"][-1][1:] != [angle, w, h]:  # the phone turned (or the first piece)
        meta.setdefault("shape", []).append([n, angle, w, h])
    meta["pieces"], meta["bytes"] = n + 1, meta.get("bytes", 0) + len(b)
    (d / "raw.json").write_text(json.dumps(meta))
    return meta



@app.websocket("/ws")
async def ws(sock: WebSocket, key: str = "", model: str = "", side: str = "right", size: int = 640, keep: int = 0, rec: int = 0,
             cut: int = 0, regbg: str = "rembg"):
    """the page sends JPEG frames, one at a time; each answer: boxes, moves so far, whether a move is being judged"""
    m = models().get(model)
    if (not secrets.compare_digest(key, KEY) or m is None or side not in ("left", "right") or size not in (480, 640, 960)
            or regbg not in live.REG_BG):
        await sock.close(1008)
        return
    await sock.accept()
    frames, answers, moves, clock = queue.Queue(), queue.Queue(), queue.Queue(), live.Clock()
    ses = collect.Session(model) if keep else None
    out = OUT / datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    rec_dir, n_rec = out / "rec", 0
    if rec:
        rec_dir.mkdir(parents=True)
        await sock.send_text(json.dumps({"folder": out.name}))  # where the camera's own video goes (/api/raw)

    def feed():
        while (f := frames.get()) is not None:
            yield f

    def watch():
        try:
            live.run(feed(), side, size=size, window=False, out=out, held=m[0], cut=bool(cut), reg_bg=regbg,
                     on_frame=lambda d, l, busy: answers.put({"dets": d, "head": l[0].split(" · q")[0], "moves": l[1:], "busy": busy}),
                     on_move=lambda *m: moves.put(m))
        except BaseException as e:  # SystemExit: a model file missing
            answers.put({"error": str(e) or type(e).__name__})

    threading.Thread(target=watch, daemon=True).start()
    try:
        while True:
            got = time.time()
            n, sent, b = live.unpack(await sock.receive_bytes())  # frame number and when the page took it (live.HEAD)
            bgr = cv2.imdecode(np.frombuffer(b, np.uint8), cv2.IMREAD_COLOR)
            if bgr is None:
                continue
            t = clock(sent, got)
            if rec:
                (rec_dir / f"{t:.3f}.jpg").write_bytes(b)  # more_data.py reads the time from the name; dets.jsonl has its seq
                n_rec += 1
            frames.put((t, bgr, n))
            try:
                a = await asyncio.to_thread(answers.get, True, 120)  # the first frame waits for the models to open
            except queue.Empty:
                a = {"error": "응답이 없습니다."}
            if ses:
                a["kept"] = ses.n
            if rec:
                a["rec"] = n_rec
            await sock.send_text(json.dumps({**a, "ms": round((time.time() - got) * 1000), "seq": n}, ensure_ascii=False))
            if "error" in a:
                break
            if ses:  # after the answer: the page is busy with the next frame meanwhile
                await asyncio.to_thread(ses.frame, t, b, bgr, a["dets"])
                while not moves.empty():
                    ses.move(*moves.get())
    except WebSocketDisconnect:
        pass
    finally:
        frames.put(None)  # live.run judges what is left, then ends


LED = {"sock": None, "waiting": {}}  # the Pi on /ws/led (pi_led.py) and the /api/led calls waiting for its answer
LED_SLOTS = 8


@app.websocket("/ws/led")
async def ws_led(sock: WebSocket, key: str = ""):
    """the Pi with the closet LEDs dials in and stays; a newer connection takes over from an older one"""
    if not secrets.compare_digest(key, KEY):
        await sock.close(1008)
        return
    await sock.accept()
    LED["sock"] = sock
    try:
        while True:
            m = json.loads(await sock.receive_text())  # the ESP's answer to one command
            if (f := LED["waiting"].get(m.get("id"))) and not f.done():
                f.set_result(m)
    except WebSocketDisconnect:
        pass
    finally:
        if LED["sock"] is sock:
            LED["sock"] = None


@app.post("/api/led")
async def api_led(key: str = Form(""), slot: int = Form(0), on: int = Form(1), secs: float = Form(10), color: str = Form(""),
                  all_off: int = Form(0)):
    """lights the LED of rail slot 1-8 (clothes.storage_location) for secs (0: until turned off), or turns it / all off.
    -> {"ok", "reply"}: the ESP's own answer, e.g. "OK L3 ON". 503: the Pi is not connected, 504: it did not answer"""
    check(key)
    if not all_off and not 1 <= slot <= LED_SLOTS:
        raise HTTPException(400, f"slot는 1~{LED_SLOTS}입니다.")
    if not 0 <= secs <= 3600 or color and not re.fullmatch(r"[0-9A-Fa-f]{6}", color):
        raise HTTPException(400, "secs는 0~3600, color는 RRGGBB입니다.")
    if (sock := LED["sock"]) is None:
        raise HTTPException(503, "LED 파이(pi_led.py)가 연결돼 있지 않습니다.")
    i = secrets.token_hex(8)
    m = {"id": i, "all_off": True} if all_off else {"id": i, "slot": slot, "on": bool(on), "secs": secs, "color": color}
    LED["waiting"][i] = f = asyncio.get_running_loop().create_future()
    try:
        await sock.send_text(json.dumps(m))
        r = await asyncio.wait_for(f, 5)
    except asyncio.TimeoutError:
        raise HTTPException(504, "LED 파이가 응답하지 않습니다.")
    except RuntimeError:  # the socket went away meanwhile
        raise HTTPException(503, "LED 파이 연결이 끊겼습니다.")
    finally:
        LED["waiting"].pop(i, None)
    return {"ok": bool(r.get("ok")), "reply": r.get("reply", "")}


MAX_VIDEO = 2 * 1024 ** 3
JOBS = {}  # folder: {"frames", "moves", "done", "error"} of a recorded file sent to /api/video
VIDEO_PAGE = """<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>영상 넣기</title><body style="font-family:sans-serif;max-width:640px;margin:16px auto;padding:0 16px">
<h3>녹화 영상 넣기</h3><form id="f"><input type="file" name="file" accept="video/*" required>
<p>옷장 쪽: <select name="side"><option value="right">오른쪽</option><option value="left">왼쪽</option></select>
<p><button>올리기</button></form><pre id="o"></pre><script>
const key = new URLSearchParams(location.search).get("key") || "", o = document.getElementById("o");
document.getElementById("f").onsubmit = e => {
  e.preventDefault(); const d = new FormData(e.target); d.append("key", key); o.textContent = "올리는 중...";
  const x = new XMLHttpRequest(); x.open("POST", "/api/video");
  x.upload.onprogress = p => o.textContent = "올리는 중 " + Math.round(100 * p.loaded / p.total) + "%";
  x.onload = () => { if (x.status != 200) return o.textContent = x.responseText; const f = JSON.parse(x.responseText).folder;
    const tick = async () => { const j = await (await fetch(`/api/video/${f}?key=${key}`)).json();
      o.textContent = `${f}\\n프레임 ${j.frames}${j.done ? " · 끝" : " · 판정 중"}${j.error ? "\\n오류: " + j.error : ""}\\n\\n` + j.moves.join("\\n");
      if (!j.done) setTimeout(tick, 2000); }; tick(); };
  x.send(d); };
</script>"""


@app.get("/video")
def video_page():
    return HTMLResponse(VIDEO_PAGE)


@app.post("/api/video")
def api_video(key: str = Form(""), side: str = Form("right"), file: UploadFile = File(...)):
    """a recorded file, judged as if it had just been live (live.video): the page polls /api/video/<folder>"""
    check(key)
    if side not in ("left", "right"):
        raise HTTPException(400, "side")
    out = OUT / datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    out.mkdir(parents=True)
    path = out / ("upload" + (Path(file.filename or "").suffix.lower() or ".mp4"))
    with path.open("wb") as f:
        while b := file.file.read(1 << 20):
            if f.tell() + len(b) > MAX_VIDEO:
                raise HTTPException(413, "2 GB까지")
            f.write(b)
    job = JOBS[out.name] = {"frames": 0, "moves": [], "done": False, "error": None}

    def seen(d, l, busy):
        job["frames"] += 1
        job["moves"] = l[1:]

    def work():
        try:
            live.run(live.video(path), side, window=False, out=out, wait=True, held=live.HELD, on_frame=seen)
        except BaseException as e:
            job["error"] = str(e) or type(e).__name__
        job["done"] = True
        (out / "moves.txt").write_text("\n".join(job["moves"]), encoding="utf-8")

    threading.Thread(target=work, daemon=True).start()
    return {"folder": out.name}


@app.get("/api/video/{folder}")
def api_video_state(folder: str, key: str = ""):
    check(key)
    if folder not in JOBS:
        raise HTTPException(404, "없는 작업")
    return JOBS[folder]


def cert():
    """a self-signed certificate for this PC's names and addresses, made once"""
    key, crt = CERT / "key.pem", CERT / "cert.pem"
    if crt.exists():
        return key, crt
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID
    k = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "closet camweb")])
    alt = [x509.DNSName("localhost"), x509.DNSName(socket.gethostname())] + [x509.IPAddress(ipaddress.ip_address(a)) for a in {"127.0.0.1", *ips()}]
    now = datetime.now(timezone.utc)
    c = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(k.public_key()).serial_number(x509.random_serial_number())
         .not_valid_before(now - timedelta(days=1)).not_valid_after(now + timedelta(days=825))
         .add_extension(x509.SubjectAlternativeName(alt), False).sign(k, hashes.SHA256()))
    CERT.mkdir(exist_ok=True)
    key.write_bytes(k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    crt.write_bytes(c.public_bytes(serialization.Encoding.PEM))
    return key, crt


def ips():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("192.168.0.1", 9))  # no packet is sent: only picks the address of the way out
        return [s.getsockname()[0]]
    except OSError:
        return []
    finally:
        s.close()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--http", action="store_true", help="no https: cameras then work only at http://localhost")
    a = ap.parse_args()
    live.db.dotenv()  # the repo's .env -> the team DB on any PC (FITMATE_NO_DB=1: off)
    s = "http" if a.http else "https"
    for h in ["localhost"] + ips():
        print(f"{s}://{h}:{a.port}/?key={KEY}", flush=True)
    print(f"포트포워딩했다면 다른 곳에서: {s}://<공인 IP>:{a.port}/?key={KEY}", flush=True)
    k, c = (None, None) if a.http else cert()
    # open the models now, not at the first viewer: on this CPU they take ~1 min, and the 11-29 test gave up before
    threading.Thread(target=lambda: (live.yolo(live.HELD), live.yolo(live.POSE), live.match.nets()), daemon=True).start()
    uvicorn.run(app, host="0.0.0.0", port=a.port, ssl_keyfile=k and str(k), ssl_certfile=c and str(c), log_level="warning")


if __name__ == "__main__":
    main()
