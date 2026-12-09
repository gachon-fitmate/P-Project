"""등록 사진을 탐지 → 크롭 → 분류 순서로 처리한다.

    # 촬영 원본을 학습용 크롭으로 변환
    python -m vision.pipeline crop --src data/raw --dst data/crops

    # 폰으로 찍은 사진을 학습 데이터로 가져오기 (원본 정리 + 크롭)
    python -m vision.pipeline add 사진폴더

    # 사진 처리 결과 확인
    python -m vision.pipeline run front.jpg back.jpg --save out/
"""

from __future__ import annotations

import argparse
import re
import time
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageDraw

from . import config
from .crop import crop_garment
from .dataset import IMG_EXT, load_image, next_garment, scan
from .detect import GarmentDetector, check_ready, pick_ready


@dataclass
class Result:
    image: Image.Image                 # LLM에 넘길 이미지. 크롭을 끄면 원본 그대로다
    ready: bool                        # False면 다시 찍어야 하는 사진
    reason: str
    category: str | None = None
    view: str | None = None
    category_scores: dict | None = None
    view_scores: dict | None = None
    box: tuple | None = None
    conf: float | None = None


class Pipeline:
    """모델은 처음 필요해질 때 불러온다. 가중치 파일이 없는 분류 단계는 건너뛴다."""

    def __init__(self, weight_dir=config.WEIGHT_DIR, detector=None, device=None):
        self.weight_dir = Path(weight_dir)
        self.device = device
        self._detector = detector
        self._classifiers = {}
        self._missing = set()

    @property
    def detector(self):
        if self._detector is None:
            self._detector = GarmentDetector(device=self.device)
        return self._detector

    def has(self, task):
        """분류 가중치 파일이 있는지 확인한다. 없으면 건너뛴다는 사실을 한 번만 알린다."""
        path = self.weight_dir / f"{task}.pt"
        if path.exists():
            return True
        if task not in self._missing:
            self._missing.add(task)
            print(f"[pipeline] {path} 없음 → {task} 분류를 건너뜁니다")
        return False

    def classifier(self, task):
        if task not in self._classifiers:
            from .classifier import Classifier

            path = self.weight_dir / f"{task}.pt"
            if not path.exists():
                raise FileNotFoundError(
                    f"{path} 가 없습니다. 먼저 python -m vision.train --task {task} 로 학습하세요.")
            self._classifiers[task] = Classifier(path, self.device)
        return self._classifiers[task]

    def run(self, image, use_crop=True, remove_bg=True, use_category=True, use_view=True):
        """사진 한 장을 처리한다.

        각 단계는 인자로 끌 수 있다. 단계별 기여도를 비교하는 실험에서는 같은 사진을
        설정만 바꿔 다시 돌리면 된다.
        """
        img = load_image(image)
        result = Result(image=img, ready=True, reason="ok")

        if use_crop:
            det = self.detector.detect_one(img)
            result.ready, result.reason = check_ready(det, img.size)
            if det is None:
                return result
            result.box, result.conf = det.box, det.conf
            result.image = crop_garment(img, det, remove_bg=remove_bg)

        if use_category and self.has("category"):
            result.category, result.category_scores = self.classifier("category").predict(result.image)
        if use_view and self.has("view"):
            result.view, result.view_scores = self.classifier("view").predict(result.image)
        return result

    def run_garment(self, images, **switches):
        """옷 한 벌을 찍은 여러 장을 차례로 처리한다."""
        return [self.run(img, **switches) for img in images]


def merge_category(results):
    """여러 장의 종류 확률을 평균해 옷 한 벌의 종류를 정한다.

    방향에 따라 예측이 갈릴 수 있어서 한 장의 결과만 믿지 않는다.
    """
    scored = [r.category_scores for r in results if r.category_scores]
    if not scored:
        return None
    mean = {c: sum(s[c] for s in scored) / len(scored) for c in scored[0]}
    return max(mean, key=mean.get)


def crop_dataset(src, dst, remove_bg=True):
    """촬영 원본 폴더를 같은 구조의 크롭 폴더로 변환한다. 옷을 못 찾은 사진은 건너뛴다."""
    src, dst = Path(src), Path(dst)
    detector = GarmentDetector()
    saved, missed, not_ready = 0, [], 0

    for s in scan(src):
        img = load_image(s.path)
        det = detector.detect_one(img)
        if det is None:
            missed.append(str(s.path.relative_to(src)))
            continue
        if not check_ready(det, img.size)[0]:
            not_ready += 1
        out = (dst / s.path.relative_to(src)).with_suffix(".jpg")
        out.parent.mkdir(parents=True, exist_ok=True)
        crop_garment(img, det, remove_bg=remove_bg).save(out, quality=95)
        saved += 1

    print(f"저장 {saved}장, 미탐지 {len(missed)}장, 촬영 기준 미달(저장은 함) {not_ready}장")
    if missed:
        dst.mkdir(parents=True, exist_ok=True)
        (dst / "missed.txt").write_text("\n".join(missed), encoding="utf-8")
        print(f"미탐지 목록: {dst / 'missed.txt'}")


def _natural(path):
    """파일 이름 속 숫자를 수로 비교한다. photo_2 가 photo_10 보다 앞에 온다."""
    return [int(token) if token.isdigit() else token for token in re.split(r"(\d+)", path.stem)]


def _contact_sheet(rows, path, side=220):
    """가져온 사진을 한 장에 모은다. 크롭을 만들지 못한 사진은 원본에 사유를 적어 둔다."""
    columns = 8
    sheet = Image.new("RGB", (columns * side, -(-len(rows) // columns) * (side + 18)), "white")
    pen = ImageDraw.Draw(sheet)
    for i, row in enumerate(rows):
        x, y = (i % columns) * side, (i // columns) * (side + 18)
        thumb = row["image"].copy()
        thumb.thumbnail((side - 4, side - 4))
        sheet.paste(thumb, (x + (side - thumb.width) // 2, y + 18))
        pen.text((x + 4, y + 3), f"{row['garment']} {row['view']}" + ("" if row["ok"] else "  X"),
                 fill="black" if row["ok"] else "red")
        if not row["ok"]:
            pen.rectangle((x + 1, y + 18, x + side - 2, y + side + 16), outline="red", width=3)
    path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(path, quality=90)


def add_photos(src, raw_dir=config.RAW_DIR, crop_dir=config.CROP_DIR, max_side=config.IMPORT_MAX_SIDE):
    """폰으로 찍은 사진을 학습 데이터로 가져온다.

    src 아래 종류 폴더(top/bottom/outer)에 옷마다 앞면, 뒷면 순서로 사진이 들어 있다고 본다.
    옷마다 <번호>_<종류> 폴더를 새로 만들어 원본(긴 변을 max_side 로 줄인 것)을 raw_dir 에,
    크롭을 crop_dir 에 둔다. 옷을 찾지 못했거나 촬영 기준에 못 미친 사진은 원본만 남기고 크롭은
    만들지 않는다. src 의 파일은 건드리지 않고, 이미 가져온 사진은 다시 가져오지 않는다.
    """
    src, raw_dir, crop_dir = Path(src), Path(raw_dir), Path(crop_dir)
    per_garment = len(config.VIEWS)
    photos = {}
    for category in config.CATEGORIES:
        folder = src / category
        files = sorted((f for f in folder.iterdir() if f.suffix.lower() in IMG_EXT), key=_natural) \
            if folder.is_dir() else []
        if len(files) % per_garment:
            raise SystemExit(f"{folder}: 사진이 {len(files)}장입니다. 옷마다 "
                             f"{', '.join(config.KOREAN[v] for v in config.VIEWS)} 순서로 한 장씩 있어야 합니다.")
        photos[category] = files
    if not any(photos.values()):
        raise SystemExit(f"{src} 아래에 {', '.join(config.CATEGORIES)} 폴더와 사진이 있어야 합니다.")

    known = {f.name for f in raw_dir.rglob("*") if f.is_file()} if raw_dir.is_dir() else set()
    detector = GarmentDetector()
    rows, skipped = [], 0
    for category, files in photos.items():
        for start in range(0, len(files), per_garment):
            pair = files[start:start + per_garment]
            if all(f"{f.stem}.jpg" in known for f in pair):
                skipped += 1
                continue
            garment = next_garment(category, (raw_dir, crop_dir))
            notes = []
            for view, file in zip(config.VIEWS, pair):
                img = load_image(file)
                img.thumbnail((max_side, max_side))
                out = raw_dir / garment / view
                out.mkdir(parents=True, exist_ok=True)
                img.save(out / f"{file.stem}.jpg", quality=92)

                # 화면 끝에 걸친 후보는 옷을 든 사람의 팔이나 입고 있는 옷이라 고르지 않는다
                det, ready, reason = pick_ready(detector.detect(img), img.size)
                if ready:
                    crop = crop_garment(img, det)
                    out = crop_dir / garment / view
                    out.mkdir(parents=True, exist_ok=True)
                    crop.save(out / f"{file.stem}.jpg", quality=95)
                rows.append({"garment": garment, "view": view, "ok": ready, "image": crop if ready else img})
                notes.append(f"{config.KOREAN[view]} " + ("크롭" if ready else f"원본만 ({reason})"))
            print(f"{garment}: {' / '.join(notes)}")

    done = sum(r["ok"] for r in rows)
    print(f"\n옷 {len(rows) // per_garment}벌, 사진 {len(rows)}장: 크롭 {done}장, 원본만 {len(rows) - done}장"
          + (f" (이미 가져온 옷 {skipped}벌은 건너뜀)" if skipped else ""))
    if rows:
        sheet = config.ROOT / "out" / "add" / f"{time.strftime('%Y%m%d_%H%M%S')}.jpg"
        _contact_sheet(rows, sheet)
        print(f"한눈에 보기: {sheet}")
    return rows


def main():
    p = argparse.ArgumentParser(description="의류 등록 전처리")
    sub = p.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("crop", help="촬영 원본을 학습용 크롭으로 변환")
    c.add_argument("--src", default=str(config.RAW_DIR))
    c.add_argument("--dst", default=str(config.CROP_DIR))
    c.add_argument("--keep-bg", action="store_true", help="배경을 지우지 않고 박스만 자른다")

    a = sub.add_parser("add", help="폰으로 찍은 사진을 학습 데이터로 가져오기")
    a.add_argument("src", help="top/bottom/outer 폴더에 옷마다 앞면, 뒷면 순서로 사진을 담아 둔 폴더")

    r = sub.add_parser("run", help="사진을 처리하고 결과를 출력")
    r.add_argument("images", nargs="+")
    r.add_argument("--weights", default=str(config.WEIGHT_DIR))
    r.add_argument("--save", default=None, help="처리된 이미지를 저장할 폴더")
    r.add_argument("--no-crop", action="store_true")
    r.add_argument("--keep-bg", action="store_true")
    r.add_argument("--no-category", action="store_true")
    r.add_argument("--no-view", action="store_true")

    args = p.parse_args()
    if args.cmd == "crop":
        crop_dataset(args.src, args.dst, remove_bg=not args.keep_bg)
        return
    if args.cmd == "add":
        add_photos(args.src)
        return

    pipe = Pipeline(args.weights)
    results = pipe.run_garment(
        args.images,
        use_crop=not args.no_crop, remove_bg=not args.keep_bg,
        use_category=not args.no_category, use_view=not args.no_view,
    )
    for i, (path, res) in enumerate(zip(args.images, results), start=1):
        print(f"{path}: ready={res.ready} ({res.reason}) category={res.category} view={res.view}")
        if args.save:
            out = Path(args.save)
            out.mkdir(parents=True, exist_ok=True)
            # 방향별 폴더에서 같은 파일명이 들어올 수 있어 순번을 붙인다
            res.image.save(out / f"{i:02d}_{Path(path).stem}.jpg", quality=95)
    print(f"종류(평균): {merge_category(results)}")


if __name__ == "__main__":
    main()
