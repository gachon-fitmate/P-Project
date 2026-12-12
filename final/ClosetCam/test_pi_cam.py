"""pi_cam.Door: the door's magnet switch -> camera on/off, with a made-up switch and clock (no Pi needed)"""
import pi_cam


def run(steps, debounce=.2, tail=1.):
    """steps: (time, shut) read in order -> whether the camera is wanted at each"""
    now = {"shut": False}
    d = pi_cam.Door(lambda: now["shut"], debounce=debounce, tail=tail)
    out = []
    for t, s in steps:
        now["shut"] = s
        out.append(d(t))
    return out


def test_door():
    # starts open: on at once; starts shut: off at once (no tail before anything happened)
    assert run([(0, False)]) == [True] and run([(0, True)]) == [False]
    # opens: on once it has held 0.2 s
    assert run([(0, True), (1, False), (1.1, False), (1.25, False)]) == [False, False, False, True]
    # a 0.1 s bounce while open changes nothing
    assert run([(0, False), (1, True), (1.1, False), (1.3, True), (1.4, False)]) == [True] * 5
    # shuts: still on through the 1 s tail (from when the shut counted, 0.2 s after it began), then off
    assert run([(0, False), (5, True), (5.2, True), (6.1, True), (6.3, True)]) == [True, True, True, True, False]
    # opened again within the tail: stays on, no gap
    assert run([(0, False), (5, True), (5.2, True), (5.6, False), (5.8, False), (7, False)]) == [True] * 6
    # tail 0: off the moment the shut counts
    assert run([(0, False), (5, True), (5.2, True)], tail=0) == [True, True, False]


if __name__ == "__main__":
    test_door()
    print("ok")
