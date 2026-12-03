"""Analyze one photo from the calibrated camera and print all eight home states."""

import argparse
from contextlib import redirect_stdout
import json
from pathlib import Path
import sys

import cv2

from hanger_runtime import CONFIG_PATH, HangerModels, analyze_slots, read_config, read_model_options, read_snapshot


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", type=Path, required=True, help="photo taken with the calibrated closet camera")
    parser.add_argument("--config", type=Path, default=CONFIG_PATH)
    args = parser.parse_args()
    try:
        config_path = args.config.resolve()
        config = read_config(config_path)
        frame = read_snapshot(args.image)
        with redirect_stdout(sys.stderr):
            analyzer = HangerModels(**read_model_options(config, config_path.parent))
            results, _ = analyze_slots(analyzer, frame)
        print(json.dumps({"slots": results}, allow_nan=False))
    except (OSError, RuntimeError, ValueError, cv2.error) as exc:
        parser.exit(1, f"오류: {exc}\n")


if __name__ == "__main__":
    main()
