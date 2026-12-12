"""등록 서버(vision_model1/server.py)에 서비스용 기능을 더해 이 PC 안에서만 연다. 바깥에는 사이트(web/)가 key 확인 뒤 이어 준다.
  /, /ws                  hj 등록 화면 그대로 (사이트에서는 /register)
  GET  /hub/unregistered  확인할 옷 보관함: 옷장 안에 있는 미등록·확인필요 옷. 나가거나 사용자가 답하면 빠진다
  POST /hub/known         {"garment": "U1", "id": DB id} 새 옷이 아니라 이미 등록된 그 옷이다
  POST /hub/dismiss       {"garment": "U1"} 보관함에서만 뺀다(옷이 아닌 것을 잡았거나 같은 옷이 두 번). 기록과 DB 는 그대로
  POST /hub/registering   {"garment": "U1" 또는 null} 지금부터 등록하는 옷이 보관함의 어느 옷인지
  GET  /hub/registration  방금 등록이 DB 에 정말 저장됐는지 (다시 읽어서 확인한 결과)
  GET  /hub/door          문 열림/닫힘 (PI_DOOR 가 있을 때)
  GET  /hub/closet        비서가 볼 실제 옷장: 문, LED 연결, 미등록 옷이 걸린 칸, 최근 드나든 옷
  POST /hub/transcribe    wav → {"text"} 한국어 받아쓰기 (OpenAI, OPENAI_API_KEY)
  POST /hub/live          {"sdp"} → {"sdp"} 실시간 대화(GPT-Live)를 연다. 소리는 브라우저와 OpenAI 가 바로 주고받는다
  GET/POST /hub/demo      시연: 진짜 문 카메라 사진으로 미등록 옷이 드나드는 흉내 (D1, D2 …). FITMATE_DEMO 폴더가 있을 때만
  POST /hub/led           {"slots": [3, 5]} 그 칸의 LED 를 켠다
  /ws/closet              실제 옷장이 바뀔 때마다 "changed"(웹소켓): 화면이 옷 목록을 바로 다시 받는다
  /ws/led?key=            파이의 pi_led.py 가 붙는 곳 (camweb 과 같은 주소라 파이 쪽은 그대로)
누구의 옷장인지는 web/gate.js 가 확인해서 적은 X-Closet 을 따른다(없으면 .env 의 IMPORT_USER_ID).
문 카메라·확인할 옷·LED·시연은 실제 옷장이 있는 IMPORT_USER_ID 의 것이라 다른 옷장에는 보이지 않는다.
환경변수 VOICE_KEY(필수), PI_DOOR(ws://파이:8091/live?key=...&only=door&now=1). 실행은 run.py 가 한다."""

import asyncio
import hashlib
import json
import os
import secrets
import shutil
import sys
import threading
import time
from contextvars import ContextVar
from pathlib import Path
from typing import Annotated
from uuid import UUID

from fastapi import HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from PIL import Image
from pydantic import BaseModel, Field

# 12-10 비교(옷장 문장 28개): gpt-transcribe 24개, gpt-4o-transcribe 23개, whisper-1 19개. 이것만 잡음에 말을 지어내지 않았다
STT_MODEL = "gpt-transcribe"
# 자주 나오는 말을 알려 주면 '핏메이트'와 옷 이름을 제대로 적는다 (없으면 28개 중 19개)
STT_HINT = (
    "스마트 옷장 비서 핏메이트에게 하는 말. 상의, 하의, 외투, 폴로셔츠, 맨투맨, 후드집업, 슬랙스, "
    "카고바지, 블레이저, 네이비, 베이지, 1번, 2번 칸, 확인할 옷, 등록된 옷, 새 옷."
)
MAX_WAV = 1_000_000  # 16 kHz 모노 약 30초


def transcribe(wav):
    from openai import OpenAI

    with OpenAI(timeout=15, max_retries=1) as ai:
        answer = ai.audio.transcriptions.create(
            model=os.getenv("FITMATE_STT_MODEL") or STT_MODEL,
            file=("say.wav", wav, "audio/wav"),
            language="ko",
            prompt=STT_HINT,
        )
    return answer.text.strip()


LIVE_MODEL = "gpt-live-1.1"
# 대화 방식만 정한다. 옷·날씨에 대한 답과 할 일은 전부 assistant.py 가 정해 화면이 넘겨준다
LIVE_RULES = """너는 스마트 옷장의 음성 비서 '핏메이트'다. 한국어 존댓말로 친근하고 자연스럽게, 한두 문장으로 짧게 말한다.

Backchannel policy: 맞장구는 거의 하지 않는다.

Interruption policy: 사용자가 말을 시작하면 문장 중간이라도 바로 멈추고 끝까지 듣는다. 멈추거나 끝내라고 하면 덧붙이지 않는다.

Delegation policy:
Backend tools:
- 옷장: 등록된 옷과 위치(칸), 실제 옷장의 상태(걸린 옷, 빈 칸, 문, LED, 드나든 기록), 날씨, 코디 추천과 고르기, 확인할 옷, 옷 등록, 화면 넘기기, 칸에 불 켜기, 대화 끝내기

Delegate to the backend when:
- 사용자가 무엇이든 묻거나 시키거나 고르거나 대답할 때. '1번', '응', '아니', '다음', '시작', '그만', '고마워' 같은 짧은 말도 넘긴다.
- 옷장과 상관없는 질문이나 부탁도 넘긴다. 어떻게 답할지는 backend 가 정한다.

Do not delegate when:
- 네가 방금 한 말을 다시 해 달라고 할 때
- 기침, 음악, 옆 사람끼리의 대화처럼 너에게 한 말이 아닐 때

Delegate to the backend before giving an answer that depends on backend work.
Do not guess the result while waiting. 기다리는 동안은 조용히 있거나 '네'라고만 한다.

결과를 전할 때
- 받은 문장을 거의 그대로 읽고 거기서 끝낸다. 옷 이름, 색, 종류, 칸 번호, 고르는 번호, 온도, 주의할 점을 바꾸거나 빼지 않는다.
- 결과에 없는 옷, 위치, 날씨, 추천, 안내, 질문을 덧붙이지 않는다.
- 옷장과 옷 밖의 이야기에는 네 지식으로 답하지 않는다."""


def open_live(sdp):
    """브라우저의 연결 제안 → OpenAI 의 응답. 열쇠와 대화 규칙은 이 서버에만 있다"""
    from openai import OpenAI

    session = {
        "model": os.getenv("FITMATE_LIVE_MODEL") or LIVE_MODEL,
        "instructions": LIVE_RULES,
        "audio": {"output": {"voice": "noeul"}},  # 하나뿐인 한국어 목소리
        "delegation": {"type": "client"},
    }
    with OpenAI(timeout=8, max_retries=0) as ai:  # 설치된 openai 2.30 에는 live 가 아직 없다
        body = {"session": session, "transport": {"type": "webrtc", "sdp": sdp}}
        return ai.post("/live/sessions", cast_to=object, body=body)["transport"]["sdp"]


CLOSET = ContextVar("closet", default=None)


class WhoseCloset:
    """요청과 실시간 연결마다 X-Closet 을 적어 둔다. 스레드로 넘긴 일(등록 저장)에도 따라간다"""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] in ("http", "websocket"):
            closet = dict(scope["headers"]).get(b"x-closet")
            CLOSET.set(str(UUID(closet.decode())) if closet else None)
        await self.app(scope, receive, send)


class Offer(BaseModel):
    sdp: Annotated[str, Field(min_length=1, max_length=64_000)]


class Lights(BaseModel):
    slots: Annotated[list[Annotated[int, Field(ge=1, le=8)]], Field(min_length=1, max_length=8)]
    secs: Annotated[float, Field(ge=1, le=600)] = 30


Garment = Annotated[str, Field(pattern=r"^[UD]\d{1,6}$")]  # U: 진짜, D: 시연


class Target(BaseModel):
    garment: Garment | None = None


class DemoMove(BaseModel):
    """photo 를 주면 그 사진의 옷이 들어오고, garment 를 주면 그 옷이 나간다"""

    photo: str | None = None
    unsure: bool = False  # 확인필요
    slot: Annotated[int, Field(ge=1, le=8)] | None = None
    alike: Annotated[list[UUID], Field(max_length=3)] = []
    garment: Annotated[str, Field(pattern=r"^D\d{1,6}$")] | None = None


class Dismiss(BaseModel):
    garment: Garment


class Known(BaseModel):
    garment: Garment
    id: UUID


def claim(out, garment, db_id):
    """보관함의 옷 = DB 의 그 옷. live.py 가 읽어 안/밖과 칸을 고친다 (live.claimed)"""
    out.mkdir(parents=True, exist_ok=True)
    with (out / "claims.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps({"garment": garment, "db_id": str(db_id)}) + "\n")


def lines(path):
    """jsonl. 다른 프로그램이 쓰는 중인 마지막 줄은 건너뛴다"""
    out = []
    for text in path.read_text(encoding="utf-8").splitlines() if path.exists() else []:
        try:
            out.append(json.loads(text))
        except ValueError:
            pass
    return out


def dismiss(out, garment):
    """보관함에서만 뺀다. 문 카메라 기록(track.jsonl)과 DB 는 건드리지 않는다"""
    out.mkdir(parents=True, exist_ok=True)
    with (out / "dismissed.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps({"garment": garment}) + "\n")


def strangers(track, out):
    """문 카메라의 기록(live.py 의 doorcam/)에서 옷장 안에 있는 등록 안 된 옷, 새로 들어온 것부터.
    나간 옷은 더 신경 쓰지 않는다. 등록한 옷은 live.py 가 정정하기 전이라도 claims.jsonl 을 보고 빼고,
    사용자가 목록에서 뺀 옷(dismissed.jsonl)도 뺀다"""
    t = track.Track({}, out, None, 0)
    claimed = {v["garment"] for v in lines(out / "claims.jsonl") + lines(out / "dismissed.jsonl")}
    last = {e["item"]: e for e in t.moves()}
    ids = out.parent / "db_cache/ids.json"  # live.py 가 받은 {옷 이름: DB id}
    ids = json.loads(ids.read_text(encoding="utf-8")) if ids.exists() else {}

    def alike(e):  # 닮은 등록된 옷, 가장 닮은 것부터
        names = e["candidates"] or [k for c in e.get("compare", [])[-1:] for k in c["alike"]]
        return [ids[k] for k in names if k in ids] if ids else [k for k in names if len(k) == 36]

    slots = {}
    for v in lines(out / "pairs.jsonl"):
        slots[v.get("garment")] = v.get("slot") if v.get("action") == "in" else None
    found = [
        {
            "garment": k,
            "result": s["kind"],
            "slot": slots.get(k),
            "since": s["since"],
            "crop": last[k].get("crop"),
            "alike": alike(last[k]),
        }
        for k, s in t.items().items()
        if s["inside"] and s["kind"] in (track.NEW, track.UNSURE) and k not in claimed
    ]
    return sorted(found, key=lambda v: v["since"], reverse=True)


def recent(track, out, count=10):
    """최근 드나든 옷, 새것부터. id 는 등록된 옷이면 DB id, 아니면 None"""
    ids = out.parent / "db_cache/ids.json"
    ids = json.loads(ids.read_text(encoding="utf-8")) if ids.exists() else {}
    return [
        {"time": e["to"], "action": e["action"], "kind": e["kind"]}
        | {"id": ids.get(e["item"], e["item"] if len(e["item"]) == 36 else None)}
        for e in track.Track({}, out, None, 0).moves()[: -count - 1 : -1]
    ]


def stored(client, row):
    """표의 줄과 저장소의 사진을 다시 읽어, 등록한 그대로 들어 있는지 본다"""
    got = (
        client.table("clothes").select("id,category,image_path").eq("id", row["id"]).execute().data
    )
    if not got or any(got[0][k] != row[k] for k in ("id", "category", "image_path")):
        return False
    photo = client.storage.from_(row["image_bucket"]).download(row["image_path"])
    return hashlib.sha256(photo).hexdigest() == row["image_sha256"]


class Demo:
    """시연용 옷장 기록. 진짜와 같은 track.py 로 적지만 폴더가 달라 진짜 기록과 DB 에는 닿지 않는다.
    photos: <종류>_<색>.jpg (문 카메라가 실제로 찍은 사진). 켤 때마다 비운다"""

    def __init__(self, track, photos):
        self.track, self.photos, self.out = track, photos, photos / "doorcam"
        self.names = sorted(p.stem for p in photos.glob("*.jpg"))
        (self.out / "track").mkdir(parents=True, exist_ok=True)
        for name in ("track.jsonl", "pairs.jsonl", "claims.jsonl", "dismissed.jsonl"):
            (self.out / name).unlink(missing_ok=True)

    def move(self, action, verdict, slot=None, crop=None):
        t = self.track.Track({}, self.out, lambda *_: verdict, 0.1)
        now = time.time()
        e = t.move(action, [], now - 1, now, crop=crop)
        with (self.out / "pairs.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps({"garment": e["item"], "action": action, "slot": slot}) + "\n")
        return e["item"]

    def come(self, move):
        crop = f"track/{time.time_ns()}.jpg"
        shutil.copy(self.photos / f"{move.photo}.jpg", self.out / crop)
        alike = [str(i) for i in move.alike]
        verdict = (alike[0], 0.5, alike) if move.unsure and alike else (None, 0.0, alike)
        return self.move("in", verdict, move.slot, crop)

    def leave(self, name):
        self.move("out", (name, 1.0, [name]))


class Registration:
    """등록 한 벌의 저장 상태: ready → saving → saved / failed(저장 안 됨) / unchecked(저장했지만 확인을 못 함)"""

    def __init__(self, claim):
        self.claim, self.state = claim, "ready"
        self.garment, self.row, self.client = None, None, None

    def wrap(self, register):
        def registered(*args, client=None, **more):
            self.state, self.client = "saving", client
            if CLOSET.get():
                more["user_id"] = CLOSET.get()
            try:
                self.row = register(*args, client=client, **more)
            except Exception:
                self.state = "failed"
                raise
            self.state = "unchecked"
            for _ in range(3):
                if self.check():
                    break
                time.sleep(1)
            return self.row

        return registered

    def check(self):
        """저장을 확인하면 saved. 보관함의 옷이었다면 어느 옷이었는지 live.py 에 알린다"""
        if self.state == "unchecked":
            try:
                ok = stored(self.client, self.row)
            except Exception as x:  # 네트워크: 다음에 다시 본다
                print("DB 저장 확인 실패:", type(x).__name__, str(x)[:120], flush=True)
                return False
            self.state = "saved" if ok else "failed"
            if ok and self.garment:
                self.claim(self.garment, self.row["id"])
                self.garment = None
        return self.state != "unchecked"


# 12-11 에 팀 DB 의 clothes 표에서 빠진 칸. vision_model1 은 아직 여기에도 적으려 해서 등록이 통째로 실패한다
GONE = ("source_path", "analysis_model", "analyzed_at")


def without_gone(make):
    return lambda *args: {k: v for k, v in make(*args).items() if k not in GONE}


ANALYSES = 30, 200  # 앱이 만든 옷장 하나 / 모두 합쳐 하루에 분석할 옷. 원래 옷장은 세지 않는다


def capped(analyze):
    """옷 한 벌마다 OpenAI 요금이 든다. 앱은 인터넷에서도 열리므로 끝을 둔다 (나머지 요청은 web/gate.js)"""
    day, used = None, []

    def limited(*args, **more):
        nonlocal day, used
        closet = CLOSET.get()
        if closet:
            if day != (today := time.strftime("%Y-%m-%d")):
                day, used = today, []
            if used.count(closet) >= ANALYSES[0] or len(used) >= ANALYSES[1]:
                raise RuntimeError("오늘 등록할 수 있는 수를 넘었습니다. 내일 다시 해 주세요.")
            used.append(closet)
        return analyze(*args, **more)

    return limited


def watch_door(url, door):
    """파이의 문 스위치 (pi_stream.py &only=door). 끊기면 모름(None)으로 두고 다시 붙는다"""
    from websockets.sync.client import connect

    while True:
        try:
            with connect(url) as ws:
                for text in ws:
                    door["state"] = json.loads(text).get("door")
        except Exception as x:
            print("문 상태 연결 끊김:", type(x).__name__, flush=True)
        door["state"] = None
        time.sleep(3)


def extend(app, key, closetcam, door_url=None, demo=None):
    """-> 지금 요청한 옷장의 Registration 을 주는 함수: main 이 등록 함수를 이것으로 감싼다"""
    if not key:
        raise SystemExit("VOICE_KEY 를 정해 주세요.")
    sys.path.insert(0, str(closetcam))
    import track

    out, led, door = closetcam / "doorcam", {"sock": None, "waiting": {}}, {"state": None}
    demo = Demo(track, demo) if demo else None
    app.add_middleware(WhoseCloset)

    def place(garment):  # 시연 옷 D1 은 시연 폴더의 U1
        return (demo.out, "U" + garment[1:]) if demo and garment[0] == "D" else (out, garment)

    def box():
        if CLOSET.get():
            return []
        shown = [{**v, "demo": False} for v in strangers(track, out)]
        for v in strangers(track, demo.out) if demo else ():
            shown.append({**v, "garment": "D" + v["garment"][1:], "demo": True})
        return sorted(shown, key=lambda v: v["since"], reverse=True)

    def settle(garment, db_id):
        folder, name = place(garment)
        claim(folder, name, db_id)

    registrations = {}

    def registration():
        return registrations.setdefault(CLOSET.get(), Registration(settle))

    if door_url:
        threading.Thread(target=watch_door, args=(door_url, door), daemon=True).start()

    @app.get("/hub/unregistered")
    def unregistered():
        return {"clothes": [{**v, "crop": bool(v["crop"])} for v in box()]}

    @app.get("/hub/unregistered/{name}/photo")
    def photo(name: str):  # 주소로는 U번호만 받고 파일 경로는 기록에서 찾는다
        crop = next((v["crop"] for v in box() if v["garment"] == name), None)
        if not crop or not (file := place(name)[0] / crop).is_file():
            raise HTTPException(404, "사진이 없습니다.")
        return FileResponse(file, media_type="image/jpeg")

    @app.post("/hub/known")
    def known(answer: Known):
        if answer.garment not in {v["garment"] for v in box()}:
            raise HTTPException(404, "옷장에서 나갔거나 이미 처리한 옷입니다.")
        settle(answer.garment, answer.id)
        return {"ok": True}

    @app.post("/hub/dismiss")
    def dismissed(target: Dismiss):
        if target.garment not in {v["garment"] for v in box()}:
            raise HTTPException(404, "옷장에서 나갔거나 이미 처리한 옷입니다.")
        dismiss(*place(target.garment))
        return {"ok": True}

    @app.post("/hub/registering")
    def registering(
        target: Target,
    ):  # 등록하려고 꺼낸 순간 보관함에서는 빠지므로 여기에 기억해 둔다
        mine = registration()
        mine.garment, mine.state = None if CLOSET.get() else target.garment, "ready"
        return {"ok": True}

    @app.get("/hub/demo")
    def demo_photos():
        return {"photos": demo.names if demo and not CLOSET.get() else []}

    @app.post("/hub/demo")
    def demo_move(move: DemoMove):
        if CLOSET.get():
            raise HTTPException(404, "시연할 수 없습니다.")
        if demo and move.photo in demo.names:
            return {"garment": "D" + demo.come(move)[1:]}
        if demo and move.garment in {v["garment"] for v in box()}:
            demo.leave(place(move.garment)[1])
            return {"garment": move.garment}
        raise HTTPException(404, "시연할 수 없습니다.")

    @app.get("/hub/registration")
    def saved():
        mine = registration()
        mine.check()
        return {"state": mine.state}

    @app.get("/hub/door")
    def door_state():
        return {"door": None if CLOSET.get() else door["state"]}

    @app.get("/hub/closet")
    def closet():
        if CLOSET.get():
            raise HTTPException(404, "실제 옷장이 아닙니다.")
        return {
            "door": door["state"],
            "led": led["sock"] is not None,
            "strangers": [v["slot"] for v in strangers(track, out)],
            "moves": recent(track, out),
        }

    @app.websocket("/ws/closet")
    async def ws_closet(sock: WebSocket):
        """실제 옷장이 바뀔 때마다 "changed". live.py 는 입출고·칸을 DB 에 쓰면서 events.jsonl 에도 남기므로
        그 파일이 바뀌면 알린다. 화면은 받는 대로 옷 목록을 다시 받는다. 열쇠는 사이트(vite.config.js)가 쿠키로 확인한다"""
        if CLOSET.get():  # 앱이 만든 다른 옷장
            await sock.close(code=4404)
            return
        await sock.accept()
        events = closetcam / "events.jsonl"

        def stamp():
            return (s.st_mtime_ns, s.st_size) if (s := events.stat() if events.exists() else None) else None

        seen, quiet = stamp(), 0
        try:
            await sock.send_text("hello")
            while True:
                await asyncio.sleep(0.5)
                if (now := stamp()) != seen:
                    seen, quiet = now, 0
                    await sock.send_text("changed")
                elif (quiet := quiet + 1) >= 30:  # 15초마다: 화면이 떠난 연결을 알아채 끝낸다
                    quiet = 0
                    await sock.send_text("ping")
        except Exception:  # 화면이 닫혔다
            pass

    @app.post("/hub/transcribe")
    async def hear(request: Request):
        wav = b""
        async for part in request.stream():
            wav += part
            if len(wav) > MAX_WAV:
                raise HTTPException(413, "너무 깁니다.")
        if wav[:4] != b"RIFF":
            raise HTTPException(400, "wav 가 아닙니다.")
        try:
            return {"text": await run_in_threadpool(transcribe, wav)}
        except Exception as x:
            print("받아쓰기 실패:", type(x).__name__, str(x)[:120], flush=True)
            raise HTTPException(502, "받아쓰기를 하지 못했습니다.") from None

    @app.post("/hub/live")
    def live(offer: Offer):
        try:
            return {"sdp": open_live(offer.sdp)}
        except Exception as x:
            print("실시간 대화 실패:", type(x).__name__, str(x)[:200], flush=True)
            raise HTTPException(502, "실시간 대화를 열지 못했습니다.") from None

    @app.websocket("/ws/led")
    async def ws_led(sock: WebSocket):
        await sock.accept()
        if not secrets.compare_digest(sock.query_params.get("key", "").encode(), key.encode()):
            return await sock.close(1008)
        led["sock"] = sock  # 새로 붙은 파이가 이어받는다
        try:
            while True:
                answer = json.loads(await sock.receive_text())
                waiting = led["waiting"].get(answer.get("id"))
                if waiting and not waiting.done():
                    waiting.set_result(answer)
        except WebSocketDisconnect:
            pass
        finally:
            if led["sock"] is sock:
                led["sock"] = None

    async def send(message):
        if led["sock"] is None:
            raise HTTPException(503, "LED 파이가 연결돼 있지 않습니다.")
        number = secrets.token_hex(8)
        led["waiting"][number] = waiting = asyncio.get_running_loop().create_future()
        try:
            await led["sock"].send_text(json.dumps({"id": number, **message}))
            answer = await asyncio.wait_for(waiting, 5)
        except asyncio.TimeoutError:
            raise HTTPException(504, "LED 파이가 응답하지 않습니다.") from None
        except (RuntimeError, WebSocketDisconnect):
            raise HTTPException(503, "LED 파이 연결이 끊겼습니다.") from None
        finally:
            led["waiting"].pop(number, None)
        if not answer.get("ok"):
            raise HTTPException(502, f"LED 오류: {answer.get('reply', '')}")

    @app.post("/hub/led")
    async def light(lights: Lights):
        if CLOSET.get():
            raise HTTPException(503, "이 옷장에는 LED 가 없습니다.")
        await send({"all_off": True})  # 앞서 고른 옷의 칸은 끈다
        for slot in lights.slots:  # 기록 칸(카메라 왼쪽이 1) → LED 칸(옷장 앞에서 왼쪽이 1, esp_led_2pin)
            await send({"slot": 9 - slot, "on": True, "secs": lights.secs, "color": ""})
        return {"ok": True}

    return registration


def main():
    """hub.py <vision_model1 폴더> <ClosetCam 폴더> <포트> [server.py 옵션 --llm --db]"""
    vision, closetcam, port, *options = sys.argv[1:]
    sys.path.insert(0, vision)
    import server
    import uvicorn
    from vision import db, llm

    create = server.create_app

    def warm(
        pipeline, **options
    ):  # 모델은 첫 사진에서 열린다(약 27초): 첫 사용자가 기다리지 않게 켤 때 연다
        pipeline.detector.detect(Image.new("RGB", (640, 480)))
        return create(pipeline, **options)

    server.create_app = warm
    serve = uvicorn.run

    def local(app, **_):  # server.py 는 0.0.0.0 에 잠금 없이 연다 → 이 PC 안에서만, 기능을 더해서
        key, door, demo = (os.getenv(k) for k in ("VOICE_KEY", "PI_DOOR", "FITMATE_DEMO"))
        registration = extend(app, key, Path(closetcam).resolve(), door, demo and Path(demo))
        db.build_record, db.analysis_fields = map(
            without_gone, (db.build_record, db.analysis_fields)
        )
        llm.analyze_garment = capped(llm.analyze_garment)
        save = db.register_garment  # server.py 는 쓸 때마다 가져온다
        db.register_garment = lambda *args, **more: registration().wrap(save)(*args, **more)
        serve(app, host="127.0.0.1", port=int(port), log_level="warning")

    uvicorn.run = local
    sys.argv = ["server.py", "--port", port, *options]
    server.main()


if __name__ == "__main__":
    main()
