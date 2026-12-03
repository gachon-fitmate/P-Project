#!/usr/bin/env bash
# Both closet cameras on the Pi, one door switch (GPIO18-GND):
#   door camera   (USB 1080p, /dev/video2) -> pi_cam.py -> camweb on the server (judging stays there), only while the door is open
#   inside camera (USB 720p,  /dev/video0) -> incam/hanger_pi.py (jy_incam pi_incam): hanger slot 1~8 arrivals, on the Pi
# pi_cam.py holds GPIO18 (gpiozero, pull-up); hanger_pi.py only reads it with pinctrl, so both see the same door.
#   bash ~/fitmate/run_all.sh [server IP, default 192.168.0.83]     logs: ~/fitmate/logs/pi_cam.log, incam.log; Ctrl+C stops both
#   bash ~/fitmate/run_all.sh stream     no camweb: the door camera as pi_stream.py (any PC: live.py --url), log pi_stream.log
set -u
cd "$HOME/fitmate"
SERVER=${1:-192.168.0.83}
pinctrl set 18 ip pu  # pull-up before either reads it (magnet near = 0 = closed)
trap 'kill 0' EXIT
if [ "$SERVER" = stream ]; then
  venv/bin/python -u pi_stream.py --cam 2 >> logs/pi_stream.log 2>&1 &  # no door switch here: it streams all the time
else
  venv/bin/python -u pi_cam.py "$SERVER" "$(cat camweb_key.txt)" --cam 2 --door 18 >> logs/pi_cam.log 2>&1 &
fi
# each line stamped with this Pi's clock (hanger_pi.py prints none), so pair_log.py can line it up with the door calls
(cd incam && exec ../venv/bin/python -u hanger_pi.py --stdout-only) 2>&1 | while IFS= read -r l; do printf '%(%T)T %s\n' -1 "$l"; done >> logs/incam.log &
echo "door camera: $SERVER, inside camera: logs/incam.log"
wait
