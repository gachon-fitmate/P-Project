import argparse
import csv
import json
import os
import statistics
import time
from pathlib import Path

os.environ.setdefault("OMP_NUM_THREADS", "4")
os.environ.setdefault("MKL_NUM_THREADS", "4")

import cv2
import torch
from ultralytics import YOLO

from train_detectors import DATASET, DEPLOYED, EXPERIMENT, PRETRAINED, ROOT, hash_file


MODELS = {"detect5": DEPLOYED}
MODELS.update({name: EXPERIMENT / name / "weights" / "best.pt" for name in PRETRAINED})
THRESHOLDS = (0.30, 0.40, 0.50, 0.60, 0.75)
IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}
MATCH_IOU = 0.50
INPUT_SIZE = 640


def list_images(path):
    return sorted(file for file in path.iterdir() if file.suffix.lower() in IMAGE_SUFFIXES)


def read_label(path):
    boxes = []
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            category, x, y, width, height = map(float, line.split())
            if category != 0:
                raise ValueError(f"Unexpected class in {path}: {category}")
            boxes.append((x - width / 2, y - height / 2, x + width / 2, y + height / 2))
    return boxes


def iou(first, second):
    width = max(0.0, min(first[2], second[2]) - max(first[0], second[0]))
    height = max(0.0, min(first[3], second[3]) - max(first[1], second[1]))
    intersection = width * height
    union = ((first[2] - first[0]) * (first[3] - first[1])
             + (second[2] - second[0]) * (second[3] - second[1]) - intersection)
    return intersection / union if union else 0.0


def match_predictions(truth, predictions, threshold):
    available = set(range(len(truth)))
    matches = []
    false_positives = []
    for score, box in sorted(predictions, key=lambda item: item[0], reverse=True):
        if score < threshold:
            break
        best = max(available, key=lambda index: iou(box, truth[index]), default=None)
        if best is not None and iou(box, truth[best]) >= MATCH_IOU:
            matches.append((truth[best], box))
            available.remove(best)
        else:
            false_positives.append(box)
    return matches, false_positives


def slot_for(box, slots):
    x, y = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    hits = [slot["slot_id"] for slot in slots
            if slot["bounds"][0] <= x < slot["bounds"][2]
            and slot["bounds"][1] <= y < slot["bounds"][3]]
    return hits[0] if len(hits) == 1 else None


def score_frame(truth, predictions, threshold, slots):
    matches, false_positives = match_predictions(truth, predictions, threshold)
    correct_slot = 0
    truth_in_slot = 0
    false_positive_in_slot = 0
    if slots:
        truth_in_slot = sum(slot_for(box, slots) is not None for box in truth)
        correct_slot = sum(slot_for(label, slots) is not None
                           and slot_for(label, slots) == slot_for(box, slots)
                           for label, box in matches)
        false_positive_in_slot = sum(slot_for(box, slots) is not None for box in false_positives)
    return {"truth": len(truth), "tp": len(matches), "fp": len(false_positives),
            "fn": len(truth) - len(matches), "correct_slot": correct_slot,
            "truth_in_slot": truth_in_slot, "false_positive_in_slot": false_positive_in_slot}


def predict(model, frame, confidence):
    return model.predict(frame, imgsz=INPUT_SIZE, conf=confidence, iou=0.70,
                         device="cpu", verbose=False)[0]


def detections(model, frame):
    boxes = predict(model, frame, 0.001).boxes
    return list(zip(boxes.conf.tolist(), boxes.xyxyn.tolist()))


def summarize(rows):
    truth = sum(row["truth"] for row in rows)
    tp = sum(row["tp"] for row in rows)
    fp = sum(row["fp"] for row in rows)
    fn = truth - tp
    return {
        "images": len(rows), "truth": truth, "tp": tp, "fp": fp, "fn": fn,
        "precision": tp / (tp + fp) if tp + fp else 0.0,
        "recall": tp / truth if truth else 0.0,
        "f1": 2 * tp / (2 * tp + fp + fn) if 2 * tp + fp + fn else 0.0,
        "background_fp": sum(row["fp"] for row in rows if row["truth"] == 0),
        "correct_slot": sum(row["correct_slot"] for row in rows),
        "truth_in_slot": sum(row["truth_in_slot"] for row in rows),
        "false_positive_in_slot": sum(row["false_positive_in_slot"] for row in rows),
    }


def main():
    parser = argparse.ArgumentParser(description="Compare saved hanger detectors on the fixed validation split.")
    parser.add_argument("--models", nargs="+", choices=tuple(MODELS), default=list(MODELS))
    parser.add_argument("--output", type=Path, default=EXPERIMENT / "evaluation.json")
    args = parser.parse_args()
    torch.set_num_threads(4)
    torch.set_num_interop_threads(1)
    cv2.setNumThreads(1)
    root = DATASET.parent
    train = list_images(root / "images" / "train")
    val = list_images(root / "images" / "val")
    final_photos = list_images(ROOT / "hanger_final_env_photos" / "val")
    final_names = {"phone_" + path.stem for path in final_photos}
    if len(final_names) != 9 or len(val) != 24:
        raise ValueError("The archived validation split has changed.")
    train_hashes = {hash_file(path) for path in train}
    layout_path = ROOT / "pi_incam" / "hanger_live_slots.json"
    slots = json.loads(layout_path.read_text(encoding="utf-8"))["slots"]
    samples = []
    for path in val:
        frame = cv2.imread(str(path))
        if frame is None:
            raise ValueError(f"Failed to decode {path}")
        truth = read_label(root / "labels" / "val" / (path.stem + ".txt"))
        samples.append((path.name, frame, truth, path.stem in final_names))
    if sum(sample[3] for sample in samples) != len(final_names):
        raise ValueError("Could not match all final-environment images to their annotations.")
    result = {
        "train_images": len(train),
        "val_images": len(val),
        "exact_train_val_duplicates": [path.name for path in val if hash_file(path) in train_hashes],
        "final_environment_images": [name for name, _, _, final in samples if final],
        "thresholds": list(THRESHOLDS), "match_iou": MATCH_IOU, "imgsz": INPUT_SIZE,
        "models": {},
    }
    for name in args.models:
        print(f"Evaluating {name}", flush=True)
        model = YOLO(str(MODELS[name]))
        metrics = model.val(data=str(DATASET), imgsz=INPUT_SIZE, batch=1, device="cpu",
                            workers=0, plots=False, verbose=False, conf=0.001, iou=0.70,
                            project=str(EXPERIMENT / "validation"), name=name)
        maps = {"map50": float(metrics.box.map50), "map50_95": float(metrics.box.map)}
        rows = []
        dimmed = {"0.5": [], "0.6": []}
        for filename, frame, truth, final in samples:
            predictions = detections(model, frame)
            for threshold in THRESHOLDS:
                scores = score_frame(truth, predictions, threshold, slots if final else None)
                rows.append({"image": filename, "final_environment": final, "threshold": threshold, **scores})
            if final:
                dimmed_predictions = detections(model, cv2.convertScaleAbs(frame, alpha=0.65))
                for threshold, dimmed_rows in dimmed.items():
                    dimmed_rows.append(score_frame(truth, dimmed_predictions, float(threshold), slots))
        operating_points = {}
        for threshold in THRESHOLDS:
            chosen = [row for row in rows if row["threshold"] == threshold]
            operating_points[str(threshold)] = {
                "all": summarize(chosen),
                "final_environment": summarize([row for row in chosen if row["final_environment"]]),
            }
        torch.set_num_threads(4)
        for _, frame, _, _ in samples[:3]:
            predict(model, frame, 0.60)
        timings = []
        for _ in range(3):
            for _, frame, _, _ in samples:
                started = time.perf_counter()
                predict(model, frame, 0.60)
                timings.append((time.perf_counter() - started) * 1000)
        result["models"][name] = {
            "weight_sha256": hash_file(MODELS[name]),
            "end_to_end": bool(getattr(model.model, "end2end", False)),
            **maps,
            "operating_points": operating_points,
            "synthetic_dim_65_percent": {threshold: summarize(rows) for threshold, rows in dimmed.items()},
            "timing_cpu_ms": {"median": statistics.median(timings), "mean": statistics.mean(timings),
                              "p90": sorted(timings)[(len(timings) * 9 + 9) // 10 - 1],
                              "frames": len(timings), "torch_threads": torch.get_num_threads()},
        }
        with args.output.with_name(f"{args.output.stem}_{name}.csv").open(
                "w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
        args.output.write_text(json.dumps(result, indent=2), encoding="utf-8")
        print(f"Completed {name}: {maps}", flush=True)


if __name__ == "__main__":
    main()
