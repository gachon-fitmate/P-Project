"""DeepFashion2 garment cut-outs (datasets/deepfashion2/crops, jpg + mask png) pasted onto the frames of one recording
where nothing is held (people in the back allowed) -> collect/synth_df2/images, labels. DF2: non-commercial, never published.
  python synth_df2.py <rec folder> [n]"""
import random
import sys
from pathlib import Path

import collect
import cv2
import live
import more_data
import numpy as np

C = Path(__file__).resolve().parent
CROPS, OUT = C / "datasets/deepfashion2/crops/train", C / "collect/synth_df2"


def main():
    rec, n = Path(sys.argv[1]), int(sys.argv[2]) if len(sys.argv) > 2 else 600
    rng, bgs, last = random.Random(0), [], -1e9
    for t, p in more_data.frames(rec):
        if t - last < .5:
            continue
        bgr = live.imread(p)
        dets = live.see(bgr, 640)
        if any(c in (0, 1) and s >= more_data.WEAK for c, s, _ in dets):  # held garment or arm in view
            continue
        bgs.append((bgr, [(c, b) for c, s, b in dets if c == 2 and s >= collect.KEEP[2]]))
        last = t
    masks = sorted(CROPS.glob("*.png"))
    (OUT / "images").mkdir(parents=True, exist_ok=True)
    (OUT / "labels").mkdir(exist_ok=True)
    made = 0
    while made < n:
        m = rng.choice(masks)
        k, a = ((cv2.imread(str(m), 0) > 127) * 255).astype(np.uint8), cv2.imread(str(m.with_suffix(".jpg")))
        if a is None or (k > 0).mean() < .2:
            continue
        bg, hangers = rng.choice(bgs)
        r = more_data.paste(bg, (a, k), rng)
        if r is None:
            continue
        im, mk = r
        H, W = mk.shape
        ys, xs = np.where(mk)
        rows = [(0, xs.min() / W, ys.min() / H, (xs.max() + 1) / W, (ys.max() + 1) / H)]
        rows += [(c, *b) for c, b in hangers if mk[int(b[1] * H):int(np.ceil(b[3] * H)), int(b[0] * W):int(np.ceil(b[2] * W))].mean() < .5]
        cv2.imwrite(str(OUT / f"images/d{made:05d}.jpg"), im)
        (OUT / f"labels/d{made:05d}.txt").write_text("\n".join(f"{c} {(a0 + z) / 2:.5f} {(b0 + w) / 2:.5f} {z - a0:.5f} {w - b0:.5f}" for c, a0, b0, z, w in rows))
        made += 1
    print(f"합성 {made}장, 배경 {len(bgs)}장 -> {OUT}")


if __name__ == "__main__":
    main()
