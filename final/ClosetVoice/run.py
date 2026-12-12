"""Fitmate 서비스를 한 번에 켠다. Ctrl+C 로 모두 끈다. 하나가 죽으면 그것만 다시 켠다.
  옷장·추천·비서 API (api.py, 8501, 이 PC 안에서만)
  등록·LED·미등록 옷 (hub.py, 8502, 이 PC 안에서만)
  사이트 (web/, --port, https, key 필요)
  문 카메라 판정 (ClosetCam/live.py, --pi 를 줄 때만)

python ClosetVoice/run.py --key-file <key 파일> [--port 8000] [--pi "http://fitmate-pi.local:8090/stream?key=..."]
처음 한 번: uv sync --locked / cd ClosetVoice/web && npm ci / 등록 서버용 파이썬에 vision_model1/requirements.txt"""

import argparse
import os
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
HUB_NEEDS = ("SUPABASE_URL", "SUPABASE_KEY", "IMPORT_USER_ID", "OPENAI_API_KEY")


def settings(path):
    """.env 의 KEY=값. 값은 출력하지 않는다"""
    lines = path.read_text(encoding="utf-8").splitlines()
    pairs = [x.split("=", 1) for x in lines if "=" in x and not x.lstrip().startswith("#")]
    return {k.strip(): v.strip().strip("\"'") for k, v in pairs}


def main():
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--port", type=int, default=5173)
    ap.add_argument(
        "--key-file", type=Path, help="사이트 key 가 든 파일. 없으면 VOICE_KEY 환경변수"
    )
    ap.add_argument("--env-file", type=Path, default=ROOT / ".env")
    ap.add_argument("--vision", type=Path, default=ROOT / "vision_model1")
    ap.add_argument("--closetcam", type=Path, default=ROOT / "ClosetCam")
    ap.add_argument(
        "--hub-python", default=sys.executable, help="등록 서버(torch 등)를 돌릴 파이썬"
    )
    ap.add_argument("--chroma", type=Path, help="검색 데이터 폴더. 없으면 .env 의 CHROMA_PATH")
    ap.add_argument("--pi", help="파이 문 카메라 주소: 주면 입출고 판정(live.py)도 켠다")
    ap.add_argument("--no-db", action="store_true", help="시험용: 등록해도 팀 DB 에 쓰지 않는다")
    ap.add_argument(
        "--demo", type=Path, help="시연 버튼을 보인다: 문 카메라 사진 폴더(종류_색.jpg)"
    )
    a = ap.parse_args()
    key = a.key_file.read_text().strip() if a.key_file else os.getenv("VOICE_KEY", "")
    if not key:
        ap.error("--key-file 이나 VOICE_KEY 가 필요합니다")

    team = settings(a.env_file)
    base = {**os.environ, "PYTHONUTF8": "1", "PYTHONUNBUFFERED": "1"}
    api = {
        **base,
        **team,
        "LANGFUSE_TRACING_ENABLED": os.getenv("LANGFUSE_TRACING_ENABLED", "true"),
    }
    if a.chroma:
        api["CHROMA_PATH"] = str(a.chroma.resolve())
    api_python = ROOT / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    hub = {**base, **{k: team[k] for k in HUB_NEEDS if k in team}, "VOICE_KEY": key}
    if a.demo:
        hub["FITMATE_DEMO"] = str(a.demo.resolve())
    hub_args = [HERE / "hub.py", a.vision.resolve(), a.closetcam.resolve(), 8502, "--llm"]
    vite = ["node", "node_modules/vite/bin/vite.js"]
    site = ["preview", "--host", "0.0.0.0", "--mode", "tablet", "--port", a.port]
    jobs = {
        "추천 API": ([api_python, "-m", "ClosetVoice.api"], ROOT, api),
        "등록": ([a.hub_python, *hub_args, *([] if a.no_db else ["--db"])], a.vision, hub),
        "사이트": ([*vite, *site], HERE / "web", {**base, "VOICE_KEY": key}),
    }
    if a.pi:
        pi = urlsplit(a.pi)  # 문 스위치는 같은 파이의 8091 (pi_stream.py)
        hub["PI_DOOR"] = f"ws://{pi.hostname}:8091/live?{pi.query}&only=door&now=1"
        live = [a.hub_python, "live.py", "--url", a.pi, "--side", "right", "--no-window"]
        jobs["문 카메라"] = (
            live,
            a.closetcam,
            {**base, **({"FITMATE_NO_DB": "1"} if a.no_db else {})},
        )

    subprocess.run([*vite, "build"], cwd=HERE / "web", check=True)
    running = {}
    try:
        while True:
            for name, (command, folder, env) in jobs.items():
                p = running.get(name)
                if p is None or p.poll() is not None:
                    print(
                        f"{time.strftime('%H:%M:%S')} {name} "
                        + ("켬" if p is None else f"다시 켬 (종료 코드 {p.returncode})"),
                        flush=True,
                    )
                    running[name] = subprocess.Popen([str(x) for x in command], cwd=folder, env=env)
            time.sleep(3)
    except KeyboardInterrupt:
        pass
    finally:
        for p in running.values():
            p.terminate()


if __name__ == "__main__":
    main()
