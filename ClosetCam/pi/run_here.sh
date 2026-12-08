#!/usr/bin/env bash
# run_all.sh stream, with the cameras picked by name rather than by number (the numbers swap with plug order):
#   door camera   = "USB Camera 1080P" (IMX662)  -> pi_stream.py (live.py --url on a PC judges)
#   inside camera = "USB HD Camera" (720p)       -> incam_events.py with incam/hanger_pi_here.json (its index)
set -u
cd "$HOME/fitmate"
dev() { readlink -f /dev/v4l/by-id/*"$1"*-video-index0 | sed 's#/dev/video##'; }
DOOR=$(dev USB_Camera_1080P); IN=$(dev Generic_USB_HD_Camera)
echo "door camera /dev/video$DOOR, inside camera /dev/video$IN"
venv/bin/python - "$IN" <<'EOF'
import json, sys
c = json.load(open("incam/hanger_pi.json")); c["camera"]["index"] = int(sys.argv[1])
json.dump(c, open("incam/hanger_pi_here.json", "w"), indent=2)
EOF
pinctrl set 18 ip pu
trap 'kill 0' EXIT
venv/bin/python -u pi_stream.py --cam "$DOOR" --door 18 >> logs/pi_stream.log 2>&1 &
venv/bin/python -u incam_events.py --config incam/hanger_pi_here.json 2>&1 | while IFS= read -r l; do printf '%(%T)T %s\n' -1 "$l"; done >> logs/incam.log &
wait
