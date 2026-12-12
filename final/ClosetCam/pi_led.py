"""Closet LEDs on the Raspberry Pi 5: server -> this Pi (wireless) -> ESP32 (USB serial) -> the NeoPixel at a rail slot.
The Pi dials the server's /ws/led and keeps it (dials again when Wi-Fi drops), so the server never has to reach the Pi.
Each message the server sends, {"id": "..", "slot": 3, "on": true, "secs": 10, "color": "00AAFF"} or {"id": "..",
"all_off": true}, goes to the ESP as one line (esp_led/main.py) and the ESP's answer goes back: {"id": "..", "ok": true,
"reply": "OK L3 ON"}.
  python3 pi_led.py <server address> <key> [--port 8000] [--serial /dev/ttyUSB0] [--cert cert.pem]
  python3 pi_led.py --test 3            slot 3 on for 5 s, then off: the ESP and LEDs alone, no server
On the Pi: pip install pyserial websockets (both in ~/fitmate/venv, see pi/setup.sh)."""
import argparse
import asyncio
import json
import re
import ssl
import time
import urllib.parse

SLOTS = 8


def line(m):
    """a server message -> the ESP's command line; ValueError when it is not one"""
    if m.get("all_off"):
        return "ALL OFF"
    slot = m.get("slot")
    if not isinstance(slot, int) or isinstance(slot, bool) or not 1 <= slot <= SLOTS:
        raise ValueError(f"slot는 1~{SLOTS}")
    if not m.get("on", True):
        return f"L{slot} OFF"
    secs = float(m.get("secs", 10))
    if not 0 <= secs <= 3600:
        raise ValueError("secs는 0~3600")
    color = m.get("color") or ""
    if color and not re.fullmatch(r"[0-9A-Fa-f]{6}", color):
        raise ValueError("color는 RRGGBB")
    return f"L{slot} ON {secs:g}" + (f" {color.upper()}" if color else "")


def answer(cmd):
    """the ESP's answer when a command works: PING -> PONG, "L3 ON 10 00AAFF" -> "OK L3 ON", "ALL OFF" -> "OK ALL OFF\""""
    return "PONG" if cmd == "PING" else "OK " + " ".join(cmd.split()[:2])


class Esp:
    """the ESP on USB serial, opened once and kept: opening the port resets the board (its auto-reset wiring), so every
    open checks it answers (PING -> PONG)"""

    def __init__(self, port, baud=115200):
        self.port, self.baud, self.s = port, baud, None

    def open(self):
        import serial
        self.close()
        self.s = serial.Serial(self.port, self.baud, timeout=.2)
        end = time.time() + 8
        clean = 0
        while time.time() < end:  # PING until PONG twice in a row with nothing else: the board may be booting (lines
            time.sleep(.4)        # lost, noise) or long up (its READY long gone)
            junk = self.s.read(4096)  # whatever came before, until it is quiet
            self.s.write(b"PING\n")
            clean = clean + 1 if not junk and self.s.readline().strip() == b"PONG" else 0
            if clean == 2:
                return
        raise OSError(f"ESP가 {self.port}에서 PING에 답하지 않습니다 (펌웨어 esp_led/main.py가 main.py로 들어 있는지)")

    def close(self):
        if self.s:
            self.s.close()
            self.s = None

    def send(self, cmd, wait=2.):
        """one command -> the ESP's answer line; opens (again) the port when needed and tries once more if it fails.
        Only this command's answer counts ("L3 ON 10" -> "OK L3 ON" or an ERR), not a late one to something before"""
        ok = answer(cmd)
        for attempt in (0, 1):
            try:
                if self.s is None:
                    self.open()
                self.s.reset_input_buffer()
                self.s.write(cmd.encode() + b"\n")
                end = time.time() + wait
                while time.time() < end:
                    r = self.s.readline().decode("utf-8", "replace").strip()
                    if r == ok or r.startswith("ERR"):
                        return r
                raise OSError("ESP 응답 없음")
            except OSError:
                self.close()
                if attempt:
                    raise


async def serve(a, esp):
    ctx = ssl.create_default_context()
    if a.cert:
        ctx.load_verify_locations(a.cert)
        ctx.check_hostname = False
    else:
        ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE
    import websockets
    url = f"wss://{a.server}:{a.port}/ws/led?" + urllib.parse.urlencode({"key": a.key})
    wait = 2
    while True:
        try:
            async with websockets.connect(url, ssl=ctx) as ws:
                print(f"{time.strftime('%H:%M:%S')} 서버 연결: {a.server}", flush=True)
                wait = 2
                async for raw in ws:
                    m = json.loads(raw)
                    try:
                        r = await asyncio.to_thread(esp.send, line(m))
                        ans = {"ok": r.startswith(("OK", "PONG")), "reply": r}
                    except (ValueError, OSError) as e:
                        ans = {"ok": False, "reply": str(e)}
                    print(f"{time.strftime('%H:%M:%S')} {m} -> {ans['reply']}", flush=True)
                    await ws.send(json.dumps({"id": m.get("id"), **ans}, ensure_ascii=False))
        except (OSError, websockets.ConnectionClosed, websockets.InvalidStatus) as e:
            print(f"{time.strftime('%H:%M:%S')} 서버 연결 끊김({type(e).__name__}), {wait}초 뒤 다시", flush=True)
            await asyncio.sleep(wait)
            wait = min(wait * 2, 30)


def main():
    p = argparse.ArgumentParser(description="옷장 LED: 서버 -> 파이 -> ESP32")
    p.add_argument("server", nargs="?", help="서버 PC 주소")
    p.add_argument("key", nargs="?", help="camweb 주소의 key=")
    p.add_argument("--port", type=int, default=8000)
    p.add_argument("--serial", default="/dev/ttyUSB0", help="ESP32의 USB 시리얼 포트")
    p.add_argument("--cert", default="", help="서버의 camweb_cert/cert.pem 사본: 서버 확인")
    p.add_argument("--test", type=int, metavar="SLOT", help="서버 없이 이 칸을 5초 켜 봄")
    a = p.parse_args()
    esp = Esp(a.serial)
    if a.test:
        print(esp.send("PING"), esp.send(line({"slot": a.test, "secs": 5})), flush=True)
        time.sleep(5.5)
        print(esp.send("ALL OFF"), flush=True)
        return
    if not (a.server and a.key):
        p.error("서버 주소와 key가 필요합니다 (또는 --test 칸번호)")
    try:
        asyncio.run(serve(a, esp))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
