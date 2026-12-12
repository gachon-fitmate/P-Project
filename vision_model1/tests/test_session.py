"""옷 한 벌의 등록 진행: 언제 저장하고, 언제 다시 찍게 하는지."""

import unittest

from PIL import Image
from vision import config
from vision.detect import Detection
from vision.session import RegistrationSession

FRAME = Image.new("RGB", (200, 200), "white")
HELD = (40, 40, 160, 160)       # 화면 가운데에 펼쳐 든 옷
SHIFTED = (70, 70, 190, 190)    # 세는 도중 크게 움직인 옷


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


class FakeDetector:
    def __init__(self):
        self.box = None

    def detect(self, image):
        return [] if self.box is None else [Detection(box=self.box, conf=0.9, label="shirt")]


class FakePipeline:
    def __init__(self):
        self.detector = FakeDetector()

    def has(self, name):
        return False   # 분류 모델 없이 진행 규칙만 본다


class Registration(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.pipeline = FakePipeline()
        self.session = RegistrationSession(self.pipeline, guide=None, guide_portrait=None, clock=self.clock)

    def at(self, seconds, box):
        """seconds 시점에 box 위치의 옷이 보이는 프레임을 넣는다. box 가 None 이면 옷이 안 보인다."""
        self.clock.now = seconds
        self.pipeline.detector.box = box
        return self.session.step(FRAME)

    def hold(self, start, box=HELD, step=0.1):
        """start 부터 box 를 들고 저장될 때까지 프레임을 넣는다. 저장된 시점의 상태를 돌려준다."""
        t = start
        while True:
            state = self.at(t, box)
            if state.status in ("captured", "done"):
                return t, state
            t = round(t + step, 2)
            if t > start + 10:
                raise AssertionError(f"저장되지 않았습니다: {state}")

    def test_nothing_is_saved_before_start(self):
        for t in range(5):
            self.assertEqual(self.at(t, HELD).status, "idle")
        self.assertEqual(self.session.results, [])

    def test_saves_front_then_back_only_after_holding(self):
        self.session.start()
        self.assertEqual(self.at(1.0, HELD).status, "waiting")   # 들어 올릴 시간
        first, state = self.hold(config.START_DELAY)
        self.assertEqual(state.status, "captured")
        self.assertGreaterEqual(first - config.START_DELAY, config.READY_HOLD)

        # 뒤집지 않고 그대로 들고 있으면 기다리는 시간이 지나도 저장하지 않는다
        later = first + config.CAPTURE_COOLDOWN + 3
        state = self.at(later, HELD)
        self.assertEqual(state.status, "waiting")
        self.assertIn("뒤집어", state.hint)

        self.at(later + 0.1, None)                                # 뒤집느라 잠깐 안 보인다
        self.at(later + 0.1 + config.FLIP_MIN_AWAY, None)
        _, state = self.hold(later + 1)
        self.assertEqual(state.status, "done")
        self.assertEqual([r.view for r in self.session.results], config.VIEWS)

    def test_a_short_dropout_keeps_counting(self):
        self.session.start()
        t = config.START_DELAY
        self.assertEqual(self.at(t, HELD).status, "holding")
        self.assertEqual(self.at(t + 0.1, None).status, "holding")   # 손이 흔들려 한 프레임 놓침
        _, state = self.hold(t + 0.2)
        self.assertEqual(state.status, "captured")

    def test_moving_while_counting_starts_over(self):
        self.session.start()
        t = config.START_DELAY
        self.at(t, HELD)
        self.assertEqual(self.at(t + 1.5, SHIFTED).status, "holding")
        state = self.at(t + config.READY_HOLD + 0.1, SHIFTED)
        self.assertEqual(state.status, "holding")                      # 움직인 때부터 다시 센다
        self.assertGreater(state.remaining, 0)

    def take_both(self):
        self.session.start()
        first, _ = self.hold(config.START_DELAY)
        later = first + config.CAPTURE_COOLDOWN + 1
        self.at(later, None)
        self.at(later + config.FLIP_MIN_AWAY, None)
        return self.hold(later + 1)[0]

    def test_photos_taken_back_first_are_put_in_order(self):
        self.take_both()
        first, second = (r.image for r in self.session.results)
        self.assertEqual(self.session.apply_views(["back", "front"]), "swapped")
        self.assertEqual([r.view for r in self.session.results], config.VIEWS)
        self.assertEqual([r.image for r in self.session.results], [second, first])

    def test_the_same_side_twice_is_retaken_once(self):
        end = self.take_both()
        self.assertEqual(self.session.apply_views(["front", "front"]), "retake")
        self.assertEqual(len(self.session.results), 1)
        self.assertEqual(self.session.target, "back")
        self.assertIn("두 번", self.at(end + 0.1, HELD).hint)

        # 다시 찍어도 같은 면이라고 하면 더 묻지 않고 안내한 순서를 믿는다 (앞뒤가 같은 옷)
        later = end + config.CAPTURE_COOLDOWN + 1
        self.at(later, None)
        self.at(later + config.FLIP_MIN_AWAY, None)
        self.hold(later + 1)
        self.assertEqual(self.session.apply_views(["front", "front"]), "ok")
        self.assertTrue(self.session.done)

    def test_unknown_sides_change_nothing(self):
        self.take_both()
        self.assertEqual(self.session.apply_views([None, None]), "ok")
        self.assertEqual([r.view for r in self.session.results], config.VIEWS)


if __name__ == "__main__":
    unittest.main()
