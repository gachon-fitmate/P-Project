"""음성 옷장의 API: 옷장 서버(DataBase/ui.py)를 고치지 않고 이 화면에 필요한 것만 얹는다.
  GET  /api/clothes    원래와 같고 옷 종류(clothing_type)가 더 있다
  POST /api/picks      종류별 상위 3벌 (picks.py)
  POST /api/assistant  비서: 말한 문장 → 대답과 화면이 할 일 (assistant.py)
저장소 맨 위에서 uv run --locked python -m ClosetVoice.api (보통은 run.py 가 켠다)"""

import json
import logging
import threading
from urllib.parse import urlsplit

from ClosetVoice import assistant, picks
from DataBase import ui
from DataBase.Scripts.clients import get_supabase_client


def load_clothes():
    clothes, photos = (
        [],
        {},
    )  # 버킷 → {경로: 옷}. 한 벌씩 주소를 받으면 31벌에 10초 걸려 한 번에 받는다
    keys = ("id", "name", "category", "color", "material", "storage_location")
    for row in assistant.wardrobe(str(ui.get_wardrobe_user().id)):
        item = {key: row.get(key) for key in keys} | {"photo_url": None}
        item["clothing_type"] = (row.get("attributes") or {}).get("clothing_type")
        if row.get("image_bucket") and row.get("image_path"):
            photos.setdefault(row["image_bucket"], {})[row["image_path"]] = item
        clothes.append(item)
    for bucket, items in photos.items():
        try:
            signed = get_supabase_client().storage.from_(bucket).create_signed_urls([*items], 600)
            for one in signed:
                if not one["error"]:
                    items[one["path"]]["photo_url"] = one["signedURL"]
        except Exception:
            logging.warning("사진 URL 생성 실패: %s", bucket, exc_info=True)
    return clothes


class Handler(ui.WardrobeHandler):
    def do_POST(self):
        path = urlsplit(self.path).path
        if path == "/api/assistant":
            if self._validate_access(check_origin=True):
                self._assistant()
        elif path == "/api/picks":  # 검사·진행 상황·오류 처리는 /api/outfit 것을 그대로 쓴다
            self.path = "/api/outfit"
            super().do_POST()
        else:
            self._send(404, b"Not found", "text/plain")

    def _assistant(self):
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 65536:
                raise ValueError
            request = assistant.AssistantRequest.model_validate_json(self.rfile.read(length))
        except ValueError:
            status, result = 400, {"error": "요청 형식이 올바르지 않습니다."}
        else:
            try:
                status, result = 200, assistant.reply(ui.get_wardrobe_user(), request)
            except Exception:
                logging.exception("비서 응답 실패")
                status, result = 502, {"error": "비서를 사용할 수 없습니다."}
        body = json.dumps(result, ensure_ascii=False).encode()
        self._send(status, body, "application/json; charset=utf-8")


# 이 프로그램 안에서만 바꿔 끼운다. 원래 서버(python -m DataBase.ui)에는 영향이 없다
ui.WardrobeHandler, ui.recommend, ui.load_clothes = Handler, picks.recommend, load_clothes

if __name__ == "__main__":
    threading.Thread(target=assistant.keep_weather, daemon=True).start()
    ui.main()
