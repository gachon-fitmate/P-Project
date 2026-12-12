"""단일 사용자 옷장 서버. uv run --locked python -m DataBase.ui로 실행한다."""

import argparse
import json
import logging
import mimetypes
import os
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit
from uuid import UUID

from pydantic import ValidationError

from DataBase.Scripts.clients import ConfigurationError, get_supabase_client
from Recommendation.alerts import install_email_alerts
from Recommendation.errors import (
    InvalidRecommendationDate,
    InvalidRecommendationLocation,
    InvalidSelectedClothing,
    RecommendationError,
    SelectedClothingNotFound,
)
from Recommendation.failure import report_failure
from Recommendation.graph import recommend
from Recommendation.schemas import RecommendationClarification, RecommendationRequest

_FRONTEND = Path(__file__).resolve().parent.parent / "frontend" / "dist"
_OUTFIT = "/api/outfit"
_CLOTHES = "/api/clothes"


@dataclass(frozen=True)
class WardrobeUser:
    id: UUID


def get_wardrobe_user() -> WardrobeUser:
    """Use the configured owner for the localhost-only tool."""
    get_supabase_client()  # Load .env and validate the API-key configuration.
    user_id = os.getenv("IMPORT_USER_ID", "").strip()
    if not user_id:
        raise ConfigurationError(".env에 IMPORT_USER_ID를 설정해 주세요.")
    try:
        return WardrobeUser(id=UUID(user_id))
    except ValueError:
        raise ConfigurationError("IMPORT_USER_ID는 UUID 형식으로 입력해 주세요.") from None


def load_clothes() -> list[dict]:
    """Browse the configured owner's wardrobe using the local server's API key."""
    # The client factory loads .env before we read IMPORT_USER_ID.
    db = get_supabase_client()
    user_id = os.getenv("IMPORT_USER_ID", "").strip()
    if not user_id:
        raise ConfigurationError(".env에 IMPORT_USER_ID를 설정해 주세요.")
    try:
        user_id = str(UUID(user_id))
    except ValueError:
        raise ConfigurationError("IMPORT_USER_ID는 UUID 형식으로 입력해 주세요.") from None
    clothes = []
    offset = 0
    while True:
        rows = (
            db.table("clothes")
            .select("*")
            .eq("user_id", user_id)
            .order("id")
            .range(offset, offset + 99)
            .execute()
            .data
        )
        if not rows:
            break
        for row in rows:
            item = {
                key: row.get(key)
                for key in (
                    "id",
                    "name",
                    "category",
                    "color",
                    "material",
                    "storage_location",
                    "is_available",
                    "location_verified_at",
                )
            }
            item["photo_url"] = None
            if row.get("image_bucket") and row.get("image_path"):
                try:
                    signed = db.storage.from_(row["image_bucket"]).create_signed_url(
                        row["image_path"], 600
                    )
                    item["photo_url"] = signed.get("signedURL")
                except Exception:
                    logging.warning("사진 URL 생성 실패: %s", row["id"])
            clothes.append(item)
        offset += len(rows)
    return clothes


class WardrobeHandler(BaseHTTPRequestHandler):
    def _validate_access(self, *, check_origin: bool = False) -> bool:
        """Validate request addresses; this does not authenticate a user."""
        authority = self.headers.get("Host", "")
        try:
            parsed = urlsplit(f"//{authority}")
            host = parsed.hostname
            # Accessing port also rejects invalid port numbers.
            parsed.port
            valid = (
                bool(host)
                and not parsed.username
                and not parsed.password
                and not parsed.path
                and not parsed.query
                and not parsed.fragment
                and not any(char.isspace() for char in authority)
            )
        except ValueError:
            valid = False
            host = None
        allowed_hosts = {
            value.strip().lower()
            for value in os.getenv("ALLOWED_HOSTS", "localhost,127.0.0.1").split(",")
            if value.strip()
        }
        if not valid or host not in allowed_hosts:
            self._send(403, b"Host not allowed", "text/plain")
            return False
        if check_origin:
            configured = os.getenv("ALLOWED_ORIGINS")
            allowed_origins = (
                {value.strip() for value in configured.split(",") if value.strip()}
                if configured is not None
                else {f"http://{authority}"}
            )
            origin = self.headers.get("Origin")
            if origin is not None and origin not in allowed_origins:
                self._send(403, b"Invalid origin", "text/plain")
                return False
        return True

    def do_POST(self) -> None:
        if not self._validate_access(check_origin=True):
            return
        if urlsplit(self.path).path != _OUTFIT:
            self._send(404, b"Not found", "text/plain")
            return
        streaming = False
        try:
            length = int(self.headers.get("Content-Length", "0"))
            # 다시 추천받기 요청에는 이전 추천(최대 3번)이 함께 담겨 기본 요청보다 길다.
            if not 0 < length <= 65536:
                raise ValueError("요청 내용이 비어 있거나 너무 깁니다.")
            payload = json.loads(self.rfile.read(length))
            if not isinstance(payload, dict):
                raise ValueError("요청 형식이 올바르지 않습니다.")
            request = RecommendationRequest.model_validate(payload)
            user = get_wardrobe_user()
            if "application/x-ndjson" in self.headers.get("Accept", ""):
                self.send_response(200)
                self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Connection", "close")
                self.end_headers()
                self.close_connection = True
                streaming = True
                recommendation = recommend(user, request, on_progress=self._stream_event)
            else:
                recommendation = recommend(user, request)
            result = recommendation.model_dump(mode="json")
            if isinstance(recommendation, RecommendationClarification):
                status = 422
                result["error"] = recommendation.message
            else:
                status = 200
        except BrokenPipeError, ConnectionResetError, ConnectionAbortedError:
            return
        except SelectedClothingNotFound as exc:
            status, result = 404, {"error": str(exc)}
            report_failure(exc, status=status, endpoint=_OUTFIT)
        except (
            InvalidRecommendationLocation,
            InvalidRecommendationDate,
            InvalidSelectedClothing,
        ) as exc:
            status, result = 400, {"error": str(exc)}
            report_failure(exc, status=status, endpoint=_OUTFIT)
        except (RecommendationError, ConfigurationError) as exc:
            status, result = (
                503,
                {"error": "추천 서비스를 사용할 수 없습니다. 잠시 후 다시 시도해 주세요."},
            )
            report_failure(exc, status=status, endpoint=_OUTFIT)
        except ValidationError as exc:
            # 요청 전체를 보는 규칙(예: 기준 옷을 동시에 빼기)은 그 안내를 그대로 보여 준다.
            reasons = [
                str(error["ctx"]["error"])
                for error in exc.errors()
                if error["type"] == "value_error" and not error["loc"] and "ctx" in error
            ]
            status, result = (
                400,
                {
                    "error": reasons[0]
                    if reasons
                    else "요청 문장, 지역 또는 선택한 의류 ID 형식을 확인해 주세요."
                },
            )
        except ValueError as exc:
            status, result = 400, {"error": str(exc)}
        except Exception as exc:
            status, result = (
                502,
                {"error": "코디 제안을 받지 못했습니다. 잠시 후 다시 시도해 주세요."},
            )
            report_failure(exc, status=status, endpoint=_OUTFIT)
        if streaming:
            try:
                self._stream_event({"type": "result" if status == 200 else "error", "data": result})
            except BrokenPipeError, ConnectionResetError, ConnectionAbortedError:
                pass
        else:
            self._send(
                status,
                json.dumps(result, ensure_ascii=False).encode(),
                "application/json; charset=utf-8",
            )

    def _stream_event(self, event):
        self.wfile.write((json.dumps(event, ensure_ascii=False) + "\n").encode("utf-8"))
        self.wfile.flush()

    def _send(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        if not self._validate_access():
            return
        request = urlsplit(self.path)
        if request.path == "/healthz":
            # Liveness only: do not call Supabase, Chroma or a paid LLM API.
            self._send(200, b'{"status": "ok"}', "application/json; charset=utf-8")
            return
        if request.path == "/":
            page = _FRONTEND / "index.html"
            if not page.is_file():
                self._send(
                    503,
                    "React UI를 먼저 빌드해 주세요: cd frontend && npm ci && npm run build".encode(),
                    "text/plain; charset=utf-8",
                )
                return
            self._send(200, page.read_bytes(), "text/html; charset=utf-8")
            return
        if request.path.startswith("/assets/"):
            root = (_FRONTEND / "assets").resolve()
            asset = (_FRONTEND / unquote(request.path).lstrip("/")).resolve()
            if not asset.is_relative_to(root) or not asset.is_file():
                self._send(404, b"Not found", "text/plain")
                return
            content_type = (
                {".js": "text/javascript", ".css": "text/css"}.get(asset.suffix)
                or mimetypes.guess_type(asset.name)[0]
                or "application/octet-stream"
            )
            self._send(200, asset.read_bytes(), content_type)
            return
        if request.path != _CLOTHES:
            self._send(404, b"Not found", "text/plain")
            return
        try:
            result = {"clothes": load_clothes()}
            status = 200
        except ConfigurationError as exc:
            status, result = (
                503,
                {"error": "옷을 불러올 수 없습니다. 잠시 후 다시 시도해 주세요."},
            )
            report_failure(exc, status=status, endpoint=_CLOTHES)
        except ValueError as exc:
            status, result = 400, {"error": str(exc)}
        except Exception as exc:
            status, result = (
                502,
                {"error": "옷을 불러오지 못했습니다. 잠시 후 다시 시도해 주세요."},
            )
            report_failure(exc, status=status, endpoint=_CLOTHES)
        self._send(
            status,
            json.dumps(result, ensure_ascii=False).encode(),
            "application/json; charset=utf-8",
        )


def main() -> None:
    parser = argparse.ArgumentParser(description="단일 사용자 옷장 서버")
    parser.add_argument("--host", default=os.getenv("APP_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=os.getenv("APP_PORT", "8501"))
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("--port는 1~65535 범위여야 합니다.")
    alerter = install_email_alerts()
    print(f"오류 알림 메일: {'켜짐' if alerter else '꺼짐 (ALERT_* 설정 없음)'}", flush=True)
    with ThreadingHTTPServer((args.host, args.port), WardrobeHandler) as server:
        print(f"옷장 서버 수신 주소 {args.host}:{args.port} (종료: Ctrl+C)", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
