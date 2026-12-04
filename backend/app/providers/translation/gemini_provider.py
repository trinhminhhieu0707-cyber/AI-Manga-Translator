"""
Google Gemini TranslationProvider using official `google-genai` SDK.

Key invariants:
- Text-only: never sends images.
- API key is read ONLY from OS Keyring via SecretStore (never DB, .env, or logs).
- Any caught SDK exception is scrubbed with `redact_secrets` before surfacing.
- Uses short_id enum constraint in `response_json_schema` (never sends UUIDs).
- Sets `thinking_config=ThinkingConfig(thinking_level=...)` (default 'minimal')
  to minimize thinking output tokens for translation.
"""

from __future__ import annotations

import json
import random
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

from app.core.logging import get_logger
from app.core.secrets import get_secret_store, redact_secrets
from app.providers.base import (
    ProviderHealth,
    TranslationItemResult,
    TranslationProvider,
    TranslationProviderError,
    TranslationRequest,
    TranslationResponse,
)

logger = get_logger("providers.translation.gemini")


def build_translation_json_schema(short_ids: List[str]) -> Dict[str, Any]:
    """Build JSON Schema constraining `bubble_id` to the exact enum of short IDs."""
    return {
        "type": "object",
        "required": ["items"],
        "properties": {
            "items": {
                "type": "array",
                "items": {
                    "type": "object",
                    "required": ["bubble_id", "translated_text"],
                    "properties": {
                        "bubble_id": {
                            "type": "string",
                            "enum": list(short_ids),
                        },
                        "translated_text": {"type": "string"},
                        "order_suspect": {"type": "boolean"},
                        "notes": {"type": ["string", "null"]},
                    },
                },
            }
        },
    }


def _classify_gemini_error(exc: Exception, api_key: Optional[str]) -> TranslationProviderError:
    raw = redact_secrets(str(exc), [api_key])
    low = raw.lower()
    if any(tok in low for tok in ("429", "resource_exhausted", "rate limit", "quota")):
        return TranslationProviderError(
            "Đã vượt giới hạn tốc độ hoặc hạn mức tạm thời của dịch vụ dịch. Vui lòng thử lại sau.",
            error_code="rate_limited",
            retryable=True,
        )
    if any(tok in low for tok in ("401", "403", "api_key_invalid", "permission_denied", "unauthorized")):
        return TranslationProviderError(
            "Khóa API không hợp lệ hoặc không có quyền truy cập dịch vụ dịch.",
            error_code="auth_invalid",
            retryable=False,
        )
    if any(tok in low for tok in ("safety", "prohibited", "blocked", "recitation")):
        return TranslationProviderError(
            "Nội dung bị bộ lọc an toàn của nhà cung cấp từ chối. Bạn có thể sửa tay hoặc thử lại.",
            error_code="content_blocked",
            retryable=False,
        )
    if any(tok in low for tok in ("timeout", "timed out", "connect", "dns", "network", "unavailable", "503", "502")):
        return TranslationProviderError(
            "Không thể kết nối tới dịch vụ dịch (lỗi mạng hoặc dịch vụ tạm gián đoạn).",
            error_code="network_error",
            retryable=True,
        )
    return TranslationProviderError(
        f"Lỗi từ dịch vụ dịch: {raw[:240]}",
        error_code="provider_error",
        retryable=False,
    )


class GeminiTranslationProvider(TranslationProvider):
    provider_type = "translation"
    name = "gemini"
    version = "1.0.0"
    capabilities = [
        "context_translation",
        "structured_json_schema",
        "thinking_level_control",
        "dynamic_model_list",
    ]
    supported_languages = ["ja", "en", "vi", "zh", "ko"]
    requires_gpu = False
    license = "Google Gen AI SDK (Apache-2.0); Gemini Developer API service"
    status = "IMPLEMENTED"

    def __init__(
        self,
        *,
        default_model: str = "gemini-3.5-flash-lite",
        fallback_models: Optional[List[str]] = None,
        thinking_level: str = "minimal",
        keyring_service: str = "ai-comic-translator",
        secret_reference: str = "gemini_api_key",
        max_concurrent_requests: int = 1,
        max_backoff_seconds: float = 32.0,
    ) -> None:
        self.default_model = default_model
        self.fallback_models = list(fallback_models or ["gemini-3.5-flash-lite", "gemini-3.8-flash"])
        self.thinking_level = thinking_level
        self.keyring_service = keyring_service
        self.secret_reference = secret_reference
        self.max_backoff_seconds = max(2.0, float(max_backoff_seconds))
        self._semaphore = threading.BoundedSemaphore(max(1, int(max_concurrent_requests)))
        self._cached_models: Optional[List[str]] = None
        self._models_cached_at: float = 0.0

    def is_loaded(self) -> bool:
        return True

    def unload(self) -> None:
        return None

    def _get_api_key(self) -> Optional[str]:
        store = get_secret_store(self.keyring_service)
        return store.get_secret(self.secret_reference)

    def _build_client(self, api_key: str):
        try:
            from google import genai  # type: ignore
        except Exception as exc:
            raise TranslationProviderError(
                "Thiếu thư viện google-genai trong môi trường backend.",
                error_code="sdk_missing",
                retryable=False,
            ) from exc
        return genai.Client(api_key=api_key)

    def healthcheck(self) -> ProviderHealth:
        store = get_secret_store(self.keyring_service)
        avail, avail_msg = store.is_available()
        if not avail:
            return ProviderHealth(
                healthy=False,
                model_downloaded=False,
                loaded=False,
                message=avail_msg,
                details={"keyring_available": False, "key_configured": False},
            )
        has_key = store.has_secret(self.secret_reference)
        if not has_key:
            return ProviderHealth(
                healthy=False,
                model_downloaded=False,
                loaded=False,
                message="Chưa cấu hình khóa API cho dịch thuật.",
                details={"keyring_available": True, "key_configured": False},
            )
        return ProviderHealth(
            healthy=True,
            model_downloaded=True,
            loaded=True,
            message="Sẵn sàng (khóa đã lưu trong keyring hệ điều hành).",
            details={
                "keyring_available": True,
                "key_configured": True,
                "default_model": self.default_model,
            },
        )

    def list_models(self) -> List[str]:
        now = time.monotonic()
        if self._cached_models and (now - self._models_cached_at) < 300.0:
            return list(self._cached_models)

        try:
            api_key = self._get_api_key()
        except Exception:
            api_key = None

        if not api_key:
            return list(self.fallback_models)

        try:
            with self._build_client(api_key) as client:
                discovered: List[str] = []
                for m in client.models.list():
                    name = str(getattr(m, "name", "") or "")
                    if name.startswith("models/"):
                        name = name[len("models/") :]
                    if not name.startswith("gemini-"):
                        continue
                    # Skip non-text specialized models (embedding, image-only, tts, live-only)
                    low = name.lower()
                    if any(skip in low for skip in ("embedding", "imagen", "veo", "-tts", "-image")):
                        continue
                    actions = getattr(m, "supported_actions", None) or []
                    if actions and "generateContent" not in actions:
                        continue
                    if name not in discovered:
                        discovered.append(name)
                if discovered:
                    # Keep configured default first if present
                    if self.default_model in discovered:
                        discovered.remove(self.default_model)
                        discovered.insert(0, self.default_model)
                    self._cached_models = discovered
                    self._models_cached_at = now
                    return list(discovered)
        except Exception as exc:
            logger.warning("Gemini models.list() fallback to configured list: %s", redact_secrets(str(exc), [api_key]))

        return list(self.fallback_models)

    def test_connection(self, model_name: Optional[str] = None) -> Tuple[bool, str]:
        api_key = self._get_api_key()
        if not api_key:
            return False, "Chưa có khóa API trong keyring hệ điều hành."
        target_model = (model_name or self.default_model).strip()
        try:
            with self._build_client(api_key) as client:
                # Lightweight check via models.list + optional models.get
                found = False
                for m in client.models.list(config={"page_size": 20}):
                    m_name = str(getattr(m, "name", "") or "")
                    if m_name.endswith(target_model) or m_name == target_model:
                        found = True
                        break
                if found:
                    return True, f"Kết nối thành công (model {target_model} khả dụng)."
                return True, "Kết nối API thành công."
        except Exception as exc:
            err = _classify_gemini_error(exc, api_key)
            return False, str(err)

    def translate(self, request: TranslationRequest) -> TranslationResponse:
        api_key = self._get_api_key()
        if not api_key:
            raise TranslationProviderError(
                "Chưa cấu hình khóa API dịch thuật trong keyring.",
                error_code="auth_missing",
                retryable=False,
            )

        from google.genai import types  # type: ignore

        short_ids = [item.short_id for item in request.items]
        schema = build_translation_json_schema(short_ids)
        thinking_lvl = (request.thinking_level or self.thinking_level or "minimal").strip().lower()
        model_name = (request.model_name or self.default_model).strip()

        config_kwargs: Dict[str, Any] = {
            "system_instruction": request.system_instruction,
            "response_mime_type": "application/json",
            "response_json_schema": schema,
            "temperature": request.temperature,
        }
        try:
            config_kwargs["thinking_config"] = types.ThinkingConfig(thinking_level=thinking_lvl)
        except Exception:
            # Older SDK or model fallback without failing request
            pass

        gen_config = types.GenerateContentConfig(**config_kwargs)

        attempt = 0
        backoff = 1.5
        last_err: Optional[TranslationProviderError] = None

        while True:
            try:
                with self._semaphore:
                    with self._build_client(api_key) as client:
                        resp = client.models.generate_content(
                            model=model_name,
                            contents=request.user_prompt,
                            config=gen_config,
                        )
                break
            except Exception as exc:
                err = _classify_gemini_error(exc, api_key)
                last_err = err
                if err.retryable and err.error_code == "rate_limited" and attempt < 3:
                    delay = min(self.max_backoff_seconds, backoff * (2**attempt)) + random.uniform(0.0, 0.5)
                    logger.warning(
                        "Gemini rate-limited (attempt %d); backing off %.2fs",
                        attempt + 1,
                        delay,
                    )
                    time.sleep(delay)
                    attempt += 1
                    continue
                raise err from None
        else:  # pragma: no cover
            if last_err:
                raise last_err

        finish_reason = None
        candidates = getattr(resp, "candidates", None) or []
        if candidates:
            fr = getattr(candidates[0], "finish_reason", None)
            finish_reason = str(fr) if fr is not None else None
            if finish_reason and any(
                blk in finish_reason.upper() for blk in ("SAFETY", "PROHIBITED", "BLOCKLIST", "SPII")
            ):
                raise TranslationProviderError(
                    "Nội dung bị bộ lọc an toàn của nhà cung cấp từ chối. Bạn có thể sửa tay hoặc thử lại.",
                    error_code="content_blocked",
                    retryable=False,
                )

        raw_text = (getattr(resp, "text", None) or "").strip()
        if not raw_text:
            raise TranslationProviderError(
                "Nhà cung cấp trả về phản hồi rỗng.",
                error_code="empty_response",
                retryable=True,
            )

        usage = getattr(resp, "usage_metadata", None)
        input_tokens = getattr(usage, "prompt_token_count", None) if usage else None
        output_tokens = getattr(usage, "candidates_token_count", None) if usage else None

        parsed_items = parse_translation_json(raw_text)
        return TranslationResponse(
            raw_text=raw_text,
            items=parsed_items,
            provider=self.name,
            model_name=model_name,
            input_tokens=int(input_tokens) if input_tokens is not None else None,
            output_tokens=int(output_tokens) if output_tokens is not None else None,
            finish_reason=finish_reason,
        )


def parse_translation_json(raw_text: str) -> List[TranslationItemResult]:
    """Parse JSON returned by LLM into TranslationItemResult list.

    Raises TranslationProviderError(error_code='invalid_json') on malformed output.
    """
    cleaned = (raw_text or "").strip()
    if cleaned.startswith("```"):
        # Strip accidental markdown code fences
        lines = cleaned.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        cleaned = "\n".join(lines).strip()

    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        raise TranslationProviderError(
            f"Phản hồi JSON không hợp lệ: {exc.msg}",
            error_code="invalid_json",
            retryable=True,
        ) from exc

    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        raise TranslationProviderError(
            "Phản hồi JSON thiếu danh sách 'items'.",
            error_code="invalid_schema",
            retryable=True,
        )

    results: List[TranslationItemResult] = []
    for entry in data["items"]:
        if not isinstance(entry, dict):
            raise TranslationProviderError(
                "Phần tử trong 'items' không đúng định dạng object.",
                error_code="invalid_schema",
                retryable=True,
            )
        bid = entry.get("bubble_id")
        txt = entry.get("translated_text")
        if not isinstance(bid, str) or not isinstance(txt, str):
            raise TranslationProviderError(
                "Phần tử thiếu 'bubble_id' hoặc 'translated_text' dạng chuỗi.",
                error_code="invalid_schema",
                retryable=True,
            )
        results.append(
            TranslationItemResult(
                short_id=bid.strip(),
                translated_text=txt.strip(),
                order_suspect=bool(entry.get("order_suspect", False)),
                notes=str(entry["notes"]).strip() if entry.get("notes") is not None else None,
            )
        )
    return results

