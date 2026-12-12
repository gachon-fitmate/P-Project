"""Shared model, slot tracking and transport code for the closet camera."""

import argparse
from dataclasses import dataclass
from http.client import HTTPException
import json
from pathlib import Path
from queue import Queue
from threading import Thread
from time import sleep
from types import SimpleNamespace
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

import cv2
import numpy as np


ROOT = Path(__file__).resolve().parent
HOOK_WEIGHTS = ROOT / "models" / "detect5.pt"
STATE_WEIGHTS = ROOT / "models" / "classify-3.pt"
SLOTS_PATH = ROOT / "hanger_live_slots.json"
CONFIG_PATH = ROOT / "hanger_pi.json"
DEFAULT_HOOK_CONF = 0.60
DEFAULT_HOOK_IMAGE_SIZE = 640
DEFAULT_STATE_SCORE = 0.70
DEFAULT_CROP_WIDTH = 0.10
DEFAULT_CROP_HEIGHT = 0.55
STATE_IMAGE_SIZE = 224
EMPTY = "empty_hanger"
LOADED = "with_clothes"
NO_HOOK_STATE = "no_hook_detected"
HOME_IDS = tuple(range(1, 9))
HOOK_SECONDS = 2.0
STATE_CONFIRM_FRAMES = 3
NO_HOOK = "No hook"
INITIAL_HOOK = "Initial hook"
MULTIPLE_HOOKS = "Multiple hooks"
HOOK_CONFIRMED = "Hook confirmed"
EMPTY_HANGER = "Empty hanger"
WITH_CLOTHES = "With clothes"
UNCLEAR = "Unclear"
STATE_LABELS = {EMPTY: EMPTY_HANGER, LOADED: WITH_CLOTHES}


def require_yolo():
    try:
        from ultralytics import YOLO
        return YOLO
    except ImportError as exc:
        raise RuntimeError("YOLO가 설치되지 않았습니다. 이 환경에 ultralytics와 PyTorch를 설치해야 합니다.") from exc


@dataclass
class Region:
    hook: tuple
    bounds: tuple

    def crop(self, frame):
        x1, y1, x2, y2 = self.bounds
        image = frame[y1:y2, x1:x2]
        height, width = image.shape[:2]
        # Pad to square so classification preprocessing keeps the entire crop.
        pad_y, pad_x = max(0, width - height), max(0, height - width)
        return cv2.copyMakeBorder(
            image, pad_y // 2, pad_y - pad_y // 2,
            pad_x // 2, pad_x - pad_x // 2, cv2.BORDER_CONSTANT, value=(114, 114, 114),
        )


def state_region_bounds(frame_shape, center_x, hook_bottom, args):
    height, width = frame_shape[:2]
    half_width = width * args.crop_width / 2
    top = max(0, round(hook_bottom - height * 0.04))
    left = max(0, round(center_x - half_width))
    right = min(width, round(center_x + half_width))
    bottom = min(height, round(top + height * args.crop_height))
    if right - left >= 16 and bottom - top >= 16:
        return left, top, right, bottom
    return None


def find_regions(detector, frame, args):
    result = detector.predict(frame, conf=args.hook_conf, imgsz=args.hook_imgsz, verbose=False)[0]
    regions = []
    for x1, y1, x2, y2 in result.boxes.xyxy.tolist():
        bounds = state_region_bounds(frame.shape, (x1 + x2) / 2, y2, args)
        if bounds is not None:
            hook = (round(x1), round(y1), round(x2), round(y2))
            regions.append(Region(hook, bounds))
    return sorted(regions, key=lambda region: region.hook[0] + region.hook[2])


def load_model(weights, task):
    if not weights.is_file():
        raise RuntimeError(f"가중치 파일을 찾을 수 없습니다. {weights}")
    model = require_yolo()(str(weights))
    if model.task != task:
        raise RuntimeError(f"{weights.name}의 종류는 {model.task}입니다. {task} 모델이 필요합니다.")
    return model


def classify(classifier, frame, regions, min_score):
    if not regions:
        return []
    crops = [region.crop(frame) for region in regions]
    results = classifier.predict(crops, imgsz=STATE_IMAGE_SIZE, verbose=False)
    states = []
    for result in results:
        score = float(result.probs.top1conf)
        label = result.names[result.probs.top1] if score >= min_score else "unknown"
        states.append((label, score))
    return states


@dataclass(frozen=True)
class Slot:
    slot_id: int
    bounds: tuple  # x1, y1, x2, y2 as fractions of the full frame

    def contains(self, x, y):
        x1, y1, x2, y2 = self.bounds
        return x1 <= x < x2 and y1 <= y < y2


def parse_slots(document):
    entries = document.get("slots") if isinstance(document, dict) else None
    if not isinstance(entries, list) or not entries:
        raise ValueError("홈 설정에 하나 이상의 slots 항목이 필요합니다.")

    slots = {}
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError("각 홈은 slot_id와 bounds를 가진 객체여야 합니다.")
        slot_id, bounds = entry.get("slot_id"), entry.get("bounds")
        if type(slot_id) is not int or slot_id < 1 or slot_id in slots:
            raise ValueError("slot_id는 중복 없는 양의 정수여야 합니다.")
        if not isinstance(bounds, list) or len(bounds) != 4 or any(
            type(value) not in (int, float) or not 0 <= value <= 1 for value in bounds
        ):
            raise ValueError(f"{slot_id}번 홈 좌표는 0~1 사이의 값 네 개여야 합니다.")
        x1, y1, x2, y2 = bounds
        if x1 >= x2 or y1 >= y2:
            raise ValueError(f"{slot_id}번 홈의 박스 너비와 높이는 양수여야 합니다.")
        for previous in slots.values():
            px1, py1, px2, py2 = previous.bounds
            if max(x1, px1) < min(x2, px2) and max(y1, py1) < min(y2, py2):
                raise ValueError(f"{slot_id}번과 {previous.slot_id}번 홈의 고리 영역이 겹칩니다.")
        slots[slot_id] = Slot(slot_id, tuple(bounds))
    return [slots[slot_id] for slot_id in sorted(slots)]


def validate_home_ids(slots):
    if tuple(slot.slot_id for slot in slots) != HOME_IDS:
        raise ValueError(
            f"홈 위치를 {HOME_IDS[0]}번부터 {HOME_IDS[-1]}번까지 지정해야 합니다. "
            "hanger_live.py --calibrate로 다시 설정해 주세요."
        )


def match_regions(slots, regions, frame_shape):
    height, width = frame_shape[:2]
    matches = {slot.slot_id: [] for slot in slots}
    for region in regions:
        x1, y1, x2, y2 = region.hook
        center_x, center_y = (x1 + x2) / (2 * width), (y1 + y2) / (2 * height)
        for slot in slots:
            if slot.contains(center_x, center_y):
                matches[slot.slot_id].append(region)
                break
    return matches


def slot_state_regions(slots, matches, frame_shape, options):
    regions = {}
    for slot in slots:
        hooks = matches[slot.slot_id]
        if len(hooks) != 1:
            continue
        hook = hooks[0].hook
        center_x = (slot.bounds[0] + slot.bounds[2]) * frame_shape[1] / 2
        bounds = state_region_bounds(frame_shape, center_x, hook[3], options)
        if bounds is not None:
            regions[slot.slot_id] = Region(hook, bounds)
    return regions


def classify_slot_regions(analyzer, frame, regions):
    predictions = classify(analyzer.classifier, frame, list(regions.values()), analyzer.min_state_score)
    if len(predictions) != len(regions):
        raise RuntimeError("옷걸이 분류 결과 개수가 분류 영역 개수와 일치하지 않습니다.")
    return dict(zip(regions, predictions))


def analyze_slots(analyzer, frame):
    """Return a state for every home and the regions used for classification."""
    hooks = find_regions(analyzer.detector, frame, analyzer.crop_options)
    matches = match_regions(analyzer.slots, hooks, frame.shape)
    regions = slot_state_regions(analyzer.slots, matches, frame.shape, analyzer.crop_options)
    predictions = classify_slot_regions(analyzer, frame, regions)
    results = []
    for slot_id, occupants in matches.items():
        state, score = "unknown", None
        if not occupants:
            state, reason = NO_HOOK_STATE, "hook_not_detected"
        elif len(occupants) > 1:
            reason = "multiple_hooks"
        elif slot_id not in predictions:
            reason = "invalid_state_region"
        else:
            state, score = predictions[slot_id]
            reason = "below_state_threshold" if state == "unknown" else None
        results.append({"slot_id": slot_id, "state": state, "score": score, "reason": reason})
    return results, regions


def read_config(path):
    with path.open(encoding="utf-8-sig") as source:
        config = json.load(source)
    if not isinstance(config, dict):
        raise ValueError("설정 파일은 JSON 객체여야 합니다.")
    return config


def config_path(config, folder, key, default=None):
    value = config.get(key, default)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{key} 파일 경로를 지정해 주세요.")
    path = (folder / value).resolve()
    if not path.is_file():
        raise FileNotFoundError(f"{key} 파일을 찾을 수 없습니다. {path}")
    return path


def read_model_options(config, folder):
    def ratio(key, default):
        value = config.get(key, default)
        if type(value) not in (int, float) or not 0 < value <= 1:
            raise ValueError(f"{key}는 0보다 크고 1 이하의 숫자여야 합니다.")
        return value

    hook_imgsz = config.get("hook_imgsz", DEFAULT_HOOK_IMAGE_SIZE)
    if type(hook_imgsz) is not int or hook_imgsz < 32 or hook_imgsz % 32:
        raise ValueError("hook_imgsz는 32의 양의 배수여야 합니다.")
    return {
        "slots_path": config_path(config, folder, "slot_layout", SLOTS_PATH.name),
        "hook_weights": config_path(config, folder, "hook_weights", "models/detect5.pt"),
        "state_weights": config_path(config, folder, "state_weights", "models/classify-3.pt"),
        "hook_conf": ratio("hook_conf", DEFAULT_HOOK_CONF),
        "min_state_score": ratio("min_state_score", DEFAULT_STATE_SCORE),
        "crop_width": ratio("crop_width", DEFAULT_CROP_WIDTH),
        "crop_height": ratio("crop_height", DEFAULT_CROP_HEIGHT),
        "hook_imgsz": hook_imgsz,
    }


class HangerModels:
    """Load the fixed slot layout and both trained models once."""

    def __init__(self, slots_path=SLOTS_PATH, hook_weights=HOOK_WEIGHTS, state_weights=STATE_WEIGHTS,
                 *, hook_conf=DEFAULT_HOOK_CONF, min_state_score=DEFAULT_STATE_SCORE,
                 crop_width=DEFAULT_CROP_WIDTH, crop_height=DEFAULT_CROP_HEIGHT,
                 hook_imgsz=DEFAULT_HOOK_IMAGE_SIZE):
        with Path(slots_path).open(encoding="utf-8-sig") as source:
            self.slots = parse_slots(json.load(source))
        validate_home_ids(self.slots)
        self.detector = load_model(Path(hook_weights), "detect")
        self.classifier = load_model(Path(state_weights), "classify")
        if set(self.detector.names.values()) != {"hanger"}:
            raise ValueError("고리 탐지에는 hanger 클래스를 학습한 모델이 필요합니다.")
        if set(self.classifier.names.values()) != {EMPTY, LOADED}:
            raise ValueError("상태 분류에는 empty_hanger와 with_clothes를 학습한 모델이 필요합니다.")
        self.crop_options = SimpleNamespace(hook_conf=hook_conf, crop_width=crop_width, crop_height=crop_height,
                                            hook_imgsz=hook_imgsz)
        self.min_state_score = min_state_score


@dataclass
class HomeWatch:
    occupied: bool = False
    present_since: float = None
    missing_since: float = None
    display_state: str = NO_HOOK
    pending_state: str = None
    pending_frames: int = 0

    def reset_arrival(self):
        self.present_since = None
        self.pending_state = None
        self.pending_frames = 0

    def update_classification(self, state):
        if state not in STATE_LABELS:
            self.pending_state, self.pending_frames = None, 0
            return
        if state != self.pending_state:
            self.pending_state, self.pending_frames = state, 0
        self.pending_frames += 1


@dataclass(frozen=True)
class HangerTransition:
    slot_id: int
    direction: str
    state: str
    observed_since: float


class HomeWatcher:
    def __init__(self, analyzer, *, hook_only=False, hook_seconds=HOOK_SECONDS,
                 state_confirm_frames=STATE_CONFIRM_FRAMES):
        validate_home_ids(analyzer.slots)
        self.analyzer = analyzer
        self.hook_only = hook_only
        self.hook_seconds = hook_seconds
        self.state_confirm_frames = state_confirm_frames
        self.reset()

    def reset(self):
        self.homes = {slot_id: HomeWatch() for slot_id in HOME_IDS}
        self.initial_frame = True

    def update(self, frame, now):
        statuses, _ = self.observe_frame(frame, now)
        return statuses

    def observe_frame(self, frame, now):
        """Return displayed states and confirmed arrivals or removals for this frame."""
        regions = find_regions(self.analyzer.detector, frame, self.analyzer.crop_options)
        matches = match_regions(self.analyzer.slots, regions, frame.shape)

        statuses = {}
        arrivals = []
        transitions = []
        for slot_id, home in self.homes.items():
            count = len(matches[slot_id])
            if self.initial_frame and count:
                home.occupied = True
                home.display_state = INITIAL_HOOK

            if count == 0:
                home.reset_arrival()
                if home.occupied:
                    if home.missing_since is None:
                        home.missing_since = now
                    duration = now - home.missing_since
                    if duration < self.hook_seconds:
                        statuses[slot_id] = f"Checking removal {duration:.1f}/{self.hook_seconds:g}s"
                        continue
                    transitions.append(HangerTransition(slot_id, "out", "no_hanger", home.missing_since))
                    home.occupied = False
                    home.display_state = NO_HOOK
                    home.missing_since = None
                statuses[slot_id] = NO_HOOK
            else:
                home.missing_since = None
                if count > 1:
                    home.reset_arrival()
                    statuses[slot_id] = MULTIPLE_HOOKS
                elif home.occupied:
                    statuses[slot_id] = home.display_state
                else:
                    if home.present_since is None:
                        home.present_since = now
                    arrivals.append(slot_id)
        self.initial_frame = False

        predictions = {}
        if not self.hook_only and arrivals:
            # Gather class evidence during the arrival window so scores cannot delay event order.
            arrival_slots = [slot for slot in self.analyzer.slots if slot.slot_id in arrivals]
            regions = slot_state_regions(arrival_slots, matches, frame.shape, self.analyzer.crop_options)
            predictions = classify_slot_regions(self.analyzer, frame, regions)
        for slot_id in arrivals:
            state, _ = predictions.get(slot_id, (None, None))
            home = self.homes[slot_id]
            home.update_classification(state)
            duration = now - home.present_since
            if duration < self.hook_seconds:
                statuses[slot_id] = f"Hook {duration:.1f}/{self.hook_seconds:g}s"
                continue
            stable = home.pending_frames >= self.state_confirm_frames
            confirmed_state = home.pending_state if stable else "unknown"
            transitions.append(HangerTransition(slot_id, "in", confirmed_state, home.present_since))
            home.occupied = True
            home.display_state = HOOK_CONFIRMED if self.hook_only else STATE_LABELS.get(confirmed_state, UNCLEAR)
            statuses[slot_id] = home.display_state
            home.reset_arrival()
        # A move can confirm both edges in the same frame. Report the old home first.
        transitions.sort(key=lambda event: (event.observed_since, event.direction != "out", event.slot_id))
        return statuses, transitions


def read_snapshot(path):
    data = np.frombuffer(Path(path).read_bytes(), dtype=np.uint8)
    frame = cv2.imdecode(data, cv2.IMREAD_COLOR) if data.size else None
    if frame is None:
        raise ValueError(f"사진을 읽을 수 없습니다. {path}")
    return frame


def read_frame(camera):
    ok, frame = camera.read()
    if not ok:
        raise RuntimeError("카메라 영상을 읽지 못했습니다.")
    return frame


class OrderedEventSender:
    """Post queued events in order without blocking video inference."""

    def __init__(self, endpoint):
        self.endpoint = endpoint
        self.queue = Queue()
        self.error = None
        self.worker = Thread(target=self._run, name="hanger-event-sender", daemon=True)
        self.worker.start()

    def check(self):
        if self.error is not None:
            raise self.error

    def send(self, event):
        self.check()
        self.queue.put(event)

    def close(self):
        self.queue.put(None)
        self.worker.join()
        self.check()

    def _run(self):
        while True:
            event = self.queue.get()
            if event is None:
                return
            try:
                self._post(event)
            except (OSError, HTTPException, ValueError) as exc:
                self.error = RuntimeError(f"이벤트 {event['sequence']}번 전송 실패. {exc}")
                return

    def _post(self, event):
        request = Request(self.endpoint, data=json.dumps(event).encode("utf-8"),
                          headers={"Content-Type": "application/json"}, method="POST")
        for attempt in range(3):
            try:
                with urlopen(request, timeout=3):
                    return
            except (OSError, HTTPException) as exc:
                retryable = not isinstance(exc, HTTPError) or exc.code in (408, 429) or exc.code >= 500
                if not retryable or attempt == 2:
                    raise
                sleep(0.25 * (attempt + 1))


def http_endpoint(value):
    url = urlsplit(value)
    if url.scheme not in ("http", "https") or not url.hostname:
        raise argparse.ArgumentTypeError("expected an HTTP or HTTPS URL")
    return value
