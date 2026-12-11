"""db.py against a fake Supabase REST server: pull keeps photos and keys, push writes only the table's columns, the rest stays local"""
import json, os, tempfile, threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse
import db

ROWS = [{"id": "11111111-aaaa", "user_id": "u1", "name": "셔츠", "image_bucket": "b", "image_path": "u1/1/x.jpg", "image_sha256": "s1",
         "is_available": False, "storage_location": None, "location_verified_at": None},
        {"id": "22222222-bbbb", "user_id": "u1", "name": "셔츠", "image_bucket": "b", "image_path": "u1/2/y.png", "image_sha256": "s2",
         "is_available": False, "storage_location": None, "location_verified_at": None}]
seen = []


class Fake(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, body, kind="application/json"):
        self.send_response(200 if self.headers["apikey"] == "k" else 401)
        self.send_header("Content-Type", kind)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        u = urlparse(self.path)
        if u.path == "/rest/v1/clothes":
            assert parse_qs(u.query)["user_id"] == ["eq.u1"]
            self._send(json.dumps(ROWS).encode())
        else:
            seen.append(("photo", u.path))
            self._send(b"img:" + u.path.encode(), "image/jpeg")

    def do_PATCH(self):
        seen.append(("patch", parse_qs(urlparse(self.path).query)["id"], json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
        self._send(b"")


def test_db():
    srv = HTTPServer(("127.0.0.1", 0), Fake)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    with tempfile.TemporaryDirectory() as d:
        db.CACHE, db.LOCAL = Path(d) / "cache", Path(d) / "local.jsonl"
        os.environ.pop("SUPABASE_URL", None)
        assert not db.on() and db.push({"item": "셔츠"}) == [] and db.garments() == {}  # unset: nothing happens
        os.environ.update(SUPABASE_URL=f"http://127.0.0.1:{srv.server_port}/", SUPABASE_KEY="k", FITMATE_USER_ID="u1")
        assert db.pull(taken=["후드"]) == 2
        g = db.garments()
        assert sorted(g) == ["셔츠", "셔츠·2222"], g  # same name twice: the second gets part of its id
        assert (g["셔츠"] / "front.jpg").read_bytes() == b"img:/storage/v1/object/b/u1/1/x.jpg" and (g["셔츠·2222"] / "front.png").exists()
        n = len(seen)
        (g["셔츠"] / "back.jpg").write_bytes(b"by hand")
        db.pull()  # photos unchanged: not fetched again; the hand-added photo stays
        assert len(seen) == n and (g["셔츠"] / "back.jpg").exists()
        assert db.inside() == {"셔츠": False, "셔츠·2222": False}  # no slot: they start outside the closet
        e = {"item": "셔츠·2222", "action": "in", "start": 1e9, "end": 1e9 + 2, "p": .9, "crop": "track/a.jpg"}
        assert db.push(e) == ["location_verified_at"] and "storage_location" not in seen[-1][2]  # 입고: the slot comes with place()
        _, i, body = seen[-1]
        assert i == ["eq.22222222-bbbb"] and "is_available" not in body and body["location_verified_at"].startswith("2001-09-09T")
        local = json.loads(db.LOCAL.read_text(encoding="utf-8"))
        assert local["id"] == "22222222-bbbb" and local["last_action"] == "in" and local["match_p"] == .9 and "is_available" not in local
        assert db.place("셔츠·2222", 3) == ["storage_location"] and seen[-1][2] == {"storage_location": "3"}
        assert db.inside() == {"셔츠": False, "셔츠·2222": True}  # the cache follows the write (no pull needed after a restart)
        assert db.push({**e, "action": "out"}) == ["location_verified_at", "storage_location"]  # 출고: null
        assert seen[-1][2]["storage_location"] is None and "is_available" not in seen[-1][2]
        assert db.inside() == {"셔츠": False, "셔츠·2222": False}
        f = db.CACHE / "22222222-bbbb" / "row.json"
        for said, inn in (("8번 칸", True), ("33번 칸", False), ("3", True), ("0", False)):  # the rail has slots 1-8 only
            f.write_text(json.dumps({**json.loads(f.read_text(encoding="utf-8")), "storage_location": said}), encoding="utf-8")
            assert db.inside()["셔츠·2222"] is inn, said
        assert db.push({**e, "item": "U3"}) == []  # unregistered: no row
        ROWS.pop()
        db.pull()  # gone from the DB: gone here
        assert sorted(db.garments()) == ["셔츠"]
        os.environ["SUPABASE_KEY"] = "wrong"
        try:
            db.pull()
            raise AssertionError("a wrong key must raise")
        except db.requests.HTTPError:
            pass
        assert sorted(db.garments()) == ["셔츠"]  # the old cache stays
    srv.shutdown()


def test_dotenv():  # a made-up repo: P/.env and P/ClosetCam/; the real .env and DB are never touched
    keys, root, saved = ("SUPABASE_URL", "SUPABASE_KEY", "FITMATE_USER_ID", "FITMATE_NO_DB"), db.ROOT, dict(os.environ)
    try:
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / ".env").write_text('OPENAI_API_KEY=x\nSUPABASE_URL="http://f"\nSUPABASE_KEY=k\nIMPORT_USER_ID=u9\n', encoding="utf-8")
            db.ROOT = Path(d) / "ClosetCam"
            for k in keys:
                os.environ.pop(k, None)
            db.dotenv()
            assert db.env() == ("http://f", "k", "u9")
            assert os.environ.get("OPENAI_API_KEY") == saved.get("OPENAI_API_KEY")  # only the DB's three are read
            os.environ["SUPABASE_KEY"] = "mine"  # the environment wins over the file
            db.dotenv()
            assert db.env()[1] == "mine"
            os.environ["FITMATE_NO_DB"] = "1"  # off, file or not
            db.dotenv()
            assert not db.on()
    finally:
        db.ROOT = root
        os.environ.clear()
        os.environ.update(saved)


if __name__ == "__main__":
    test_db()
    test_dotenv()
    print("ok")
