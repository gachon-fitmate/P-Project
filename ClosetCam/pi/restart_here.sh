#!/usr/bin/env bash
# stop run_here.sh and its two programs, then start it again (detached)
cd "$HOME/fitmate"
pkill -f '^bash tools/run_here.sh'; sleep 2
pkill -f '^venv/bin/python -u (pi_stream|incam_events)\.py'; sleep 1
setsid nohup bash tools/run_here.sh >> logs/run_here.out 2>&1 < /dev/null &
