import hashlib
import json
import os
from pathlib import Path
from time import perf_counter

os.environ.setdefault("OMP_NUM_THREADS", "4")
os.environ.setdefault("MKL_NUM_THREADS", "4")

import torch
from ultralytics import YOLO, __version__


EXPERIMENT = Path(__file__).resolve().parent
ROOT = EXPERIMENT.parents[1]
DATASET = ROOT / "hanger_state_dataset_final"
DEPLOYED = ROOT / "pi_incam" / "models" / "classify-3.pt"
NAMES = ("empty_hanger", "with_clothes")
IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}
SOURCES = {
    "yolo11n-cls": EXPERIMENT / "pretrained" / "yolo11n-cls.pt",
    "yolo26n-cls": EXPERIMENT / "pretrained" / "yolo26n-cls.pt",
    "yolo11s-cls": EXPERIMENT / "pretrained" / "yolo11s-cls.pt",
    "yolov8n-cls-control": ROOT / "yolov8n-cls.pt",
}


def checksum(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def images_in(split):
    return sorted(path for label in NAMES for path in (DATASET / split / label).iterdir()
                  if path.suffix.lower() in IMAGE_SUFFIXES)


def main():
    torch.set_num_threads(4)
    torch.set_num_interop_threads(1)
    settings = dict(epochs=12, batch=16, imgsz=224, device="cpu", workers=0,
                    seed=0, optimizer="AdamW", lr0=0.001, lrf=0.05, momentum=0.9,
                    warmup_epochs=1.0, deterministic=True, amp=False, plots=False)
    train, val = images_in("train"), images_in("val")
    if (len(train), len(val)) != (763, 69):
        raise ValueError("The archived state classification split has changed.")
    for name in SOURCES:
        if (EXPERIMENT / name).exists():
            raise FileExistsError(EXPERIMENT / name)
    manifest = {
        "ultralytics": __version__,
        "torch": torch.__version__,
        "deployed_sha256": checksum(DEPLOYED),
        "data_sha256": {str(path.relative_to(DATASET)): checksum(path) for path in train + val},
        "pretrained_sha256": {name: checksum(path) for name, path in SOURCES.items()},
        "training_settings": settings,
    }
    (EXPERIMENT / "training_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    for name, weight in SOURCES.items():
        started = perf_counter()
        print(f"Starting {name}", flush=True)
        model = YOLO(str(weight), task="classify")
        model.train(data=str(DATASET), project=str(EXPERIMENT), name=name, **settings)
        elapsed = perf_counter() - started
        (EXPERIMENT / name / "training_seconds.txt").write_text(f"{elapsed:.2f}\n", encoding="utf-8")
        print(f"Completed {name} after {elapsed:.1f} s", flush=True)
        del model


if __name__ == "__main__":
    main()
