"""Every garment that passes the closet door gets an id, an in/out state and the time it passed, whatever it is:
registered (its garment key), unregistered (U1, U2, ...) or unsure (also Un, with candidates; resolve() settles it later).
The same garment twice is two objects: the one that can make the move (inside -> out) made it, and when none can, it is
another one ("twin"; "odd", because a missed move looks the same. resolve() joins it to the first).
An unregistered or unsure garment is followed only while it is in the closet: once out it is forgotten, and a new U if it comes back.
out/track.jsonl only ever grows; the state is replayed from it, so a wrong call can be corrected afterwards.
The inside camera (not ours) reads the same file: "start"/"end" are epoch seconds of the same clock, "from"/"to" local time."""
import json, time
from pathlib import Path
import numpy as np

REGISTERED, NEW, UNSURE = "등록", "미등록", "확인필요"
AGAIN = 2.0  # s: the same garment going the same way again this soon is still the same move
DOOR = "@문"  # key + DOOR: how a registered garment looked at the door the last time it was surely seen


class Track:
    def __init__(self, registered, out, decide, margin, same=None, inside=None):
        """registered: {garment key: embeddings [(views, dim) per model]}; decide(query, closet, same) -> (key or None, p, look-alikes);
        same: {key: the keys that look the same}; inside: {key: in the closet at the start} (the team DB's storage_location), else in"""
        self.out, self.file, self.registered = Path(out), Path(out) / "track.jsonl", registered
        self.decide, self.margin, self.same0, self.inside0 = decide, margin, same or {}, inside or {}
        self.log = [json.loads(l) for l in self.file.read_text(encoding="utf-8").splitlines() if l.strip()] if self.file.exists() else []

    def _add(self, e):
        self.out.mkdir(parents=True, exist_ok=True)
        with open(self.file, "a", encoding="utf-8") as f:
            f.write(json.dumps(e, ensure_ascii=False) + "\n")
        self.log.append(e)
        return e

    def moves(self):
        """the door events in time order, with later corrections applied"""
        fixed = {e["resolve"]: e["as"] for e in self.log if "resolve" in e}
        maybe = {}  # garments registered later that this unsure one may be (recheck)
        for e in self.log:
            if "maybe" in e:
                maybe.setdefault(e["maybe"], []).extend(k for k in e["add"] if k not in maybe.get(e["maybe"], []))
        out = []
        for e in self.log:
            if "resolve" in e or "maybe" in e:
                continue
            if e["item"] in maybe and e["item"] not in fixed:
                c = list(dict.fromkeys([*e["candidates"], *maybe[e["item"]]]))
                e = {**e, "candidates": c, "kind": UNSURE if c and e["kind"] == NEW else e["kind"]}
            if e["item"] in fixed:  # Un turned out to be a registered garment, or certainly a new one
                as_ = fixed[e["item"]]
                e = {**e, "item": e["item"] if as_ == NEW else as_, "kind": NEW if as_ == NEW else REGISTERED, "candidates": []}
            out.append(e)
        return sorted(out, key=lambda e: e["end"])

    def items(self):
        """id -> kind, inside?, since when, and the unsure items that may be this garment"""
        s = {k: dict(kind=REGISTERED, inside=self.inside0.get(k, True), since=None, maybe=[]) for k in self.registered}  # as the DB says, else in the closet
        for e in self.moves():
            if e["item"] not in s or s[e["item"]]["kind"] != REGISTERED:
                s.setdefault(e["item"], dict(maybe=[]))["kind"] = e["kind"]
            s[e["item"]].update(inside=e["action"] == "in", since=e["to"])
            for c in e["candidates"]:
                if c in s and e["item"] not in s[c]["maybe"]:
                    s[c]["maybe"].append(e["item"])
        return s

    def same(self):
        """{key: everything that looks the same, itself included}: registered twins and the ones seen at the door"""
        s = {k: set(v) for k, v in self.same0.items()}
        for e in self.moves():
            if e.get("twin") and e["item"] != e["twin"]:
                g = s.get(e["item"], {e["item"]}) | s.get(e["twin"], {e["twin"]})
                for k in g:
                    s[k] = g
        for k in self.registered:  # its door look is the same garment
            g = s.get(k, {k}) | {k + DOOR}
            for j in g:
                s[j] = g
        return s

    def gone(self, at):
        """the unregistered and unsure ones that had left by `at`: nobody follows them any more"""
        return {k for k, s in self.items().items() if s["kind"] != REGISTERED and not s["inside"] and at - self.last(k) >= AGAIN}

    def closet(self, at=float("inf")):
        """everything a garment at the door at time `at` is compared with: the registered photos, how a registered garment looked at the door
        the last time it was surely seen (cut-out photos and crops in the hand are far apart: door test 88% -> 98% right),
        and how the unregistered ones in the closet looked passing the door the first time"""
        v, gone = dict(self.registered), self.gone(at)
        for e in self.moves():
            if e["item"] in gone:
                continue
            k = e["item"] + DOOR if e["item"] in self.registered and not e["odd"] else e["item"]
            if (k.endswith(DOOR) or k not in v) and (self.out / e["frames"]).exists():  # a guess never becomes a registered look
                with np.load(self.out / e["frames"]) as z:
                    v[k] = [z[n] for n in z.files]
        return v

    def move(self, action, frames, start, end, crop=None):
        """a garment went "in" or "out" between start and end; frames: embeddings of how it looked [(frames, dim) per model]"""
        assert action in ("in", "out") and end >= start, (action, start, end)
        gone, seen_all = self.gone(start), self.closet(start)
        now, same, twin, odd, cands, compare = {k: s for k, s in self.items().items() if k not in gone}, self.same(), None, False, [], []
        for seen in (self.registered, seen_all):  # the photos first: what passed the door before was seen less well
            key, p, alike = self.decide(frames, seen, same)
            key, alike = key and key.removesuffix(DOOR), list(dict.fromkeys(k.removesuffix(DOOR) for k in alike))
            compare.append({"against": "photos" if seen is self.registered else "photos+door", "best": key, "p": round(float(p), 3), "alike": alike})
            if sure := key is not None and p >= .5 + self.margin:
                break
        if sure:
            group = [key, *[k for k in alike if k != key], *now]  # most alike first
            group = [k for k in dict.fromkeys(group) if k in same.get(key, {key}) and k in now]
            last = next((e for e in self.moves()[::-1] if e["item"] in group), None)
            if last and last["action"] == action and start - last["end"] < AGAIN:
                return None
            can = [k for k in group if now[k]["inside"] == (action == "out")]
            if not can and action == "out":  # a registered garment that is not in there leaves: the unregistered one that looked like this was it
                u = {k: v for k, v in seen_all.items() if k in now and now[k]["kind"] != REGISTERED and now[k]["inside"]}
                k, q, _ = self.decide(frames, u, {}) if u else (None, 0., [])
                can = [k] if k is not None and q > .5 - self.margin else []
            if can:
                item, kind = can[0], now[can[0]]["kind"]
                cands = next((e["candidates"] for e in self.moves()[::-1] if e["item"] == item), []) if kind == UNSURE else []
            else:
                twin, odd = key, True
        else:
            cands = alike[:3] if key is not None and p > .5 - self.margin else []
        if not sure or twin:
            item = f"U{1 + max([int(e['item'][1:]) for e in self.log if 'item' in e and e['new']], default=0)}"
            kind = UNSURE if cands else NEW
        stamp = lambda t: time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(t)) + f".{int(t % 1 * 1000):03d}"
        name = f"track/{len(self.log) + 1:05d}.npz"
        (self.out / "track").mkdir(parents=True, exist_ok=True)
        np.savez(self.out / name, *frames)
        return self._add({"item": item, "kind": kind, "action": action, "start": start, "end": end, "from": stamp(start), "to": stamp(end),
                          "p": round(float(p), 3), "candidates": cands, "odd": odd, "twin": twin, "new": not sure or twin is not None, "frames": name, "crop": crop, "compare": compare})

    def real(self, item):
        """the registered key an unsure item turned out to be, else the item itself"""
        as_ = next((e["as"] for e in self.log[::-1] if e.get("resolve") == item), None)
        return as_ if as_ and as_ != NEW else item

    def last(self, item):
        """when this garment's newest move ended, None if it never passed"""
        return next((e["end"] for e in self.moves()[::-1] if e["item"] == item), None)

    def recheck(self, keys, since):
        """garments just registered (keys of self.registered) against the unregistered / unsure ones that passed the door since
        `since` (12-09: a garment carried in while the tablet page was still registering it became U). How each first looked
        at the door is compared with the new photos only (decide pads the rest with unrelated garments, as for a small closet).
        Sure: resolve(item, key, by="db"), the most alike one per key; one per key so a garment never becomes two. Between:
        the key joins its candidates. A U the user settled is left alone.
        -> ([(item, key, p)] settled, [(item, [keys])] that may be one of them)"""
        keys = [k for k in keys if k in self.registered]
        settled = {e["resolve"] for e in self.log if "resolve" in e}
        first, last = {}, {}
        for e in self.moves():  # one already settled as a registered garment comes back under that key
            if e["kind"] in (NEW, UNSURE) and not e["twin"] and e["item"] not in settled and e["item"] not in self.registered:
                first.setdefault(e["item"], e)
                last[e["item"]] = e
        best, maybe = {}, []
        for item, e in first.items() if keys else ():
            if last[item]["end"] < since or last[item]["action"] == "out" or not (self.out / e["frames"]).exists():
                continue
            with np.load(self.out / e["frames"]) as z:
                q = [z[n] for n in z.files]
            key, p, alike = self.decide(q, {k: self.registered[k] for k in keys}, {})
            alike = [k for k in alike if k in keys]
            if key is not None and p >= .5 + self.margin:
                best.setdefault(key, []).append((float(p), item))
            elif key is not None and p > .5 - self.margin:
                maybe.append((item, alike[:3] or [key]))
        sure = []
        for key, found in best.items():
            found.sort(reverse=True)
            p, item = found[0]
            self.resolve(item, key, by="db")
            sure.append((item, key, round(p, 3)))
            maybe += [(i, [key]) for _, i in found[1:]]
        for item, ks in maybe:
            self._add({"maybe": item, "add": ks, "time": time.time(), "by": "db"})
        return sure, maybe

    def resolve(self, item, as_, by="user"):
        """the user (or the inside camera: by) says what an unsure item is: a registered key, or NEW"""
        assert as_ == NEW or as_ in self.registered, as_
        assert any(e.get("item") == item and e["new"] for e in self.log), item
        return self._add({"resolve": item, "as": as_, "time": time.time(), "by": by})


if __name__ == "__main__":
    import tempfile
    base = np.eye(8, dtype=np.float32)
    like = lambda v, s: [(s * v + np.sqrt(1 - s * s) * base[7])[None]]
    def decide(q, closet, same):  # similarity stands in for the classifier: p = similarity
        s = {k: float((q[0] @ v[0].T).max()) for k, v in closet.items()}
        o = sorted(s, key=s.get)[::-1]
        return (o[0], s[o[0]], o[:3]) if o else (None, 0., [])
    new = lambda reg, d, same=None: Track(reg, d, decide, .1, same)
    shirt, coat, scarf = base[:3]
    reg = {"shirt": [shirt[None]], "coat": [coat[None]]}
    with tempfile.TemporaryDirectory() as d:
        t = new(reg, d)
        e = t.move("out", like(shirt, .95), 100.0, 101.25)
        assert (e["item"], e["kind"], e["odd"]) == ("shirt", REGISTERED, False) and e["to"].endswith(".250")
        assert not t.items()["shirt"]["inside"] and t.items()["coat"]["inside"]
        e = t.move("in", like(scarf, .97), 110, 111)               # never seen: gets a number
        assert (e["item"], e["kind"], e["candidates"]) == ("U1", NEW, []) and t.items()["U1"]["inside"]
        e = t.move("out", like(scarf, .96), 120, 121)              # ...and keeps it
        assert (e["item"], e["kind"]) == ("U1", NEW) and not t.items()["U1"]["inside"]
        e = t.move("out", [(.5 * coat + .87 * base[5])[None]], 130, 131)  # perhaps the coat
        assert (e["item"], e["kind"], e["candidates"][0]) == ("U2", UNSURE, "coat"), e
        assert t.items()["coat"]["inside"] and "U2" in t.items()["coat"]["maybe"]
        assert t.move("in", like(shirt, .95), 150, 151)["item"] == "shirt"
        assert t.move("in", like(shirt, .95), 151.5, 152) is None  # still the same move
        t.resolve("U2", "coat")
        t = new(reg, d)                                            # restart: all from the file
        s = t.items()
        assert not s["coat"]["inside"] and "U2" not in s and s["shirt"]["inside"] and not s["U1"]["inside"], s
        assert t.move("in", [base[3][None]], 160, 161)["item"] == "U3"  # numbers are never reused
        e = t.move("in", like(shirt, .95), 200, 201)               # the shirt is inside: this is a second one
        assert (e["item"], e["kind"], e["twin"], e["odd"]) == ("U4", NEW, "shirt", True) and t.items()["shirt"]["inside"]
        a, b = (t.move("out", like(shirt, .95), x, x + 1)["item"] for x in (210, 220))
        assert {a, b} == {"shirt", "U4"} and not t.items()["shirt"]["inside"] and not t.items()["U4"]["inside"]
        assert t.move("in", like(shirt, .95), 230, 231)["item"] in (a, b)
        pair = {"a": {"a", "b"}, "b": {"a", "b"}}                  # registered twice
        t = new({"a": [shirt[None]], "b": [shirt[None]]}, Path(d) / "pair", pair)
        assert {t.move("out", like(shirt, .99), x, x + 1)["item"] for x in (1, 10)} == {"a", "b"}
        assert {t.move("in", like(shirt, .99), x, x + 1)["item"] for x in (20, 30)} == {"a", "b"}
        assert t.move("in", like(shirt, .99), 40, 41)["item"] == "U1"  # a third
        assert new({}, Path(d) / "empty").move("in", [shirt[None]], 1, 2)["kind"] == NEW
        t = new({"shirt": [shirt[None]]}, Path(d) / "door")  # crumpled in the hand it is far from its photo...
        assert t.move("out", [(.7 * shirt + .714 * base[6])[None]], 1, 2)["item"] == "shirt"
        e = t.move("in", [(.3 * shirt + .954 * base[6])[None]], 10, 11)  # ...but near how it looked at the door
        assert (e["item"], e["kind"]) == ("shirt", REGISTERED) and t.items()["shirt"]["inside"], e
        assert new({"shirt": [shirt[None]]}, Path(d) / "door2").move("in", [(.3 * shirt + .954 * base[6])[None]], 1, 2)["kind"] != REGISTERED
        t = new(dict(reg), Path(d) / "forget")                     # out: followed no more
        assert t.move("in", like(scarf, .97), 1, 2)["item"] == "U1" and t.move("out", like(scarf, .97), 10, 11)["item"] == "U1"
        assert t.move("out", like(scarf, .97), 12, 12.5) is None   # still the same move
        assert t.move("in", like(scarf, .97), 20, 21)["item"] == "U2" and [k for k, s in t.items().items() if s["inside"]] == ["shirt", "coat", "U2"]
        t = Track(dict(reg), Path(d) / "wrong", decide, .1, inside={"shirt": False})  # the shirt goes in, badly seen: U1...
        assert t.move("in", [(.35 * shirt + .937 * base[6])[None]], 1, 2)["item"] == "U1"
        e = t.move("out", [(.75 * shirt + .661 * base[6])[None]], 10, 11)  # ...and leaves well seen: that was U1, not one more shirt
        assert (e["item"], e["twin"]) == ("U1", None) and not t.items()["U1"]["inside"] and not t.items()["shirt"]["inside"], e
        t = Track({"shirt": [shirt[None]], "coat": [coat[None]]}, Path(d) / "db", decide, .1, inside={"shirt": False})  # DB: shirt is out
        assert not t.items()["shirt"]["inside"] and t.items()["coat"]["inside"]
        e = t.move("in", like(shirt, .95), 1, 2)                   # put in: the shirt itself, not a second one
        assert (e["item"], e["kind"], e["twin"]) == ("shirt", REGISTERED, None) and t.items()["shirt"]["inside"], e
        t = new(dict(reg), Path(d) / "late")                       # carried in while the tablet page was still registering it
        assert t.move("in", like(scarf, .95), 100, 101)["item"] == "U1"
        assert t.move("in", like(base[4], .95), 110, 111)["item"] == "U2"  # another garment, never registered
        t.move("in", like(base[5], .5), 115, 116)                  # U3: a bit like the scarf
        t.move("in", like(base[6], .95), 10, 11)                   # U4: long before, left alone
        t.registered["scarf"] = [scarf[None]]                      # the DB has it now
        sure, maybe = t.recheck(["scarf"], since=50)
        assert sure == [("U1", "scarf", .95)] and maybe == [], (sure, maybe)
        s = t.items()
        assert "U1" not in s and s["scarf"]["kind"] == REGISTERED and s["scarf"]["inside"] and s["U2"]["kind"] == NEW
        assert t.real("U1") == "scarf" and t.real("U2") == "U2"
        assert t.recheck(["scarf"], since=50) == ([], [])          # done once
        t.registered["hat"] = [base[5][None]]                     # p .5: may be
        sure, maybe = t.recheck(["hat"], since=50)
        assert sure == [] and maybe == [("U3", ["hat"])], (sure, maybe)
        u3 = new(t.registered, Path(d) / "late").items()["U3"]     # from the file again
        assert u3["kind"] == UNSURE and "U3" in new(t.registered, Path(d) / "late").items()["hat"]["maybe"], u3
        t = new(dict(reg), Path(d) / "late2")                      # the same garment seen as two Us: one key, one garment
        t.move("in", like(scarf, .97), 1, 2), t.move("in", like(scarf, .9), 5, 6)
        t.resolve("U2", NEW)                                       # the user said U2 is new: left alone
        t.registered["scarf"] = [scarf[None]]
        assert t.recheck(["scarf"], 0) == ([("U1", "scarf", .97)], []) and t.items()["U2"]["kind"] == NEW
    print("ok")
