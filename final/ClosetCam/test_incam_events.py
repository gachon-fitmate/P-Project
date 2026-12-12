"""pi/incam_events.Clothes: clothes put on / taken off hangers already in place, with a made-up watcher and looks"""
import sys
from pathlib import Path
from types import SimpleNamespace as NS

sys.path.insert(0, str(Path(__file__).resolve().parent / "pi"))
import incam_events as ie  # noqa: E402


def test_clothes():
    homes = {i: NS(occupied=i in (1, 2), present_since=None) for i in range(1, 9)}
    looks = {"now": {1: "empty_hanger", 2: "with_clothes"}}
    c = ie.Clothes(NS(homes=homes), look=lambda f: [{"slot_id": i, "state": looks["now"].get(i, "no_hook_detected")} for i in homes])
    assert c(None, 0) == []                                   # first look: where each begins, no event
    looks["now"] = {1: "with_clothes", 2: "with_clothes"}      # clothes put on hanger 1
    assert c(None, .5) == []                                  # sooner than CHECK: no look
    assert c(None, 1) == [] and c(None, 2) == []              # 2 looks in a row: not sure yet
    assert c(None, 3) == [(1, "on", "with_clothes", 1)]       # 3rd: on, since the first look that saw it
    looks["now"] = {1: "empty_hanger", 2: "with_clothes"}      # a hand in front for one look, then back
    assert c(None, 4) == []
    looks["now"] = {1: "with_clothes", 2: "with_clothes"}
    assert c(None, 5) == [] and c(None, 6) == [] and c(None, 7) == []
    looks["now"] = {1: "with_clothes", 2: "unknown"}           # unsure looks are no evidence
    assert c(None, 8) == [] and c.known[2] == "with_clothes"
    looks["now"] = {1: "with_clothes", 2: "empty_hanger"}      # clothes taken off hanger 2
    assert [c(None, t) for t in (9, 10, 11)][-1] == [(2, "off", "empty_hanger", 9)]
    # a hanger taken away says what it held; a new one starts from what it came with
    assert c.hanger(NS(direction="out", slot_id=2, state="no_hanger")) == {"was": "empty_hanger"}
    assert c.hanger(NS(direction="in", slot_id=5, state="with_clothes")) == {} and c.known[5] == "with_clothes"
    homes[3].present_since = 12                                # still arriving: the watcher's own business
    looks["now"] = {1: "with_clothes", 3: "with_clothes"}
    assert c(None, 12) == [] and 3 not in c.known


def test_look():
    k = ie.Look(5)
    assert not k(True, 0)                                   # shut from the start: no look
    assert k(False, 1) and k(True, 2) and k(True, 6.9) and not k(True, 7) and not k(True, 20)  # 5 s on after it shut
    assert k(False, 21) and k(True, 22) and k(False, 24) and k(True, 25) and k(True, 29.9) and not k(True, 30)  # reopened: anew


def test_snap():
    s = ie.Snap(3)
    assert not s(True, 0) and not s(True, 2.9) and s(True, 3) and not s(True, 9)  # shut (or at start): once, 3 s later
    assert not s(False, 10) and not s(True, 11) and not s(False, 12) and not s(True, 13)  # opened again within 3 s: none
    assert not s(True, 15.9) and s(True, 16)


def test_once():
    import numpy as np
    from pi_stream import small
    calls, t = [], [0.]
    rt = NS(find_regions=lambda d, f, a: calls.append(f) or [len(calls)])
    seen = ie.once(rt, small, fresh=10, clock=lambda: t[0])
    still, hand = np.full((720, 1280, 3), 90, np.uint8), np.full((720, 1280, 3), 90, np.uint8)
    hand[200:400, 300:500] = 200
    a = still.copy()
    assert rt.find_regions(0, a, 0) == [1] and rt.find_regions(0, a, 0) == [1]  # the watcher and Clothes: detected once
    t[0] = 1
    assert rt.find_regions(0, still.copy(), 0) == [1] and len(calls) == 1 and seen["moved"] == 0  # nothing moved: reused
    t[0] = 2
    assert rt.find_regions(0, hand.copy(), 0) == [2] and seen["moved"] == 2  # a hand: the detector again
    t[0] = 13
    assert rt.find_regions(0, hand.copy(), 0) == [3] and seen["moved"] == 2  # still, but FRESH s since: again

if __name__ == "__main__":
    test_once()
    test_clothes()
    test_look()
    test_snap()
    print("ok")
