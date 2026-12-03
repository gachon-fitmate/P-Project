"""held + pose on every frame, the door pipeline as it runs: one camera, or two cameras at once.
   ~/fitmate/venv/bin/python bench_pair.py [--size 640] [--cams 1|2] [--secs 20] [--pin]
Needs the NCNN exports bench.py makes (<name>_<size>_ncnn_model/)."""
import argparse, multiprocessing as mp, time
from pathlib import Path
import numpy as np

MODELS = Path.home() / "fitmate" / "models"


def cam(size, secs, q, cores):
    import os
    if cores: os.sched_setaffinity(0, cores)   # NCNN sizes its threads to the cores it may use; unpinned, two cameras fight over all 4
    import torch; torch.set_num_threads(len(cores) or 4)
    from ultralytics import YOLO
    held = YOLO(str(MODELS / f"held_{size}_ncnn_model"), task="detect")
    pose = YOLO(str(MODELS / f"pose_{size}_ncnn_model"), task="pose")
    frame = np.random.default_rng(0).integers(0, 255, (1080, 1920, 3), dtype=np.uint8)
    for _ in range(3): held.predict(frame, imgsz=size, verbose=False); pose.predict(frame, imgsz=size, verbose=False)
    n, t, end = 0, time.perf_counter(), time.perf_counter() + secs
    while time.perf_counter() < end:
        held.predict(frame, imgsz=size, verbose=False); pose.predict(frame, imgsz=size, verbose=False); n += 1
    q.put(n / (time.perf_counter() - t))


def main():
    a = argparse.ArgumentParser(); a.add_argument("--size", type=int, default=640)
    a.add_argument("--cams", type=int, default=1); a.add_argument("--secs", type=float, default=20)
    a.add_argument("--pin", action="store_true", help="split the 4 cores evenly between the cameras")
    a = a.parse_args()
    q, k = mp.Queue(), 4 // a.cams
    ps = [mp.Process(target=cam, args=(a.size, a.secs, q, set(range(i * k, i * k + k)) if a.pin else set())) for i in range(a.cams)]
    for p in ps: p.start()
    for p in ps: p.join()
    fps = [q.get() for _ in ps]
    print(f"size {a.size} cams {a.cams}: " + " / ".join(f"{f:.1f} fps ({1000 / f:.0f} ms)" for f in fps), flush=True)


if __name__ == "__main__":
    main()
