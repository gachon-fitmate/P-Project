"""direction, gaps, still things (a face, a worn shirt) and crops; no models needed"""
import numpy as np
import live

F = np.zeros((72, 128, 3), np.uint8)
NEAR, FAR = (.6, 0, 1, 1), (.05, .5, .5, 1)  # at the closet / low on the user's side


def play(path, side="right", conf=.8, dt=.1):
    ev, got = live.Events(side), []
    for i, b in enumerate(path):
        got += ev.step(i * dt, [(conf, b)] if b else [], F)
    return got + ev.flush()


def way(a, z, n=12):
    return [tuple(np.array(a) + (np.array(z) - a) * i / (n - 1)) for i in range(n)]


def test_live():
    assert [m[0] for m in play(way(NEAR, FAR))] == ["out"]
    assert [m[0] for m in play(way(FAR, NEAR))] == ["in"]
    mirror = lambda b: (1 - b[2], b[1], 1 - b[0], b[3])
    assert [m[0] for m in play(way(mirror(NEAR), mirror(FAR)), "left")] == ["out"]
    assert play([(0, 0, .2, .7)] * 40) == []                                    # a face at the edge
    assert play(way(NEAR, FAR) + way(FAR, NEAR)) == []                          # out and straight back: nothing changed
    assert play(way(NEAR, FAR), conf=.5) == []                                  # never sure
    assert play(way(NEAR, FAR, 4)) == []                                        # too short
    holes = way(FAR, NEAR, 20)
    holes[5:9] = [None] * 4
    assert len(play(holes)) == 1                                                # a few lost frames: still one move
    two = play(way(NEAR, FAR) + [None] * 10 + way(FAR, NEAR))
    assert [m[0] for m in two] == ["out", "in"] and two[0][2] < two[1][1]
    action, start, end, crops = play(way(FAR, NEAR))[0]
    assert len(crops) == 5 and all(c.size for c in crops) and 0 <= start < end
    both, got = live.Events("right"), []                                        # a still face does not join the garment
    for i, b in enumerate(way(FAR, NEAR)):
        got += both.step(i * .1, [(.8, b), (.9, (0, 0, .12, .3))], F)
    assert [m[0] for m in got + both.flush()] == ["in"]
    slow = [None] * 30 + way(NEAR, FAR, 3) + [None] * 10                        # a slow PC (~0.4 s a frame): taken out in 1 s
    assert [m[0] for m in play(slow, dt=.4)] == ["out"]
    assert play([None] * 30 + [NEAR] + [None] * 10, dt=.4) == []     # one frame is still not a move
    jump = [None] * 30 + [FAR, (.25, .5, .7, 1), (.6, .3, 1, .9), NEAR] + [None] * 10  # .35 between looks: still one garment
    assert [m[0] for m in play(jump, dt=.4)] == ["in"]
    f = [[(.1, .2), (.12, .2)]]
    assert live.is_person((0, 0, .3, .6), f) and not live.is_person((.2, 0, .6, 1), f) and not live.is_person((0, 0, .9, 1), f)


def test_still():
    """a TV taken for a garment is held back after 3 s; a garment passing, or put back past the same place later, is not"""
    from live import Still
    st, tv = Still(), (0., 0., .3, .7)
    seen = [st(i / 7, [(.9, (0., 0., .3 + .01 * (i % 3), .7))])[0] for i in range(7 * 10)]  # 10 s at 7 a second, jittering
    assert not any(seen[:20]) and all(seen[22:])
    assert st(10.1, [(.9, (.5, .3, .7, .8))]) == [False]  # a garment elsewhere at the same time
    assert st(40, [(.9, tv)]) == [False]  # gone 30 s: forgotten, starts again
    st = Still()  # from a recording: out past x .26 at 43.1 s, back in past x .23 at 47.2 s
    assert st(43.1, [(.7, (.16, .3, .36, .7))]) == [False] and st(47.2, [(.9, (.13, .3, .33, .7))]) == [False]


def test_refresh():
    """the DB looked at again before a move is compared: a garment registered meanwhile counts, one deleted is gone; DB down
    or off: the list as it was (a fake DB, no network)"""
    import tempfile
    from track import Track
    keep = live.db.on, live.db.pull, live.registered, live.inside, live.match.twins
    reg, pulls = {"a": [1]}, []
    try:
        live.db.on = lambda: True
        live.db.pull = lambda taken=(): pulls.append(1) or len(reg)
        live.registered = lambda cid=None, bg="rembg": dict(reg)
        live.inside = lambda cid=None: {k: False for k in reg}  # the DB: every garment out of the closet
        live.match.twins = lambda c: {k: {k} for k in c}
        with tempfile.TemporaryDirectory() as d:
            t = Track({"a": [1]}, d, None, 0)
            assert live.refresh(t) == (set(), set()) and len(pulls) == 1 and t.inside0 == {}  # nothing new: Track as it was
            reg["b"] = [2]  # registered on the tablet page
            assert live.refresh(t) == ({"b"}, set()) and set(t.registered) == {"a", "b"} and t.inside0 == {"a": False, "b": False}
            assert not t.items()["b"]["inside"]
            del reg["a"]
            assert live.refresh(t) == (set(), {"a"}) and set(t.registered) == {"b"}
            def down(taken=()):
                raise OSError("no network")
            live.db.pull, reg["c"] = down, [3]
            assert live.refresh(t) == (set(), set()) and set(t.registered) == {"b"}
            live.db.on = lambda: False
            assert live.refresh(t) == (set(), set())
    finally:
        live.db.on, live.db.pull, live.registered, live.inside, live.match.twins = keep


def test_late():
    """a garment carried in while the tablet page was still registering it: called U1, paired with slot 3; the DB has it a
    minute later -> U1 becomes it, its in/out and slot go to the DB, "정정" in events.jsonl; a pairing that comes after the
    settling goes to the garment too (fake DB, no network)"""
    import json, tempfile
    from pathlib import Path
    from track import Track
    b = np.eye(8, dtype=np.float32)
    def decide(q, closet, same):
        s = {k: float((q[0] @ v[0].T).max()) for k, v in closet.items()}
        o = sorted(s, key=s.get)[::-1]
        return (o[0], s[o[0]], o[:3]) if o else (None, 0., [])
    keep = live.db.on, live.db.pull, live.db.push, live.db.place, live.db.ids, live.registered, live.inside, live.match.twins, live.EVENTS
    reg, wrote = {"shirt": [b[0][None]]}, []
    try:
        with tempfile.TemporaryDirectory() as d:
            live.EVENTS = Path(d) / "events.jsonl"
            live.db.on = lambda: True
            live.db.pull = lambda taken=(): len(reg)
            live.db.push = lambda e: wrote.append(("push", e["item"], e["action"])) or ["location_verified_at"]
            live.db.place = lambda item, slot: wrote.append(("place", item, slot)) or ["storage_location"]
            live.db.ids = lambda: {k: "id-" + k for k in reg}
            live.registered = lambda cid=None, bg="rembg": dict(reg)
            live.inside = lambda cid=None: {k: False for k in reg}
            live.match.twins = lambda c: {k: {k} for k in c}
            t = Track(dict(reg), d, decide, .1)
            e = t.move("in", [(.95 * b[2] + .312 * b[7])[None]], live.time.time() - 60, live.time.time() - 59, crop="track/x.jpg")
            assert e["item"] == "U1"
            live.paired(d, t.real)([({**e, "item": "U1"}, {"slot": 3, "t": e["end"], "state": "with_clothes"})], [])
            assert wrote == [("place", "U1", 3)]  # the fake DB takes anything; the real one has no U1 and writes nothing
            wrote.clear()
            assert live.refresh(t) == (set(), set()) and wrote == []
            reg["vest"] = [b[2][None]]  # registered on the tablet page
            assert live.refresh(t) == ({"vest"}, set())
            assert t.real("U1") == "vest" and t.items()["vest"]["inside"] and "U1" not in t.items()
            assert wrote == [("push", "vest", "in"), ("place", "vest", 3)], wrote
            fix = [json.loads(l) for l in live.EVENTS.read_text(encoding="utf-8").splitlines() if '"정정"' in l]
            assert len(fix) == 1 and (fix[0]["was"], fix[0]["garment"], fix[0]["slot"], fix[0]["db_id"]) == ("U1", "vest", 3, "id-vest")
            wrote.clear()
            e2 = t.move("in", [b[4][None]], live.time.time() - 30, live.time.time() - 29, crop="track/y.jpg")  # U2, paired only after it is settled
            reg["hat"] = [b[4][None]]
            live.refresh(t)
            live.paired(d, t.real)([(e2, {"slot": 5, "t": e2["end"], "state": "with_clothes"})], [])
            assert ("place", "hat", 5) in wrote and ("place", "U2", 5) not in wrote, wrote
            wrote.clear()
            hat = lambda action, ago: t.move(action, [b[4][None]], live.time.time() - ago, live.time.time() - ago + 1, crop="track/z.jpg")
            out, back, out2 = hat("out", 20), hat("in", 15), hat("out", 10)  # taken out again before its 입고 was paired
            assert [e["item"] for e in (out, back, out2)] == ["hat"] * 3
            said = live.paired(d, t.real, t.last)
            said([(back, {"slot": 6, "t": back["end"], "state": "with_clothes"})], [])
            assert wrote == []  # the 출고's null stays
            back = hat("in", 5)
            said([(back, {"slot": 5, "t": back["end"], "state": "with_clothes"})], [])
            assert wrote == [("place", "hat", 5)], wrote
            assert live.slot_of(d, "hat") == 5 and live.slot_of(d, "nobody") is None
            # registered from the site's list hours after it was carried in: too late for recheck, but the site says which it was
            wrote.clear()
            old = t.move("in", [b[5][None]], live.time.time() - 9000, live.time.time() - 8999, crop="track/o.jpg")
            live.paired(d, t.real)([(old, {"slot": 7, "t": old["end"], "state": "with_clothes"})], [])
            wrote.clear()
            (Path(d) / "claims.jsonl").write_text(json.dumps({"garment": old["item"], "db_id": "id-coat"}) + "\n", encoding="utf-8")
            assert live.refresh(t) == (set(), set()) and t.real(old["item"]) == old["item"]  # not in the DB list yet: waits
            reg["coat"] = [b[5][None]]
            assert live.refresh(t) == ({"coat"}, set()) and t.real(old["item"]) == "coat"
            assert wrote == [("push", "coat", "in"), ("place", "coat", 7)], wrote
            assert live.refresh(t) == (set(), set()) and len(wrote) == 2  # once
            # a garment registered long ago, carried in and not recognized: the user says in the site's list which one it is
            wrong = t.move("in", [(.2 * b[0] + .98 * b[6])[None]], live.time.time() - 50, live.time.time() - 49, crop="track/w.jpg")
            assert wrong["item"].startswith("U") and not t.items()["shirt"]["inside"], wrong
            live.paired(d, t.real)([(wrong, {"slot": 2, "t": wrong["end"], "state": "with_clothes"})], [])
            wrote.clear()
            with (Path(d) / "claims.jsonl").open("a", encoding="utf-8") as f:
                f.write(json.dumps({"garment": wrong["item"], "db_id": "id-shirt"}) + "\n")
            assert live.refresh(t) == (set(), set()) and t.items()["shirt"]["inside"] and wrong["item"] not in t.items()
            assert wrote == [("push", "shirt", "in"), ("place", "shirt", 2)], wrote
    finally:
        (live.db.on, live.db.pull, live.db.push, live.db.place, live.db.ids, live.registered, live.inside, live.match.twins,
         live.EVENTS) = keep


if __name__ == "__main__":
    test_live()
    test_still()
    test_refresh()
    test_late()
    print("ok")
