#!/usr/bin/env bash
# Builds the model environment on the Raspberry Pi 5 (no sudo needed). Safe to run again.
#   ~/fitmate/venv    Python venv (sees the system picamera2/libcamera too)
#   ~/fitmate/models  .pt files copied from a PC, and their NCNN exports
#   ~/fitmate/logs    run logs
set -euo pipefail
ROOT="$HOME/fitmate"
mkdir -p "$ROOT/models" "$ROOT/logs"
[ -d "$ROOT/venv" ] || python3 -m venv --system-site-packages "$ROOT/venv"
. "$ROOT/venv/bin/activate"
pip install -U pip wheel
# CPU-only torch first: PyPI's aarch64 torch drags in ~3 GB of NVIDIA CUDA wheels the Pi can't use
pip install torch torchvision --index-url https://download.pytorch.org/whl/cpu
# then ultralytics (+opencv) without touching torch; ncnn/pnnx for the fast Pi format, onnxruntime as a second option
pip install ultralytics ncnn pnnx onnx onnxslim onnxruntime
# pi_cam.py: websockets to the server; gpiozero (door sensor) and picamera2 come from the system
pip install websockets
# pi_led.py: pyserial to the ESP32; esptool/mpremote put MicroPython and esp_led/main.py on it
pip install pyserial esptool mpremote
pip list 2>/dev/null | grep -qi '^nvidia' && echo "WARNING: CUDA wheels got in"
python - <<'PY'
import platform, cv2, numpy, torch, ultralytics, ncnn, onnxruntime, websockets, gpiozero, serial
print("python", platform.python_version(), "| cv2", cv2.__version__, "| numpy", numpy.__version__,
      "| torch", torch.__version__, "| ultralytics", ultralytics.__version__,
      "| ncnn", ncnn.__version__, "| onnxruntime", onnxruntime.__version__)
try:
    import picamera2; print("picamera2 ok")
except Exception as e: print("picamera2 missing:", e)
PY
echo SETUP-OK
