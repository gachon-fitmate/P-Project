"""사진에서 등록할 옷을 찾고, 등록에 쓸 만한 상태로 찍혔는지 판정한다."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np

from . import config
from .dataset import load_image


@dataclass
class Detection:
    box: tuple[int, int, int, int]   # x1, y1, x2, y2 (원본 픽셀 좌표)
    conf: float
    label: str
    mask: np.ndarray | None = None   # 원본과 같은 크기의 bool 배열. 분할 모델일 때만 있다


class GarmentDetector:
    """Ultralytics 가중치를 감싼 탐지기.

    YOLOE(텍스트 프롬프트)와 일반 YOLO 가중치를 모두 받는다. 어느 쪽이든 detect()의
    반환 형식은 같아서, 가중치를 바꿔도 뒤 단계 코드는 그대로 쓸 수 있다.
    """

    def __init__(self, weights=config.DETECT_WEIGHTS, prompts=config.DETECT_PROMPTS,
                 text_prompt=None, device=None):
        from ultralytics import YOLO, YOLOE

        if text_prompt is None:
            text_prompt = Path(str(weights)).name.lower().startswith("yoloe")
        if text_prompt:
            self.model = YOLOE(weights)
            self.model.set_classes(prompts, self.model.get_text_pe(prompts))
        else:
            self.model = YOLO(weights)
        self.device = device

    def detect(self, image, conf=config.DETECT_CONF):
        """신뢰도 conf 이상인 옷 후보를 모두 돌려준다."""
        img = load_image(image)
        # retina_masks=True 여야 마스크가 원본 해상도로 나온다.
        # 프롬프트가 여러 개라 같은 옷이 다른 이름으로 겹쳐 잡히므로 클래스 구분 없이 NMS를 건다.
        result = self.model.predict(img, conf=conf, retina_masks=True, agnostic_nms=True,
                                    device=self.device, verbose=False)[0]
        boxes = result.boxes
        masks = None
        if result.masks is not None:
            masks = result.masks.data.cpu().numpy() > 0.5

        detections = []
        for i in range(len(boxes)):
            x1, y1, x2, y2 = (int(round(v)) for v in boxes.xyxy[i].tolist())
            detections.append(Detection(
                box=(x1, y1, x2, y2),
                conf=float(boxes.conf[i]),
                label=result.names[int(boxes.cls[i])],
                mask=masks[i] if masks is not None else None,
            ))
        return detections

    def detect_one(self, image, pick=config.PICK):
        """등록 대상 한 벌만 고른다. 후보가 없으면 None."""
        img = load_image(image)
        return pick_target(self.detect(img), img.size, pick)


def _area(box):
    x1, y1, x2, y2 = box
    return max(0, x2 - x1) * max(0, y2 - y1)


def _size(detection):
    """옷이 사진에서 차지하는 넓이. 마스크가 있으면 옷으로 칠해진 픽셀 수, 없으면 박스 넓이."""
    if detection.mask is not None:
        return int(detection.mask.sum())
    return _area(detection.box)


def pick_target(detections, image_size, how=config.PICK):
    """여러 후보 중 등록 대상을 고른다.

    사용자가 옷을 몸 앞에 들고 찍으면 입고 있는 옷도 함께 잡힐 수 있다. 들고 있는 옷이
    카메라에 더 가깝고 크게 찍히므로 기본값은 가장 큰 옷이다.
    크기는 박스가 아니라 마스크 넓이로 잰다. 입고 있는 옷은 들고 있는 옷에 가려 소매 같은
    조각만 보이는데, 박스는 그 조각들을 모두 둘러싸서 들고 있는 옷의 박스보다 커지기도 한다.
    """
    if not detections:
        return None
    if how == "largest":
        return max(detections, key=_size)
    if how == "conf":
        return max(detections, key=lambda d: d.conf)
    if how == "center":
        w, h = image_size

        def dist(d):
            x1, y1, x2, y2 = d.box
            return ((x1 + x2) / 2 - w / 2) ** 2 + ((y1 + y2) / 2 - h / 2) ** 2

        return min(detections, key=dist)
    raise ValueError(f"알 수 없는 선택 기준: {how}")


def _overlap(a, b):
    """두 박스가 겹치는 영역의 넓이."""
    return _area((max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])))


def iou(a, b):
    """두 박스가 겹치는 정도 (0~1)."""
    inter = _overlap(a, b)
    return inter / max(1, _area(a) + _area(b) - inter)


def check_ready(detection, image_size, guide=None):
    """등록에 써도 되는 사진인지 판정한다. (통과 여부, 사유)를 돌려준다.

    guide(안내선 박스, 픽셀 좌표)를 주면 옷이 안내선 안에 들어왔는지로 판정하고,
    주지 않으면 화면 전체를 기준으로 판정한다.
    사유 문자열은 화면 안내 문구로 그대로 쓸 수 있게 짧게 적었다.
    """
    if detection is None:
        return False, "옷을 찾지 못했습니다"

    w, h = image_size
    x1, y1, x2, y2 = detection.box
    if detection.conf < config.READY_MIN_CONF:
        return False, "옷이 또렷하게 보이지 않습니다"

    mx, my = w * config.READY_EDGE_MARGIN, h * config.READY_EDGE_MARGIN
    cut = x1 <= mx or y1 <= my or x2 >= w - mx or y2 >= h - my

    if guide is not None:
        # 탐지 영역 끝에 닿은 박스는 영역 밖으로 이어지는 옷이다. 입고 있는 옷이 대표적인데,
        # 화면 아래로 이어지기 때문에 여기서 걸러진다.
        if cut:
            return False, "옷 전체가 네모 안에 들어오게 해 주세요"
        # 안내선과의 IoU는 박스 모양까지 같아야 높게 나와서 바지처럼 길쭉한 옷이 불리하다.
        # 옷 박스가 안내선 안에 얼마나 들어왔는지와 크기를 따로 본다.
        if _overlap(detection.box, guide) / max(1, _area(detection.box)) < config.GUIDE_MIN_INSIDE:
            return False, "옷을 네모 안에 맞춰 주세요"
        span = max((x2 - x1) / max(1, guide[2] - guide[0]), (y2 - y1) / max(1, guide[3] - guide[1]))
        if span < config.GUIDE_MIN_SPAN:
            return False, "옷을 펼쳐서 네모에 더 크게 보여 주세요"
        return True, "ok"

    if cut:
        return False, "옷이 화면 밖으로 나갔습니다"

    if _area(detection.box) / (w * h) < config.READY_MIN_AREA:
        return False, "옷을 카메라에 더 가까이 대 주세요"

    return True, "ok"


def pick_ready(detections, image_size, guide=None, how=config.PICK):
    """후보 가운데 등록할 옷을 고르고 판정까지 한다. (탐지, 통과 여부, 사유)를 돌려준다.

    통과한 후보가 있으면 그중에서 고른다. 화면을 넓게 보면 입고 있는 옷도 후보로 잡히는데,
    가장 큰 것 하나만 보면 화면 끝에 걸친 그 옷 때문에 들고 있는 옷이 계속 거절된다.
    통과한 후보가 없으면 가장 큰 후보의 사유를 안내에 쓴다.
    """
    passed = [d for d in detections if check_ready(d, image_size, guide)[0]]
    chosen = pick_target(passed or detections, image_size, how)
    return (chosen, *check_ready(chosen, image_size, guide))
