"""Speed of each YOLO model in ~/fitmate/models on the Pi, as .pt (torch) and as NCNN.
   ~/fitmate/venv/bin/python bench.py [--size 640] [--runs 30]
NCNN exports (<name>_<size>_ncnn_model/) are made next to the .pt the first time."""
import argparse, time
from pathlib import Path
import numpy as np
from ultralytics import YOLO

MODELS = Path.home() / "fitmate" / "models"


def speed(model, frame, size, runs):
    for _ in range(3): model.predict(frame, imgsz=size, verbose=False)   # warm-up
    t = time.perf_counter()
    for _ in range(runs): model.predict(frame, imgsz=size, verbose=False)
    return (time.perf_counter() - t) / runs * 1000


def main():
    a = argparse.ArgumentParser(); a.add_argument("--size", type=int, default=640); a.add_argument("--runs", type=int, default=30)
    a = a.parse_args()
    frame = np.random.default_rng(0).integers(0, 255, (1080, 1920, 3), dtype=np.uint8)  # a camera-sized frame
    print(f"{'model':<14}{'format':<8}{'ms':>8}{'fps':>7}")
    for pt in sorted(MODELS.glob("*.pt")):
        ncnn = pt.with_name(f"{pt.stem}_{a.size}_ncnn_model")   # ultralytics always writes <name>_ncnn_model, so each size gets renamed
        if not ncnn.exists(): Path(YOLO(str(pt)).export(format="ncnn", imgsz=a.size)).rename(ncnn)
        for fmt, path in (("pt", pt), ("ncnn", ncnn)):
            ms = speed(YOLO(str(path), task=YOLO(str(pt)).task), frame, a.size, a.runs)
            print(f"{pt.stem:<14}{fmt:<8}{ms:8.1f}{1000 / ms:7.1f}", flush=True)


if __name__ == "__main__":
    main()
