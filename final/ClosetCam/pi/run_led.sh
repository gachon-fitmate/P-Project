#!/usr/bin/env bash
# pi_led.py (closet LEDs) kept running; boot.sh starts this when the Pi is switched on. By hand, also after a new address:
#   bash tools/run_led.sh          stops the one running, starts again detached, log in logs/pi_led.out
# The server PC's address is the one line in ~/fitmate/led_server.txt, the key is camweb_key.txt.
# The ESP32 is reset before pi_led.py opens it: 12-11, right after the Pi was switched on, it answered no PING until it was.
set -u
cd "$HOME/fitmate" || exit 1
mkdir -p logs
if [ "${1:-}" != loop ]; then
    pkill -f '^bash tools/run_led.sh loop'
    pkill -f '^venv/bin/python3? -u pi_led\.py'; sleep 1
    setsid nohup bash tools/run_led.sh loop >> logs/pi_led.out 2>&1 < /dev/null &
    exit 0
fi
say() { printf '%(%T)T %s\n' -1 "$1"; }
while true; do
    SERVER=$(tr -d '[:space:]' < led_server.txt)
    if [ -z "$SERVER" ]; then say "led_server.txt에 서버 PC 주소가 없습니다"; sleep 30; continue; fi
    if [ -e /dev/ttyUSB0 ]; then
        timeout 20 venv/bin/python - <<'EOF' && say "ESP32 다시 시작" || say "ESP32를 다시 시작하지 못함"
import serial, time
s = serial.Serial("/dev/ttyUSB0", 115200)
s.dtr = False  # GPIO0 high: run main.py, not the download mode
s.rts = True   # EN low
time.sleep(.2)
s.rts = False
time.sleep(2)
s.close()
EOF
    fi
    venv/bin/python -u pi_led.py "$SERVER" "$(cat camweb_key.txt)"
    say "pi_led.py 끝남($?), 5초 뒤 다시 켬"
    sleep 5
done
