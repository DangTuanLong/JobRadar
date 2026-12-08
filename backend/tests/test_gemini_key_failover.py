"""Unit tests for 3-key Gemini API failover, cooldowns, streaming, and log scrubbing."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from types import SimpleNamespace
from typing import Any

import pytest
from google.genai import errors as genai_errors

from app.core.config import Settings
from app.services.gemini_key_pool import (
    RATE_LIMIT_COOLDOWN_SECONDS,
    FailoverGeminiClient,
    GeminiKeyPool,
    GeminiKeySlot,
)


class _StubAsyncModels:
    def __init__(
        self,
        *,
        on_generate: Any = None,
        on_stream: Any = None,
        on_embed: Any = None,
    ) -> None:
        self._on_generate = on_generate
        self._on_stream = on_stream
        self._on_embed = on_embed

    async def generate_content(self, *, model: str, contents: Any, config: Any = None) -> Any:
        return await self._on_generate(model, contents, config)

    async def generate_content_stream(
        self, *, model: str, contents: Any, config: Any = None
    ) -> AsyncIterator[Any]:
        return self._on_stream(model, contents, config)

    async def embed_content(self, *, model: str, contents: Any, config: Any = None) -> Any:
        return await self._on_embed(model, contents, config)


def _stub_slot(index: int, slot_name: str, **callbacks: Any) -> GeminiKeySlot:
    models = _StubAsyncModels(**callbacks)
    client = SimpleNamespace(aio=SimpleNamespace(models=models))
    return GeminiKeySlot(slot_name=slot_name, index=index, client=client)  # type: ignore[arg-type]


def test_settings_gemini_key_slots_orders_and_deduplicates() -> None:
    """gemini_key_slots preserves 1->2->3 order while dropping empty or duplicate keys."""
    cfg = Settings(
        _env_file=None,
        GEMINI_API_KEY="  secret-key-alpha-111 ",
        GEMINI_API_KEY2="secret-key-alpha-111",
        GEMINI_API_KEY3=" secret-key-gamma-333 ",
    )
    assert cfg.gemini_key_slots == (
        ("GEMINI_API_KEY", "secret-key-alpha-111"),
        ("GEMINI_API_KEY3", "secret-key-gamma-333"),
    )


@pytest.mark.asyncio
async def test_failover_key1_quota_to_key2_auth_error_to_key3_and_scrubs_logs(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Exhausting Key 1 (429) and Key 2 (403) falls through to Key 3 without leaking keys."""
    calls: list[str] = []
    err_429 = genai_errors.ClientError(
        429,
        {"error": {"code": 429, "status": "RESOURCE_EXHAUSTED", "message": "Quota exceeded"}},
    )
    err_403 = genai_errors.ClientError(
        403,
        {
            "error": {
                "code": 403,
                "status": "PERMISSION_DENIED",
                "message": "Invalid secret-key-beta-222",
            }
        },
    )

    async def fail_429(*_args: Any) -> Any:
        calls.append("slot1")
        raise err_429

    async def fail_403(*_args: Any) -> Any:
        calls.append("slot2")
        raise err_403

    async def ok_slot3(*_args: Any) -> Any:
        calls.append("slot3")
        return SimpleNamespace(text="ok-from-key3")

    pool = GeminiKeyPool(
        (
            _stub_slot(1, "GEMINI_API_KEY", on_generate=fail_429),
            _stub_slot(2, "GEMINI_API_KEY2", on_generate=fail_403),
            _stub_slot(3, "GEMINI_API_KEY3", on_generate=ok_slot3),
        )
    )
    client = FailoverGeminiClient(pool)

    with caplog.at_level(logging.WARNING):
        res = await client.aio.models.generate_content(
            model="gemini-3.5-flash-lite", contents="hello"
        )

    assert res.text == "ok-from-key3"
    assert calls == ["slot1", "slot2", "slot3"]
    log_text = " ".join(rec.message for rec in caplog.records)
    assert "GEMINI_API_KEY" in log_text and "GEMINI_API_KEY2" in log_text
    assert "secret-key-alpha-111" not in log_text
    assert "secret-key-beta-222" not in log_text


@pytest.mark.asyncio
async def test_cooldown_skips_rate_limited_slot_until_expiry() -> None:
    """After a 429 on Key 1, subsequent calls prefer Key 2 until cooldown expires."""
    now = [100.0]
    calls: list[str] = []
    key1_fail = [True]
    err_429 = genai_errors.ClientError(
        429, {"error": {"code": 429, "status": "RESOURCE_EXHAUSTED"}}
    )

    async def on_k1(*_args: Any) -> Any:
        calls.append("k1")
        if key1_fail[0]:
            raise err_429
        return SimpleNamespace(text="k1-recovered")

    async def on_k2(*_args: Any) -> Any:
        calls.append("k2")
        return SimpleNamespace(text="k2-ok")

    pool = GeminiKeyPool(
        (_stub_slot(1, "GEMINI_API_KEY", on_generate=on_k1),
         _stub_slot(2, "GEMINI_API_KEY2", on_generate=on_k2)),
        clock=lambda: now[0],
    )
    client = FailoverGeminiClient(pool)

    r1 = await client.aio.models.generate_content(model="gemini-4-hydrogen", contents="a")
    r2 = await client.aio.models.generate_content(model="gemini-4-hydrogen", contents="b")
    assert r1.text == "k2-ok" and r2.text == "k2-ok"
    assert calls == ["k1", "k2", "k2"]

    now[0] += RATE_LIMIT_COOLDOWN_SECONDS + 1.0
    key1_fail[0] = False
    r3 = await client.aio.models.generate_content(model="gemini-4-hydrogen", contents="c")
    assert r3.text == "k1-recovered"
    assert calls == ["k1", "k2", "k2", "k1"]


@pytest.mark.asyncio
async def test_non_auth_bad_request_fails_fast_without_trying_other_keys() -> None:
    """A genuine 400 INVALID_ARGUMENT schema error must fail fast on Key 1."""
    calls: list[str] = []
    err_400 = genai_errors.ClientError(
        400, {"error": {"code": 400, "status": "INVALID_ARGUMENT", "message": "Invalid schema"}}
    )

    async def bad_schema(*_args: Any) -> Any:
        calls.append("k1")
        raise err_400

    async def ok_k2(*_args: Any) -> Any:
        calls.append("k2")
        return SimpleNamespace(text="should-not-run")

    pool = GeminiKeyPool(
        (_stub_slot(1, "GEMINI_API_KEY", on_generate=bad_schema),
         _stub_slot(2, "GEMINI_API_KEY2", on_generate=ok_k2))
    )
    client = FailoverGeminiClient(pool)

    with pytest.raises(genai_errors.ClientError):
        await client.aio.models.generate_content(model="gemini-4-hydrogen", contents="x")
    assert calls == ["k1"]


@pytest.mark.asyncio
async def test_stream_failover_on_first_chunk_and_no_replay_after_yield() -> None:
    """Streaming switches keys if Key 1 fails before chunk 1, but never replays mid-stream."""
    err_429 = genai_errors.ClientError(
        429, {"error": {"code": 429, "status": "RESOURCE_EXHAUSTED"}}
    )
    stream_calls: list[str] = []

    def s1_fail_first(*_args: Any) -> AsyncIterator[Any]:
        stream_calls.append("s1")

        async def _gen() -> AsyncIterator[Any]:
            if False:
                yield None
            raise err_429

        return _gen()

    def s2_ok(*_args: Any) -> AsyncIterator[Any]:
        stream_calls.append("s2")

        async def _gen() -> AsyncIterator[Any]:
            yield SimpleNamespace(text="A ")
            yield SimpleNamespace(text="B")

        return _gen()

    pool = GeminiKeyPool(
        (_stub_slot(1, "GEMINI_API_KEY", on_stream=s1_fail_first),
         _stub_slot(2, "GEMINI_API_KEY2", on_stream=s2_ok))
    )
    client = FailoverGeminiClient(pool)
    stream = await client.aio.models.generate_content_stream(
        model="gemini-3.5-flash-lite", contents="hi"
    )
    chunks = [chunk.text async for chunk in stream]
    assert chunks == ["A ", "B"]
    assert stream_calls == ["s1", "s2"]

    # Mid-stream failure after yielding 1st chunk must NOT fail over and duplicate chunk 1.
    mid_calls: list[str] = []

    def s1_mid_drop(*_args: Any) -> AsyncIterator[Any]:
        mid_calls.append("s1")

        async def _gen() -> AsyncIterator[Any]:
            yield SimpleNamespace(text="partial-")
            raise genai_errors.ServerError(503, {"error": {"status": "UNAVAILABLE"}})

        return _gen()

    pool2 = GeminiKeyPool(
        (_stub_slot(1, "GEMINI_API_KEY", on_stream=s1_mid_drop),
         _stub_slot(2, "GEMINI_API_KEY2", on_stream=s2_ok))
    )
    client2 = FailoverGeminiClient(pool2)
    received: list[str] = []
    with pytest.raises(genai_errors.ServerError):
        stream2 = await client2.aio.models.generate_content_stream(
            model="gemini-3.5-flash-lite", contents="hi"
        )
        async for chunk in stream2:
            received.append(chunk.text)
    assert received == ["partial-"]
    assert mid_calls == ["s1"]


@pytest.mark.asyncio
async def test_embed_content_failover_across_three_keys() -> None:
    """embed_content fails over sequentially Key 1 -> Key 2 -> Key 3."""
    calls: list[str] = []

    async def e1(*_args: Any) -> Any:
        calls.append("k1")
        raise genai_errors.ClientError(429, {"error": {"status": "RESOURCE_EXHAUSTED"}})

    async def e2(*_args: Any) -> Any:
        calls.append("k2")
        raise genai_errors.ServerError(503, {"error": {"status": "UNAVAILABLE"}})

    async def e3(*_args: Any) -> Any:
        calls.append("k3")
        return SimpleNamespace(embeddings=[[0.1, 0.2]])

    pool = GeminiKeyPool(
        (
            _stub_slot(1, "GEMINI_API_KEY", on_embed=e1),
            _stub_slot(2, "GEMINI_API_KEY2", on_embed=e2),
            _stub_slot(3, "GEMINI_API_KEY3", on_embed=e3),
        )
    )
    client = FailoverGeminiClient(pool)
    out = await client.aio.models.embed_content(model="gemini-embedding-001", contents=["hello"])
    assert out.embeddings == [[0.1, 0.2]]
    assert calls == ["k1", "k2", "k3"]
