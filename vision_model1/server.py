"""태블릿 등록 화면을 위한 웹 서버.

이 PC에서 실행해 두면 태블릿 브라우저가 접속해 카메라 영상을 보내고, 서버는 프레임마다
RegistrationSession 으로 판정한 결과를 돌려준다. 화면(web/index.html)은 받은 결과를 그리기만
하므로 판정 규칙은 웹캠 버전(demo_webcam.py)과 같다.

    python server.py                       # 실행하면 태블릿에서 열 주소가 출력된다
    python server.py --llm --db            # 촬영이 끝나면 속성 추출과 팀 DB 등록까지
    python server.py --save-raw data/raw/01_top --save-crop out/

이 PC와 태블릿은 같은 네트워크(예: 휴대폰 핫스팟)에 연결되어 있어야 한다.
브라우저는 https 로 연 화면에서만 카메라를 허용하므로 처음 실행할 때 자체 서명 인증서를 만든다.
태블릿에서 처음 접속하면 경고가 한 번 뜨는데 '고급 → 계속'으로 넘어가면 된다.
"""

import argparse
import asyncio
import base64
import datetime
import io
import ipaddress
import json
import socket
import time
from functools import partial
from pathlib import Path

import uvicorn
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from PIL import Image
from starlette.concurrency import run_in_threadpool
from vision import config
from vision.session import RegistrationSession

ROOT = Path(__file__).parent
WEB_DIR = ROOT / "web"
CERT_DIR = ROOT / "certs"

# 화면에 보여 줄 속성 이름
ATTRIBUTE_LABELS = {
    "clothing_type": "세부 종류", "colors": "색", "pattern": "무늬", "sleeve_length": "소매",
    "garment_length": "길이", "description": "설명",
}


def local_ip():
    """같은 네트워크의 다른 기기가 이 PC에 접속할 때 쓰는 주소."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("8.8.8.8", 80))   # 실제로 보내지는 않는다. 바깥으로 나가는 쪽 주소만 알아낸다
            return s.getsockname()[0]
        except OSError:
            return "127.0.0.1"


def ensure_cert(ip):
    """https 에 쓸 자체 서명 인증서를 준비한다. 이미 있으면 그대로 쓴다."""
    cert_file, key_file = CERT_DIR / "cert.pem", CERT_DIR / "key.pem"
    if cert_file.exists() and key_file.exists():
        return cert_file, key_file

    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Fitmate")])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name).issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=365))
        .add_extension(x509.SubjectAlternativeName([
            x509.DNSName("localhost"), x509.IPAddress(ipaddress.ip_address(ip)),
        ]), critical=False)
        .sign(key, hashes.SHA256())
    )
    CERT_DIR.mkdir(exist_ok=True)
    cert_file.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_file.write_bytes(key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL,
        serialization.NoEncryption()))
    return cert_file, key_file


def thumbnail(image, side=360):
    """결과 화면에 보여 줄 작은 사진. 파일을 따로 두지 않도록 data URL 로 만들어 보낸다."""
    small = image.copy()
    small.thumbnail((side, side))
    buf = io.BytesIO()
    small.save(buf, "PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def state_message(state, size, session):
    """판정 결과를 화면으로 보낼 형태로 바꾼다. 좌표는 화면 크기와 무관하게 쓰도록 0~1 비율로 보낸다."""
    w, h = size

    def ratio(box):
        return None if box is None else [box[0] / w, box[1] / h, box[2] / w, box[3] / h]

    return {
        "type": "state", "status": state.status, "message": state.message, "hint": state.hint,
        "target": state.target, "captured": list(state.captured),
        "guide": ratio(state.guide), "box": ratio(state.box), "remaining": state.remaining,
        "category": config.KOREAN.get(session.category),
    }


def create_app(pipeline, guide=config.GUIDE_BOX, use_llm=False, llm_backend=config.LLM_BACKEND, category_by=None,
               db_client=None, save_raw=None, save_crop=None):
    app = FastAPI()
    lock = asyncio.Lock()   # 모델이 하나라 프레임은 한 번에 하나씩 처리한다

    @app.get("/")
    def index():
        return FileResponse(WEB_DIR / "index.html", headers={"Cache-Control": "no-store"})

    def on_views(session, seen):
        """LLM이 읽은 사진별 방향으로 세션을 바로잡고, 무슨 일이 있었는지 남긴다."""
        outcome = session.apply_views(seen)
        if outcome != "ok":
            print("[llm] " + {"swapped": "앞뒤가 바뀌어 찍혀 순서를 바로잡았습니다",
                              "retake": "같은 면이 두 번 찍혀 한 면을 다시 찍습니다"}[outcome])
        return outcome

    async def finish(sock, session):
        """촬영이 끝난 뒤의 처리. 오래 걸리는 단계는 시작하기 전에 화면에 진행 문구를 먼저 보낸다.

        같은 면이 두 번 찍혀 다시 찍어야 하면 False 를 돌려준다.
        """
        result = {"type": "result", "category": config.KOREAN.get(session.category),
                  "attributes": [], "registered": None, "errors": []}
        print("저장된 방향: " + ", ".join(config.KOREAN[r.view] for r in session.results)
              + (f" / 종류: {result['category']}" if result["category"] else ""))
        category = session.category   # 분류 모델의 답. LLM을 쓰면 LLM의 답으로 바꾼다
        attrs = None                  # LLM이 추출한 속성. 추출에 실패하면 비어 있는 채로 등록한다

        if use_llm:
            from vision.llm import analyze_garment, category_source
            await sock.send_json({"type": "busy", "message": "속성을 추출하는 중입니다"})
            try:
                began = time.perf_counter()
                attrs = await run_in_threadpool(analyze_garment, session.results, llm_backend, category_by,
                                                partial(on_views, session) if config.LLM_CHECK_VIEWS else None)
                if attrs is None:
                    return False
                print(f"[llm] {config.LLM_BACKENDS[llm_backend]['model']} / {time.perf_counter() - began:.1f}초")
                category = attrs["category"]
                result["category"] = config.KOREAN[category]
                print(f"[llm] 종류: {result['category']} (정한 쪽: {category_source(llm_backend, category_by)}"
                      f" / 분류 모델의 답: {config.KOREAN.get(session.category, '없음')})")
                result["attributes"] = [[key, label, attrs[key]]
                                        for key, label in ATTRIBUTE_LABELS.items() if attrs.get(key)]
            except Exception as e:
                print(f"[llm] 속성 추출 실패: {e}")
                result["errors"].append("속성을 추출하지 못했습니다")

        if db_client is not None:
            from vision.db import register_garment
            await sock.send_json({"type": "busy", "message": "옷장에 등록하는 중입니다"})
            try:
                row = await run_in_threadpool(register_garment, session.results,
                                              client=db_client, category=category, attributes=attrs,
                                              model=config.LLM_BACKENDS[llm_backend]["model"])
                print(f"[db] 등록 완료: {row['name']} (id {row['id']})")
                result["registered"] = row["name"]
            except Exception as e:
                print(f"[db] 등록 실패: {e}")
                result["errors"].append("옷장에 등록하지 못했습니다. 옷장에 넣기 전에 다시 등록해 주세요")

        # 사진은 LLM이 앞뒤를 바로잡은 뒤의 순서로 보낸다
        result["photos"] = [[config.KOREAN[r.view], thumbnail(r.image)] for r in session.results]
        await sock.send_json(result)
        return True

    @app.websocket("/ws")
    async def ws(sock: WebSocket):
        """화면 하나와의 연결. 사진(바이너리)이 오면 판정 결과를, 명령(텍스트)이 오면 그 처리를 한다."""
        await sock.accept()
        await sock.send_json({"type": "hello",
                              "views": [[v, config.KOREAN[v]] for v in config.VIEWS]})
        session = RegistrationSession(pipeline, guide=guide)
        finished = False
        last_message = None
        try:
            while True:
                packet = await sock.receive()
                if packet["type"] == "websocket.disconnect":
                    break

                if packet.get("text") is not None:
                    command = json.loads(packet["text"]).get("type")
                    if command in ("start", "reset"):
                        # 등록 한 번에 세션 하나. 다음 옷은 새 세션으로 시작한다
                        session, finished = RegistrationSession(pipeline, guide=guide), False
                        if command == "start":
                            session.start()
                    continue

                frame = Image.open(io.BytesIO(packet["bytes"])).convert("RGB")
                saved_before = len(session.results)
                async with lock:
                    state = await run_in_threadpool(session.step, frame)
                if len(session.results) > saved_before:
                    session.save_latest(save_raw, save_crop)
                if state.message != last_message:
                    print(f"[{state.status}] {state.message}")
                    last_message = state.message

                await sock.send_json(state_message(state, frame.size, session))
                if session.done and not finished:
                    finished = await finish(sock, session)
        except WebSocketDisconnect:
            pass

    return app


def main():
    p = argparse.ArgumentParser(description="태블릿 등록 화면을 위한 웹 서버")
    p.add_argument("--port", type=int, default=8443)
    p.add_argument("--weights", default=str(config.WEIGHT_DIR))
    p.add_argument("--save-raw", default=None,
                   help="저장된 원본 프레임을 <폴더>/<방향>/ 아래에 남긴다. 예) data/raw/01_top")
    p.add_argument("--save-crop", default=None, help="크롭된 이미지를 <폴더>/<방향>/ 아래에 남긴다")
    p.add_argument("--llm", action="store_true", help="촬영이 끝나면 LLM으로 속성을 추출한다")
    p.add_argument("--llm-backend", choices=list(config.LLM_BACKENDS), default=None,
                   help="속성 추출에 쓸 LLM. 주면 --llm 도 켜진다 (기본: config.LLM_BACKEND)")
    p.add_argument("--category", choices=list(config.CATEGORY_SOURCES), default=None,
                   help="종류(상의/하의/외투)를 정하는 쪽. 속성 추출은 그대로다. 주면 --llm 도 켜진다 "
                        "(기본: 속성을 추출하는 LLM이 함께 정한다)")
    p.add_argument("--db", action="store_true", help="촬영이 끝나면 팀 DB에 등록한다")
    p.add_argument("--no-guide", action="store_true", help="안내선 없이 화면 전체에서 옷을 찾는다")
    args = p.parse_args()

    db_client = None
    if args.db:
        # 접속 값이 빠졌으면 촬영을 다 마친 뒤가 아니라 시작할 때 알 수 있게 먼저 연결한다
        from vision import db
        try:
            db_client = db.connect()
        except Exception as e:
            raise SystemExit(f"DB에 연결할 수 없습니다: {e}")

    from vision.pipeline import Pipeline

    use_llm = args.llm or args.llm_backend is not None or args.category is not None
    if use_llm:
        # 소형 모델을 쓰는 구성이면 미리 올려 둔다. Ollama가 꺼져 있는 것도 여기서 알 수 있다
        from vision import llm
        try:
            llm.warm_up(args.llm_backend or config.LLM_BACKEND, args.category)
        except OSError as e:
            raise SystemExit(f"소형 모델을 불러올 수 없습니다. Ollama가 켜져 있는지 확인하세요: {e}")

    app = create_app(
        Pipeline(args.weights), guide=None if args.no_guide else config.GUIDE_BOX,
        use_llm=use_llm, llm_backend=args.llm_backend or config.LLM_BACKEND, category_by=args.category,
        db_client=db_client, save_raw=args.save_raw, save_crop=args.save_crop,
    )

    ip = local_ip()
    cert_file, key_file = ensure_cert(ip)
    print(f"태블릿에서 열 주소: https://{ip}:{args.port}")
    print("끝내려면 Ctrl+C")
    try:
        uvicorn.run(app, host="0.0.0.0", port=args.port, log_level="warning",
                    ssl_certfile=str(cert_file), ssl_keyfile=str(key_file))
    finally:
        if use_llm:
            from vision import llm
            llm.flush()


if __name__ == "__main__":
    main()
