#!/usr/bin/env bash
# The Pi was switched on: start run_here.sh (cameras, door signal) and run_led.sh (closet LEDs) by itself. Registered once, no sudo:
#   (crontab -l 2>/dev/null | grep -v tools/boot.sh; echo '@reboot bash $HOME/fitmate/tools/boot.sh') | crontab -
# The Pi has no clock battery: it wakes up with the time it was switched off at. The events carry the time, so wait for the
# network's time first (12-11: ~1 min), but no longer than 90 s: without internet it starts anyway.
cd "$HOME/fitmate" || exit 1
mkdir -p logs
for _ in $(seq 90); do
    [ "$(timedatectl show -p NTPSynchronized --value)" = yes ] && break
    sleep 1
done
echo "$(date '+%F %T') 켜짐 $(cut -d. -f1 /proc/uptime)초 뒤 시작, 시계 맞춤: $(timedatectl show -p NTPSynchronized --value)" >> logs/boot.log
[ -s led_server.txt ] && bash tools/run_led.sh
exec bash tools/restart_here.sh
