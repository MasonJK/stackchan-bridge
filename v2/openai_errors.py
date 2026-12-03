"""Safe diagnostics for the OpenAI Responses API boundary."""

from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import math
import re

import httpx

QUOTA_CODES = {
    "credit_balance_exhausted": "OpenAI API 선불 크레딧이 소진됐어요. 해당 조직의 결제 설정에서 크레딧을 충전해 주세요.",
    "organization_spend_limit_exceeded": "OpenAI 조직 지출 한도에 도달했어요. 조직의 지출 한도를 확인해 주세요.",
    "project_spend_limit_exceeded": "OpenAI 프로젝트 지출 한도에 도달했어요. 이 키가 속한 프로젝트의 지출 한도를 확인해 주세요.",
    "organization_usage_limit_exceeded": "OpenAI 조직의 승인 사용 한도에 도달했어요. 조직의 사용 한도를 확인해 주세요.",
    "insufficient_quota": "OpenAI API 크레딧이나 프로젝트 사용 한도를 확인해야 해요. 결제 및 사용량 설정을 확인해 주세요.",
}
RATE_CODES = {"rate_limit_exceeded", "slow_down"}
RATE_TYPES = {"rate_limit_error", "rate_limit_exceeded", "requests", "tokens"}
PERMISSION_CODES = {"model_not_found", "permission_denied"}
RATE_DIMENSIONS = ("requests", "tokens", "project-tokens")
LASTING_ERRORS = {"quota", "unknown_429"}
RATE_LIMIT_MESSAGE = "OpenAI API 요청 속도 제한에 걸렸어요. 잠시 후 다시 시도해 주세요."
UNKNOWN_429_MESSAGE = "OpenAI에서 요청을 제한했지만 정확한 원인을 확인하지 못했어요. 진단 정보를 확인해 주세요."
IDENTIFIER = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.:-]{0,111}\Z")
REQUEST_ID = re.compile(r"req_[a-zA-Z0-9]{1,96}\Z")
NUMBER = re.compile(r"[0-9]{1,12}(?:\.[0-9]{1,6})?\Z")
INTERVAL = re.compile(r"(?:[0-9]{1,10}(?:\.[0-9]{1,6})?(?:ms|[dhms])){1,5}\Z")


class ProviderError(Exception):
    def __init__(
        self, message: str, status: int = 502, *, category: str = "provider_error",
        upstream_status: int | None = None, diagnostic: dict | None = None, attempts: int = 1,
    ):
        super().__init__(message)
        self.status = status
        self.category = category
        self.upstream_status = upstream_status
        self.diagnostic = diagnostic
        self.attempts = attempts

    @property
    def recoverable(self) -> bool:
        return self.category in ("rate_limit", "timeout", "network", "unavailable")


def safe_identifier(value: object) -> str | None:
    if isinstance(value, str) and IDENTIFIER.fullmatch(value) and not value.lower().startswith(("sk-", "sk_", "sess-", "bearer")):
        return value
    return None


def retry_after_seconds(value: str | None, now: datetime | None = None) -> float | None:
    if not value:
        return None
    value = value.strip()
    if NUMBER.fullmatch(value):
        return float(value)
    try:
        timestamp = parsedate_to_datetime(value)
        if timestamp.tzinfo is None:
            return None
        return max(0, (timestamp - (now or datetime.now(timezone.utc))).total_seconds())
    except (ValueError, TypeError, OverflowError):
        return None


def reset_seconds(value: str) -> float:
    scales = {"ms": .001, "s": 1, "m": 60, "h": 3600, "d": 86400}
    return sum(float(number) * scales[unit] for number, unit in re.findall(r"([0-9.]+)(ms|[dhms])", value))


def error_document(response: httpx.Response) -> dict:
    try:
        fields = response.json().get("error")
        return fields if isinstance(fields, dict) else {}
    except (AttributeError, ValueError):
        return {}


def classify(response: httpx.Response, fields: dict) -> tuple[str, str | None]:
    status = response.status_code
    code = safe_identifier(fields.get("code"))
    kind = safe_identifier(fields.get("type"))
    message = fields.get("message")
    prefix = message.lower()[:90] if isinstance(message, str) else ""
    if status == 429:
        quota = code if code in QUOTA_CODES else "insufficient_quota"
        if code in QUOTA_CODES or kind == "insufficient_quota" or prefix.startswith("you exceeded your current quota"):
            return "quota", QUOTA_CODES[quota]
        if code in RATE_CODES or kind in RATE_TYPES or prefix.startswith("rate limit reached"):
            return "rate_limit", RATE_LIMIT_MESSAGE
        return "unknown_429", UNKNOWN_429_MESSAGE
    if code in PERMISSION_CODES or status in (403, 404):
        return "project_access", "이 OpenAI 키가 속한 프로젝트의 모델 사용 권한을 확인해 주세요."
    if status == 401:
        return "authentication", "OpenAI API 키와 프로젝트 권한을 확인해 주세요."
    if status in (400, 415, 422):
        return "unsupported", None
    if status in (408, 504):
        return "timeout", None
    if status >= 500:
        return "unavailable", None
    return ("ok" if response.is_success else "provider_error"), None


def diagnostics(response: httpx.Response, model: str, mode: str) -> dict:
    fields = {} if response.is_success else error_document(response)
    category, summary = classify(response, fields)
    headers = {}
    for dimension in RATE_DIMENSIONS:
        for key in ("limit", "remaining", "reset"):
            name = f"x-ratelimit-{key}-{dimension}"
            value = response.headers.get(name, "").strip()
            pattern = INTERVAL if key == "reset" else NUMBER
            if pattern.fullmatch(value):
                headers[name] = value
    request = response.headers.get("x-request-id", "")
    after = retry_after_seconds(response.headers.get("retry-after"))
    return {
        "source": "openai", "model": safe_identifier(model), "mode": mode, "status": response.status_code,
        "category": category, "type": safe_identifier(fields.get("type")), "code": safe_identifier(fields.get("code")),
        # Summarize recognized errors without echoing upstream prose or embedded request data.
        "message": summary or ("공급자 상세 메시지는 보호 처리했어요." if fields.get("message") else None),
        "retryAfterSeconds": after, "rateLimits": headers,
        "requestId": request if REQUEST_ID.fullmatch(request) else None,
    }


def advised_delay(diagnostic: dict) -> float | None:
    delay = diagnostic["retryAfterSeconds"]
    if delay is not None:
        return delay
    headers = diagnostic["rateLimits"]
    resets = [
        reset_seconds(headers[f"x-ratelimit-reset-{dimension}"])
        for dimension in RATE_DIMENSIONS
        if headers.get(f"x-ratelimit-remaining-{dimension}") is not None
        and float(headers[f"x-ratelimit-remaining-{dimension}"]) == 0
        and f"x-ratelimit-reset-{dimension}" in headers
    ]
    return max(resets, default=None)


def retry_header(delay: float | None) -> dict[str, str]:
    return {"Retry-After": str(math.ceil(delay))} if delay is not None else {}
