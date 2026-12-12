"""The inside camera (incam/, jy_incam's pi_incam: same models, slots and door switch) -> one JSON line per hanger event,
with the time it happened, for pairing with the door camera (pair.py):
  {"t": unix time it happened (this Pi's clock), "slot": 1-8, "dir": ..., "state": ...}
  dir "in":  a hanger hung up (state: with_clothes / empty_hanger / unknown, as hanger_pi.py says)
      "out": a hanger taken off ("was": what it last held, with_clothes / empty_hanger / null)
      "on":  clothes put on a hanger already there;  "off": clothes taken off one, the hanger left
      "snap": SNAP s after the door shut, one photo of the rail, logs/snap/<"photo"> (jy_incam's README: the server reads all
              8 slots from it; pi_stream /incam/snap serves it, live.py reads it)
hanger_pi.py prints arrivals only, no time (the moment it is sure, ~2 s later), and classifies a hanger only as it arrives;
here every hanger in place is classified again every CHECK s, and a change that holds SURE looks in a row counts (a hand
in front of it for a moment does not). Run from ~/fitmate (run_all.sh does):
  venv/bin/python -u incam_events.py [--config incam/hanger_pi.json]"""
import argparse
import json
import os
import signal
import sys
import time
from contextlib import redirect_stdout
from pathlib import Path
from threading import Event

import cv2
import numpy as np

INCAM = Path(__file__).resolve().parent / "incam"
EMPTY, LOADED = "empty_hanger", "with_clothes"  # incam/hanger_runtime.py's states (imported there only in main: tests run without it)
CHECK, SURE = 1., 3  # s between looks at the hangers in place; looks in a row a new state must hold
SNAP = 7.  # s after the door shuts: settled in the dark, and the ceiling light is still on (pi_stream.py LIGHT_OFF 8 s)
LOOK_ON = 5.  # s the hanger models go on looking after the door shuts: a hanger hung as the door closed is still caught
# every frame as fast as the detector went (256 ms, ~1.6 cores) took ~160 % CPU of the Pi 5 with the door open (12-05).
# A hanger must stay 2 s (arrival_seconds) and hold its state 3 looks (state_confirm_frames): 2 a second settles it in ~2 s
FPS = 2.
FRESH = 10.  # s: the detector runs at least this often even when nothing seems to move
SETTLE = CHECK * (SURE + 2)  # s after the last movement Clothes keeps looking (a change needs SURE looks to count)
SNAPS = Path(__file__).resolve().parent / "logs" / "snap"
# the newest frame looked at, small, for a person to watch (pi_stream /incam/now): in RAM, not the SD card
NOW = (Path("/dev/shm") if Path("/dev/shm").is_dir() else SNAPS.parent) / "fitmate_incam_now.jpg"


LOOK = NOW.with_suffix(".json")  # what the models saw in the frame last looked at (pi_stream /incam/look)


def swap(path, data):
    """write whole, then swap in: a reader never gets half of it"""
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def judged(t, shape, slots, statuses, homes, known, hooks):
    """one look -> LOOK: {"t", "slots": [{"slot", "bounds" (0-1), "status" (hanger_runtime's words this frame),
    "holds" (what the hanger there settled on, or null)}], "hooks": [[x1, y1, x2, y2] 0-1, the hook detector's boxes]}"""
    h, w = shape[:2]
    return json.dumps({"t": round(t, 3), "hooks": [[round(x1 / w, 4), round(y1 / h, 4), round(x2 / w, 4), round(y2 / h, 4)]
                                                    for x1, y1, x2, y2 in hooks],
                       "slots": [{"slot": s.slot_id, "bounds": list(s.bounds), "status": statuses.get(s.slot_id),
                                  "holds": known.get(s.slot_id) if homes[s.slot_id].occupied else None} for s in slots]}).encode()


def keep(frame, long=640):
    """frame -> NOW (written whole, then swapped in: a reader never gets half a picture)"""
    k = long / max(frame.shape[:2])
    ok, b = cv2.imencode(".jpg", cv2.resize(frame, None, fx=k, fy=k, interpolation=cv2.INTER_AREA) if k < 1 else frame,
                         [cv2.IMWRITE_JPEG_QUALITY, 80])
    if ok:
        swap(NOW, b.tobytes())


class Snap:
    """when to take the photo: SNAP s after the door shut, unless it opens again first. __call__(shut, now) -> take it now"""

    def __init__(self, after=SNAP):
        self.after, self.at, self.was = after, None, False

    def __call__(self, shut, now):
        if shut and not self.was:
            self.at = now + self.after
        self.was = shut
        if not shut:
            self.at = None
        if self.at is not None and now >= self.at:
            self.at = None
            return True
        return False


class Look:
    """whether the hanger models look: the door open, or shut less than LOOK_ON s ago. __call__(shut, now) -> look now.
    Shut from the start (not opened yet): no look"""

    def __init__(self, after=LOOK_ON):
        self.after, self.since, self.opened = after, None, False

    def __call__(self, shut, now):
        if not shut:
            self.since, self.opened = None, True
            return True
        if not self.opened:
            return False
        if self.since is None:
            self.since = now
        if now - self.since < self.after:
            return True
        self.opened = False
        return False


class Clothes:
    """what each hanger in place holds -> "on"/"off" events. watcher: the HomeWatcher (which slots hold a settled hanger);
    look(frame): [{"slot_id", "state"}] for every slot (analyze_slots: the hook detector + the state classifier)"""

    def __init__(self, watcher, look=None):
        self.watcher, self.known, self.seen, self.last = watcher, {}, {}, -CHECK
        if look is None:
            from hanger_runtime import analyze_slots
            look = lambda f: analyze_slots(watcher.analyzer, f)[0]  # noqa: E731
        self.look = look

    def hanger(self, x):
        """a hanger came / went (the watcher's transition) -> its extra fields"""
        if x.direction == "in":
            self.known[x.slot_id] = x.state if x.state in (EMPTY, LOADED) else None
            return {}
        self.seen.pop(x.slot_id, None)
        return {"was": self.known.pop(x.slot_id, None)}

    def __call__(self, frame, t):
        """-> [(slot, "on"/"off", state, since)], looking at most every CHECK s"""
        if t - self.last < CHECK:
            return []
        self.last, out = t, []
        for r in self.look(frame):
            i, now = r["slot_id"], r["state"]
            home = self.watcher.homes[i]
            if not home.occupied or home.present_since is not None or now not in (EMPTY, LOADED):
                continue  # no settled hanger, or a hand / unsure look: no evidence either way
            if self.known.get(i) is None:  # a hanger there since the start: what it holds now is where it begins
                self.known[i] = now
            elif now == self.known[i]:
                self.seen.pop(i, None)
            else:
                state, since, n = self.seen.get(i, (now, t, 0))
                self.seen[i] = (now, since, n + 1) if state == now else (now, t, 1)
                if self.seen[i][2] >= SURE:
                    self.known[i] = now
                    out.append((i, "on" if now == LOADED else "off", now, self.seen.pop(i)[1]))
        return out


def once(rt, small, share=.005, fresh=FRESH, clock=time.monotonic):
    """the hook detector (~0.46 CPU-s a frame on the Pi 5) only when the rail looks different: the watcher and Clothes'
    look both ask it for the same frame, and an open closet nobody touches looks the same frame after frame (the watcher
    still gets every frame, its timers go on). Different: pi_stream's movement test (small(), over `share` of it changed)
    against the frame last detected on, or `fresh` s since. rt: incam/hanger_runtime (its file stays as jy_incam wrote it;
    both call its module-level find_regions). -> {"moved": when it last looked different}"""
    find, last = rt.find_regions, {"moved": -1e9, "t": -1e9}

    def find_regions(detector, frame, args):
        if last.get("frame") is not frame:
            s, now = small(frame), clock()
            moved = "small" not in last or np.mean(cv2.absdiff(s, last["small"]) > 25) > share
            if moved or now - last["t"] > fresh:
                last.update(small=s, t=now, regions=find(detector, frame, args))
            if moved:
                last["moved"] = now
            last["frame"] = frame
        return last["regions"]
    rt.find_regions = find_regions
    return last


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--config", type=Path, default=INCAM / "hanger_pi.json")
    p.add_argument("--fps", type=float, default=FPS, help="frames a second looked at while the door is open")
    a = p.parse_args()
    sys.path.insert(0, str(INCAM))
    import hanger_pi
    from pi_stream import small
    from door_sensor import open_door_reader
    import hanger_runtime
    from hanger_runtime import HangerModels, HomeWatcher
    seen = once(hanger_runtime, small)
    stop, out = Event(), sys.stdout
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    s = hanger_pi.load_settings(a.config.resolve(), stdout_only=True)

    def say(t, slot, way, state, **more):
        out.write(json.dumps({"t": round(t, 3), "slot": slot, "dir": way, "state": state, **more}) + "\n")
        out.flush()

    with redirect_stdout(sys.stderr):  # the models' own prints: not events
        watcher = HomeWatcher(HangerModels(**s.model_options), hook_seconds=s.arrival_seconds, state_confirm_frames=s.state_confirm_frames)
        clothes = Clothes(watcher)  # kept across door cycles: with the door shut nothing on the rail changes
        with open_door_reader(s.door, s.folder) as door, hanger_pi.open_camera(s.camera) as read:
            print("옷장 홈 1~8번 감시를 시작합니다 (옷걸이 걸림·빠짐, 옷 걸림·빠짐, 시각 포함).", file=sys.stderr, flush=True)
            was_open, snap, look = False, Snap(), Look()
            while not stop.is_set():
                shut = not door()
                if snap(shut, time.monotonic()):  # also once at the start with the door shut: where the run begins
                    for _ in range(4):  # what the camera held from before the door shut
                        read()
                    name = time.strftime("%Y%m%d-%H%M%S") + ".jpg"
                    SNAPS.mkdir(parents=True, exist_ok=True)  # ponytail: one ~100 KB photo per closing, never deleted
                    f = read()
                    cv2.imwrite(str(SNAPS / name), f)
                    keep(f)
                    say(time.time(), None, "snap", None, photo=name)
                if not look(shut, time.monotonic()):
                    was_open = False
                    stop.wait(.1)
                    continue
                if not was_open:  # as hanger_pi.py: each opening starts from the hangers there now
                    was_open, due = True, 0.
                    watcher.reset()
                # a.fps looks a second, not as fast as the CPU goes; in between the camera is still read (~10 a second,
                # for a person watching /incam/now, and its queue never holds old frames for the next look)
                while time.monotonic() < due and not stop.is_set() and look(not door(), time.monotonic()):
                    keep(read())
                    stop.wait(.1)
                if stop.is_set():
                    break
                if not look(not door(), time.monotonic()):
                    continue
                due = time.monotonic() + 1 / a.fps
                frame = read()
                keep(frame)
                now = time.monotonic()
                clock = time.time() - now  # monotonic -> unix: when it happened, not when the watcher was sure
                statuses, moves = watcher.observe_frame(frame, now)
                for x in moves:
                    say(clock + x.observed_since, x.slot_id, x.direction, x.state, **clothes.hanger(x))
                for slot, way, state, since in clothes(frame, now) if now - seen["moved"] < SETTLE else ():
                    say(clock + since, slot, way, state)
                swap(LOOK, judged(clock + now, frame.shape, watcher.analyzer.slots, statuses, watcher.homes, clothes.known,
                                  [r.hook for r in seen.get("regions", [])]))


if __name__ == "__main__":
    main()
