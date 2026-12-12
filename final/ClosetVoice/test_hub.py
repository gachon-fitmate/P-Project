"""python ClosetVoice/test_hub.py <ClosetCam 폴더> : 가짜 파이·가짜 DB·가짜 입출고 기록으로 hub.py 시험"""

import hashlib
import json
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path
from unittest.mock import Mock

from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
from websockets.sync.server import serve

import hub

clock = iter(range(1, 100))


def move(name, action, kind="미등록"):
    t = next(clock)
    return {
        "item": name,
        "kind": kind,
        "action": action,
        "start": t,
        "end": t + 0.5,
        "to": f"2026-12-10T22:00:{t:02d}",
        "candidates": [],
        "odd": False,
        "twin": None,
        "new": True,
        "crop": f"track/{name}.jpg",
    }


log = [
    move("U1", "in"),
    move("U2", "in"),
    move("U2", "out"),
    move("U3", "in"),
    {"resolve": "U3", "as": "top-1"},
    {**move("U4", "in", "확인필요"), "candidates": ["top-1", "U1"]},
    move("top-2", "in", "등록"),
    move("U5", "out"),
    move("U6", "in"),
]
pairs = [
    {"garment": "U1", "action": "in", "slot": 4},
    {"garment": "top-2", "action": "in", "slot": 2},
]
dump = lambda rows: "".join(json.dumps(v, ensure_ascii=False) + "\n" for v in rows)  # noqa: E731


def fake_door(ws):
    ws.send('{"door": "open"}')
    time.sleep(5)


with tempfile.TemporaryDirectory() as d, serve(fake_door, "127.0.0.1", 0) as pi_door:
    threading.Thread(target=pi_door.serve_forever, daemon=True).start()
    cam = Path(d)
    out = cam / "doorcam"
    (out / "track").mkdir(parents=True)
    shutil.copy(Path(sys.argv[1]) / "track.py", cam)
    (out / "track.jsonl").write_text(dump(log), encoding="utf-8")
    (out / "pairs.jsonl").write_text(dump(pairs) + '{"gar', encoding="utf-8")
    (out / "track/U1.jpg").write_bytes(b"jpg")
    (cam / "db_cache").mkdir()
    ids = {"top-1": "00000000-0000-0000-0000-000000000001"}
    (cam / "db_cache/ids.json").write_text(json.dumps(ids), encoding="utf-8")
    app = FastAPI()
    photos = cam / "demo"
    photos.mkdir()
    (photos / "top_레드.jpg").write_bytes(b"red")
    door_url = f"ws://127.0.0.1:{pi_door.socket.getsockname()[1]}/live"
    registration = hub.extend(app, "secret", cam, door_url, photos)
    with TestClient(app) as web:

        def box():
            clothes = web.get("/hub/unregistered").json()["clothes"]
            return [(v["garment"], v["result"], v["slot"]) for v in clothes]

        # 나간 U2·U5 와 등록된 옷으로 밝혀진 U3 는 없다. 새로 들어온 것부터
        assert box() == [("U6", "미등록", None), ("U4", "확인필요", None), ("U1", "미등록", 4)], (
            box()
        )
        assert web.get("/hub/unregistered/U1/photo").content == b"jpg"
        assert web.get("/hub/unregistered/U4/photo").status_code == 404
        assert web.get("/hub/unregistered/..%2F..%2Ftrack.py/photo").status_code == 404
        assert web.get("/hub/door").json() == {"door": "open"}
        real = web.get("/hub/closet").json()
        assert (real["door"], real["led"], real["strangers"]) == ("open", False, [None, None, 4])
        assert [(m["action"], m["kind"], m["id"]) for m in real["moves"][:5]] == [
            ("in", "미등록", None),
            ("out", "미등록", None),
            ("in", "등록", None),
            ("in", "확인필요", None),
            ("in", "등록", ids["top-1"]),
        ], real
        other = {"X-Closet": "00000000-0000-0000-0000-000000000009"}
        assert web.get("/hub/closet", headers=other).status_code == 404
        try:  # 다른 옷장에는 실제 옷장의 변화를 알리지 않는다
            with web.websocket_connect("/ws/closet", headers=other) as ws:
                ws.receive_text()
            raise AssertionError("다른 옷장이 /ws/closet 에 붙었습니다")
        except WebSocketDisconnect:
            pass
        # 문 카메라가 events.jsonl 에 한 줄 쓰면 화면에 "changed" 가 간다
        with web.websocket_connect("/ws/closet") as closet:
            assert closet.receive_text() == "hello"
            (cam / "events.jsonl").write_text('{"type": "칸"}\n', encoding="utf-8")
            assert closet.receive_text() == "changed"

        # 등록: DB 에서 다시 읽어 확인돼야 saved
        photo = b"png"
        row = {
            "id": "id-1",
            "category": "top",
            "image_path": "u/1.png",
            "image_bucket": "b",
            "image_sha256": hashlib.sha256(photo).hexdigest(),
        }
        db = Mock()
        read = db.table.return_value.select.return_value.eq.return_value.execute
        load = db.storage.from_.return_value.download
        state = lambda: web.get("/hub/registration").json()["state"]  # noqa: E731
        hub.time = Mock(wraps=time, sleep=Mock())  # 다시 확인할 때 기다리지 않는다
        save = registration().wrap(lambda results, client: dict(row))
        assert web.post("/hub/registering", json={"garment": "../x"}).status_code == 422
        web.post("/hub/registering", json={"garment": "U1"})
        assert state() == "ready"
        read.side_effect = OSError("끊김")
        save([], client=db)
        assert (
            state() == "unchecked" and len(box()) == 3
        )  # 저장은 했지만 확인 못 함: 아직 문을 열면 안 된다
        read.side_effect, read.return_value.data, load.return_value = None, [dict(row)], photo
        assert state() == "saved" and [v[0] for v in box()] == [
            "U6",
            "U4",
        ]  # 확인되면 보관함에서 빠진다
        assert [json.loads(x) for x in (out / "claims.jsonl").read_text().splitlines()] == [
            {"garment": "U1", "db_id": "id-1"}
        ]
        load.return_value = b"broken"
        save([], client=db)
        assert state() == "failed"
        read.return_value.data = []
        save([], client=db)
        assert state() == "failed"
        try:
            registration().wrap(Mock(side_effect=ValueError("종류 없음")))([], client=db)
            raise AssertionError("오류를 삼켰다")
        except ValueError:
            assert state() == "failed"
        assert len((out / "claims.jsonl").read_text().splitlines()) == 1

        # 이미 등록된 옷이었다: 닮은 옷을 보여 주고, 고르면 보관함에서 빠진다. 나간 옷(U2)은 받지 않는다
        alike = {v["garment"]: v["alike"] for v in web.get("/hub/unregistered").json()["clothes"]}
        shirt = "00000000-0000-0000-0000-000000000001"
        assert alike == {"U6": [], "U4": [shirt]}, alike
        assert web.post("/hub/known", json={"garment": "U4", "id": "x"}).status_code == 422
        assert web.post("/hub/known", json={"garment": "U2", "id": shirt}).status_code == 404
        assert web.post("/hub/known", json={"garment": "U4", "id": shirt}).json() == {"ok": True}
        assert [v[0] for v in box()] == ["U6"]
        assert json.loads((out / "claims.jsonl").read_text().splitlines()[-1]) == {
            "garment": "U4",
            "db_id": shirt,
        }

        assert web.post("/hub/led", json={"slots": [3]}).status_code == 503  # 파이 없음
        assert web.post("/hub/led", json={"slots": [9]}).status_code == 422
        try:
            with web.websocket_connect("/ws/led?key=wrong") as pi:
                pi.receive_text()
            raise AssertionError("틀린 key 로 붙었다")
        except WebSocketDisconnect:
            pass
        # 시연: 진짜 기록은 그대로 두고 D 번호로 들어왔다가, 나가거나 답하면 빠진다
        before = (out / "track.jsonl").read_bytes(), (out / "claims.jsonl").read_bytes()
        demo = lambda **move: web.post("/hub/demo", json=move)  # noqa: E731
        assert web.get("/hub/demo").json() == {"photos": ["top_레드"]}
        assert demo(photo="top_레드", slot=6).json() == {"garment": "D1"}
        assert demo(photo="top_레드", unsure=True, alike=[shirt]).json() == {"garment": "D2"}
        assert demo(photo="../track").status_code == 404 and demo(garment="D9").status_code == 404
        shown = web.get("/hub/unregistered").json()["clothes"]
        got = [(v["garment"], v["result"], v["slot"], v["alike"], v["demo"]) for v in shown]
        assert got[0] == ("D2", "확인필요", None, [shirt], True), got
        assert got[1:] == [("D1", "미등록", 6, [], True), ("U6", "미등록", None, [], False)], got
        assert web.get("/hub/unregistered/D1/photo").content == b"red"
        # 목록에서 빼기: 보관함에서만 빠지고, 다시 빼거나 없는 번호는 받지 않는다
        assert demo(photo="top_레드").json() == {"garment": "D3"}
        assert web.post("/hub/dismiss", json={"garment": "D3"}).json() == {"ok": True}
        assert "D3" not in [v[0] for v in box()]
        assert web.post("/hub/dismiss", json={"garment": "D3"}).status_code == 404
        assert web.post("/hub/dismiss", json={"garment": "../x"}).status_code == 422
        assert demo(garment="D1").status_code == 200 and [v[0] for v in box()] == ["D2", "U6"]
        assert web.post("/hub/known", json={"garment": "D2", "id": shirt}).json() == {"ok": True}
        assert [v[0] for v in box()] == ["U6"]
        assert before == ((out / "track.jsonl").read_bytes(), (out / "claims.jsonl").read_bytes())
        hub.transcribe = lambda wav: "상의 보여줘"
        assert web.post("/hub/transcribe", content=b"RIFFxx").json() == {"text": "상의 보여줘"}
        assert web.post("/hub/transcribe", content=b"xx").status_code == 400
        assert web.post("/hub/transcribe", content=b"RIFF" + b"0" * 1_000_000).status_code == 413
        hub.transcribe = Mock(side_effect=OSError("끊김"))
        assert web.post("/hub/transcribe", content=b"RIFFxx").status_code == 502
        hub.open_live = lambda sdp: "answer to " + sdp
        assert web.post("/hub/live", json={"sdp": "v=0"}).json() == {"sdp": "answer to v=0"}
        assert web.post("/hub/live", json={"sdp": ""}).status_code == 422
        hub.open_live = Mock(side_effect=OSError("끊김"))
        assert web.post("/hub/live", json={"sdp": "v=0"}).status_code == 502
        with web.websocket_connect("/ws/led?key=secret") as pi:
            seen = []

            def fake_pi():
                for _ in range(3):
                    m = json.loads(pi.receive_text())
                    seen.append("off" if m.get("all_off") else m["slot"])
                    pi.send_text(json.dumps({"id": m["id"], "ok": True, "reply": "OK"}))

            t = threading.Thread(target=fake_pi)
            t.start()
            assert web.post("/hub/led", json={"slots": [3, 5]}).json() == {"ok": True}
            t.join()
            assert seen == ["off", 6, 4], seen  # 기록 칸 3·5 = 옷장 앞에서 6·4번째 LED
    # 앱이 만든 다른 옷장: 실제 옷장의 문 카메라·시연·LED 는 안 보이고 건드리지 못하며, 등록은 그 사용자로 저장된다
    me, claims = "11111111-1111-1111-1111-111111111111", (out / "claims.jsonl").read_bytes()
    with TestClient(app, headers={"X-Closet": me}) as other:
        assert other.get("/hub/unregistered").json() == {"clothes": []}
        assert other.get("/hub/demo").json() == {"photos": []}
        assert other.get("/hub/door").json() == {"door": None}
        assert other.get("/hub/unregistered/U6/photo").status_code == 404
        for path, body in {
            "/hub/known": {"garment": "U6", "id": shirt},
            "/hub/dismiss": {"garment": "U6"},
            "/hub/demo": {"photo": "top_레드"},
            "/hub/led": {"slots": [3]},
        }.items():
            assert other.post(path, json=body).status_code in (404, 503), path
        other.post("/hub/registering", json={"garment": "U6"})
        token, got = hub.CLOSET.set(me), {}
        read.return_value.data, load.return_value = [dict(row)], photo
        registration().wrap(lambda results, client, user_id: got.update(id=user_id) or dict(row))(
            [], client=db
        )
        hub.CLOSET.reset(token)
        assert got == {"id": me} and (out / "claims.jsonl").read_bytes() == claims
        assert other.get("/hub/registration").json() == {"state": "saved"}
    with TestClient(app) as web:
        assert web.get("/hub/registration").json() == {
            "state": "failed"
        }  # 남의 등록과 섞이지 않는다
        assert len(web.get("/hub/unregistered").json()["clothes"]) == 1
limited = hub.capped(lambda: "ok")
assert [limited() for _ in range(hub.ANALYSES[1] + 1)][-1] == "ok"  # 원래 옷장
hub.CLOSET.set("a")
assert [limited() for _ in range(hub.ANALYSES[0])][-1] == "ok"
try:
    limited()
    raise AssertionError("한도를 넘었다")
except RuntimeError:
    pass
hub.CLOSET.set("b")
assert limited() == "ok"
hub.CLOSET.set(None)
assert hub.without_gone(lambda name: {"name": name, "source_path": 1, "analyzed_at": 2})("a") == {
    "name": "a"
}
print("hub ok")
