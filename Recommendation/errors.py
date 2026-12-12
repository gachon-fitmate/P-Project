"""추천 실행 중 호출자가 처리할 수 있는 오류.

각 오류 클래스는 재요청·알림 판단에 쓰는 속성을 가진다.

- retry: "never"(다시 시도하지 않음), "once"(한 번 더 시도, 최대 2회 실행),
  "transient"(일시적 오류로 재시도, 최대 3회 실행)
- alert: 재요청까지 실패했을 때 담당자에게 알릴 대상인지
- service: 오류가 난 외부 서비스 이름(인스턴스 속성, 없으면 None)
- node: 최종 실패한 추천 그래프 노드 이름(인스턴스 속성, graph.recommend()가 기록)
"""

from typing import ClassVar, Literal

RetryMode = Literal["never", "once", "transient"]


class RecommendationError(RuntimeError):
    """추천을 완료할 수 없다."""

    retry: ClassVar[RetryMode] = "never"
    alert: ClassVar[bool] = True

    def __init__(self, message: str = "", *, service: str | None = None):
        super().__init__(message)
        self.service = service
        self.node: str | None = None


class RecommendationAuthRequired(RecommendationError):
    """사용자 인증 정보가 필요하다."""

    alert = False


class SelectedClothingNotFound(RecommendationError):
    """사용자 옷장에서 선택한 옷을 찾을 수 없다."""

    alert = False


class InvalidSelectedClothing(RecommendationError):
    """선택한 옷 중 같은 영역(상의·하의·외투)의 옷이 두 벌 이상이다."""

    alert = False


class InvalidRecommendationLocation(RecommendationError):
    """날씨를 조회할 지역 입력을 처리할 수 없다."""

    alert = False


class InvalidRecommendationDate(RecommendationError):
    """요청한 날짜가 날씨 예보로 볼 수 있는 범위를 벗어났다."""

    alert = False


class RecommendationUnavailable(RecommendationError):
    """추천에 필요한 서비스나 설정을 사용할 수 없다."""


class TransientServiceError(RecommendationUnavailable):
    """외부 서비스의 일시적 오류(연결 실패, 타임아웃, 429, 5xx)."""

    retry = "transient"


class RecommendationConfigError(RecommendationUnavailable):
    """API 키·권한·.env·컬렉션 설정 오류. 재시도해도 해결되지 않는다."""


class IntentAnalysisFailed(RecommendationError):
    """LLM에서 완성된 의도 분석을 받지 못했다."""

    retry = "once"


class OutfitPlanFailed(RecommendationError):
    """LLM에서 완성된 코디 조건을 받지 못했다."""

    retry = "once"
