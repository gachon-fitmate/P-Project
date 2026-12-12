#!/usr/bin/env bash
# The closet LED firmware onto the ESP32 plugged into this Pi:  bash tools/flash_esp.sh 2pin|neopixel [--all]
#   2pin      eight plain 2-pin LEDs, a GPIO each (esp_led_2pin/main.py)
#   neopixel  a WS2812B chain on GPIO16 (esp_led/main.py)
# MicroPython goes on first when the board does not answer as one (this erases what was on it), or always with --all.
set -euo pipefail
KIND=${1:-}; [ "$KIND" = 2pin ] || [ "$KIND" = neopixel ] || { echo "2pin 또는 neopixel 을 정해 주세요"; exit 1; }
cd "$HOME/fitmate"
PORT=/dev/ttyUSB0 FW=ESP32_GENERIC-20260824-v1.29.0.bin BIN=venv/bin
[ -e "$PORT" ] || { echo "ESP32 가 $PORT 에 없습니다. 데이터가 되는 USB 케이블로 꽂아 주세요."; exit 1; }
pkill -f '^bash tools/run_led.sh loop' || true  # only one program can hold the port
pkill -f '^venv/bin/python3? -u pi_led\.py' || true
sleep 1
if [ "${2:-}" = --all ] || ! timeout 20 $BIN/mpremote connect $PORT exec 'print("ok")' 2>/dev/null | grep -q ok; then
    [ -s "esp/$FW" ] || curl -fL -o "esp/$FW" "https://micropython.org/resources/firmware/$FW"
    $BIN/esptool --port $PORT erase-flash
    $BIN/esptool --port $PORT --baud 115200 write-flash -z 0x1000 "esp/$FW"  # 460800 drops out
    sleep 3
fi
$BIN/mpremote connect $PORT cp "esp/$KIND/main.py" :main.py + reset
sleep 2
for slot in 1 2 3 4 5 6 7 8; do $BIN/python pi_led.py --test $slot; done
echo "ESP-OK: 1번부터 8번 칸까지 차례로 켜졌는지 확인하세요."
[ ! -s led_server.txt ] || bash tools/run_led.sh
