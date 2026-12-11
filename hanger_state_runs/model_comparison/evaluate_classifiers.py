import csv
import json
import statistics
from collections import Counter
from time import perf_counter

import cv2
import torch
from ultralytics import YOLO

from train_classifiers import (DATASET, DEPLOYED, EXPERIMENT, IMAGE_SUFFIXES, NAMES,
                               ROOT, SOURCES, checksum, images_in)


THRESHOLD = 0.70
INPUT_SIZE = 224
MODELS = {"classify-3": DEPLOYED, **{
    name: EXPERIMENT / name / "weights" / "best.pt" for name in SOURCES
}}


def predict(classifier, image):
    result = classifier.predict(image, imgsz=INPUT_SIZE, device="cpu", verbose=False)[0]
    return result.names[result.probs.top1], float(result.probs.top1conf)


def summarize(rows):
    outcomes = Counter((row["truth"], row["decision"]) for row in rows)
    return {
        "images": len(rows),
        "top1_correct": sum(row["truth"] == row["top1"] for row in rows),
        "correct": sum(row["truth"] == row["decision"] for row in rows),
        "unknown": sum(row["decision"] == "unknown" for row in rows),
        "incorrect": sum(row["decision"] not in (row["truth"], "unknown") for row in rows),
        "confusion": {
            truth: {decision: outcomes[truth, decision] for decision in (*NAMES, "unknown")}
            for truth in NAMES
        },
    }


def main():
    torch.set_num_threads(4)
    torch.set_num_interop_threads(1)
    cv2.setNumThreads(1)
    training = images_in("train")
    validation = images_in("val")
    final_captures = ROOT / "hanger_final_env_photos" / "val"
    final_names = {"phone_" + path.stem for path in final_captures.iterdir()
                   if path.suffix.lower() in IMAGE_SUFFIXES}
    if (len(training), len(validation), len(final_names)) != (763, 69, 9):
        raise ValueError("The archived classification and camera validation splits have changed.")
    samples = []
    for path in validation:
        image = cv2.imread(str(path))
        if image is None:
            raise ValueError(f"Could not decode {path}")
        source = path.stem.rsplit("_", 4)[0]
        samples.append((path, image, source in final_names))
    if sum(final for _, _, final in samples) != 33:
        raise ValueError("Could not match the 33 archived final-environment crops.")
    training_hashes = {checksum(path) for path in training}
    data = {
        "training_images": len(training),
        "validation_images": len(validation),
        "validation_class_counts": dict(Counter(path.parent.name for path in validation)),
        "final_class_counts": dict(Counter(path.parent.name for path, _, final in samples if final)),
        "exact_train_val_duplicates": [str(path.relative_to(DATASET)) for path in validation
                                       if checksum(path) in training_hashes],
        "min_state_score": THRESHOLD,
        "imgsz": INPUT_SIZE,
        "models": {},
    }
    output = EXPERIMENT / "evaluation.json"
    for name, weight in MODELS.items():
        print(f"Evaluating {name}", flush=True)
        classifier = YOLO(str(weight), task="classify")
        predict(classifier, samples[0][1])
        if set(classifier.names.values()) != set(NAMES):
            raise ValueError(f"Unexpected classes in {weight}")
        torch.set_num_threads(4)
        for _, image, _ in samples[:3]:
            predict(classifier, image)
        rows, timings = [], []
        for round_index in range(2):
            for path, image, final in samples:
                start = perf_counter()
                label, score = predict(classifier, image)
                timings.append((perf_counter() - start) * 1000)
                if round_index == 0:
                    rows.append({"image": str(path.relative_to(DATASET)), "truth": path.parent.name,
                                 "final_environment": final, "top1": label, "score": score,
                                 "decision": label if score >= THRESHOLD else "unknown"})
        data["models"][name] = {
            "weight_sha256": checksum(weight),
            "all": summarize(rows),
            "final_environment": summarize([row for row in rows if row["final_environment"]]),
            "cpu_ms": {"median": statistics.median(timings),
                       "p90": sorted(timings)[(len(timings) * 9 + 9) // 10 - 1],
                       "frames": len(timings), "torch_threads": torch.get_num_threads()},
        }
        with (EXPERIMENT / f"evaluation_{name}.csv").open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
        output.write_text(json.dumps(data, indent=2), encoding="utf-8")
        print(f"Completed {name}: {data['models'][name]['all']}", flush=True)


if __name__ == "__main__":
    main()
