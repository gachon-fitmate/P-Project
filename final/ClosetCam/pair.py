"""Door camera moves <-> inside camera hanger events, by time (live.py while it runs, pi/pair_log.py from the logs).
  입고 (in):  a slot getting clothes from BEFORE s before the move ended to AFTER s after (carried in, then hung): a hanger
              hung up with them ("in"), or put on a hanger already there ("on")
  출고 (out): a slot losing clothes from AFTER s before the move started to BEFORE s after (taken off, then carried out): its
              hanger taken with them ("out"), or taken off and the hanger left ("off")
Moves are settled strictly in time order, each taking the earliest free hanger event in its window: people hang and take
garments in the order they pass the door, and a later move never takes the hanger an earlier one is still waiting for.
A move whose window has closed with nothing in it stays unpaired; a hanger event no window can reach any more is left over
(the door camera missed that garment, or dropped it as "not a garment"). An empty hanger hung up or taken away moves no garment.
Times: one clock (live.py turns the Pi's into its own). The inside camera says when the hanger came/went, not when it was sure."""
import threading

BEFORE, AFTER = 10., 60.
SLACK = 8.  # s the inside camera's report may lag its event (it is sure ~2-4 s after the hanger came, then polling)
LONGEST = 30.  # s a move may last (live.Events keeps a track up to that): how far back a later-reported 출고 can reach
EMPTY = "empty_hanger"  # incam/hanger_runtime.py: a hanger without clothes
WAYS = {"in": ("in", "on"), "out": ("out", "off")}  # pi/incam_events.py: which hanger events a door move can be
SAY = {"in": "옷걸이 걸림", "out": "옷걸이 빠짐", "on": "옷 걸림", "off": "옷 빠짐"}


class Pair:
    def __init__(self, before=BEFORE, after=AFTER, slack=SLACK):
        self.before, self.after, self.slack = before, after, slack
        self.moves, self.hangers, self.lock = [], [], threading.Lock()

    def window(self, m):
        return (m["end"] - self.before, m["end"] + self.after) if m["action"] == "in" else (m["start"] - self.after, m["start"] + self.before)

    def seen(self, action, start, end):
        """a door move found, not judged yet: hanger events in its window wait for it (judging took ~35 s on the laptop,
        12-08: a hanger hung 1 s after a 입고 was given up as 옷걸이만 18 s later, before the move came). move() with the same
        action, start and end fills it in; drop() forgets it (not a garment, the same move again, judging failed)"""
        with self.lock:
            self.moves.append({"action": action, "start": start, "end": end, "pending": True})

    def _pending(self, action, start, end):
        return next((m for m in self.moves if m.get("pending") and (m["action"], m["start"], m["end"]) == (action, start, end)), None)

    def move(self, action, start, end, **info):
        """a door move: action "in"/"out", start/end unix time; info comes back with its result"""
        with self.lock:
            m = self._pending(action, start, end)
            if m is None:
                self.moves.append({"action": action, "start": start, "end": end, **info})
            else:
                m.update(info)
                del m["pending"]

    def drop(self, action, start, end):
        """a move seen() that judging threw away (nothing if move() already filled it in)"""
        with self.lock:
            m = self._pending(action, start, end)
            if m is not None:
                self.moves.remove(m)

    def hanger(self, t, slot, way, state=None, was=None):
        """the inside camera at time t on rail slot `slot`: way "in"/"out" a hanger came / went, "on"/"off" clothes put on /
        taken off one there. state: what it holds now; was: what a hanger taken away held"""
        if (way == "in" and state == EMPTY) or (way == "out" and was == EMPTY):
            return  # an empty hanger: no garment came or went
        with self.lock:
            self.hangers.append({"t": t, "slot": slot, "dir": way, "state": state})

    def settle(self, now):
        """-> ([(move, hanger or None)] decided now, [hanger events no move can take any more])"""
        with self.lock:
            self.moves.sort(key=lambda m: self.window(m)[0])
            done = []
            while self.moves:
                m = self.moves[0]
                if m.get("pending"):  # still being judged: it and every later move wait (at the very end it is dropped)
                    if now < float("inf"):
                        break
                    self.moves.pop(0)
                    continue
                a, z = self.window(m)
                h = min((h for h in self.hangers if h["dir"] in WAYS[m["action"]] and a <= h["t"] <= z), key=lambda h: h["t"], default=None)
                if now < (h["t"] if h else z) + self.slack:
                    break  # an earlier hanger (or, with none, its own) may still be on its way; later moves wait behind it
                if h:
                    self.hangers.remove(h)
                done.append((self.moves.pop(0), h))
            # out of reach: before every waiting move's window, and before any window a move judged from now on can have
            # (one ending now at the earliest for 입고; one that began LONGEST s ago for 출고)
            first = self.window(self.moves[0])[0] if self.moves else float("inf")
            reach = {"in": now - self.before - self.slack, "out": now - LONGEST - self.after - self.slack}
            gone = [h for h in self.hangers if h["t"] < min(first, reach[{"on": "in", "off": "out"}.get(h["dir"], h["dir"])])]
            self.hangers = [h for h in self.hangers if h not in gone]
        return done, gone
