"""웹캠으로 옷 등록 흐름을 확인한다. 태블릿 화면으로 쓸 때는 server.py 를 실행한다.

    python demo_webcam.py                              # 기본 카메라
    python demo_webcam.py --source 1                   # 다른 카메라
    python demo_webcam.py --save-raw data/raw/01_top   # 저장된 원본을 학습 데이터 폴더에 모으기
    python demo_webcam.py --collect top                # 상의를 여러 벌 이어서 찍어 학습 데이터로 모으기
    python demo_webcam.py --llm                        # 촬영이 끝나면 LLM으로 속성 추출
    python demo_webcam.py --llm-backend ollama         # 속성 추출을 이 PC의 소형 모델로
    python demo_webcam.py --db                         # 촬영이 끝나면 팀 DB에 등록
    python demo_webcam.py --no-guide                   # 안내선 없이 화면 전체에서 옷을 찾기

분류 가중치(weights/view.pt, weights/category.pt)가 없으면 해당 단계는 건너뛴다.
--llm 을 쓰려면 OPENAI_API_KEY 환경변수가, --db 를 쓰려면 .env 에 Supabase 접속 값이 있어야 한다.
.env 에 Langfuse 키가 있으면 LLM 호출 기록이 Langfuse에 남는다.
소형 모델을 쓰려면 Ollama가 실행 중이고 config.LLM_BACKENDS 에 적힌 모델이 받아져 있어야 한다.
키: 스페이스 등록 시작(끝난 뒤에는 다음 옷), r 처음으로, q 종료
"""

import argparse
import dataclasses
import math
import time
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from vision import config
from vision.dataset import next_garment
from vision.pipeline import Pipeline
from vision.session import RegistrationSession

WINDOW = "Fitmate - garment registration"
IDLE_MESSAGE = "스페이스를 누르면 등록을 시작합니다"
# OpenCV의 putText는 한글을 그리지 못해서 PIL로 그린다. 운영체제별 기본 한글 글꼴 위치.
FONT_PATHS = [
    "C:/Windows/Fonts/malgunbd.ttf",
    "C:/Windows/Fonts/malgun.ttf",
    "/System/Library/Fonts/AppleSDGothicNeo.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/nanum/NanumGothic.ttf",
]
SHORT = {"front": "앞", "back": "뒤"}
BOX_COLORS = {"holding": (40, 200, 90), "captured": (40, 200, 90), "done": (40, 200, 90),
              "wrong_view": (230, 60, 60)}


def load_font(size):
    for path in FONT_PATHS:
        if Path(path).exists():
            return ImageFont.truetype(path, size)
    return None


def to_pil(frame_bgr):
    return Image.fromarray(cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB))


def draw_overlay(frame_bgr, state, font, small_font, category=None):
    """안내 문구, 진행 상황, 탐지 박스를 프레임 위에 그린다. 종류가 정해졌으면 함께 표시한다."""
    img = to_pil(frame_bgr)
    d = ImageDraw.Draw(img, "RGBA")
    w, h = img.size

    if state.guide:
        # 안내선 바깥을 살짝 어둡게 해서 옷을 맞출 자리가 눈에 들어오게 한다
        gx1, gy1, gx2, gy2 = state.guide
        for area in ((0, 0, w, gy1), (0, gy2, w, h), (0, gy1, gx1, gy2), (gx2, gy1, w, gy2)):
            d.rectangle(area, fill=(0, 0, 0, 90))
        d.rectangle(state.guide, outline=(255, 255, 255, 230), width=max(2, w // 320))

    if state.box:
        color = BOX_COLORS.get(state.status, (255, 150, 30))
        d.rectangle(state.box, outline=color + (255,), width=max(3, w // 200))

    if state.remaining is not None and font is not None:
        # 저장까지 남은 시간을 크게 세어 준다. 언제 찍히는지 알아야 옷을 펴고 기다릴 수 있다
        count = str(max(1, math.ceil(state.remaining)))
        cx, cy = ((state.guide[0] + state.guide[2]) / 2, (state.guide[1] + state.guide[3]) / 2) \
            if state.guide else (w / 2, h / 2)
        big = font.font_variant(size=h // 4)
        d.text((cx, cy), count, font=big, fill=(255, 255, 255, 235), anchor="mm",
               stroke_width=max(2, h // 180), stroke_fill=(0, 0, 0, 200))

    bar_h = int(h * 0.19)
    d.rectangle((0, 0, w, bar_h), fill=(0, 0, 0, 170))
    progress = " ".join(("●" if v in state.captured else "○") + SHORT[v] for v in config.VIEWS)
    if font is None:
        # 한글 글꼴을 못 찾은 환경. 상태 코드만 표시하고 문구는 터미널에 출력한다
        cv2_img = cv2.cvtColor(np.asarray(img.convert("RGB")), cv2.COLOR_RGB2BGR)
        cv2.putText(cv2_img, f"{state.status} {len(state.captured)}/{len(config.VIEWS)}",
                    (20, bar_h // 2 + 10), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (255, 255, 255), 2)
        return cv2_img

    d.text((w * 0.03, bar_h * 0.10), state.message, font=font, fill="white")
    hint = f"종류: {config.KOREAN[category]}" if category else state.hint
    d.text((w * 0.03, bar_h * 0.62), hint, font=small_font, fill=(255, 210, 120))
    tw = d.textlength(progress, font=small_font)
    d.text((w * 0.97 - tw, bar_h * 0.62), progress, font=small_font, fill="white")
    return cv2.cvtColor(np.asarray(img.convert("RGB")), cv2.COLOR_RGB2BGR)


def print_attributes(attrs):
    """LLM이 돌려준 속성을 터미널에 한 줄씩 출력한다."""
    width = max(len(k) for k in attrs)
    for key, value in attrs.items():
        if key == "category" and value:
            value = config.KOREAN.get(value, value)
        if isinstance(value, list):
            value = ", ".join(value)
        print(f"  {key:<{width}}  {value}")


def run(source=0, weight_dir=config.WEIGHT_DIR, save_raw=None, save_crop=None, use_llm=False,
        use_db=False, guide=config.GUIDE_BOX, llm_backend=config.LLM_BACKEND, category_by=None,
        collect=None):
    """등록을 한 번 이상 진행하고, 마지막 세션을 돌려준다.

    collect 에 종류를 주면 학습 데이터 수집으로 동작한다. 옷 한 벌마다 data/raw 와 data/crops 아래에
    <번호>_<종류> 폴더를 새로 만들어 원본과 크롭을 남긴다.
    """
    db_client = None
    if use_db:
        # 접속 값이 빠졌으면 촬영을 다 마친 뒤가 아니라 시작할 때 알 수 있게 먼저 연결한다
        from vision import db
        try:
            db_client = db.connect()
        except Exception as e:
            raise SystemExit(f"DB에 연결할 수 없습니다: {e}")

    if use_llm:
        # 소형 모델을 쓰는 구성이면 미리 올려 둔다. Ollama가 꺼져 있는 것도 여기서 알 수 있다
        from vision import llm
        try:
            llm.warm_up(llm_backend, category_by)
        except OSError as e:
            raise SystemExit(f"소형 모델을 불러올 수 없습니다. Ollama가 켜져 있는지 확인하세요: {e}")

    cap = cv2.VideoCapture(source)
    if not cap.isOpened():
        raise SystemExit(f"카메라(또는 영상)를 열 수 없습니다: {source}")

    pipeline = Pipeline(weight_dir)
    session = RegistrationSession(pipeline, guide=guide)
    font = small_font = None
    last_message = None
    category = None   # 화면에 보여 줄 종류. 분류 모델의 답으로 시작해 LLM을 쓰면 LLM의 답으로 바뀐다
    garment = None    # 수집 중인 옷의 폴더 이름. 옷이 바뀌면 다시 정한다

    while True:
        ok, frame = cap.read()
        if not ok:
            break
        if font is None:
            font, small_font = load_font(frame.shape[0] // 17), load_font(frame.shape[0] // 26)

        saved_before = len(session.results)
        state = session.step(to_pil(frame))
        if state.status == "idle":
            # 실제 서비스에서는 화면의 등록 버튼이 하는 일을 여기서는 스페이스 키가 대신한다
            state = dataclasses.replace(state, message=IDLE_MESSAGE)

        if len(session.results) > saved_before:
            if collect:
                # 첫 장이 찍힐 때 번호를 정한다. 시작만 하고 그만둔 옷의 빈 폴더가 남지 않는다
                garment = garment or next_garment(collect)
                session.save_latest(config.RAW_DIR / garment, config.CROP_DIR / garment)
                print(f"[수집] {garment} 저장 ({len(session.results)}/{len(session.views)})")
            else:
                session.save_latest(save_raw, save_crop)

        if state.message != last_message:
            print(f"[{state.status}] {state.message}")
            last_message = state.message
        if state.status == "done" and len(session.results) > saved_before:
            summary = "저장된 방향: " + ", ".join(config.KOREAN[v] for v in state.captured)
            category = session.category
            attrs = None   # LLM이 추출한 속성. 추출에 실패하면 비어 있는 채로 등록한다
            if category:
                summary += f" / 종류: {config.KOREAN[category]}"
            print(summary)

            def show_waiting(message):
                # 응답을 기다리는 몇 초 동안 화면이 멈추므로, 멈춘 이유를 먼저 띄워 둔다
                waiting = dataclasses.replace(state, message=message)
                cv2.imshow(WINDOW, draw_overlay(frame, waiting, font, small_font, category))
                cv2.waitKey(1)

            if use_llm:
                show_waiting("속성을 추출하는 중입니다")
                from vision.llm import analyze_garment, category_source
                try:
                    began = time.perf_counter()
                    attrs = analyze_garment(session.results, llm_backend, category_by,
                                            session.apply_views if config.LLM_CHECK_VIEWS else None)
                    model = config.LLM_BACKENDS[llm_backend]["model"]
                    print(f"[llm] {model} / {time.perf_counter() - began:.1f}초")
                    if attrs is None:
                        print("[llm] 같은 면이 두 번 찍혀 한 면을 다시 찍습니다")
                    else:
                        print_attributes(attrs)
                        print(f"  (종류를 정한 쪽: {category_source(llm_backend, category_by)}"
                              f" / 분류 모델의 답: {config.KOREAN.get(session.category, '없음')})")
                        category = attrs["category"]
                except Exception as e:
                    print(f"[llm] 속성 추출 실패: {e}")

            if use_db and session.done:
                show_waiting("DB에 등록하는 중입니다")
                try:
                    row = db.register_garment(session.results, client=db_client, category=category,
                                              attributes=attrs,
                                              model=config.LLM_BACKENDS[llm_backend]["model"])
                    print(f"[db] 등록 완료: {row['name']} (id {row['id']})")
                except Exception as e:
                    print(f"[db] 등록 실패: {e}")

        if not session.done:
            category = None
        cv2.imshow(WINDOW, draw_overlay(frame, state, font, small_font, category))
        key = cv2.waitKey(1) & 0xFF
        if key == ord("q"):
            break
        if key == ord("r"):
            session, garment = RegistrationSession(pipeline, guide=guide), None
        if key == ord(" "):
            if session.done:
                session, garment = RegistrationSession(pipeline, guide=guide), None
            if not session.started:
                session.start()

    cap.release()
    cv2.destroyAllWindows()
    if use_llm:
        from vision import llm
        llm.flush()
    return session


def main():
    p = argparse.ArgumentParser(description="웹캠으로 옷 등록 흐름 확인")
    p.add_argument("--source", default="0", help="카메라 번호 또는 영상 파일 경로")
    p.add_argument("--weights", default=str(config.WEIGHT_DIR))
    p.add_argument("--save-raw", default=None,
                   help="저장된 원본 프레임을 <폴더>/<방향>/ 아래에 남긴다. 예) data/raw/01_top")
    p.add_argument("--save-crop", default=None, help="크롭된 이미지를 <폴더>/<방향>/ 아래에 남긴다")
    p.add_argument("--collect", choices=config.CATEGORIES, default=None,
                   help="학습 데이터 수집. 옷마다 data/raw, data/crops 아래에 <번호>_<종류> 폴더를 새로 만들어 "
                        "원본과 크롭을 남긴다. 스페이스로 다음 옷으로 넘어간다")
    p.add_argument("--llm", action="store_true", help="촬영이 끝나면 LLM으로 속성을 추출한다")
    p.add_argument("--llm-backend", choices=list(config.LLM_BACKENDS), default=None,
                   help="속성 추출에 쓸 LLM. 주면 --llm 도 켜진다 (기본: config.LLM_BACKEND)")
    p.add_argument("--category", choices=list(config.CATEGORY_SOURCES), default=None,
                   help="종류(상의/하의/외투)를 정하는 쪽. 속성 추출은 그대로다. 주면 --llm 도 켜진다 "
                        "(기본: 속성을 추출하는 LLM이 함께 정한다)")
    p.add_argument("--db", action="store_true", help="촬영이 끝나면 팀 DB에 등록한다")
    p.add_argument("--no-guide", action="store_true", help="안내선 없이 화면 전체에서 옷을 찾는다")
    args = p.parse_args()

    source = int(args.source) if args.source.isdigit() else args.source
    run(source, args.weights, args.save_raw, args.save_crop,
        use_llm=args.llm or args.llm_backend is not None or args.category is not None, use_db=args.db,
        guide=None if args.no_guide else config.GUIDE_BOX,
        llm_backend=args.llm_backend or config.LLM_BACKEND, category_by=args.category,
        collect=args.collect)


if __name__ == "__main__":
    main()
