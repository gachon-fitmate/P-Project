"""pi/pi_stream.Gate: door switch + movement -> what goes out, with a made-up switch, clock and pictures; push(): the
websocket's &only=door (the ClosetLight phone app) gets door lines and no pictures (no Pi needed)"""
import asyncio
import socket
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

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


def test_only_door():
    with socket.socket() as so:
        so.bind(("127.0.0.1", 0))
        port = so.getsockname()[1]
    grab = SimpleNamespace(state="closed", n=1, jpg=b"\xff\xd8jpg")
    pi_stream.push(grab, "k", port, now=Path(tempfile.mkdtemp()) / "now.jpg")
    time.sleep(.5)

    async def main():
        from websockets.asyncio.client import connect
        async with connect(f"ws://127.0.0.1:{port}/live?key=k&only=door") as ws:
            assert await ws.recv() == '{"door": "closed"}'
            grab.state, grab.n = "send", 2
            assert await asyncio.wait_for(ws.recv(), 2) == '{"door": "open"}'
            grab.state = "still"  # open, nothing moving: still "open", no new line
            try:
                m = await asyncio.wait_for(ws.recv(), .5)
                raise AssertionError(f"sent with only=door: {m[:10]!r}")
            except asyncio.TimeoutError:
                pass
            grab.state = "closed"
            assert await asyncio.wait_for(ws.recv(), 2) == '{"door": "closed"}'
        async with connect(f"ws://127.0.0.1:{port}/live?key=k") as ws:  # a person watching still gets the pictures
            got = {await asyncio.wait_for(ws.recv(), 2) for _ in range(2)}
            assert b"D\xff\xd8jpg" in got, got
    asyncio.run(main())


def test_light_stays_on_after_shut():
    """the light app hears "closed" LIGHT_OFF s after the switch settles (the inside photo is taken in the light), the
    server PC (&now=1) at once, a person watching when the pictures stop (tail); opened again in time, the light stays on"""
    with socket.socket() as so:
        so.bind(("127.0.0.1", 0))
        port = so.getsockname()[1]
    shut = {"v": False}
    door = pi_stream.Door(lambda: shut["v"], debounce=.2, tail=1.)
    grab = SimpleNamespace(state=None, n=0, jpg=None, gate=pi_stream.Gate(door))
    pi_stream.LIGHT_OFF = 2.

    async def main():
        from websockets.asyncio.client import connect

        async def camera():  # what Grab.run does with the gate, 30 times a second
            while True:
                grab.state = "closed" if grab.gate.shut(time.time()) else "send"
                await asyncio.sleep(1 / 30)
        cam = asyncio.create_task(camera())
        url = f"ws://127.0.0.1:{port}/live?key=k"
        async with connect(url + "&only=door") as light, connect(url + "&only=door&now=1") as hub, connect(url) as person:
            for ws in (light, hub, person):
                assert await asyncio.wait_for(ws.recv(), 2) == '{"door": "open"}'

            async def till(ws, want):
                t = time.monotonic()
                assert await asyncio.wait_for(ws.recv(), 4) == want
                return time.monotonic() - t
            shut["v"] = True
            a, b, c = await asyncio.gather(*(till(ws, '{"door": "closed"}') for ws in (light, hub, person)))
            assert 1.9 < a < 2.8 and b < .6 and 1 < c < 1.8, (a, b, c)
            shut["v"] = False
            a, b, c = await asyncio.gather(*(till(ws, '{"door": "open"}') for ws in (light, hub, person)))
            assert a < .6 and b < .6 and c < .6, (a, b, c)
            shut["v"] = True  # shut and opened again within LIGHT_OFF: the light never goes off, the server PC hears both
            assert await asyncio.wait_for(hub.recv(), 2) == '{"door": "closed"}'
            shut["v"] = False
            assert await asyncio.wait_for(hub.recv(), 2) == '{"door": "open"}'
            try:
                got = await asyncio.wait_for(light.recv(), 2.5)
            except asyncio.TimeoutError:
                got = None
            assert got is None, got
        async with connect(url + "&only=door") as late:  # a new light, then shut: "closed" LIGHT_OFF s later
            shut["v"] = True
            assert await asyncio.wait_for(late.recv(), 2) == '{"door": "open"}'
            assert await asyncio.wait_for(late.recv(), 4) == '{"door": "closed"}'
        async with connect(url + "&only=door") as later:  # came while shut: "closed" at once, no light
            assert await asyncio.wait_for(later.recv(), 1) == '{"door": "closed"}'
        cam.cancel()
    pi_stream.push(grab, "k", port, now=Path(tempfile.mkdtemp()) / "now.jpg")
    time.sleep(.5)
    asyncio.run(main())


def test_no_camera():
    """--cam none: the door still goes out, with a black picture"""
    shut = {"v": True}
    grab = pi_stream.Grab("none", pi_stream.Gate(pi_stream.Door(lambda: shut["v"], debounce=.1, tail=.1)))

    def till(state):
        end = time.time() + 3
        while grab.state != state:
            assert time.time() < end, (grab.state, state)
            time.sleep(.02)
    till("closed")
    shut["v"] = False
    till("send")
    time.sleep(.3)
    im = pi_stream.cv2.imdecode(np.frombuffer(grab.jpg, np.uint8), pi_stream.cv2.IMREAD_COLOR)
    assert im.shape == (540, 960, 3) and im.max() < 5, im.shape
    shut["v"] = True
    till("closed")


if __name__ == "__main__":
    test_gate()
    test_only_door()
    test_light_stays_on_after_shut()
    test_no_camera()
    print("ok")
