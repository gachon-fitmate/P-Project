"""live.inside_camera + pi_stream /incam: the Pi's hanger log over HTTP -> pairs on this PC's clock (no camera, no Pi)"""
import json, sys, tempfile, threading, time
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "pi"))
import live, pair, pi_stream  # noqa: E402


class PiClock:  # the Pi's clock 100 s ahead of this PC's
    @staticmethod
    def time():
        return time.time() + 100


def test_inside():
    d = Path(tempfile.mkdtemp())
    log = d / "incam.log"
    log.write_text('09:00:00 옷장 홈 1~8번 감시를 시작합니다.\n09:00:01 {"t": 1, "slot": 8, "dir": "in", "state": "with_clothes"}\n', encoding="utf-8")
    real, pi_stream.time = pi_stream.time, PiClock
    events, live.EVENTS = live.EVENTS, d / "events.jsonl"
    srv = ThreadingHTTPServer(("127.0.0.1", 0), pi_stream.handler(None, "k", log))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_port}/incam?key=k"
    try:
        p, got, stop = pair.Pair(before=2, after=4, slack=1), [], threading.Event()
        said = live.paired(d)
        look = lambda f: [{"slot_id": 1, "state": "with_clothes", "score": .9, "reason": None, "size": list(f.shape[:2])}]  # noqa: E731
        threading.Thread(target=live.inside_camera, args=(url, p, lambda a, b: (got.append((a, b)), said(a, b)), stop,
                                                          live.rail(d, look)), daemon=True).start()
        time.sleep(1.5)  # first answer: the old line (t=1) is before this run and never comes
        now = time.time()
        p.move("in", now - 2, now, item="U1", kind="미등록", crop="track/a.jpg")
        (d / "snap").mkdir()
        live.cv2.imwrite(str(d / "snap" / "20261205-090003.jpg"), live.np.zeros((72, 128, 3), live.np.uint8))
        with log.open("a", encoding="utf-8") as f:  # hung 1 s after the door, on the Pi's clock; then the door shut: a photo
            f.write(f'09:00:02 {json.dumps({"t": now + 1 + 100, "slot": 3, "dir": "in", "state": "with_clothes"})}\n')
            f.write(f'09:00:03 {json.dumps({"t": now + 2 + 100, "slot": None, "dir": "snap", "state": None, "photo": "20261205-090003.jpg"})}\n')
        for _ in range(80):
            if any(a for a, _ in got):
                break
            time.sleep(.1)
        stop.set()
        done = [x for a, _ in got for x in a]
        assert [(m["item"], h["slot"], round(h["t"] - now)) for m, h in done] == [("U1", 3, 1)], done
        assert not any(b for _, b in got)  # slot 8 from before the run is no leftover
        v = json.loads((d / "pairs.jsonl").read_text(encoding="utf-8"))
        assert v["slot"] == 3 and v["garment"] == "U1" and v["db"] == []
        ev = [json.loads(l) for l in live.EVENTS.read_text(encoding="utf-8").splitlines()]
        e = next(x for x in ev if x["type"] == "칸")  # what the UI reads (/api/events): unregistered U1 on slot 3
        assert (e["type"], e["result"], e["garment"], e["slot"]) == ("칸", "미등록", "U1", 3) and e["time"] > e["move_time"], e
        r = next(x for x in ev if x["type"] == "칸 전체")  # the photo after the door shut, fetched and read on this PC
        assert r["slots"][0]["state"] == "with_clothes" and r["slots"][0]["size"] == [72, 128], r
        assert r["photo"].endswith("snap/20261205-090003.jpg") and (d / "snap" / "20261205-090003.jpg").exists()
        for bad in ("../incam.log", "..%2Fsnap%2F20261205-090003.jpg", "x.jpg"):  # photos only, by bare name
            try:
                live.urllib.request.urlopen(url.replace("/incam?", "/incam/snap?") + "&name=" + bad, timeout=3)
                raise AssertionError(bad)
            except live.urllib.error.HTTPError as x:
                assert x.code == 404
        # the stream's key guards this too
        try:
            live.urllib.request.urlopen(url.replace("key=k", "key=x"), timeout=3)
            raise AssertionError("no key check")
        except live.urllib.error.HTTPError as x:
            assert x.code == 403
    finally:
        srv.shutdown()
        pi_stream.time, live.EVENTS = real, events


def test_hangers_log():
    d = Path(tempfile.mkdtemp()) / "incam.log"
    d.write_text('x\n10:00:00 {"t": 5, "slot": 1, "dir": "out"}\n10:00:01 {"slot_id": 2}\nbad {\n10:00:02 {"t": 9, "slot": 2, "dir": "in"}\n', encoding="utf-8")
    assert [e["slot"] for e in pi_stream.hangers(d, 0)] == [1, 2] and [e["slot"] for e in pi_stream.hangers(d, 5)] == [2]
    assert pi_stream.hangers(d.with_name("none.log"), 0) == []


if __name__ == "__main__":
    test_hangers_log()
    test_inside()
    print("ok")
