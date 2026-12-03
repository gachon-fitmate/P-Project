"""등록이 끝난 옷을 팀 DB(Supabase)에 저장한다.

앞면 크롭 이미지를 저장소에 올리고 clothes 표에 한 줄을 추가한다.
색, 무늬 같은 속성은 여기서 채우지 않는다. DB 쪽 분석 단계가 저장된 이미지를 읽어 채운다.

접속 값은 환경변수나 vision_model1/.env 에서 읽는다.

    SUPABASE_URL      프로젝트 주소
    SUPABASE_KEY      서버용 키. 표와 저장소에 쓸 수 있어야 한다
    IMPORT_USER_ID    옷 주인으로 기록할 사용자 UUID

    client = connect()
    row = register_garment(session.results, client=client)
"""

import hashlib
import io
import os
import time
from uuid import NAMESPACE_URL, UUID, uuid5

from . import config
from .pipeline import merge_category

TABLE = "clothes"
BUCKET = "clothes-images"
MAX_BYTES = 6 * 1024 * 1024   # 버킷에 걸려 있는 파일 크기 제한


def _setting(name):
    from dotenv import load_dotenv

    # 이미 잡혀 있는 환경변수가 .env 보다 우선한다
    load_dotenv(config.ROOT / ".env", override=False)
    value = os.getenv(name, "").strip()
    if not value:
        raise RuntimeError(f"{name} 값이 없습니다. vision_model1/.env 를 확인하세요.")
    return value


def connect():
    """Supabase 클라이언트를 만든다. 값이 빠져 있으면 여기서 바로 알 수 있다."""
    from supabase import create_client

    client = create_client(_setting("SUPABASE_URL"), _setting("SUPABASE_KEY"))
    _setting("IMPORT_USER_ID")
    return client


def front_image(results):
    """DB에는 옷 한 벌당 사진이 한 장만 들어간다. 앞면을 쓰고, 없으면 첫 장을 쓴다."""
    for r in results:
        if r.view == "front":
            return r.image
    return results[0].image


def _to_png(image):
    """DB의 기존 사진과 같은 PNG로 저장한다. 손실이 없어 배경을 지운 경계가 그대로 남는다."""
    buf = io.BytesIO()
    image.convert("RGB").save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def build_record(payload, size, category, name, user_id):
    """clothes 표에 넣을 한 줄을 만든다.

    id와 저장 경로는 폴더 단위로 옷을 올리는 기존 등록 스크립트와 같은 규칙으로 만든다.
    저장 경로의 첫 폴더가 사용자 ID여야 본인 사진만 읽도록 한 저장소 정책에 맞는다.
    """
    source_path = f"registered/{name}.png"
    item_id = str(uuid5(NAMESPACE_URL, f"ai-closet:{user_id}:{source_path}"))
    digest = hashlib.sha256(payload).hexdigest()
    return {
        "id": item_id,
        "user_id": user_id,
        "name": name,
        "category": category,
        "source_path": source_path,
        "image_bucket": BUCKET,
        "image_path": f"{user_id}/{item_id}/{digest}.png",
        "image_sha256": digest,
        "image_mime_type": "image/png",
        "image_width": size[0],
        "image_height": size[1],
    }


def register_garment(results, name=None, client=None, user_id=None, category=None):
    """옷 한 벌의 처리 결과를 DB에 등록하고, 저장한 한 줄을 돌려준다.

    name 을 주지 않으면 '<종류>-<등록 시각>' 으로 붙인다. 같은 이름으로 다시 등록할 수는 없다.
    category 를 주지 않으면 분류 모델의 결과를 쓴다. LLM이 정한 종류로 등록할 때 넘긴다.
    """
    category = category or merge_category(results)
    if category not in config.CATEGORIES:
        # 표의 category 칸은 비워 둘 수 없다
        raise ValueError("옷의 종류가 정해지지 않아 등록할 수 없습니다. "
                         "weights/category.pt 를 두거나 --llm 으로 종류를 정해야 합니다.")

    image = front_image(results)
    payload = _to_png(image)
    if len(payload) > MAX_BYTES:
        raise ValueError("이미지가 6MB를 넘어 저장소에 올릴 수 없습니다.")

    client = client or connect()
    user_id = str(UUID(user_id or _setting("IMPORT_USER_ID")))
    name = name or f"{category}-{time.strftime('%Y%m%d-%H%M%S')}"
    record = build_record(payload, image.size, category, name, user_id)

    # 사진을 먼저 올린다. 표에 줄이 있는데 사진이 없으면 분석 단계가 실패하기 때문이다
    client.storage.from_(BUCKET).upload(
        path=record["image_path"], file=payload,
        file_options={"content-type": record["image_mime_type"]},
    )
    client.table(TABLE).insert(record).execute()
    return record
