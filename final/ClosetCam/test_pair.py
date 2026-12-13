"""pair.Pair: door moves <-> hanger events, with made-up times (no camera needed)"""
from pair import Pair


def run(moves, hangers, now):
    p = Pair()
    for m in moves:
        p.move(*m[:3], name=m[3])
    for h in hangers:
        p.hanger(*h)
    done, gone = p.settle(now)
    return [(m["name"], h and h["slot"]) for m, h in done], [h["slot"] for h in gone], p


def test_pair():
    # two garments in, hung in the order they came: first to first (FIFO), not by nearest time
    d, g, _ = run([("in", 0, 2, "A"), ("in", 5, 7, "B")], [(9, 3, "in", "with_clothes"), (12, 5, "in", "with_clothes")], 100)
    assert d == [("A", 3), ("B", 5)] and g == []
    # a hanger still to come: nothing settled until its window (+ slack) is over, later moves wait behind
    d, g, p = run([("in", 0, 2, "A"), ("in", 5, 7, "B")], [(30, 4, "in", None)], 31)
    assert d == [] and g == []
    p.hanger(40, 6, "in", None)
    d, g = p.settle(70)
    assert [h["slot"] for _, h in d] == [4, 6]
    # nothing hung within 60 s: unpaired, once the window and slack are over
    d, g, _ = run([("in", 0, 2, "A")], [(63, 1, "in", None)], 69)
    assert d == []
    d, g, _ = run([("in", 0, 2, "A")], [(63, 1, "in", None)], 71)
    assert d == [("A", None)]
    # an empty hanger is no garment coming in; a hanger arriving before the window is left over
    d, g, _ = run([("in", 100, 102, "A")], [(50, 2, "in", None), (110, 7, "in", "empty_hanger"), (115, 8, "in", "with_clothes")], 200)
    assert d == [("A", 8)] and g == [2]  # the empty hanger is not even kept
    # 출고: a hanger taken off up to 60 s before the garment passes the door; an arrival does not count
    d, g, _ = run([("out", 100, 103, "C")], [(30, 1, "out", "no_hanger"), (70, 2, "in", None), (80, 3, "out", "no_hanger")], 200)
    assert d == [("C", 3)] and sorted(g) == [1, 2]
    # an earlier hanger reported late still goes first: a candidate is only taken once the slack after it has passed
    p = Pair()
    p.move("in", 0, 2, name="A")
    p.hanger(9, 3, "in", None)
    assert p.settle(12) == ([], [])
    p.hanger(6, 5, "in", None)
    d, _ = p.settle(20)
    assert [h["slot"] for _, h in d] == [5]
    # a removal stays takeable for a 출고 judged later (up to LONGEST + 60 + slack back)
    p = Pair()
    p.hanger(0, 4, "out", None)
    assert p.settle(60) == ([], [])
    p.move("out", 40, 45, name="D")
    d, _ = p.settle(100)
    assert [h["slot"] for _, h in d] == [4]
    # clothes put on / taken off a hanger already there count too; an empty hanger taken away does not
    d, g, _ = run([("in", 0, 2, "A"), ("out", 100, 103, "B")],
                  [(20, 6, "on", "with_clothes"), (60, 1, "out", "no_hanger", "empty_hanger"), (90, 7, "off", "empty_hanger")], 300)
    assert d == [("A", 6), ("B", 7)] and g == []
    # seen once: a 입고 judged 33 s after it ended, its hanger hung 1 s after: seen() at once keeps the hanger waiting for it
    p = Pair()
    p.seen("in", 10, 12.8)
    p.hanger(13.9, 8, "in", "with_clothes")
    assert p.settle(40) == ([], [])  # without seen(): given up as 옷걸이만 (13.9 < 40 - 10 - 8)
    p.move("in", 10, 12.8, name="U2")
    d, g = p.settle(46)
    assert [(m["name"], h["slot"]) for m, h in d] == [("U2", 8)] and g == [] and "pending" not in d[0][0]
    # thrown away by judging (not a garment): drop() and the hanger is left over as before; drop() after move() does nothing
    p = Pair()
    p.seen("in", 10, 12.8)
    p.hanger(13.9, 8, "in", "with_clothes")
    p.drop("in", 10, 12.8)
    d, g = p.settle(40)
    assert d == [] and [h["slot"] for h in g] == [8]
    p = Pair()
    p.seen("out", 5, 6)
    p.move("out", 5, 6, name="X")
    p.drop("out", 5, 6)
    assert [m["name"] for m, _ in p.settle(1000)[0]] == ["X"]
    # a move later behind one still judged waits; at the very end (inf) one never judged is dropped, the rest settle
    p = Pair()
    p.seen("in", 0, 2)
    p.move("in", 5, 7, name="B")
    p.hanger(9, 3, "in", None)
    assert p.settle(500) == ([], [])
    d, _ = p.settle(float("inf"))
    assert [(m["name"], h and h["slot"]) for m, h in d] == [("B", 3)]


if __name__ == "__main__":
    test_pair()
    print("ok")
