"""Door camera calls (logs/pi_cam.log, the camweb way) <-> inside camera hanger events (logs/incam.log), from the logs
afterwards, by pair.py's rule (the camweb-less way pairs live in live.py: <PC>/doorcam/pairs.jsonl).
  python3 pair_log.py [--logs ~/fitmate/logs] [--day 2026-12-05]"""
import argparse
import json
import re
import sys
import time
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent.parent))  # pair.py: next to this file on the Pi, one up in the repo
from pair import SAY, Pair  # noqa: E402

WORD = {"입고": "in", "출고": "out"}


def read(logs, day):
    """-> door calls [(unix time, in/out, the call)], hanger events [dict with "t"]. pi_cam.log has the time of day only"""
    door = [(time.mktime(time.strptime(f"{day} {m[1]}", "%Y-%m-%d %H:%M:%S")), WORD[m[2]], m[3])
            for l in (logs / "pi_cam.log").read_text(encoding="utf-8").splitlines()
            if (m := re.match(r"(\d\d:\d\d:\d\d) (입고|출고) · (.*)", l))]
    hang = []
    for l in (logs / "incam.log").read_text(encoding="utf-8").splitlines():
        try:
            e = json.loads(l[l.index("{"):])
        except ValueError:
            continue
        if isinstance(e, dict) and "t" in e and time.strftime("%Y-%m-%d", time.localtime(e["t"])) == day:
            hang.append(e)
    return door, hang


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--logs", type=Path, default=Path.home() / "fitmate/logs")
    p.add_argument("--day", default=time.strftime("%Y-%m-%d"))
    a = p.parse_args()
    door, hang = read(a.logs, a.day)
    pr = Pair()
    for t, act, call in door:  # ponytail: a call's time is when pi_cam printed it, ~1-3 s after the move ended
        pr.move(act, t, t, item=call)
    for e in hang:
        pr.hanger(e["t"], e["slot"], e["dir"], e.get("state"), e.get("was"))
    done, gone = pr.settle(float("inf"))
    hms = lambda t: time.strftime("%H:%M:%S", time.localtime(t))  # noqa: E731
    for m, h in sorted(done, key=lambda x: x[0]["end"]):
        side = f"{9 - h['slot']}번 칸 · {h['state']} ({h['t'] - m['end']:+.0f}초)" if h else "짝 없음"
        print(f"{hms(m['end'])} {'입고' if m['action'] == 'in' else '출고'} · {m['item']}  ->  {side}")
    for h in gone:
        print(f"{hms(h['t'])} 옷걸이만: {9 - h['slot']}번 칸 {SAY[h['dir']]} · {h['state']} (문 카메라 판정 없음)")
    print(f"문 카메라 {len(done)}건, 짝 {sum(h is not None for _, h in done)}건, 옷걸이만 {len(gone)}건")


if __name__ == "__main__":
    main()
