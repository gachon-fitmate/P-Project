"""Read a stable open/closed signal from the Pi door switch."""

from contextlib import contextmanager
import re
import shutil
import subprocess
from time import monotonic

from hanger_runtime import config_path


class DebouncedDoor:
    def __init__(self, read_open, debounce, clock=monotonic):
        self.read_open = read_open
        self.debounce = debounce
        self.clock = clock
        self.is_open = None
        self.changed_at = None

    def __call__(self):
        current = self.read_open()
        now = self.clock()
        if self.is_open is None or self.debounce == 0:
            self.is_open = current
        elif current == self.is_open:
            self.changed_at = None
        elif self.changed_at is None:
            self.changed_at = now
        elif now - self.changed_at >= self.debounce:
            self.is_open = current
            self.changed_at = None
        return self.is_open


def read_pin_open(command, pin):
    try:
        reading = subprocess.run([command, "get", str(pin)], capture_output=True, text=True,
                                 check=True, timeout=2).stdout
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError(f"pinctrl로 GPIO{pin}을 읽을 수 없습니다.") from exc
    match = re.search(rf"^\s*{pin}:.*?\|\s*(hi|lo)\b", reading, re.MULTILINE)
    if match is None:
        raise RuntimeError(f"GPIO{pin}에서 hi/lo 입력을 읽을 수 없습니다.")
    return match.group(1) == "hi"


def read_file_open(path):
    value = path.read_text(encoding="utf-8-sig").strip().lower()
    if value not in ("open", "closed"):
        raise ValueError(f"{path.name}에는 open 또는 closed가 필요합니다.")
    return value == "open"


@contextmanager
def open_door_reader(config, folder):
    source = config.get("source", "pinctrl")
    debounce = config.get("debounce_seconds", 0.2)
    if type(debounce) not in (int, float) or not 0 <= debounce < float("inf"):
        raise ValueError("door.debounce_seconds는 0 이상의 초 단위 값이어야 합니다.")
    if source == "file":
        path = config_path(config, folder, "path", "door_state.txt")
        yield DebouncedDoor(lambda: read_file_open(path), debounce)
        return
    if source not in ("pinctrl", "gpiozero"):
        raise ValueError("door.source는 pinctrl, gpiozero, file 중 하나여야 합니다.")
    pin = config.get("gpio", 18)
    if type(pin) is not int or pin < 0:
        raise ValueError("door.gpio는 0 이상의 BCM GPIO 번호여야 합니다.")
    if source == "pinctrl":
        command = shutil.which("pinctrl")
        if command is None:
            raise RuntimeError("Pi에서 pinctrl 명령을 찾을 수 없습니다.")
        yield DebouncedDoor(lambda: read_pin_open(command, pin), debounce)
        return

    try:
        from gpiozero import Button
    except ImportError as exc:
        raise RuntimeError("gpiozero 모드에는 python3-gpiozero가 필요합니다.") from exc
    with Button(pin, pull_up=True, bounce_time=None) as sensor:
        yield DebouncedDoor(lambda: not sensor.is_pressed, debounce)
