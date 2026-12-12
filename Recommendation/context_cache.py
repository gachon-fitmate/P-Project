"""'다른 코디 추천받기'에서 다시 쓸 앞 단계 결과를 서버 메모리에 잠깐 보관한다.

다시 받기는 요청 문장·지역·고른 옷이 같을 때만 할 수 있으므로 요청 검토(날짜·시간대),
날씨, 의도 분석 결과가 바뀌지 않는다. 첫 추천이 끝나면 이 값을 보관하고 응답에는
열쇠(context_id)만 담는다. 다시 받기 요청이 열쇠를 보내면 같은 조건일 때만 꺼내 준다.

브라우저가 값을 직접 들고 다니지 않으므로 조작된 날씨나 의도 문장이 LLM에 들어가지 않는다.
서버를 다시 시작하거나 30분이 지나면 사라지며, 그때는 처음부터 다시 실행한다.
"""

import threading
import time
from collections import OrderedDict
from uuid import uuid4

TTL_SECONDS = 30 * 60
MAX_ENTRIES = 200

_lock = threading.Lock()
# context_id → (만료 시각, 조건 키, 값)
_entries: "OrderedDict[str, tuple[float, tuple, dict]]" = OrderedDict()


def context_key(user_id, query: str, location: str | None, selected_ids) -> tuple:
    """보관한 값을 다시 써도 되는 조건. 하나라도 다르면 다시 쓰지 않는다."""
    return (str(user_id), query, location, tuple(str(item_id) for item_id in selected_ids))


def store(key: tuple, values: dict) -> str:
    """값을 보관하고 열쇠를 돌려준다. 가장 오래된 것부터 지워 MAX_ENTRIES개를 넘지 않는다."""
    context_id = uuid4().hex
    with _lock:
        _entries[context_id] = (time.monotonic() + TTL_SECONDS, key, dict(values))
        while len(_entries) > MAX_ENTRIES:
            _entries.popitem(last=False)
    return context_id


def load(context_id: str | None, key: tuple) -> dict | None:
    """열쇠가 있고, 만료되지 않았고, 조건이 같을 때만 보관한 값을 돌려준다."""
    if not context_id:
        return None
    with _lock:
        entry = _entries.get(context_id)
        if entry is None:
            return None
        expires, stored_key, values = entry
        if expires <= time.monotonic():
            del _entries[context_id]
            return None
    return dict(values) if stored_key == key else None


def clear() -> None:
    """보관한 값을 모두 지운다(테스트용)."""
    with _lock:
        _entries.clear()
