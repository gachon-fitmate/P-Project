"""추천 흐름의 외부 호출 타임아웃(초).

LangGraph RetryPolicy에는 요청 전체 시간 상한이 없으므로 호출마다 타임아웃을 두어
최악의 응답 시간을 제한한다. 최악의 시간 계산은 Recommendation/이메일_발송_구현_단계.md
3단계를 참고한다.
"""

# OpenAI SDK 재시도 횟수(SDK 기본값). 연결 오류·타임아웃·408·409·429·5xx를
# Retry-After를 따르며 재시도한다. LangGraph는 OpenAI 일시적 오류를 다시 시도하지 않는다.
OPENAI_MAX_RETRIES = 2

# LLM 호출은 출력 길이(max_output_tokens)에 맞춰 정한다.
OPENAI_TIMEOUT_REVIEW = 15.0  # review_request_intent, 출력 200 토큰
OPENAI_TIMEOUT_INTENT = 20.0  # analyze_intent, 출력 400 토큰
OPENAI_TIMEOUT_PLAN = 30.0  # generate_outfit_plan, 출력 1200 토큰
OPENAI_TIMEOUT_EMBEDDING = 10.0  # 검색 문장 임베딩

# Open-Meteo 요청 1회. 날씨 조회 1번에 지역 검색 1~2회와 예보 1회를 호출한다.
WEATHER_TIMEOUT = 5.0

# Supabase DB 조회와 Storage 서명 URL 요청 1회. 라이브러리 기본값은 120초·20초다.
SUPABASE_TIMEOUT = 10.0
