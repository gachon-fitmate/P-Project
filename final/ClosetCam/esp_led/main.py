"""ESP32 (MicroPython) closet LEDs: one NeoPixel (WS2812B) per rail slot, chained slot 1 -> 8 from GPIO16.
The Pi sends one command per line over USB serial (115200) and gets one answer line:
  PING                    -> PONG
  L3 ON [secs] [RRGGBB]   -> OK L3 ON      slot 3 on; off again after secs (0 or left out: stays on)
  L3 OFF                  -> OK L3 OFF
  ALL OFF                 -> OK ALL OFF
anything else -> ERR <why>. Starts with every LED off and prints "READY led 8".
Put on the board (MicroPython already flashed):  mpremote connect /dev/ttyUSB0 cp esp_led/main.py :main.py + reset"""
import sys
import time

import machine
import neopixel

PIN, N = 16, 8            # data pin to slot 1's DIN, slots on the rail
BRIGHT = 64               # 0-255 cap: one LED at 64 draws ~15 mA, all 8 well under the Pi's USB budget
COLOR = (255, 255, 255)   # when the command gives none

try:  # MicroPython
    ticks, later, passed = time.ticks_ms, time.ticks_add, time.ticks_diff
except AttributeError:  # CPython (the tests)
    ticks, later, passed = (lambda: int(time.time() * 1000)), (lambda a, b: a + b), (lambda a, b: a - b)

px = neopixel.NeoPixel(machine.Pin(PIN, machine.Pin.OUT), N)
until = [None] * N  # per slot: ticks_ms when it goes off, None = stays as it is


def put(i, rgb):
    px[i] = tuple(c * BRIGHT // 255 for c in rgb)
    until[i] = None


def handle(line):
    """one command line -> the answer line (and the LEDs changed)"""
    w = line.strip().upper().split()
    if w == ["PING"]:
        return "PONG"
    if w == ["ALL", "OFF"]:
        for i in range(N):
            put(i, (0, 0, 0))
        px.write()
        return "OK ALL OFF"
    if len(w) < 2 or w[0][:1] != "L" or not w[0][1:].isdigit():
        return "ERR unknown: " + line.strip()[:40]
    n = int(w[0][1:])
    if not 1 <= n <= N:
        return "ERR slot 1-%d" % N
    i = n - 1
    if w[1:] == ["OFF"]:
        put(i, (0, 0, 0))
        px.write()
        return "OK L%d OFF" % n
    if w[1] != "ON" or len(w) > 4:
        return "ERR use L%d ON [secs] [RRGGBB] | L%d OFF" % (n, n)
    try:
        secs = float(w[2]) if len(w) > 2 else 0
        rgb = COLOR if len(w) < 4 else tuple(int(w[3][k:k + 2], 16) for k in (0, 2, 4))
        if secs < 0 or len(w) == 4 and len(w[3]) != 6:
            raise ValueError
    except ValueError:
        return "ERR use L%d ON [secs] [RRGGBB]" % n
    put(i, rgb)
    if secs:
        until[i] = later(ticks(), int(secs * 1000))
    px.write()
    return "OK L%d ON" % n


def expire():
    """turns off the slots whose time is up"""
    now, gone = ticks(), False
    for i, u in enumerate(until):
        if u is not None and passed(now, u) >= 0:
            put(i, (0, 0, 0))
            gone = True
    if gone:
        px.write()


def main():
    import select
    handle("ALL OFF")
    print("READY led", N)
    poll, buf, last = select.poll(), "", ticks()
    poll.register(sys.stdin, select.POLLIN)
    while True:
        if poll.poll(50):
            c = sys.stdin.read(1)
            if buf and passed(ticks(), last) > 300:  # a half line left alone (noise while booting): not a command
                buf = ""
            last = ticks()
            if c in "\r\n":
                if buf.strip():
                    print(handle(buf))
                buf = ""
            elif len(buf) < 80:
                buf += c
        expire()


if __name__ == "__main__":
    main()
