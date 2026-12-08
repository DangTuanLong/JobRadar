"""Multi-key Gemini client wrapper with automatic failover and temporary cooldowns."""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from typing import Any

import httpx
from google import genai
from google.genai import errors as genai_errors

from app.core.exceptions import AppException
from app.core.logging import get_logger

logger = get_logger(__name__)

RATE_LIMIT_COOLDOWN_SECONDS = 60.0
DAILY_QUOTA_COOLDOWN_SECONDS = 300.0
TRANSIENT_COOLDOWN_SECONDS = 20.0
AUTH_KEY_COOLDOWN_SECONDS = 600.0

_AUTH_KEY_TEXT_TOKENS = (
    "API_KEY", "API KEY", "KEY_INVALID", "FAILED_PRECONDITION", "BILLING", "PERMISSION", "LOCATION",
)
_QUOTA_TEXT_TOKENS = ("QUOTA", "RESOURCE_EXHAUSTED", "RATE_LIMIT")


@dataclass(frozen=True)
class GeminiKeySlot:
    """Single configured Gemini API key slot in priority order."""

    slot_name: str
    index: int
    client: genai.Client


def _error_upper_text(exc: Exception) -> str:
    if isinstance(exc, genai_errors.APIError):
        return f"{exc.status or ''} {exc.message or ''}".upper()
    return str(exc).upper()


def _is_auth_or_key_error(exc: Exception) -> bool:
    if not isinstance(exc, genai_errors.APIError):
        return False
    if exc.code in {401, 403}:
        return True
    if exc.code == 400:
        upper = _error_upper_text(exc)
        return any(token in upper for token in _AUTH_KEY_TEXT_TOKENS)
    return False


def _is_quota_error(exc: Exception) -> bool:
    if isinstance(exc, genai_errors.APIError):
        if exc.code == 429:
            return True
        upper = _error_upper_text(exc)
        return any(token in upper for token in _QUOTA_TEXT_TOKENS)
    return "429" in str(exc) or "RESOURCE_EXHAUSTED" in str(exc).upper()


_TRANSIENT_EXC_TYPES = (
    httpx.TimeoutException,
    httpx.HTTPError,
    TimeoutError,
    ConnectionError,
    OSError,
)


def _should_failover_to_next_key(exc: Exception) -> bool:
    if isinstance(exc, AppException):
        return False
    if isinstance(exc, genai_errors.APIError):
        if exc.code == 400 and not _is_auth_or_key_error(exc):
            return any(token in _error_upper_text(exc) for token in _QUOTA_TEXT_TOKENS)
        return True
    return isinstance(exc, _TRANSIENT_EXC_TYPES)


def _summarize_gemini_error(exc: Exception) -> str:
    if isinstance(exc, genai_errors.APIError):
        return f"APIError(code={exc.code}, status={exc.status})"
    return type(exc).__name__


def _select_terminal_exception(errors: list[Exception]) -> Exception:
    for exc in reversed(errors):
        if _is_quota_error(exc):
            return exc
    for exc in reversed(errors):
        if isinstance(exc, _TRANSIENT_EXC_TYPES):
            return exc
        if isinstance(exc, genai_errors.APIError) and (exc.code or 0) >= 500:
            return exc
    return errors[-1]


class GeminiKeyPool:
    """Tracks priority-ordered Gemini API keys and per-(slot, model) cooldowns."""

    def __init__(
        self, slots: tuple[GeminiKeySlot, ...], *, clock: Callable[[], float] = time.monotonic
    ) -> None:
        if not slots:
            raise ValueError("GeminiKeyPool requires at least one GeminiKeySlot.")
        self.slots = slots
        self._clock = clock
        self._model_cooldowns: dict[tuple[str, str], float] = {}
        self._global_cooldowns: dict[str, float] = {}

    def ordered_slots(self, model: str) -> list[GeminiKeySlot]:
        """Return healthy slots in priority order, followed by cooled-down slots as last resort."""
        now = self._clock()
        norm_model = (model or "").strip().lower()
        healthy: list[GeminiKeySlot] = []
        cooled: list[GeminiKeySlot] = []
        for slot in self.slots:
            global_until = self._global_cooldowns.get(slot.slot_name, 0.0)
            model_until = self._model_cooldowns.get((slot.slot_name, norm_model), 0.0)
            if now >= global_until and now >= model_until:
                healthy.append(slot)
            else:
                cooled.append(slot)
        return healthy + cooled

    def record_success(self, slot_name: str, model: str) -> None:
        """Clear cooldowns after a slot succeeds on the given model."""
        norm_model = (model or "").strip().lower()
        self._model_cooldowns.pop((slot_name, norm_model), None)
        self._global_cooldowns.pop(slot_name, None)

    def record_failure(self, slot_name: str, model: str, exc: Exception) -> None:
        """Mark a slot cooled down based on error type (auth/quota/transient)."""
        now = self._clock()
        norm_model = (model or "").strip().lower()
        if _is_auth_or_key_error(exc):
            self._global_cooldowns[slot_name] = max(
                self._global_cooldowns.get(slot_name, 0.0),
                now + AUTH_KEY_COOLDOWN_SECONDS,
            )
            return

        if _is_quota_error(exc):
            upper = _error_upper_text(exc)
            duration = (
                DAILY_QUOTA_COOLDOWN_SECONDS
                if ("PER_DAY" in upper or "DAILY" in upper)
                else RATE_LIMIT_COOLDOWN_SECONDS
            )
            self._model_cooldowns[(slot_name, norm_model)] = max(
                self._model_cooldowns.get((slot_name, norm_model), 0.0),
                now + duration,
            )
            return

        if _should_failover_to_next_key(exc):
            self._model_cooldowns[(slot_name, norm_model)] = max(
                self._model_cooldowns.get((slot_name, norm_model), 0.0),
                now + TRANSIENT_COOLDOWN_SECONDS,
            )


class FailoverGeminiModels:
    """Async models adapter compatible with google.genai AsyncModels across key slots."""

    def __init__(self, pool: GeminiKeyPool) -> None:
        self._pool = pool

    async def generate_content(
        self, *, model: str, contents: Any, config: Any = None, **kwargs: Any
    ) -> Any:
        """Execute generate_content across priority-ordered Gemini API keys."""
        return await self._call_across_slots(
            operation="generate_content",
            model=model,
            invoker=lambda slot: slot.client.aio.models.generate_content(
                model=model, contents=contents, config=config, **kwargs
            ),
        )

    async def embed_content(
        self, *, model: str, contents: Any, config: Any = None, **kwargs: Any
    ) -> Any:
        """Execute embed_content across priority-ordered Gemini API keys."""
        return await self._call_across_slots(
            operation="embed_content",
            model=model,
            invoker=lambda slot: slot.client.aio.models.embed_content(
                model=model, contents=contents, config=config, **kwargs
            ),
        )

    async def generate_content_stream(
        self, *, model: str, contents: Any, config: Any = None, **kwargs: Any
    ) -> AsyncIterator[Any]:
        """Return an async stream that fails over keys cleanly before the first chunk yields."""
        ordered = self._pool.ordered_slots(model)

        async def _stream() -> AsyncIterator[Any]:
            errors: list[Exception] = []
            for idx, slot in enumerate(ordered):
                yielded_any = False
                try:
                    raw_stream = await slot.client.aio.models.generate_content_stream(
                        model=model,
                        contents=contents,
                        config=config,
                        **kwargs,
                    )
                    async for chunk in raw_stream:
                        if not yielded_any:
                            self._pool.record_success(slot.slot_name, model)
                            yielded_any = True
                        yield chunk
                    if not yielded_any:
                        self._pool.record_success(slot.slot_name, model)
                    return
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    if yielded_any or not _should_failover_to_next_key(exc):
                        raise
                    self._pool.record_failure(slot.slot_name, model, exc)
                    errors.append(exc)
                    has_next = idx < len(ordered) - 1
                    if not has_next:
                        raise _select_terminal_exception(errors) from exc
                    next_slot = ordered[idx + 1]
                    logger.warning(
                        "Gemini slot %s failed during generate_content_stream on model='%s' (%s); "
                        "switching to %s.",
                        slot.slot_name,
                        model,
                        _summarize_gemini_error(exc),
                        next_slot.slot_name,
                    )

        return _stream()

    async def _call_across_slots(
        self, *, operation: str, model: str, invoker: Callable[[GeminiKeySlot], Any]
    ) -> Any:
        ordered = self._pool.ordered_slots(model)
        errors: list[Exception] = []
        for idx, slot in enumerate(ordered):
            try:
                result = await invoker(slot)
                self._pool.record_success(slot.slot_name, model)
                return result
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                if not _should_failover_to_next_key(exc):
                    raise
                self._pool.record_failure(slot.slot_name, model, exc)
                errors.append(exc)
                has_next = idx < len(ordered) - 1
                if not has_next:
                    raise _select_terminal_exception(errors) from exc
                next_slot = ordered[idx + 1]
                logger.warning(
                    "Gemini slot %s failed during %s on model='%s' (%s); switching to %s.",
                    slot.slot_name,
                    operation,
                    model,
                    _summarize_gemini_error(exc),
                    next_slot.slot_name,
                )
        raise AssertionError("Unreachable")


class FailoverGeminiAio:
    """Async namespace exposing failover-wrapped models."""

    def __init__(self, pool: GeminiKeyPool) -> None:
        self.models = FailoverGeminiModels(pool)


class FailoverGeminiClient:
    """Drop-in replacement for genai.Client supporting prioritized multi-key failover."""

    def __init__(self, pool: GeminiKeyPool) -> None:
        self.pool = pool
        self.aio = FailoverGeminiAio(pool)

    def __getattr__(self, name: str) -> Any:
        return getattr(self.pool.slots[0].client, name)
