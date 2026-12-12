"""ESP32 (MicroPython) closet LEDs, the plain kind: one 2-pin single-colour LED per rail slot, each with its own resistor and
its own GPIO. Same commands and answers as esp_led/main.py (the NeoPixel chain), so pi_led.py and the server stay as they are.
One command per line over USB serial (115200), one answer line each:
  PING                    -> PONG
  L3 ON [secs] [RRGGBB]   -> OK L3 ON      slot 3 on; off again after secs (0 or left out: stays on). The colour is ignored
  L3 OFF                  -> OK L3 OFF
  ALL OFF                 -> OK ALL OFF
anything else -> ERR <why>. Starts with every LED off and prints "READY led 8".
Put on the board (MicroPython already flashed):  mpremote connect /dev/ttyUSB0 cp esp_led_2pin/main.py :main.py + reset"""
import sys
import time

import machine

# ---- wiring: change only here ------------------------------------------------------------------------------------------
# Slot 1 = the leftmost LED seen from the front of the closet. Matched from a video of the real rail (12-12: slots 1->8 on,
# 8->1 off, with the old order 23 25 26 27 32 33 13 14), then seen on the real wiring: 1->8 light left to right. ON = 1.
PINS = (
    13,  # slot 1
    14,  # slot 2   the chip drives this pin for a moment while it resets: a short flash is possible
    23,  # slot 3
    25,  # slot 4
    27,  # slot 5
    33,  # slot 6
    32,  # slot 7
    26,  # slot 8
)
ON = 1  # 1: GPIO -> resistor -> LED long leg, short leg -> GND.  0: 3V3 -> LED -> resistor -> GPIO
# ------------------------------------------------------------------------------------------------------------------------
N = len(PINS)
MAX_SECS = 3600  # pi_led.py never asks for more
# 34-39 are input only, 6-11 are the flash, 1/3 the USB serial, 0/2/5/12/15 decide how the chip boots
BAD = (0, 1, 2, 3, 5, 6, 7, 8, 9, 10, 11, 12, 15, 34, 35, 36, 37, 38, 39)
if len(set(PINS)) != N or set(PINS) & set(BAD):
    raise ValueError("PINS: a pin twice, or one that cannot drive an LED")

try:  # MicroPython
    ticks, later, passed = time.ticks_ms, time.ticks_add, time.ticks_diff
except AttributeError:  # CPython (the tests)
    ticks, later, passed = (lambda: int(time.time() * 1000)), (lambda a, b: a + b), (lambda a, b: a - b)

leds = [machine.Pin(p, machine.Pin.OUT, value=1 - ON) for p in PINS]  # off from the first moment
until = [None] * N  # per slot: ticks_ms when it goes off, None = stays as it is


def put(i, on, secs=0):
    """slot i+1 on or off; on again while on only starts its time anew, the light does not blink"""
    leds[i].value(ON if on else 1 - ON)
    until[i] = later(ticks(), int(secs * 1000)) if on and secs else None


def handle(line):
    """one command line -> the answer line (and the LEDs changed)"""
    w = line.strip().upper().split()
    if w == ["PING"]:
        return "PONG"
    if w == ["ALL", "OFF"]:
        for i in range(N):
            put(i, False)
        return "OK ALL OFF"
    if len(w) < 2 or w[0][:1] != "L" or not w[0][1:].isdigit():
        return "ERR unknown: " + line.strip()[:40]
    n = int(w[0][1:])
    if not 1 <= n <= N:
        return "ERR slot 1-%d" % N
    if w[1:] == ["OFF"]:
        put(n - 1, False)
        return "OK L%d OFF" % n
    if w[1] != "ON" or len(w) > 4:
        return "ERR use L%d ON [secs] [RRGGBB] | L%d OFF" % (n, n)
    try:
        secs = float(w[2]) if len(w) > 2 else 0
    except ValueError:
        secs = -1
    if not 0 <= secs <= MAX_SECS:  # nan too
        return "ERR use L%d ON [secs 0-%d] [RRGGBB]" % (n, MAX_SECS)
    put(n - 1, True, secs)
    return "OK L%d ON" % n


def expire():
    """turns off the slots whose time is up"""
    now = ticks()
    for i, u in enumerate(until):
        if u is not None and passed(now, u) >= 0:
            put(i, False)


def main():
    import select
    print("READY led", N)
    poll, buf, last = select.poll(), "", ticks()
    awake = later(last, 700)  # opening the port may have reset the board: pi_led.py takes READY for noise and leaves the answer
    # to the PING it sends then unread, which puts it one answer behind for good. So that PING gets none; the next one does
    poll.register(sys.stdin, select.POLLIN)
    while True:
        if poll.poll(50):  # at most 50 ms without looking at the timers
            c = sys.stdin.read(1)
            if passed(ticks(), awake) < 0:
                continue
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
