# React 옷장 UI

프로젝트 루트에서 최초 설치 및 빌드:

```powershell
cd frontend
npm ci
npm run build
cd ..
python -m DataBase.ui
```

http://localhost:8501 에서 상의·하의·외투 조회 및 추천 받기를 이용합니다.
UI 수정 후에는 `frontend`에서 `npm run build`를 다시 실행하고 브라우저를 새로고침합니다.
서버 API 변경 시 Python 서버도 재시작합니다.

개발 중에는 Python 서버를 8501 포트에서 실행하고 `frontend`에서 `npm run dev`를 실행합니다.
Vite는 `/api` 요청을 Python 서버로 전달합니다. API 키는 루트 `.env`에만 저장하며 프런트엔드에 포함하지 않습니다.

검증: `npm test` 및 `npm run build`. 프로젝트 루트의 기존 `node tests/test_wardrobe.cjs`도 React 테스트를 실행합니다.
