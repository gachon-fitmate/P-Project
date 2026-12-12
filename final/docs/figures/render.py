"""README 그림을 다시 만든다: 이 폴더의 *.html 을 Edge 로 찍어 PNG 로 저장한다(2배 해상도, 아래 빈 곳은 잘라 냄).
    final\\.venv_cam\\Scripts\\python docs\\figures\\render.py            (final 폴더에서)
글꼴은 ClosetVoice/web/node_modules 의 Pretendard(setup.ps1 이 설치). 없으면 Noto Sans KR·맑은 고딕으로 그린다."""
import subprocess, tempfile
from pathlib import Path
from PIL import Image, ImageChops

HERE = Path(__file__).resolve().parent
FINAL = HERE.parent.parent
OUT = {"pipeline": FINAL / "vision_model1/docs/pipeline.png"}  # 나머지는 docs/<이름>.png
EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"

for page in sorted(HERE.glob("*.html")):
    out = OUT.get(page.stem, FINAL / "docs" / f"{page.stem}.png")
    width = 900 if page.stem == "architecture" else 540
    with tempfile.TemporaryDirectory() as tmp:
        shot = Path(tmp) / "shot.png"
        subprocess.run([EDGE, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--force-device-scale-factor=2",
                        f"--window-size={width},4000", f"--user-data-dir={tmp}", f"--screenshot={shot}", page.as_uri()],
                       check=True, capture_output=True, timeout=60)
        img = Image.open(shot).convert("RGB")
    box = ImageChops.difference(img, Image.new("RGB", img.size, "white")).getbbox()
    img.crop((0, 0, img.width, min(img.height, box[3] + 48))).save(out, optimize=True)
    print(out.relative_to(FINAL), img.width, "x", min(img.height, box[3] + 48))
