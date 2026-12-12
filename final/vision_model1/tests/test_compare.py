"""비교할 옷 고르기. 학습에서 뺀 옷 번호(--only)만 비교에 들어가야 한다."""

import tempfile
import unittest
from pathlib import Path

import compare
from PIL import Image


class LoadGarments(unittest.TestCase):
    def test_only_the_given_numbers_are_compared(self):
        with tempfile.TemporaryDirectory() as root:
            for garment in ("05_top", "46_bottom", "47_outer"):
                for view in ("front", "back"):
                    (Path(root) / garment / view).mkdir(parents=True)
                    Image.new("RGB", (4, 4)).save(Path(root) / garment / view / "a.jpg")
            picked = compare.load_garments(root, only={46, 47})
        self.assertEqual(sorted(name for name, _, _ in picked), ["46_bottom", "47_outer"])
        self.assertEqual([r.view for r in picked[0][2]], ["front", "back"])

    def test_a_garment_missing_a_photo_still_counts_with_what_it_has(self):
        with tempfile.TemporaryDirectory() as root:
            (Path(root) / "46_top" / "front").mkdir(parents=True)
            Image.new("RGB", (4, 4)).save(Path(root) / "46_top" / "front" / "a.jpg")
            picked = compare.load_garments(root)
        self.assertEqual(len(picked[0][2]), 1)


if __name__ == "__main__":
    unittest.main()
