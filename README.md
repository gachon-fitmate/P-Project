# P-Project
# 수정될 가능성 다분

# 최초 한 번: uv.lock 생성
# uv lock

# uv.lock에 기록된 버전으로 설치
# uv sync --locked

추천 시스템/
├── database/
│   ├── init.py
│   ├── clients.py          # Supabase·ChromaDB 연결
│   ├── clothes.py          # 의류 상태·사진·보관 위치 조회
│   ├── vectors.py          # 의류 벡터 저장·검색
│   ├── preferences.py      # 사용자 선호도 조회·저장
│   ├── history.py          # 추천 이력·피드백 저장
│   ├── index_clothes.py    # 보유 의류 임베딩 등록·갱신
│   └── schema.sql          # DB 테이블·접근 정책
│
├── recommendation/
│   ├── init.py
│   ├── api.py              # 추천·피드백 요청 접수
│   ├── graph.py            # LangGraph 노드·연결·조건 분기
│   ├── state.py            # 노드 사이에 전달할 공통 상태
│   ├── nodes.py            # 각 단계의 실행 함수
│   ├── schemas.py          # 입력·LLM 출력·최종 응답 형식
│   ├── prompts.py          # 의도 분석·코디 생성 프롬프트
│   ├── llm.py              # LLM 호출
│   ├── embedding.py        # 등록·검색 공통 임베딩 생성
│   ├── weather.py          # 날씨 조회
│   ├── retrieval.py        # 적격 의류 필터링·벡터 검색
│   ├── ranking.py          # 코디 조합·유사도·선호도 정렬
│   ├── feedback.py         # 별점·선택에 따른 선호도 갱신
│   ├── speech.py           # 음성 인식
│   ├── led.py              # 보관 위치 점등
│   ├── config.py           # 모델·환경변수·추천 기준
│   └── ui.py               # 화면이 별도로 없다면 추가
│
├── .env
├── .env.example
├── .gitignore
├── requirements.txt
└── README.md

- [ClosetCam](ClosetCam/): 옷장 카메라(옷 입출고 추적). 실행 방법은 `ClosetCam/README.md`


## Docker: API와 React/Nginx 분리

| 파일 | 역할 |
|---|---|
| `Dockerfile.api` | Python 3.14.0·uv 의존성·추천 코드·로컬 Chroma 스냅샷 |
| `Dockerfile.frontend` | React 빌드 후 non-root Nginx(8080)로 정적 파일 제공 |
| `frontend/nginx.conf` | `/api/*`를 `api:8501`로 프록시, 추천 스트리밍 버퍼링 해제 |

기존 `Dockerfile`은 단일 컨테이너 참고용으로 유지하며 Compose/CD는 새 파일을 사용합니다.
프런트 이미지에는 Python, API 키, Chroma DB가 포함되지 않습니다.

### 로컬 실행

```powershell
docker compose up --build -d --wait
docker compose logs -f api frontend
```

접속 주소는 `http://localhost:8501`입니다. API 포트는 호스트에 직접 공개하지 않습니다.
빌드 전 Chroma 쓰기 작업을 중단하세요. 최초 빈 볼륨에는 이미지의 DB가 복사되며,
기존 볼륨은 재배포 시 유지됩니다. 이미지 변경만으로 DB는 덮어쓰지 않습니다.
`docker compose down -v`는 DB 볼륨까지 삭제하므로 데이터 유지 시 사용하지 않습니다.

### 운영 설정

서버 `.env` 또는 셸에 두 이미지 참조를 지정합니다. 가능하면 digest를 사용합니다.

```dotenv
P_PROJECT_API_IMAGE=ghcr.io/owner/repo/p-project-api:commit-sha
P_PROJECT_FRONTEND_IMAGE=ghcr.io/owner/repo/p-project-frontend:commit-sha
PUBLIC_HOST=wardrobe.example.com
PUBLIC_ORIGIN=https://wardrobe.example.com
```

```sh
docker compose -f docker-compose.prod.yml up -d --wait
```

운영 포트는 호스트 `127.0.0.1:8501`에만 노출됩니다. HTTPS·인증을 담당하는 프록시 뒤에 배치합니다.
API는 아직 `IMPORT_USER_ID` 단일 사용자와 `http.server` 기반입니다.
Nginx 분리만으로 로그인 인증이나 운영용 ASGI 서버 전환이 완료되지는 않습니다.

### 독립 배포 및 확장

프런트 이미지 변수만 변경한 뒤 아래 명령으로 프런트만 교체할 수 있습니다.

```sh
docker compose -f docker-compose.prod.yml up -d --no-deps --wait frontend
```

API만 교체하려면 서비스 이름을 `api`로 지정합니다. 교체 중 일시적인 502 응답은 발생할 수 있습니다.
자동 CD는 두 이미지를 빌드하고 두 digest를 한 릴리스로 기록해 함께 배포·롤백합니다.
수동 교체는 CD 릴리스 기록을 갱신하지 않으므로 다음 CD/롤백 시 기록된 조합으로 돌아갑니다.
기존 단일 이미지 릴리스도 롤백할 수 있으며 Chroma 볼륨과 운영 `.env`는 롤백하지 않습니다.

현재 Compose는 단일 VM 구성입니다. 여러 API 인스턴스로 확장하려면 로컬 persistent Chroma를
공유하는 대신 별도 Chroma HTTP 서버/관리형 DB로 분리하고 사용자별 인증을 구현해야 합니다.
