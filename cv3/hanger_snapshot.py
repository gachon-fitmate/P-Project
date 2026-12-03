"""Read one closet photo and print the eight home states as JSON."""

import argparse
import json
import sys
from contextlib import redirect_stdout
from pathlib import Path

import cv2
import numpy as np
from hanger_runtime import (
    DEFAULT_CROP_HEIGHT,
    DEFAULT_CROP_WIDTH,
    DEFAULT_HOOK_CONF,
    DEFAULT_STATE_SCORE,
    HOOK_WEIGHTS,
    SLOTS_PATH,
    STATE_WEIGHTS,
    HangerModels,
    analyze_slots,
    fraction,
)


def read_snapshot(path):
    data = np.frombuffer(path.read_bytes(), dtype=np.uint8)
    frame = cv2.imdecode(data, cv2.IMREAD_COLOR) if data.size else None
    if frame is None:
        raise ValueError(f"사진을 읽을 수 없습니다. {path}")
    return frame


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", type=Path, required=True, help="photo from the calibrated closet camera")
    parser.add_argument("--slots", type=Path, default=SLOTS_PATH)
    parser.add_argument("--hook-weights", type=Path, default=HOOK_WEIGHTS)
    parser.add_argument("--state-weights", type=Path, default=STATE_WEIGHTS)
    parser.add_argument("--hook-conf", type=fraction, default=DEFAULT_HOOK_CONF)
    parser.add_argument("--min-state-score", type=fraction, default=DEFAULT_STATE_SCORE)
    parser.add_argument("--crop-width", type=fraction, default=DEFAULT_CROP_WIDTH)
    parser.add_argument("--crop-height", type=fraction, default=DEFAULT_CROP_HEIGHT)
    args = parser.parse_args()
    try:
        frame = read_snapshot(args.image)
        with redirect_stdout(sys.stderr):
            analyzer = HangerModels(
                args.slots, args.hook_weights, args.state_weights, hook_conf=args.hook_conf,
                min_state_score=args.min_state_score, crop_width=args.crop_width, crop_height=args.crop_height,
            )
            results, _ = analyze_slots(analyzer, frame)
        print(json.dumps({"slots": results}, allow_nan=False))
    except (OSError, RuntimeError, ValueError, cv2.error) as exc:
        parser.exit(1, f"오류: {exc}\n")


if __name__ == "__main__":
    main()
