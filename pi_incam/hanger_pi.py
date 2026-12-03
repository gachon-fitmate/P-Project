"""Send ordered hanger arrivals for each closet door cycle on a Raspberry Pi."""

import argparse
from contextlib import contextmanager, redirect_stdout
from dataclasses import dataclass
import json
from pathlib import Path
import signal
import sys
from threading import Event
from time import monotonic
from typing import Optional

import cv2

from door_sensor import open_door_reader
from hanger_runtime import (
    CONFIG_PATH, HOME_IDS, HOOK_SECONDS, STATE_CONFIRM_FRAMES, HangerModels, HomeWatcher,
    OrderedEventSender, http_endpoint, read_config, read_frame, read_model_options,
)


@dataclass(frozen=True)
class CameraConfig:
    backend: str
    index: int
    width: int
    height: int


@dataclass(frozen=True)
class Settings:
    folder: Path
    door: dict
    model_options: dict
    endpoint: Optional[str]
    camera: CameraConfig
    arrival_seconds: float
    state_confirm_frames: int


def load_settings(path, *, stdout_only=False):
    config = read_config(path)

    endpoint = None
    if not stdout_only:
        endpoint = config.get("endpoint")
        if not isinstance(endpoint, str):
            raise ValueError("설정에 신호를 받을 HTTP 또는 HTTPS endpoint를 지정해 주세요.")
        try:
            http_endpoint(endpoint)
        except (argparse.ArgumentTypeError, ValueError) as exc:
            raise ValueError("endpoint는 유효한 HTTP 또는 HTTPS 주소여야 합니다.") from exc

    camera = config.get("camera", {})
    if not isinstance(camera, dict):
        raise ValueError("camera 설정은 JSON 객체여야 합니다.")
    backend = camera.get("backend", "v4l2")
    if backend not in ("v4l2", "picamera2"):
        raise ValueError("camera.backend는 v4l2 또는 picamera2여야 합니다.")
    index, width, height = camera.get("index", 0), camera.get("width", 1280), camera.get("height", 720)
    if any(type(value) is not int or value < minimum for value, minimum in ((index, 0), (width, 1), (height, 1))):
        raise ValueError("camera.index는 0 이상의 정수이고 width와 height는 양의 정수여야 합니다.")
    door = config.get("door", {})
    if not isinstance(door, dict):
        raise ValueError("door 설정은 JSON 객체여야 합니다.")
    arrival_seconds = config.get("arrival_seconds", HOOK_SECONDS)
    if type(arrival_seconds) not in (int, float) or not 0 < arrival_seconds < float("inf"):
        raise ValueError("arrival_seconds는 0보다 큰 초 단위 값이어야 합니다.")
    confirm = config.get("state_confirm_frames", STATE_CONFIRM_FRAMES)
    if type(confirm) is not int or confirm < 1:
        raise ValueError("state_confirm_frames는 양의 정수여야 합니다.")
    return Settings(
        folder=path.parent, door=door, model_options=read_model_options(config, path.parent), endpoint=endpoint,
        camera=CameraConfig(backend, index, width, height),
        arrival_seconds=arrival_seconds, state_confirm_frames=confirm,
    )


@contextmanager
def open_camera(settings):
    if settings.backend == "picamera2":
        try:
            from picamera2 import Picamera2
        except ImportError as exc:
            raise RuntimeError("CSI 카메라에는 Raspberry Pi OS의 python3-picamera2가 필요합니다.") from exc

        camera = Picamera2(settings.index)
        try:
            # Picamera2 RGB888 arrays use BGR byte order, as OpenCV expects.
            config = camera.create_video_configuration(
                main={"size": (settings.width, settings.height), "format": "RGB888"}, queue=False,
            )
            camera.configure(config)
            camera.start(show_preview=False)
            yield camera.capture_array
        finally:
            camera.close()
        return

    camera = cv2.VideoCapture(settings.index, cv2.CAP_V4L2)
    try:
        if not camera.isOpened():
            raise RuntimeError(f"USB 카메라 {settings.index}번을 열 수 없습니다.")
        camera.set(cv2.CAP_PROP_FRAME_WIDTH, settings.width)
        camera.set(cv2.CAP_PROP_FRAME_HEIGHT, settings.height)
        camera.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        yield lambda: read_frame(camera)
    finally:
        camera.release()


def stream_frames(read, camera, watcher, read_door, sender, stop, output):
    sequence = 0
    door_was_open = False
    expected_shape = (camera.height, camera.width, 3)
    while not stop.is_set():
        if sender is not None:
            sender.check()
        if not read_door():
            door_was_open = False
            stop.wait(0.10)
            continue
        if not door_was_open:
            door_was_open = True
            sequence = 0
            watcher.reset()
        frame = read()
        now = monotonic()
        if frame.shape != expected_shape:
            raise RuntimeError(f"카메라 영상 크기 또는 채널이 홈 설정과 다릅니다. 예상 {expected_shape}, 실제 {frame.shape}")
        _, transitions = watcher.observe_frame(frame, now)
        for transition in transitions:
            if transition.direction != "in":
                continue
            sequence += 1
            event = {
                "slot_id": transition.slot_id,
                "sequence": sequence,
                "state": transition.state,
            }
            if sender is not None:
                sender.send(event)
            print(json.dumps(event), file=output, flush=True)


def run(settings, stop, output):
    analyzer = HangerModels(**settings.model_options)
    watcher = HomeWatcher(analyzer, hook_seconds=settings.arrival_seconds,
                         state_confirm_frames=settings.state_confirm_frames)
    with open_door_reader(settings.door, settings.folder) as read_door, open_camera(settings.camera) as read:
        sender = OrderedEventSender(settings.endpoint) if settings.endpoint is not None else None
        try:
            print(f"옷장 홈 {HOME_IDS[0]}~{HOME_IDS[-1]}번 감시를 시작합니다.", file=sys.stderr, flush=True)
            stream_frames(read, settings.camera, watcher, read_door, sender, stop, output)
        finally:
            if sender is not None:
                sender.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=CONFIG_PATH)
    parser.add_argument("--stdout-only", action="store_true", help="print arrival events without an HTTP receiver")
    args = parser.parse_args()
    stop = Event()
    signal.signal(signal.SIGTERM, lambda _signal, _frame: stop.set())
    signal.signal(signal.SIGINT, lambda _signal, _frame: stop.set())
    output = sys.stdout
    try:
        settings = load_settings(args.config.resolve(), stdout_only=args.stdout_only)
        with redirect_stdout(sys.stderr):
            run(settings, stop, output)
    except (OSError, RuntimeError, ValueError, cv2.error) as exc:
        parser.exit(1, f"오류: {exc}\n")


if __name__ == "__main__":
    main()
