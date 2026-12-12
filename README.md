# Fitmate: 옷을 알아보는 스마트 옷장

가천대학교 AI P-실무프로젝트 스마트 옷장 팀 저장소입니다.

**최종본은 [`final`](final/) 폴더에 있습니다 → [`final/README.md`](final/README.md)**
(소개, 주요 기능, 구성도, 설치·실행 방법)

<a href="final/README.md"><img src="final/docs/architecture.png" width="900" alt="전체 구성"></a>

## 개발 중에 쓴 것

`final` 밖의 폴더들은 개발하면서 각 부분을 만들고 시험한 기록입니다. 최종본에 필요한 것은 모두 `final`에 들어 있습니다.

- [`ClosetCam`](ClosetCam/): 옷장 카메라(옷 입출고 추적) 개발본. 실행 방법은 [`ClosetCam/README.md`](ClosetCam/README.md)
- [`vision_model1`](vision_model1/): 옷 등록 모델 개발본
- `Recommendation`, `DataBase`, `frontend`: 코디 추천 웹 개발본. 아래 Docker로 따로 띄울 수 있습니다

### Docker: API와 React/Nginx 분리

| 파일 | 역할 |
|---|---|
| `Dockerfile.api` | Python 3.14.0·uv 의존성·추천 코드·로컬 Chroma 스냅샷 |
| `Dockerfile.frontend` | React 빌드 후 non-root Nginx(8080)로 정적 파일 제공 |
| `frontend/nginx.conf` | `/api/*`를 `api:8501`로 프록시, 추천 스트리밍 버퍼링 해제 |

기존 `Dockerfile`은 단일 컨테이너 참고용으로 유지하며 Compose/CD는 새 파일을 사용합니다.
프런트 이미지에는 Python, API 키, Chroma DB가 포함되지 않습니다.

#### 로컬 실행

```powershell
docker compose up --build -d --wait
docker compose logs -f api frontend
```

접속 주소는 `http://localhost:8501`입니다. API 포트는 호스트에 직접 공개하지 않습니다.
빌드 전 Chroma 쓰기 작업을 중단하세요. 최초 빈 볼륨에는 이미지의 DB가 복사되며,
기존 볼륨은 재배포 시 유지됩니다. 이미지 변경만으로 DB는 덮어쓰지 않습니다.
`docker compose down -v`는 DB 볼륨까지 삭제하므로 데이터 유지 시 사용하지 않습니다.

#### 운영 설정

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

#### 독립 배포 및 확장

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
