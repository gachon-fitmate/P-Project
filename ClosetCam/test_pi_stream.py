"""pi/pi_stream.Gate: door switch + movement -> what goes out, with a made-up switch, clock and pictures (no Pi needed)"""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent / "pi"))
import pi_stream  # noqa: E402

FLAT, HAND = np.full((90, 160), 100, np.uint8), np.full((90, 160), 100, np.uint8)
HAND[30:60, 60:100] = 200  # a hand: 1200 px of 14400 changed


def test_gate():
    door = {"open": False}
    g = pi_stream.Gate(lambda t: door["open"], still=60)
    assert g.shut(0)                                   # shut: nothing goes out
    door["open"] = True
    assert not g.shut(1) and g(1, FLAT) == "send"     # just opened: out at once
    assert g(30, FLAT) == "send" and g(60.5, FLAT) == "still"  # open, nothing moving for 60 s: quiet
    assert g(61, HAND) == "send"                       # a hand: out again at once
    assert g(100, HAND) == "send" and g(122, HAND) == "still"  # standing still counts as nothing moving
    door["open"] = False
    assert g.shut(200)
    door["open"] = True
    assert not g.shut(201) and g(201, HAND) == "send"  # opened again: out at once
    noise = FLAT + np.random.default_rng(0).integers(0, 20, FLAT.shape, dtype=np.uint8)
    n = pi_stream.Gate(None, still=60)
    n.moved = 0
    assert [n(t, noise if t % 2 else FLAT) for t in range(0, 70, 1)][-1] == "still"  # sensor noise is no movement
    assert pi_stream.Gate(None).shut(0) is False      # no switch: never shut
    off = pi_stream.Gate(lambda t: True)               # the default: no standby
    assert [off(t, FLAT) for t in range(0, 600, 10)] == ["send"] * 60  # open 10 min, nothing moving: still out
    slow = pi_stream.Gate(None, still=60)
    slow.moved = 0
    assert [slow(t / 15, FLAT) for t in range(0, 61 * 15)][-1] == "still"
    woke = [slow(61 + i / 15, np.where(HAND > 100, 100 + 2 * i, 100).astype(np.uint8)) for i in range(40)]
    assert "send" in woke and woke.index("send") <= 14  # a hand coming in 2 levels a frame: awake within ~1 s


if __name__ == "__main__":
    test_gate()
    print("ok")
