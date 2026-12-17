"""규칙·사전으로 출처를 못 찾은 반복 결제를 LLM 에게 추론시킨다.

외부로 보내는 정보는 가맹점명·금액·결제일·주기뿐이다.
기본은 Gemini API 무료 등급(Google AI Studio 에서 발급한 키)이고, LLM_PROVIDER=anthropic 으로 Claude API 로 바꿀 수 있다.
둘 다 같은 호출 형태(`make_inferer()`, `make_statement_reader()`)라 나머지 코드는 어느 쪽인지 모른다.
"""

import base64
import json
import logging
import os

logger = logging.getLogger(__name__)

# 무료 등급에서 쓸 수 있는 모델. .env 의 GEMINI_MODEL 로 바꿀 수 있다.
DEFAULT_MODEL = "gemini-3.5-flash"  # 11/09 테스트에서 응답이 확인된 모델. 3.8 은 504·타임아웃이 났다
# 업로드 요청 안에서 동기로 부르므로, 응답이 너무 늦으면 포기하고 규칙 기반 결과만 쓴다.
# 응답이 17초 안팎으로 걸릴 때가 있어(12/17 실측) 20초는 자주 끊겼다. 조회(GET)는 저장된 결과만 읽으므로 길어도 된다.
TIMEOUT_MS = int(os.environ.get("GEMINI_TIMEOUT_MS", "45000"))
# 캡처 이미지는 한 번에 수십 줄을 읽어야 해서 더 오래 기다린다. 업로드할 때 한 번만 부른다.
IMAGE_TIMEOUT_MS = 90000
SCHEMA = {
    "type": "object",
    "properties": {
        "candidates": {
            "type": "array",
            "maxItems": 3,
            "items": {
                "type": "object",
                "properties": {
                    "service": {"type": "string"},
                    "confidence": {"type": "string", "enum": ["medium", "low"]},
                    "reason": {"type": "string"},
                },
                "required": ["service", "confidence", "reason"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["candidates"],
    "additionalProperties": False,
}
PROMPT = """한국 카드 명세서의 반복 결제 한 건이 실제로 어떤 서비스인지 추정하라.
가맹점명은 결제대행사(PG사)나 앱마켓 표기일 수 있다. 근거가 약하면 후보를 비워 둬라.
앱마켓(app_store, google_play) 결제는 수수료 때문에 웹 가격보다 비쌀 수 있다. 공유 대행사(share) 결제는 원가를 여러 명이 나눈 1인분이다.
후보는 최대 3개, 확신이 없으면 confidence 를 low 로 둔다.

가맹점명: {merchant}
금액: {amount}원
주기: {cycle}
결제일: {dates}
참고 구독료 목록(서비스/요금제/가격/결제경로): {fees}"""


STATEMENT_SCHEMA = {
    "type": "object",
    "properties": {
        "transactions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "date": {"type": "string", "description": "YYYY-MM-DD"},
                    "merchant": {"type": "string"},
                    "amount": {"type": "integer", "description": "원 단위. 출금·결제는 양수, 입금은 음수"},
                    "foreign_amount": {"type": "number", "description": "해외 결제면 화면에 보이는 현지 금액(예: 20.00). 아니면 생략"},
                    "foreign_currency": {"type": "string", "description": "현지 통화 코드(USD, EUR, JPY 등). 아니면 생략"},
                },
                "required": ["date", "merchant", "amount"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["transactions"],
    "additionalProperties": False,
}
STATEMENT_PROMPT = """은행·카드 앱의 거래내역 화면 캡처다. 화면에 보이는 거래를 한 줄도 빠짐없이 옮겨라.
- date: YYYY-MM-DD. 화면의 월·연도 머리글로 연도를 정하고, 연도가 안 보이면 {today} 이전의 가장 가까운 날짜로 둔다.
- merchant: 가맹점명·받는 사람 표기를 화면 그대로 (번역·보정하지 말 것).
- amount: 출금·결제는 양수, 입금(+ 표시, 파란 글씨 등)은 음수. 잔액 숫자는 무시한다.
- foreign_amount·foreign_currency: 해외 결제라서 화면에 $20.00, USD 20.00 같은 현지 금액이 함께 보일 때만 채운다. 보이지 않으면 생략하고, 환율로 계산해 넣지 말 것.
거래 목록이 아닌 이미지면 transactions 를 빈 배열로 둔다."""


def provider() -> str:
    """사용할 LLM. LLM_PROVIDER 로 고르고, 없으면 Gemini 키가 있으면 gemini, Claude 키만 있으면 anthropic."""
    chosen = os.environ.get("LLM_PROVIDER", "").strip().lower()
    if chosen in ("gemini", "anthropic"):
        return chosen
    if not _api_key() and os.environ.get("ANTHROPIC_API_KEY"):
        return "anthropic"
    return "gemini"


def make_inferer():
    """출처 추론기. 해당 LLM 의 키가 없으면 None — LLM 단계를 건너뛴다."""
    return ClaudeInferer.from_env() if provider() == "anthropic" else GeminiInferer.from_env()


def make_statement_reader():
    """캡처 이미지 판독기. 키가 없으면 None."""
    return ClaudeStatementReader.from_env() if provider() == "anthropic" else GeminiStatementReader.from_env()


def _api_key() -> str | None:
    return os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")


def _client(timeout_ms: int):
    from google import genai

    return genai.Client(api_key=_api_key(), http_options={"timeout": timeout_ms, "retry_options": {"attempts": 1}})


def _model() -> str:
    return os.environ.get("GEMINI_MODEL") or DEFAULT_MODEL


def is_quota_error(e: Exception) -> bool:
    text = str(e)
    return "429" in text or "RESOURCE_EXHAUSTED" in text or "Rate limit" in text


class QuotaTracker:
    """무료 한도(429)를 만났는지 기억해, 업로드 응답에서 화면에 안내할 수 있게 한다."""

    quota_exceeded = False


def _generate_json(client, model: str, input, schema: dict, max_tokens: int, task: str, tracker=None) -> dict | None:
    """JSON 응답을 dict 로. 실패하면 None — 호출한 쪽이 규칙 기반 결과로 계속 진행한다."""
    try:
        interaction = client.interactions.create(
            model=model,
            input=input,
            generation_config={"thinking_level": "low", "max_output_tokens": max_tokens},
            response_format={"type": "text", "mime_type": "application/json", "schema": schema},
        )
    except Exception as e:  # noqa: BLE001
        # Interactions API 의 예외는 google.genai.errors 와 계층이 달라 공개 import 경로가 없다.
        # 무료 등급 한도 초과(429)·타임아웃·네트워크 오류 모두 여기로 온다.
        logger.warning("Gemini %s 실패: %s", task, e)
        if tracker is not None and is_quota_error(e):
            tracker.quota_exceeded = True
        return None
    if interaction.status != "completed" or not interaction.output_text:
        logger.warning("Gemini %s 중단: %s", task, interaction.status)
        return None
    try:
        return json.loads(interaction.output_text)
    except json.JSONDecodeError as e:
        logger.warning("Gemini %s 응답 파싱 실패: %s", task, e)
        return None


class GeminiInferer(QuotaTracker):
    # 대시보드를 열 때마다 분석을 다시 돌리므로, 같은 반복 결제는 서버가 켜져 있는 동안 한 번만 묻는다.
    _cache: dict[tuple, list[dict]] = {}

    def __init__(self, client=None, model: str | None = None):
        self.client = client or _client(TIMEOUT_MS)
        self.model = model or _model()

    @classmethod
    def from_env(cls):
        """API 키가 없으면 None — LLM 단계를 건너뛴다."""
        if not _api_key():
            return None
        return cls()

    def __call__(self, merchant: str, amount: int, cycle: str, dates: list[str], fees: list) -> list[dict]:
        key = (self.model, merchant, amount, cycle)  # 결제일은 키에서 뺀다: 새 달 명세서에도 같은 답을 쓴다
        if key in self._cache:
            return self._cache[key]
        fee_lines = [f"{f.service}/{f.plan}/{f.price}{f.currency}/{f.route or 'web'}" for f in fees]
        prompt = PROMPT.format(
            merchant=merchant, amount=amount, cycle=cycle, dates=", ".join(dates), fees="; ".join(fee_lines)
        )
        result = _generate_json(self.client, self.model, prompt, SCHEMA, 2000, "출처 추론", self)
        try:
            candidates = result["candidates"][:3]
        except (KeyError, TypeError):
            return []  # 실패는 캐시하지 않는다 — 다음 요청에서 다시 시도
        self._cache[key] = candidates
        return candidates


class GeminiStatementReader(QuotaTracker):
    """은행·카드앱 캡처 이미지에서 거래 목록을 읽는다. 이미지 전체가 Gemini 로 전송된다."""

    def __init__(self, client=None, model: str | None = None):
        self.client = client or _client(IMAGE_TIMEOUT_MS)
        self.model = model or _model()

    @classmethod
    def from_env(cls):
        if not _api_key():
            return None
        return cls()

    def __call__(self, data: bytes, mime_type: str) -> list[dict] | None:
        """[{"date", "merchant", "amount"}] — amount 는 지출이 양수. 읽지 못하면 None."""
        from datetime import date

        content = [
            {"type": "text", "text": STATEMENT_PROMPT.format(today=date.today().isoformat())},
            {"type": "image", "data": base64.b64encode(data).decode(), "mime_type": mime_type},
        ]
        result = _generate_json(self.client, self.model, content, STATEMENT_SCHEMA, 16000, "캡처 이미지 판독", self)
        try:
            return list(result["transactions"])
        except (KeyError, TypeError):
            return None


class StoredInferer:
    """조회(GET) 때 쓰는 추론기: DB 에 저장된 결과만 읽고 Gemini 는 부르지 않는다.

    업로드 때 `PersistentInferer` 가 저장해 둔 결과를 쓰므로 대시보드가 바로 열린다.
    """

    quota_exceeded = False

    def __call__(self, merchant, amount, cycle, dates, fees) -> list[dict]:
        from ledger.models import InferenceResult

        return InferenceResult.lookup(merchant, amount, cycle) or []


class PersistentInferer:
    """업로드 때 쓰는 추론기: 저장된 결과가 없을 때만 Gemini 를 부르고, 성공하면 DB 에 저장한다."""

    def __init__(self, inner):
        self.inner = inner

    @property
    def quota_exceeded(self) -> bool:
        return self.inner.quota_exceeded

    def __call__(self, merchant, amount, cycle, dates, fees) -> list[dict]:
        from ledger.models import InferenceResult

        stored = InferenceResult.lookup(merchant, amount, cycle)
        if stored is not None:
            return stored
        candidates = self.inner(merchant, amount, cycle, dates, fees)
        if candidates:  # 실패(빈 결과)는 저장하지 않아 다음 업로드에서 다시 시도한다
            InferenceResult.store(merchant, amount, cycle, candidates)
        return candidates


# --- Claude (Anthropic) ---------------------------------------------------------------------------
# 기본 모델은 문서의 기본값(claude-opus-5-5). 비용을 줄이려면 .env 의 CLAUDE_MODEL 을 claude-sonnet-5-5 나
# claude-haiku-5-5 로 바꾼다 (이 작업은 짧은 JSON 추출이라 작은 모델로도 충분한지 샘플로 확인한 뒤 바꾸길 권한다).
DEFAULT_CLAUDE_MODEL = "claude-opus-5-5"
CLAUDE_IMAGE_TYPES = {"image/png", "image/jpeg", "image/webp", "image/gif"}
HEIC_TYPES = {"image/heic", "image/heif"}  # Claude 가 직접 읽지 못해 JPEG 로 바꿔 보낸다


def heic_to_jpeg(data: bytes) -> bytes | None:
    """HEIC/HEIF 를 JPEG 로. 변환은 서버 안에서만 이뤄지고, 실패하면 None."""
    try:
        import io

        import pillow_heif
        from PIL import Image

        pillow_heif.register_heif_opener()
        with Image.open(io.BytesIO(data)) as image:
            out = io.BytesIO()
            image.convert("RGB").save(out, format="JPEG", quality=90)
            return out.getvalue()
    except Exception as e:  # noqa: BLE001 — 변환 실패는 '읽지 못함'으로 처리
        logger.warning("HEIC 변환 실패: %s", e)
        return None


def _claude_model() -> str:
    return os.environ.get("CLAUDE_MODEL") or DEFAULT_CLAUDE_MODEL


def _claude_client(timeout_s: float):
    import anthropic  # Claude 를 쓸 때만 필요하다 (Gemini 만 쓰면 설치하지 않아도 된다)

    return anthropic.Anthropic(timeout=timeout_s, max_retries=0)


def _claude_schema(schema: dict) -> dict:
    """구조화 출력이 지원하지 않는 maxItems 를 뺀다 (개수는 호출한 쪽에서 자른다)."""
    cleaned = json.loads(json.dumps(schema))
    cleaned["properties"] = {
        k: {kk: vv for kk, vv in v.items() if kk != "maxItems"} for k, v in cleaned["properties"].items()
    }
    return cleaned


def _is_claude_quota_error(e: Exception) -> bool:
    """429(속도·사용량 한도)나 크레딧 부족. 화면에는 둘 다 'AI 사용 한도'로 안내한다."""
    return getattr(e, "status_code", None) == 429 or "credit balance" in str(e).lower()


def _claude_json(client, model: str, content, schema: dict, max_tokens: int, task: str, tracker=None) -> dict | None:
    """JSON 응답을 dict 로. 실패하면 None — 호출한 쪽이 규칙 기반 결과로 계속 진행한다."""
    try:
        response = client.messages.create(
            model=model,
            max_tokens=max_tokens,
            output_config={"effort": "low", "format": {"type": "json_schema", "schema": _claude_schema(schema)}},
            messages=[{"role": "user", "content": content}],
        )
    except Exception as e:  # noqa: BLE001 — 한도·타임아웃·네트워크 오류 모두 규칙 기반 결과로 넘어간다
        logger.warning("Claude %s 실패: %s", task, e)
        if tracker is not None and _is_claude_quota_error(e):
            tracker.quota_exceeded = True
        return None
    if response.stop_reason in ("refusal", "max_tokens"):
        logger.warning("Claude %s 중단: %s", task, response.stop_reason)
        return None
    text = next((b.text for b in response.content if b.type == "text"), "")
    try:
        return json.loads(text)
    except json.JSONDecodeError as e:
        logger.warning("Claude %s 응답 파싱 실패: %s", task, e)
        return None


class ClaudeInferer(QuotaTracker):
    """Gemini 추론기와 같은 호출 형태. 같은 반복 결제는 서버가 켜져 있는 동안 한 번만 묻는다 (DB 저장은 PersistentInferer)."""

    _cache: dict[tuple, list[dict]] = {}

    def __init__(self, client=None, model: str | None = None):
        self.client = client or _claude_client(TIMEOUT_MS / 1000)
        self.model = model or _claude_model()

    @classmethod
    def from_env(cls):
        if not os.environ.get("ANTHROPIC_API_KEY"):
            return None
        return cls()

    def __call__(self, merchant: str, amount: int, cycle: str, dates: list[str], fees: list) -> list[dict]:
        key = (self.model, merchant, amount, cycle)
        if key in self._cache:
            return self._cache[key]
        fee_lines = [f"{f.service}/{f.plan}/{f.price}{f.currency}/{f.route or 'web'}" for f in fees]
        prompt = PROMPT.format(
            merchant=merchant, amount=amount, cycle=cycle, dates=", ".join(dates), fees="; ".join(fee_lines)
        )
        result = _claude_json(self.client, self.model, prompt, SCHEMA, 2000, "출처 추론", self)
        try:
            candidates = result["candidates"][:3]
        except (KeyError, TypeError):
            return []
        self._cache[key] = candidates
        return candidates


class ClaudeStatementReader(QuotaTracker):
    """은행·카드앱 캡처 이미지에서 거래 목록을 읽는다. 이미지 전체가 Anthropic 으로 전송된다."""

    def __init__(self, client=None, model: str | None = None):
        self.client = client or _claude_client(IMAGE_TIMEOUT_MS / 1000)
        self.model = model or _claude_model()

    @classmethod
    def from_env(cls):
        if not os.environ.get("ANTHROPIC_API_KEY"):
            return None
        return cls()

    def __call__(self, data: bytes, mime_type: str) -> list[dict] | None:
        from datetime import date

        if mime_type in HEIC_TYPES:
            data = heic_to_jpeg(data)
            if data is None:
                return None
            mime_type = "image/jpeg"
        if mime_type not in CLAUDE_IMAGE_TYPES:
            logger.warning("Claude 가 읽지 못하는 이미지 형식: %s", mime_type)
            return None
        content = [
            {"type": "image", "source": {"type": "base64", "media_type": mime_type,
                                         "data": base64.b64encode(data).decode()}},
            {"type": "text", "text": STATEMENT_PROMPT.format(today=date.today().isoformat())},
        ]
        result = _claude_json(self.client, self.model, content, STATEMENT_SCHEMA, 16000, "캡처 이미지 판독", self)
        try:
            return list(result["transactions"])
        except (KeyError, TypeError):
            return None
