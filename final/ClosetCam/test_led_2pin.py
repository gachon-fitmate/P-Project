"""esp_led_2pin/main.py (one GPIO per LED) without hardware: its commands and timers, then its real main loop talking to the
real pi_led.Esp over a fake serial line. python test_led_2pin.py"""
import queue, sys, threading, time, types
from pathlib import Path
import pi_led

HERE = Path(__file__).parent


class Pin:
    OUT = 1
    made = []

    def __init__(self, no, mode, value):
        self.no, self.log = no, [value]   # every level it was ever driven to
        Pin.made.append(self)

    def value(self, v):
        self.log.append(v)


def esp(**change):
    """the firmware on CPython, `change` edits its top lines (ON = 1 -> ON = 0)"""
    Pin.made = []
    sys.modules["machine"] = types.SimpleNamespace(Pin=Pin)
    m = types.ModuleType("esp_2pin")
    code = (HERE / "esp_led_2pin" / "main.py").read_text(encoding="utf-8")
    for a, b in change.values():
        assert code.count(a) == 1, a
        code = code.replace(a, b)
    exec(compile(code, "esp_led_2pin/main.py", "exec"), m.__dict__)
    return m


def lit(m):
    return [i + 1 for i, p in enumerate(m.leds) if p.log[-1] == m.ON]


def test_commands():
    m = esp()
    assert [p.no for p in Pin.made] == list(m.PINS) and len(m.PINS) == pi_led.SLOTS
    assert all(p.log == [0] for p in m.leds)                              # off from the start, never on before a command
    assert m.handle("PING") == "PONG" and lit(m) == []
    for n in range(1, 9):                                                 # each command moves only its own LED
        assert m.handle(f"L{n} ON") == f"OK L{n} ON" and lit(m) == [n]
        assert m.handle(f"L{n} OFF") == f"OK L{n} OFF" and lit(m) == []
    assert m.handle("L3 ON 10 00AAFF") == "OK L3 ON" == m.handle("l3 on 10 000000") and lit(m) == [3]  # colour ignored
    assert m.handle("ALL OFF") == "OK ALL OFF" and lit(m) == [] and m.until == [None] * 8
    for bad in ("L9 ON", "L0 OFF", "L3 ON x", "L3 ON -1", "L3 ON nan", "L3 ON inf", "L3 ON 3601", "L3 ON 5 00AAFF 1", "L3 BLINK", "L3", "HELLO"):
        assert m.handle(bad).startswith("ERR") and lit(m) == [], bad
    for c in ("PING", "L3 ON 10 00AAFF", "L8 ON 0", "L1 OFF", "ALL OFF"):  # what it answers is what the Pi waits for
        assert m.handle(c) == pi_led.answer(c)


def test_timers():
    m, t = esp(), [1000]
    m.ticks = lambda: t[0]
    m.handle("L1 ON 5"), m.handle("L2 ON 8"), m.handle("L3 ON"), m.handle("L4 ON 0.0001")
    t[0] += 10
    m.expire()
    assert lit(m) == [1, 2, 3]                                            # a tiny time ends too, it does not mean "stay on"
    t[0] += 3990
    before = len(m.leds[0].log)
    assert m.handle("L1 ON 5") == "OK L1 ON" and 0 not in m.leds[0].log[before:]  # again: stays lit, 5 s from now
    t[0] += 4000
    m.expire()
    assert lit(m) == [1, 3]                                               # 2 ended by itself at 8 s, 1 would have at 5
    t[0] += 1000
    m.expire()
    assert lit(m) == [3]
    m.handle("L1 ON 5"), m.handle("L1 ON")                                # then without a time: stays on
    t[0] += 10 ** 6
    m.expire()
    assert lit(m) == [1, 3]


def test_wiring():
    m = esp(on=("ON = 1 ", "ON = 0 "))                                    # LEDs to 3V3: off is high
    assert all(p.log == [1] for p in m.leds)
    m.handle("L5 ON")
    assert lit(m) == [5] and m.leds[4].log[-1] == 0
    for wrong in ("14,  # slot 1", "34,  # slot 1", "12,  # slot 1"):       # twice / input only / boot pin
        try:
            esp(pin=("13,  # slot 1", wrong))
            assert False, wrong
        except ValueError:
            pass


def test_with_pi(resets):
    """main() itself, and the Pi's own Esp class on the other end. resets: opening the port starts the board again"""
    m, up, down, boots = esp(), queue.Queue(), bytearray(), []

    class Poll:
        def __init__(self):
            self.boot = len(boots)

        def register(self, *a):
            pass

        def poll(self, ms):
            end = time.time() + ms / 1000
            while up.empty() and time.time() < end:
                time.sleep(.002)
            if self.boot != len(boots):
                raise SystemExit                                          # this run of the board ended with the reset
            return not up.empty()

    def boot():
        boots.append(1)
        me = len(boots)

        def run():
            time.sleep(.5)
            if me == len(boots):
                m.main()
        threading.Thread(target=run, daemon=True).start()

    class Serial:
        def __init__(self, port, baud, timeout):
            assert (port, baud) == ("/dev/ttyUSB0", 115200)
            self.timeout = timeout
            down.clear()                                                  # as pyserial does
            if resets:
                boot()
                down.extend(b"rst:0x1 (POWERON_RESET)\r\nentry 0x400805b4\r\n")

        def write(self, b):
            for c in b.decode():
                up.put(c)

        def read(self, n):
            end = time.time() + self.timeout
            while len(down) < n and time.time() < end:
                time.sleep(.002)
            return self.take(n)

        def take(self, n):
            b = bytes(down[:n])
            del down[:n]
            return b

        def readline(self):
            end = time.time() + self.timeout
            while b"\n" not in down and time.time() < end:
                time.sleep(.002)
            return self.take(down.find(b"\n") + 1 or len(down))

        def reset_input_buffer(self):
            down.clear()

        def close(self):
            pass

    sys.modules["serial"] = types.SimpleNamespace(Serial=Serial)
    m.sys = types.SimpleNamespace(stdin=types.SimpleNamespace(read=lambda n: up.get()))
    m.print = lambda *a: down.extend((" ".join(map(str, a)) + "\r\n").encode())  # MicroPython's line end on USB
    real, sys.modules["select"] = sys.modules.get("select"), types.SimpleNamespace(poll=Poll, POLLIN=1)
    try:
        if not resets:
            boot()
            time.sleep(1.5)                                               # long up
        pi, t = pi_led.Esp("/dev/ttyUSB0"), time.time()
        assert pi.send("PING") == "PONG" and time.time() - t < 5, time.time() - t  # at the first try (it gives up after 8 s)
        assert pi.send(pi_led.line({"slot": 2, "secs": 1})) == "OK L2 ON"
        assert pi.send(pi_led.line({"slot": 5, "secs": 0, "color": "00aaff"})) == "OK L5 ON" and lit(m) == [2, 5]
        assert pi.send("PING") == "PONG"                                  # still answers while slot 2 waits
        time.sleep(1.2)
        assert lit(m) == [5]
        assert pi.send("L5 OFF") == "OK L5 OFF" and pi.send("ALL OFF") == "OK ALL OFF" and lit(m) == []
    finally:
        boots.append(1)
        time.sleep(.1)
        sys.modules["select"] = real


if __name__ == "__main__":
    test_commands()
    test_timers()
    test_wiring()
    test_with_pi(resets=False)
    test_with_pi(resets=True)
    print("ok")
