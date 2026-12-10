"""옷 한 벌의 등록 과정을 카메라 프레임 단위로 진행한다.

화면에 안내한 방향(앞 → 뒤) 순서대로 한 장씩 모으고, 다 모이면 종류를 분류한다.
호출하는 쪽은 프레임이 들어올 때마다 step()을 부르고, 돌려받은 message와 guide(안내선)를
화면에 그리면 된다. 사용자가 등록 버튼을 눌렀을 때 start()를 불러야 촬영이 시작된다.

    session = RegistrationSession(Pipeline())
    session.start()
    while not session.done:
        state = session.step(frame)      # state.message 를 화면에 표시
    attrs = extract_attributes(session.results)
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path

from . import config
from .crop import crop_garment
from .dataset import load_image
from .detect import iou, pick_ready
from .pipeline import Result, merge_category

PROMPTS = {view: f"옷의 {config.KOREAN[view]}을 보여주세요" for view in config.VIEWS}
IDLE_MESSAGE = "등록을 시작해 주세요"
HOLD_MESSAGE = "그대로 잠시 들고 계세요"
DONE_MESSAGE = "촬영이 끝났습니다"


def _to_pixels(ratios, size):
    w, h = size
    x1, y1, x2, y2 = ratios
    return int(x1 * w), int(y1 * h), int(x2 * w), int(y2 * h)


def _expand(box, size, pad):
    """박스를 긴 변의 pad 비율만큼 사방으로 넓힌다. 화면 밖으로는 나가지 않는다."""
    w, h = size
    x1, y1, x2, y2 = box
    p = int(max(x2 - x1, y2 - y1) * pad)
    return max(0, x1 - p), max(0, y1 - p), min(w, x2 + p), min(h, y2 + p)


def _shift(box, dx, dy):
    x1, y1, x2, y2 = box
    return x1 + dx, y1 + dy, x2 + dx, y2 + dy


def search_area(img, guide=config.GUIDE_BOX, guide_portrait=config.GUIDE_BOX_PORTRAIT):
    """탐지에 쓸 영역을 정한다. (영역 이미지, 영역 기준 안내선, 영역의 왼쪽 위 좌표, 프레임 기준 안내선)

    안내선이 있으면 그 주변만 잘라 탐지한다. 뒤쪽 물건이 후보에서 빠지고, 옷이 입력에서
    차지하는 비율이 커져 탐지도 안정된다. 세로로 긴 프레임에는 guide_portrait 를 쓴다.
    저장해 둔 원본 프레임을 등록할 때와 같은 방법으로 다시 처리할 때도 이 함수를 쓴다.
    """
    if guide is None:
        return img, None, (0, 0), None
    portrait = img.height > img.width and guide_portrait
    guide_px = _to_pixels(guide_portrait if portrait else guide, img.size)
    region = _expand(guide_px, img.size, config.GUIDE_SEARCH_PAD)
    return img.crop(region), _shift(guide_px, -region[0], -region[1]), region[:2], guide_px


@dataclass
class StepState:
    status: str                  # idle | waiting | holding | captured | wrong_view | done
    message: str                 # 화면에 띄울 안내 문구
    hint: str = ""               # 통과하지 못한 이유
    target: str | None = None    # 지금 찍어야 하는 방향. 끝났으면 None
    box: tuple | None = None     # 탐지 박스. 화면에 표시할 때 쓴다
    guide: tuple | None = None   # 안내선 박스 (프레임 픽셀 좌표). 화면에 그려 준다
    remaining: float | None = None  # holding 일 때 저장까지 남은 시간(초). 화면에 세어 준다
    captured: tuple = ()         # 지금까지 저장된 방향


class RegistrationSession:
    """등록 한 번(옷 한 벌)에 하나씩 만든다.

    start()를 부르기 전에는 화면만 보여 주고 아무것도 저장하지 않는다. 옷을 들기 전에
    입고 있는 옷이 등록되는 것을 막기 위해서다.
    가중치 파일이 없는 분류 단계는 건너뛴다. check_view, use_category 로 직접 끌 수도 있다.
    guide 는 안내선 위치(화면 대비 비율)이고, None 이면 안내선 없이 화면 전체에서 옷을 찾는다.
    세로로 긴 프레임이 들어오면 guide_portrait 를 대신 쓴다.
    clock 은 테스트에서 시간을 직접 넘기기 위한 인자다.
    """

    def __init__(self, pipeline, views=config.VIEWS, check_view=True, use_category=True,
                 guide=config.GUIDE_BOX, guide_portrait=config.GUIDE_BOX_PORTRAIT, clock=time.monotonic):
        self.pipeline = pipeline
        self.views = list(views)
        self.guide = guide
        self.guide_portrait = guide_portrait
        self.check_view = check_view and pipeline.has("view")
        self.use_category = use_category and pipeline.has("category")
        self._clock = clock

        self.results = []        # 저장된 사진의 처리 결과 (안내한 순서)
        self.frames = []         # 저장된 원본 프레임
        self.category = None
        self.started = False
        self._ready_since = None
        self._last_ready = 0.0
        self._hold_box = None    # 유지 시간을 세기 시작했을 때의 박스
        self._rejects = 0
        self._resume_at = 0.0
        self._moved = True       # 직전 저장 뒤로 옷이 움직였는지. 첫 장은 확인할 것이 없다
        self._last_box = None    # 직전에 저장한 사진의 박스
        self._away_since = None
        self._guide_px = None    # 마지막 프레임 기준 안내선 좌표
        self._latest = None      # 방금 저장한 사진의 위치 (results, frames 의 인덱스)
        self._retakes = 0        # 같은 면이 찍혀 다시 찍은 횟수
        self._notice = ""        # 다시 찍는 이유. 다음 장이 저장될 때까지 안내에 붙인다

    @property
    def target(self):
        """아직 찍지 않은 방향 중 첫 번째. 다 찍었으면 None."""
        captured = {r.view for r in self.results}
        return next((v for v in self.views if v not in captured), None)

    @property
    def done(self):
        return self.target is None

    def _state(self, status, message, **extra):
        return StepState(status, message, target=self.target, guide=self._guide_px,
                         captured=tuple(r.view for r in self.results), **extra)

    def _holding(self, now, box):
        left = max(0.0, config.READY_HOLD - (now - self._ready_since))
        return self._state("holding", HOLD_MESSAGE, box=box, remaining=left)

    def start(self):
        """촬영을 시작한다. 옷을 들어 올릴 시간을 주기 위해 START_DELAY 뒤부터 저장한다."""
        self.started = True
        self._resume_at = self._clock() + config.START_DELAY

    def _search_area(self, img):
        """탐지에 쓸 영역을 정하고, 화면에 그릴 안내선 좌표를 기억해 둔다."""
        area, guide, origin, self._guide_px = search_area(img, self.guide, self.guide_portrait)
        return area, guide, origin

    def _watch_movement(self, det, ready, now):
        """직전 저장 뒤로 옷이 움직였는지 본다.

        움직임을 확인하지 않으면 옷을 뒤집지 않고 그대로 들고 있을 때 같은 면이 다음 방향으로
        한 번 더 저장된다. 한두 프레임 끊긴 것을 움직임으로 보지 않도록 일정 시간 이어져야 한다.
        """
        away = not ready or iou(det.box, self._last_box) < config.FLIP_MAX_IOU
        if not away:
            self._away_since = None
            return
        if self._away_since is None:
            self._away_since = now
        if now - self._away_since >= config.FLIP_MIN_AWAY:
            self._moved = True

    def step(self, frame):
        """프레임 한 장을 처리하고 현재 상태를 돌려준다."""
        if self.done:
            return self._state("done", DONE_MESSAGE)

        img = load_image(frame)
        area, guide, (dx, dy) = self._search_area(img)   # area 안의 좌표는 잘라낸 영역 기준이다
        if not self.started:
            return self._state("idle", IDLE_MESSAGE)

        target = self.target
        prompt = PROMPTS[target]
        now = self._clock()

        det, ready, reason = pick_ready(self.pipeline.detector.detect(area), area.size, guide)
        box = _shift(det.box, dx, dy) if det else None

        # 시작 직후와 저장 직후에는 받지 않는다. 옷을 들어 올리거나 뒤집을 시간이다.
        if not self._moved:
            self._watch_movement(det, ready, now)
        if now < self._resume_at or not self._moved:
            self._ready_since = None
            hint = self._notice or ("옷을 뒤집어 주세요" if self.results else "옷을 네모 안에 펼쳐 들어 주세요")
            return self._state("waiting", prompt, hint=hint, box=box)

        if not ready:
            # 손이 흔들리면 판정이 한두 프레임씩 끊긴다. 그때마다 처음부터 다시 세면 저장이
            # 계속 미뤄지므로, 짧게 끊긴 동안은 유지 중인 것으로 본다.
            if self._ready_since is not None and now - self._last_ready <= config.READY_GRACE:
                return self._holding(now, box)
            self._ready_since = None
            return self._state("waiting", prompt, hint=reason, box=box)

        # 옷을 펴서 가만히 들고 있는 장면만 받는다. 세는 동안 박스가 크게 움직이면 들어 올리거나
        # 고쳐 잡는 중으로 보고 처음부터 다시 센다.
        self._last_ready = now
        if self._ready_since is None or iou(det.box, self._hold_box) < config.HOLD_MIN_IOU:
            self._ready_since, self._hold_box = now, det.box
        if now - self._ready_since < config.READY_HOLD:
            return self._holding(now, box)
        self._ready_since = None

        crop = crop_garment(area, det)
        scores = None
        if self.check_view:
            seen, scores = self.pipeline.classifier("view").predict(crop)
            wrong = seen != target and scores[seen] >= config.VIEW_REJECT_CONF
            if wrong and self._rejects < config.VIEW_MAX_REJECTS:
                self._rejects += 1
                return self._state("wrong_view", f"{config.KOREAN[seen]}으로 보입니다. {prompt}", box=box)

        # 방향 라벨은 모델 예측이 아니라 안내한 순서를 따른다. 예측 확률은 view_scores 에 남긴다
        # results 는 늘 views 순서(앞면, 뒷면)로 둔다. 한 면만 다시 찍을 때는 중간에 끼워 넣는다
        self._rejects, self._notice = 0, ""
        self._latest = sum(self.views.index(r.view) < self.views.index(target) for r in self.results)
        self.results.insert(self._latest, Result(image=crop, ready=True, reason="ok", view=target,
                                                 view_scores=scores, box=box, conf=det.conf))
        self.frames.insert(self._latest, img)
        self._resume_at = now + config.CAPTURE_COOLDOWN
        self._moved, self._last_box, self._away_since = False, det.box, None

        if self.done:
            self._classify()
            return self._state("done", DONE_MESSAGE, box=box)
        return self._state("captured", f"저장했습니다. {PROMPTS[self.target]}", box=box)

    def save_latest(self, raw_dir=None, crop_dir=None):
        """방금 저장된 한 장을 파일로 남긴다.

        원본 프레임은 <raw_dir>/<방향>/, 크롭은 <crop_dir>/<방향>/ 아래에 같은 파일 이름으로 둔다.
        학습 데이터 폴더 구조와 같아서 옷마다 폴더를 바꿔 가며 찍으면 그대로 학습에 쓸 수 있다.
        """
        result, stamp = self.results[self._latest], time.strftime("%Y%m%d_%H%M%S")
        for folder, image in ((raw_dir, self.frames[self._latest]), (crop_dir, result.image)):
            if folder:
                out = Path(folder) / result.view
                out.mkdir(parents=True, exist_ok=True)
                image.save(out / f"{stamp}.jpg", quality=95)

    def apply_views(self, seen):
        """사진에서 읽어 낸 방향으로 결과를 바로잡는다. 두 장을 다 찍은 뒤에 부른다.

        seen 은 results 순서대로 그 사진에 실제로 보이는 방향이고, 알 수 없으면 None 이다.
        앞뒤가 바뀌어 찍혔으면 순서만 바꾸고 "swapped" 를 돌려준다. 같은 면이 두 번 찍혔으면
        한 장만 남기고 빠진 방향을 다시 찍는 상태로 돌아가 "retake" 를 돌려준다. 그 밖에는 "ok".
        """
        if not len(self.views) == len(self.results) == len(seen) == 2:
            return "ok"
        first, second = self.views
        a, b = seen

        if a and a == b:
            if self._retakes >= config.VIEW_MAX_RETAKES:
                return "ok"
            self._retakes += 1
            # 리스트를 새로 만들지 않고 그 자리에서 고친다. 호출한 쪽이 같은 리스트를 들고 있다
            del self.results[1:], self.frames[1:]
            self.results[0].view = a
            self.category = None
            self._notice = f"{config.KOREAN[a]}이 두 번 찍혔습니다. 옷을 뒤집어 주세요"
            self._ready_since = None
            self._resume_at = self._clock() + config.CAPTURE_COOLDOWN
            return "retake"

        if a == second or b == first:
            self.results.reverse()
            self.frames.reverse()
            for result, view in zip(self.results, self.views):
                result.view = view
            return "swapped"
        return "ok"

    def _classify(self):
        """모은 사진 전체로 종류를 정한다. 한 벌이므로 모든 사진에 같은 종류를 기록한다."""
        if not self.use_category:
            return
        classifier = self.pipeline.classifier("category")
        for r in self.results:
            _, r.category_scores = classifier.predict(r.image)
        self.category = merge_category(self.results)
        for r in self.results:
            r.category = self.category
