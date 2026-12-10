"""Preview closet homes and show hanger states after a two-second hook check."""

import argparse
import json
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile
from time import monotonic
from types import SimpleNamespace

import cv2
from hanger_runtime import (
    DEFAULT_CROP_HEIGHT,
    DEFAULT_CROP_WIDTH,
    DEFAULT_HOOK_CONF,
    DEFAULT_STATE_SCORE,
    EMPTY_HANGER,
    HOME_IDS,
    HOOK_CONFIRMED,
    HOOK_WEIGHTS,
    INITIAL_HOOK,
    MULTIPLE_HOOKS,
    NO_HOOK,
    NO_HOOK_STATE,
    SLOTS_PATH,
    STATE_LABELS,
    STATE_WEIGHTS,
    UNCLEAR,
    WITH_CLOTHES,
    HangerModels,
    HomeWatcher,
    add_footer,
    analyze_slots,
    fraction,
    load_model,
    parse_slots,
    read_frame,
)

WINDOW = "Hanger homes"
WAITING_COLOR = (0, 215, 255)
STATUS_COLORS = {
    NO_HOOK: (160, 160, 160),
    INITIAL_HOOK: (160, 160, 160),
    MULTIPLE_HOOKS: (0, 140, 255),
    HOOK_CONFIRMED: (80, 225, 90),
    EMPTY_HANGER: (255, 165, 55),
    WITH_CLOTHES: (80, 225, 90),
    UNCLEAR: (0, 140, 255),
}


def display_key(frame):
    cv2.imshow(WINDOW, frame)
    key = cv2.waitKey(1) & 0xFF
    return ord("q") if cv2.getWindowProperty(WINDOW, cv2.WND_PROP_VISIBLE) < 1 else key


def save_layout(path, document):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as temporary:
        temporary_path = Path(temporary.name)
    try:
        temporary_path.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
        temporary_path.replace(path)
    finally:
        temporary_path.unlink(missing_ok=True)


def calibrate(camera, path):
    home_count = len(HOME_IDS)
    print(f"Space로 화면을 멈추고 {HOME_IDS[0]}~{HOME_IDS[-1]}번 홈의 고리 위치에 작은 박스를 순서대로 그려 주세요.",
          file=sys.stderr)
    print(f"박스마다 Enter, {home_count}개를 모두 그렸으면 Esc를 누르세요. 빈 홈의 위치도 지정하세요.", file=sys.stderr)
    while True:
        frame = read_frame(camera)
        key = display_key(add_footer(frame, [f"Space: mark {home_count} hook positions | Q: quit"]))
        if key == ord("q"):
            return False
        if key != ord(" "):
            continue
        boxes = cv2.selectROIs(WINDOW, frame, showCrosshair=True, fromCenter=False, printNotice=False)
        if len(boxes) != home_count:
            print(f"홈 박스가 {len(boxes)}개입니다. Space를 눌러 {home_count}개를 다시 지정해 주세요.", file=sys.stderr)
            continue
        height, width = frame.shape[:2]
        entries = []
        for slot_id, box in zip(HOME_IDS, boxes):
            x, y, w, h = map(int, box)
            entries.append({"slot_id": slot_id, "bounds": [x / width, y / height, (x + w) / width, (y + h) / height]})
        document = {"slots": entries}
        try:
            parse_slots(document)
        except ValueError as exc:
            print(f"{exc} Space를 눌러 다시 지정해 주세요.", file=sys.stderr)
            continue
        save_layout(path, document)
        print(f"홈 위치 {home_count}개를 저장했습니다. {path}", file=sys.stderr)
        return True


def draw_homes(frame, slots, statuses, orders=None, *, state_regions=None, scores=None):
    height, width = frame.shape[:2]
    controls = "R: reset order | Q: quit" if orders is not None else "Q: quit"
    hint = "State box follows the marked home" if state_regions is not None else "Keep hook in a home for 2 s"
    lines = [f"{controls} | {hint}"]

    def summary(slot_id):
        if orders is not None and slot_id in orders:
            return f"Home {slot_id}: #{orders[slot_id]} | {statuses[slot_id]}"
        if scores is not None and slot_id in scores:
            return f"Home {slot_id}: {statuses[slot_id]} ({scores[slot_id]:.2f})"
        return f"Home {slot_id}: {statuses[slot_id]}"

    for left, right in zip(HOME_IDS[::2], HOME_IDS[1::2]):
        lines.append(f"{summary(left)}     {summary(right)}")
    display = add_footer(frame, lines)
    for slot in slots:
        x1, y1, x2, y2 = slot.bounds
        left, top = round(x1 * width), round(y1 * height)
        status = statuses[slot.slot_id]
        color = STATUS_COLORS.get(status, WAITING_COLOR)
        cv2.rectangle(display, (left, top), (round(x2 * width) - 1, round(y2 * height) - 1), color, 3)
        cv2.putText(display, str(slot.slot_id), (left, max(16, top - 5)), cv2.FONT_HERSHEY_SIMPLEX,
                    0.55, color, 2, cv2.LINE_AA)
        if state_regions is not None and slot.slot_id in state_regions:
            x1, y1, x2, y2 = state_regions[slot.slot_id].bounds
            cv2.rectangle(display, (x1, y1), (x2 - 1, y2 - 1), color, 2)
    return display


def preview_state_frame(frame, analyzer):
    observations, state_regions = analyze_slots(analyzer, frame)
    statuses = {}
    scores = {}
    for result in observations:
        slot_id = result["slot_id"]
        if result["state"] == NO_HOOK_STATE:
            statuses[slot_id] = NO_HOOK
        elif result["reason"] == "multiple_hooks":
            statuses[slot_id] = MULTIPLE_HOOKS
        else:
            statuses[slot_id] = STATE_LABELS.get(result["state"], UNCLEAR)
        if result["score"] is not None:
            scores[slot_id] = result["score"]
    return draw_homes(frame, analyzer.slots, statuses, state_regions=state_regions, scores=scores)


def monitor_states(camera, analyzer):
    while True:
        frame = read_frame(camera)
        if display_key(preview_state_frame(frame, analyzer)) == ord("q"):
            return


def monitor(camera, watcher):
    sequence = 0
    orders = {} if watcher.hook_only else None
    while True:
        frame = read_frame(camera)
        statuses, transitions = watcher.observe_frame(frame, monotonic())
        if orders is not None:
            for transition in transitions:
                slot_id = transition.slot_id
                if transition.direction == "out":
                    orders.pop(slot_id, None)
                else:
                    sequence += 1
                    orders[slot_id] = sequence
                    print(f"순서 {sequence}: 홈 {slot_id}", flush=True)
        key = display_key(draw_homes(frame, watcher.analyzer.slots, statuses, orders))
        if key == ord("q"):
            return
        if key == ord("r") and orders is not None:
            watcher.reset()
            sequence = 0
            orders.clear()
            print("순번을 초기화했습니다.", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--camera", type=int, default=0)
    parser.add_argument("--slots", type=Path, default=SLOTS_PATH)
    parser.add_argument("--calibrate", action="store_true", help=f"reconfigure the {len(HOME_IDS)} home positions")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--order-test", action="store_true", help="show home and arrival order using only the hook model")
    modes.add_argument("--state-test", action="store_true", help="preview state crops aligned to the marked homes")
    parser.add_argument("--hook-weights", type=Path, default=HOOK_WEIGHTS)
    parser.add_argument("--state-weights", type=Path, default=STATE_WEIGHTS)
    parser.add_argument("--hook-conf", type=fraction, default=DEFAULT_HOOK_CONF)
    parser.add_argument("--min-state-score", type=fraction, default=DEFAULT_STATE_SCORE)
    parser.add_argument("--crop-width", type=fraction, default=DEFAULT_CROP_WIDTH)
    parser.add_argument("--crop-height", type=fraction, default=DEFAULT_CROP_HEIGHT)
    args = parser.parse_args()
    camera = None
    window_open = False
    try:
        backend = {"win32": cv2.CAP_DSHOW, "linux": cv2.CAP_V4L2}.get(sys.platform, cv2.CAP_ANY)
        camera = cv2.VideoCapture(args.camera, backend)
        if not camera.isOpened():
            raise RuntimeError("카메라를 열 수 없습니다. 다른 카메라는 --camera 1로 선택할 수 있습니다.")
        camera.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
        camera.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
        cv2.namedWindow(WINDOW, cv2.WINDOW_NORMAL)
        window_open = True
        cv2.resizeWindow(WINDOW, 1100, 660)
        if args.calibrate or not args.slots.exists():
            if not calibrate(camera, args.slots):
                return
        if args.order_test:
            with args.slots.open(encoding="utf-8-sig") as source:
                slots = parse_slots(json.load(source))
            detector = load_model(args.hook_weights, "detect")
            if set(detector.names.values()) != {"hanger"}:
                raise ValueError("고리 탐지에는 hanger 클래스를 학습한 모델이 필요합니다.")
            analyzer = SimpleNamespace(slots=slots, detector=detector, crop_options=args)
        else:
            analyzer = HangerModels(
                args.slots, args.hook_weights, args.state_weights, hook_conf=args.hook_conf,
                min_state_score=args.min_state_score, crop_width=args.crop_width, crop_height=args.crop_height,
            )
        if args.state_test:
            monitor_states(camera, analyzer)
        else:
            monitor(camera, HomeWatcher(analyzer, hook_only=args.order_test))
    except KeyboardInterrupt:
        pass
    except (OSError, RuntimeError, ValueError, cv2.error) as exc:
        parser.exit(1, f"오류: {exc}\n")
    finally:
        if camera is not None:
            camera.release()
        if window_open:
            cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
