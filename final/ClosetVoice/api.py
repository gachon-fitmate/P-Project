"""음성 옷장의 API: 옷장 서버(DataBase/ui.py)를 고치지 않고 이 화면에 필요한 것만 얹는다.
  GET  /api/clothes    원래와 같고 옷 종류(clothing_type)가 더 있다
  GET  /api/weather    지금 서울 날씨 (홈 화면)
  POST /api/outfit     원래 추천(완성된 코디, 다시 받기, 옷 빼기). 방금 등록한 옷도 찾히게 먼저 검색 목록에 넣는다 (태블릿 화면)
  POST /api/picks      종류별 상위 3벌 (picks.py)
  POST /api/assistant  비서: 말한 문장 → 대답과 화면이 할 일 (assistant.py)
  POST /closets        새 사용자(빈 옷장)를 만들어 {"id"} 를 준다. web/gate.js 만 부르고 바깥에는 이어 주지 않는다
누구의 옷장인지는 gate.js 가 확인해서 적은 X-Closet 을 따른다. 없으면 .env 의 IMPORT_USER_ID.
저장소 맨 위에서 uv run --locked python -m ClosetVoice.api (보통은 run.py 가 켠다)"""

import json
import logging
import threading
import time
from contextvars import ContextVar
from urllib.parse import urlsplit
from uuid import UUID, uuid4

from ClosetVoice import assistant, picks
from DataBase import ui
from DataBase.Scripts.clients import get_supabase_client
from Recommendation.graph import recommend as team_recommend

CLOSET = ContextVar("closet", default=None)  # 요청마다 스레드가 달라 서로 섞이지 않는다
main_user = ui.get_wardrobe_user
NEW_PER_HOUR = 20  # 앱이 잘못 되풀이해도 팀 DB 에 사용자가 끝없이 생기지 않게
_made, _making = [], threading.Lock()
_route = threading.local()  # 요청마다 스레드가 따로라서, 지금 요청이 /api/picks 인지 여기에 적는다


def outfit(user, request, on_progress=None):
    """원래 추천. 등록 화면으로 방금 넣은 옷은 아직 검색 목록에 없으므로 먼저 넣는다."""
    try:
        picks.index_new(str(user.id))
    except Exception:  # 새 옷만 빠질 뿐 이미 들어 있는 옷으로는 추천할 수 있다
        logging.exception("새 옷을 검색 목록에 넣지 못했습니다")
    return team_recommend(user, request, on_progress=on_progress)


def recommend(user, request, on_progress=None):
    if getattr(_route, "picks", False):
        return picks.recommend(user, request, on_progress or (lambda event: None))
    return outfit(user, request, on_progress)


def get_wardrobe_user():
    return ui.WardrobeUser(id=CLOSET.get()) if CLOSET.get() else main_user()


def new_closet():
    """로그인할 수 없는(비밀번호 없는) 사용자 하나. 옷은 이 id 로 저장된다"""
    with _making:
        _made[:] = [t for t in _made if time.monotonic() - t < 3600]
        if len(_made) >= NEW_PER_HOUR:
            raise RuntimeError(f"한 시간에 {NEW_PER_HOUR}개까지만 만듭니다")
        _made.append(time.monotonic())
    user = {
        "email": f"closet-{uuid4().hex}@fitmate.invalid",
        "email_confirm": True,
        "app_metadata": {"made_by": "ClosetVoice"},
    }
    return get_supabase_client().auth.admin.create_user(user).user.id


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
    def _validate_access(self, *, check_origin=False):  # 모든 주소가 맨 먼저 부른다
        closet = self.headers.get("X-Closet")
        CLOSET.set(UUID(closet) if closet else None)
        return super()._validate_access(check_origin=check_origin)

    def do_GET(self):
        if urlsplit(self.path).path != "/api/weather":
            return super().do_GET()
        if self._validate_access():
            now = assistant.weather_now()
            body = now.model_dump_json() if now else '{"error": "날씨를 받지 못했습니다."}'
            self._send(200 if now else 502, body.encode(), "application/json; charset=utf-8")

    def do_POST(self):
        path = urlsplit(self.path).path
        if path == "/api/assistant":
            if self._validate_access(check_origin=True):
                self._assistant()
        elif path == "/api/outfit":
            super().do_POST()
        elif path == "/api/picks":  # 검사·진행 상황·오류 처리는 /api/outfit 것을 그대로 쓴다
            self.path, _route.picks = "/api/outfit", True
            try:
                super().do_POST()
            finally:
                _route.picks = False
        elif path == "/closets":
            if self._validate_access(check_origin=True):
                self._new_closet()
        else:
            self._send(404, b"Not found", "text/plain")

    def _new_closet(self):
        try:
            status, result = 200, {"id": new_closet()}
        except Exception:
            logging.exception("옷장 만들기 실패")
            status, result = 502, {"error": "새 옷장을 만들지 못했습니다."}
        self._send(status, json.dumps(result).encode(), "application/json; charset=utf-8")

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
ui.WardrobeHandler, ui.recommend, ui.load_clothes = Handler, recommend, load_clothes
ui.get_wardrobe_user = get_wardrobe_user

if __name__ == "__main__":
    threading.Thread(target=assistant.keep_weather, daemon=True).start()
    ui.main()
