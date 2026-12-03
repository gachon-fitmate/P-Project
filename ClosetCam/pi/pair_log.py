"""Door camera calls (logs/pi_cam.log) <-> inside camera hanger arrivals (logs/incam.log, run_all.sh stamps the time),
lined up by time: each 입고 takes the first unpaired hanger arrival from `before` s ahead of it to `after` s after it.
  python3 pair_log.py [--logs ~/fitmate/logs] [--before 10] [--after 60]"""
import argparse
import json
import re
from pathlib import Path


def sec(t):  # ponytail: one day only (a run across midnight pairs wrong there)
    h, m, s = map(int, t.split(":"))
    return h * 3600 + m * 60 + s


def read(logs):
    door = [(sec(m[1]), m[2], m[3]) for l in (logs / "pi_cam.log").read_text(encoding="utf-8").splitlines()
            if (m := re.match(r"(\d\d:\d\d:\d\d) (입고|출고) · (.*)", l))]
    hang = [(sec(m[1]), json.loads(m[2])) for l in (logs / "incam.log").read_text(encoding="utf-8").splitlines()
            if (m := re.match(r"(\d\d:\d\d:\d\d) (\{.*\})$", l))]
    return door, hang


def pair(door, hang, before=10, after=60):
    """-> [(door time, 입고/출고, call, the hanger arrival or None)], hanger arrivals left over"""
    free, out = list(hang), []
    for t, act, call in door:
        h = next((x for x in free if -before <= x[0] - t <= after), None) if act == "입고" else None
        if h:
            free.remove(h)
        out.append((t, act, call, h))
    return out, free


def hms(s):
    return f"{s // 3600:02d}:{s // 60 % 60:02d}:{s % 60:02d}"


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--logs", type=Path, default=Path.home() / "fitmate/logs")
    p.add_argument("--before", type=int, default=10)
    p.add_argument("--after", type=int, default=60)
    a = p.parse_args()
    out, free = pair(*read(a.logs), a.before, a.after)
    for t, act, call, h in out:
        side = f"{h[1]['slot_id']}번 칸 · {h[1]['state']} ({h[0] - t:+d}초)" if h else ("짝 없음" if act == "입고" else "-")
        print(f"{hms(t)} {act} · {call}  ->  {side}")
    for t, h in free:
        print(f"{hms(t)} 옷걸이만: {h['slot_id']}번 칸 · {h['state']} (문 카메라 입고 없음)")
    print(f"입고 {sum(a == '입고' for _, a, _, _ in out)}건, 짝 {sum(h is not None for *_, h in out)}건, 옷걸이만 {len(free)}건")


if __name__ == "__main__":
    main()
