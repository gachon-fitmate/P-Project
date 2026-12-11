"""옷 후보를 고르고 촬영 상태를 판정하는 규칙."""

import unittest

import numpy as np
from vision.detect import Detection, check_ready, pick_ready, pick_target

SIZE = (100, 100)
GUIDE = (20, 20, 80, 80)


def det(box, conf=0.9, mask_pixels=None):
    mask = None
    if mask_pixels is not None:
        mask = np.zeros(SIZE[::-1], bool)
        mask.flat[:mask_pixels] = True
    return Detection(box=box, conf=conf, label="shirt", mask=mask)


class CheckReady(unittest.TestCase):
    def test_garment_filling_the_guide_passes(self):
        self.assertEqual(check_ready(det((25, 22, 75, 78)), SIZE, GUIDE), (True, "ok"))

    def test_garment_touching_the_search_edge_is_cut(self):
        ok, reason = check_ready(det((25, 30, 75, 100)), SIZE, GUIDE)
        self.assertFalse(ok)
        self.assertIn("전체가", reason)

    def test_garment_outside_the_guide(self):
        ok, reason = check_ready(det((50, 30, 95, 70)), SIZE, GUIDE)
        self.assertFalse(ok)
        self.assertIn("맞춰", reason)

    def test_garment_held_too_far_away(self):
        ok, reason = check_ready(det((40, 40, 60, 60)), SIZE, GUIDE)
        self.assertFalse(ok)
        self.assertIn("크게", reason)

    def test_unsure_detection(self):
        self.assertFalse(check_ready(det((25, 22, 75, 78), conf=0.05), SIZE, GUIDE)[0])

    def test_nothing_found(self):
        self.assertFalse(check_ready(None, SIZE, GUIDE)[0])


class Picking(unittest.TestCase):
    def test_largest_is_measured_by_mask_not_box(self):
        # 입고 있는 옷은 조각만 보여 박스는 커도 마스크는 작다
        worn = det((0, 0, 100, 100), mask_pixels=500)
        held = det((25, 22, 75, 78), mask_pixels=2000)
        self.assertIs(pick_target([worn, held], SIZE), held)

    def test_a_passing_candidate_wins_over_a_bigger_failing_one(self):
        worn = det((5, 30, 95, 100), mask_pixels=5000)   # 화면 아래로 이어진다
        held = det((25, 22, 75, 78), mask_pixels=2000)
        chosen, ok, _ = pick_ready([worn, held], SIZE, GUIDE)
        self.assertIs(chosen, held)
        self.assertTrue(ok)

    def test_when_none_pass_the_reason_of_the_largest_is_shown(self):
        chosen, ok, reason = pick_ready([det((40, 40, 60, 60))], SIZE, GUIDE)
        self.assertFalse(ok)
        self.assertIn("크게", reason)


if __name__ == "__main__":
    unittest.main()
