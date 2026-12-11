import argparse
import hashlib
import json
import os
import time
from pathlib import Path

os.environ.setdefault("OMP_NUM_THREADS", "4")
os.environ.setdefault("MKL_NUM_THREADS", "4")

import torch
from ultralytics import YOLO, __version__


EXPERIMENT = Path(__file__).resolve().parent
ROOT = EXPERIMENT.parents[1]
DATASET = ROOT / "hanger_dataset_final" / "dataset.yaml"
DEPLOYED = ROOT / "pi_incam" / "models" / "detect5.pt"
PRETRAINED = {
    "yolo11n": EXPERIMENT / "pretrained" / "yolo11n.pt",
    "yolo11s": EXPERIMENT / "pretrained" / "yolo11s.pt",
    "yolo26n": EXPERIMENT / "pretrained" / "yolo26n.pt",
    "yolov8n_control": ROOT / "yolov8n.pt",
}


def hash_file(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description="Train detectors on the archived hanger split.")
    parser.add_argument("models", nargs="*", choices=tuple(PRETRAINED))
    args = parser.parse_args()
    names = args.models or list(PRETRAINED)
    torch.set_num_threads(4)
    torch.set_num_interop_threads(1)
    settings = {
        "epochs": 12,
        "batch": 8,
        "imgsz": 640,
        "device": "cpu",
        "workers": 0,
        "optimizer": "AdamW",
        "lr0": 0.001,
        "lrf": 0.05,
        "momentum": 0.9,
        "warmup_epochs": 1.0,
        "seed": 0,
        "deterministic": True,
        "rect": True,
        "mosaic": 0.0,
        "close_mosaic": 0,
        "amp": False,
        "plots": False,
        "patience": 100,
    }
    dataset_root = DATASET.parent
    dataset_files = [DATASET] + sorted(
        file for directory in ("images", "labels")
        for file in (dataset_root / directory).rglob("*") if file.is_file()
    )
    manifest = {
        "ultralytics": __version__,
        "torch": torch.__version__,
        "deployed_sha256": hash_file(DEPLOYED),
        "dataset_files": {str(file.relative_to(dataset_root)): hash_file(file) for file in dataset_files},
        "pretrained_sha256": {name: hash_file(PRETRAINED[name]) for name in names},
        "settings": settings,
    }
    (EXPERIMENT / "training_manifest.json").write_text(
        json.dumps(manifest, indent=2), encoding="utf-8"
    )
    for name in names:
        if (EXPERIMENT / name).exists():
            raise FileExistsError(EXPERIMENT / name)
        started = time.perf_counter()
        print(f"Starting {name}", flush=True)
        model = YOLO(str(PRETRAINED[name]))
        model.train(data=str(DATASET), project=str(EXPERIMENT), name=name, **settings)
        elapsed = time.perf_counter() - started
        (EXPERIMENT / name / "training_seconds.txt").write_text(f"{elapsed:.2f}\n", encoding="utf-8")
        print(f"Completed {name} after {elapsed:.1f} s", flush=True)
        del model


if __name__ == "__main__":
    main()
