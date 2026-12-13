"""탐지된 옷 영역만 남기고 배경을 지운다."""

import numpy as np
from PIL import Image, ImageDraw

from . import config

_face_detector = None


def _padded_box(box, image_size, pad):
    w, h = image_size
    x1, y1, x2, y2 = box
    p = int(max(x2 - x1, y2 - y1) * pad)
    return max(0, x1 - p), max(0, y1 - p), min(w, x2 + p), min(h, y2 + p)


def _to_square(image, color):
    """비율을 유지한 채 짧은 변에 여백을 채운다. 분류기 입력에서 옷이 찌그러지지 않게 하기 위함."""
    w, h = image.size
    side = max(w, h)
    canvas = Image.new("RGB", (side, side), color)
    canvas.paste(image, ((side - w) // 2, (side - h) // 2))
    return canvas


def find_faces(image, conf=config.FACE_CONF):
    """사진에서 얼굴 박스 (x1, y1, x2, y2) 를 찾는다. 모델 파일이 없으면 빈 목록을 돌려준다."""
    global _face_detector
    if not config.FACE_WEIGHTS.exists():
        return []
    import cv2

    if _face_detector is None:
        # 경로에 한글이 있으면 OpenCV가 파일을 열지 못하는 경우가 있어 내용을 읽어서 넘긴다
        weights = np.frombuffer(config.FACE_WEIGHTS.read_bytes(), np.uint8)
        _face_detector = cv2.FaceDetectorYN.create("onnx", weights, np.empty(0, np.uint8), (320, 320), conf)
    _face_detector.setInputSize(image.size)
    bgr = np.ascontiguousarray(np.asarray(image.convert("RGB"))[:, :, ::-1])
    _, faces = _face_detector.detect(bgr)
    if faces is None:
        return []
    return [(x, y, x + w, y + h) for x, y, w, h in faces[:, :4].tolist()]


def _erase_faces(patch, origin, faces, garment_box, color):
    """크롭에 걸친 얼굴을 배경색으로 덮는다. patch 를 그 자리에서 고친다."""
    top, height = garment_box[1], garment_box[3] - garment_box[1]
    draw = ImageDraw.Draw(patch)
    for x1, y1, x2, y2 in faces:
        if (y1 + y2) / 2 > top + height * config.FACE_ZONE:
            continue
        # 탐지 박스는 눈썹에서 턱까지라 이마와 머리카락 쪽으로 넉넉히 넓힌다.
        # 아래쪽은 옷깃과 붙어 있어 조금만 넓힌다
        w, h = x2 - x1, y2 - y1
        draw.ellipse((x1 - 0.35 * w - origin[0], y1 - 0.6 * h - origin[1],
                      x2 + 0.35 * w - origin[0], y2 + 0.15 * h - origin[1]), fill=tuple(color))


def crop_garment(image, detection, remove_bg=True, pad=config.CROP_PAD, bg_color=config.BG_COLOR,
                 erase_faces=True):
    """박스 영역을 잘라 정사각형 이미지로 돌려준다.

    remove_bg가 켜져 있고 탐지 결과에 마스크가 있으면 옷이 아닌 픽셀을 bg_color로 덮는다.
    마스크가 없는 탐지기(박스만 출력)를 쓰면 박스 크롭만 한다. 범용 배경 제거 모델은
    사람이 함께 찍힌 사진에서 옷 대신 얼굴을 전경으로 남기는 경우가 있어 쓰지 않았다.
    erase_faces 면 옷 위쪽에 함께 잘려 들어온 얼굴을 지운다.
    """
    box = _padded_box(detection.box, image.size, pad)
    patch = image.crop(box)

    if remove_bg and detection.mask is not None:
        x1, y1, x2, y2 = box
        mask = detection.mask[y1:y2, x1:x2]
        # 마스크가 비어 있으면 지울 근거가 없으니 패치를 그대로 둔다
        if mask.any():
            arr = np.asarray(patch).copy()
            arr[~mask] = bg_color
            patch = Image.fromarray(arr)

    if erase_faces:
        # 얼굴은 자르기 전 사진에서 찾는다. 크롭에는 얼굴이 일부만 들어와 못 찾을 수 있다
        _erase_faces(patch, box[:2], find_faces(image), detection.box, bg_color)

    return _to_square(patch, bg_color)
