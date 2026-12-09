#!/usr/bin/env bash
# run_all.sh stream, with the cameras picked by name rather than by number (the numbers swap with plug order):
#   door camera   = "USB Camera 1080P" (IMX662)  -> pi_stream.py (live.py --url on a PC judges)
#   inside camera = "USB HD Camera" (720p)       -> incam_events.py with incam/hanger_pi_here.json (its index)
# Each program is started again 5 s after it ends, its camera looked up again: 12-09 17:07 both cameras were unplugged and
# came back as other numbers; incam_events.py had stopped ("카메라 영상을 읽지 못했습니다") and pi_stream.py kept the old number.
set -u
cd "$HOME/fitmate"
dev() {  # /dev/video number of the camera whose name has $1, empty while it is unplugged
    local f
    f=$(ls /dev/v4l/by-id/*"$1"*-video-index0 2>/dev/null | head -1)
    [ -n "$f" ] && readlink -f "$f" | sed 's#/dev/video##'
}
say() { printf '%(%T)T %s\n' -1 "$1"; }
pinctrl set 18 ip pu
trap 'kill 0' EXIT

door() {
    while true; do
        DOOR=$(dev USB_Camera_1080P)
        if [ -n "$DOOR" ]; then
            say "door camera /dev/video$DOOR" >> logs/pi_stream.log
            venv/bin/python -u pi_stream.py --cam "$DOOR" --door 18 >> logs/pi_stream.log 2>&1
            say "pi_stream.py 끝남($?), 5초 뒤 다시 켬" >> logs/pi_stream.log
        fi
        sleep 5
    done
}

inside() {
    while true; do
        IN=$(dev Generic_USB_HD_Camera)
        if [ -n "$IN" ]; then
            venv/bin/python - "$IN" <<'EOF'
import json, sys
c = json.load(open("incam/hanger_pi.json")); c["camera"]["index"] = int(sys.argv[1])
json.dump(c, open("incam/hanger_pi_here.json", "w"), indent=2)
EOF
            say "inside camera /dev/video$IN" >> logs/incam.log
            venv/bin/python -u incam_events.py --config incam/hanger_pi_here.json 2>&1 | while IFS= read -r l; do say "$l"; done >> logs/incam.log
            say "incam_events.py 끝남, 5초 뒤 다시 켬" >> logs/incam.log
        fi
        sleep 5
    done
}

door &
inside &
wait
