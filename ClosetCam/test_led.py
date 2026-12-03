"""closet LEDs without hardware: camweb /api/led <-> /ws/led (a fake Pi), pi_led.line, and the ESP's esp_led/main.py
with a fake NeoPixel"""
import importlib.util, sys, threading, time, types
from pathlib import Path
from fastapi.testclient import TestClient
import camweb, pi_led


def test_server():
    k = camweb.KEY
    with TestClient(camweb.app) as c:  # one event loop for the Pi's socket and the calls
        call = lambda **f: c.post("/api/led", data={"key": k, **f})
        assert call(slot=3).status_code == 503                      # no Pi yet
        assert c.post("/api/led", data={"key": "x", "slot": 3}).status_code == 403
        assert call(slot=9).status_code == 400 and call(slot=3, color="red").status_code == 400
        with c.websocket_connect(f"/ws/led?key={k}") as pi:
            got = {}
            t = threading.Thread(target=lambda: got.update(r=call(slot=3, secs=10, color="00aaff")))
            t.start()
            m = pi.receive_json()
            assert {x: m[x] for x in ("slot", "on", "secs", "color")} == {"slot": 3, "on": True, "secs": 10, "color": "00aaff"}
            pi.send_json({"id": m["id"], "ok": True, "reply": "OK L3 ON"})
            t.join(5)
            assert got["r"].status_code == 200 and got["r"].json() == {"ok": True, "reply": "OK L3 ON"}
            t = threading.Thread(target=lambda: got.update(r=call(all_off=1)))
            t.start()
            m = pi.receive_json()
            assert m["all_off"] is True and "slot" not in m
            pi.send_json({"id": m["id"], "ok": True, "reply": "OK ALL OFF"})
            t.join(5)
            assert got["r"].json()["reply"] == "OK ALL OFF"
        time.sleep(.1)
        assert call(slot=3).status_code == 503                      # the Pi left
    with TestClient(camweb.app) as c:
        try:
            with c.websocket_connect("/ws/led?key=x"):
                assert False, "a wrong key must be refused"
        except Exception:
            pass


def test_line():
    assert pi_led.line({"slot": 3, "on": True, "secs": 10, "color": "00aaff"}) == "L3 ON 10 00AAFF"
    assert pi_led.line({"slot": 8, "secs": 0}) == "L8 ON 0" and pi_led.line({"slot": 1, "on": False}) == "L1 OFF"
    assert pi_led.line({"all_off": True}) == "ALL OFF"
    assert [pi_led.answer(c) for c in ("PING", "L3 ON 10 00AAFF", "L1 OFF", "ALL OFF")] == ["PONG", "OK L3 ON", "OK L1 OFF", "OK ALL OFF"]
    m = esp()  # what the ESP really answers is what the Pi waits for
    assert all(m.handle(c) == pi_led.answer(c) for c in ("PING", "L3 ON 10 00AAFF", "L1 OFF", "ALL OFF"))
    for bad in ({"slot": 0}, {"slot": 9}, {"slot": "3"}, {"slot": True}, {"slot": 2, "color": "blue"}, {"slot": 2, "secs": -1}):
        try:
            pi_led.line(bad)
            assert False, bad
        except ValueError:
            pass


def esp():
    """esp_led/main.py loaded on CPython with a fake machine/neopixel"""
    class Strip(list):
        def __init__(self, pin, n):
            super().__init__([(0, 0, 0)] * n)
            self.writes = 0

        def write(self):
            self.writes += 1
    sys.modules["machine"] = types.SimpleNamespace(Pin=type("Pin", (), {"OUT": 1, "__init__": lambda s, *a: None}))
    sys.modules["neopixel"] = types.SimpleNamespace(NeoPixel=Strip)
    spec = importlib.util.spec_from_file_location("esp_main", Path(__file__).parent / "esp_led" / "main.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_esp():
    m = esp()
    b = m.BRIGHT
    assert m.handle("PING") == "PONG"
    assert m.handle("L3 ON") == "OK L3 ON" and m.px[2] == (b, b, b) and m.until[2] is None   # white, stays on
    assert m.handle("l2 on 0.05 ff0000") == "OK L2 ON" and m.px[1] == (b, 0, 0) and m.until[1] is not None
    time.sleep(.08)
    m.expire()
    assert m.px[1] == (0, 0, 0) and m.until[1] is None and m.px[2] == (b, b, b)               # 2 timed out, 3 stays
    assert m.handle("L3 OFF") == "OK L3 OFF" and m.px[2] == (0, 0, 0)
    m.handle("L1 ON"), m.handle("L8 ON 5")
    assert m.handle("ALL OFF") == "OK ALL OFF" and set(m.px) == {(0, 0, 0)} and m.until == [None] * 8
    for bad in ("L9 ON", "L0 OFF", "L3 ON x", "L3 ON 5 12", "L3 BLINK", "HELLO", "L3 ON -1"):
        assert m.handle(bad).startswith("ERR"), bad
    assert m.px.writes > 0


if __name__ == "__main__":
    test_server()
    test_line()
    test_esp()
    print("ok")
