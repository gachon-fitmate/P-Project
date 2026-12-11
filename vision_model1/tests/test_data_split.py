"""학습·검증·시험을 나누는 규칙. 같은 옷이 양쪽에 들어가면 정확도가 실제보다 높게 나온다."""

import tempfile
import unittest
from pathlib import Path

from PIL import Image
from vision.dataset import Sample, parse_numbers, scan, split_by_garment, with_numbers
from vision.train import sample_extra


def samples(numbers, categories=("top", "bottom", "outer")):
    out = []
    for n in numbers:
        category = categories[n % len(categories)]
        for view in ("front", "back"):
            out.append(Sample(Path(f"{n:02d}_{category}/{view}/1.jpg"), f"{n:02d}_{category}", category, view))
    return out


class Numbers(unittest.TestCase):
    def test_ranges_and_single_numbers(self):
        self.assertEqual(parse_numbers("1-3, 7"), {1, 2, 3, 7})
        self.assertEqual(parse_numbers(""), set())

    def test_bad_input_is_refused(self):
        for text in ("a-3", "1-b", "1~3"):
            with self.assertRaises(ValueError):
                parse_numbers(text)

    def test_keep_or_drop_by_number(self):
        data = samples(range(1, 7))
        self.assertEqual({s.garment[:2] for s in with_numbers(data, {2, 3})}, {"02", "03"})
        self.assertNotIn("02", {s.garment[:2] for s in with_numbers(data, {2, 3}, keep=False)})


class Split(unittest.TestCase):
    def test_a_garment_never_lands_on_both_sides(self):
        train, val = split_by_garment(samples(range(1, 31)), val_ratio=0.2, seed=0)
        self.assertFalse({s.garment for s in train} & {s.garment for s in val})
        self.assertEqual({s.category for s in val}, {"top", "bottom", "outer"})

    def test_same_seed_same_split(self):
        data = samples(range(1, 31))
        self.assertEqual(split_by_garment(data, seed=0)[1], split_by_garment(data, seed=0)[1])

    def test_public_sample_is_fixed_by_seed_and_sorted(self):
        public = [Sample(Path(f"{c}/{i:03d}_x.jpg"), f"{i:03d}_{c}", c, None)
                  for c in ("top", "bottom", "outer") for i in range(50)]
        picked = sample_extra(public, 10, seed=0)
        self.assertEqual(picked, sample_extra(public, 10, seed=0))
        self.assertEqual(len(picked), 30)
        tops = [s.path.name for s in picked if s.category == "top"]
        self.assertEqual(tops, sorted(tops))


class Scan(unittest.TestCase):
    def test_folders_that_break_the_naming_rule_are_skipped(self):
        with tempfile.TemporaryDirectory() as root:
            for folder in ("01_top/front", "01_top/side", "02_hat/front", "notes/front"):
                (Path(root) / folder).mkdir(parents=True)
                Image.new("RGB", (4, 4)).save(Path(root) / folder / "a.jpg")
            found = scan(root)
        self.assertEqual([(s.garment, s.view) for s in found], [("01_top", "front")])


if __name__ == "__main__":
    unittest.main()
