"""Send ordered hanger arrivals for each closet door cycle on a Raspberry Pi."""

import argparse
import json
import signal
import sys
from contextlib import contextmanager, redirect_stdout
from dataclasses import dataclass
from pathlib import Path
from threading import Event
from time import monotonic

import cv2
from hanger_runtime import (
    DEFAULT_CROP_HEIGHT,
    DEFAULT_CROP_WIDTH,
    DEFAULT_HOOK_CONF,
    DEFAULT_STATE_SCORE,
    HOME_IDS,
    HangerModels,
    HomeWatcher,
    OrderedEventSender,
    http_endpoint,
    read_frame,
)

DEFAULT_CONFIG = Path(__file__).resolve().with_name("hanger_pi.json")


@dataclass(frozen=True)
class CameraConfig:
    backend: str
    index: int
    width: int
    height: int


@dataclass(frozen=True)
class Settings:
    slot_layout: Path
    door_state_file: Path
    hook_weights: Path
    state_weights: Path
    endpoint: str
    camera: CameraConfig
    hook_conf: float
    min_state_score: float
    crop_width: float
    crop_height: float


def load_settings(path):
    with path.open(encoding="utf-8-sig") as source:
        config = json.load(source)
    if not isinstance(config, dict):
        raise ValueError("설정 파일은 JSON 객체여야 합니다.")

    def file_path(key):
        value = config.get(key)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"설정에 {key} 파일 경로를 지정해 주세요.")
        result = (path.parent / value).resolve()
        if not result.is_file():
            raise FileNotFoundError(f"{key} 파일을 찾을 수 없습니다. {result}")
        return result

    def ratio(key, default):
        value = config.get(key, default)
        if type(value) not in (int, float) or not 0 < value <= 1:
            raise ValueError(f"{key}는 0보다 크고 1 이하인 숫자여야 합니다.")
        return value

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
    return Settings(
        slot_layout=file_path("slot_layout"), door_state_file=file_path("door_state_file"),
        hook_weights=file_path("hook_weights"),
        state_weights=file_path("state_weights"), endpoint=endpoint,
        camera=CameraConfig(backend, index, width, height),
        hook_conf=ratio("hook_conf", DEFAULT_HOOK_CONF), min_state_score=ratio("min_state_score", DEFAULT_STATE_SCORE),
        crop_width=ratio("crop_width", DEFAULT_CROP_WIDTH), crop_height=ratio("crop_height", DEFAULT_CROP_HEIGHT),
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


def door_is_open(path):
    state = path.read_text(encoding="utf-8-sig").strip().lower()
    if state not in ("open", "closed"):
        raise ValueError(f"문 상태 파일에는 open 또는 closed를 적어 주세요. {path}")
    return state == "open"


def stream_frames(read, camera, watcher, read_door, sender, stop, output):
    sequence = 0
    door_was_open = False
    while not stop.is_set():
        sender.check()
        frame = read()
        now = monotonic()
        expected_shape = (camera.height, camera.width, 3)
        if frame.shape != expected_shape:
            raise RuntimeError(f"카메라 영상 크기 또는 채널이 홈 설정과 다릅니다. 예상 {expected_shape}, 실제 {frame.shape}")
        if not read_door():
            door_was_open = False
            continue
        if not door_was_open:
            door_was_open = True
            sequence = 0
            watcher.reset()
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
            sender.send(event)
            print(json.dumps(event), file=output, flush=True)


def run(settings, stop, output):
    door_is_open(settings.door_state_file)
    analyzer = HangerModels(
        settings.slot_layout, settings.hook_weights, settings.state_weights, hook_conf=settings.hook_conf,
        min_state_score=settings.min_state_score, crop_width=settings.crop_width, crop_height=settings.crop_height,
    )
    watcher = HomeWatcher(analyzer)
    with open_camera(settings.camera) as read:
        sender = OrderedEventSender(settings.endpoint)
        try:
            print(f"옷장 홈 {HOME_IDS[0]}~{HOME_IDS[-1]}번 감시를 시작합니다.", file=sys.stderr, flush=True)
            stream_frames(read, settings.camera, watcher, lambda: door_is_open(settings.door_state_file),
                          sender, stop, output)
        finally:
            sender.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    args = parser.parse_args()
    stop = Event()
    signal.signal(signal.SIGTERM, lambda _signal, _frame: stop.set())
    signal.signal(signal.SIGINT, lambda _signal, _frame: stop.set())
    output = sys.stdout
    try:
        settings = load_settings(args.config.resolve())
        with redirect_stdout(sys.stderr):
            run(settings, stop, output)
    except (OSError, RuntimeError, ValueError, cv2.error) as exc:
        parser.exit(1, f"오류: {exc}\n")


if __name__ == "__main__":
    main()
