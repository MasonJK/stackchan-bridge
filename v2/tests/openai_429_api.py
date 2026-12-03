"""Bounded request recovery and safe diagnostics at the real provider boundary."""

import asyncio
from datetime import datetime, timezone
import json
from time import monotonic

import httpx
import pytest
from fastapi.testclient import TestClient

from v2 import providers
from v2.app import SCENARIOS, compare_scenario, create_app
from v2.openai_errors import advised_delay, diagnostics, retry_after_seconds
from v2.providers import OpenAIProvider, ProviderError, Settings
from v2.replies import DialogueReply
from v2.tests.api import BASE, FIRST, INSTRUCTIONS

KEY = "sk-synthetic-private-key"
TEXT = "안녕하세요!"


def success():
    return httpx.Response(200, headers={"x-request-id": "req_ok1"}, json={"status": "completed", "output": [
        {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": TEXT}]},
    ]})


def throttled(code="rate_limit_exceeded", kind="rate_limit_error", **headers):
    return httpx.Response(429, headers=headers, json={"error": {
        "type": kind, "code": code, "message": f"Sensitive input: {KEY} and private dialogue",
    }})


@pytest.mark.parametrize(("code", "kind", "category"), [
    ("insufficient_quota", "insufficient_quota", "quota"),
    ("credit_balance_exhausted", "insufficient_quota", "quota"),
    ("project_spend_limit_exceeded", "insufficient_quota", "quota"),
    ("organization_usage_limit_exceeded", "insufficient_quota", "quota"),
    ("unrecognized", "other", "unknown_429"),
])
def test_persistent_or_unknown_429_returns_safe_fields_without_retry(code, kind, category):
    async def run():
        calls = []

        def transport(request):
            calls.append(request)
            return throttled(code, kind, **{"retry-after": "10", "x-request-id": "req_234abc",
                                            "x-ratelimit-reset-tokens": "2m5s"})

        async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as client:
            provider = OpenAIProvider(Settings(api_key=KEY), client)
            with pytest.raises(ProviderError) as failure:
                await provider.reply([FIRST], INSTRUCTIONS)
            error = failure.value
            assert error.status == 429 and error.category == category and error.attempts == 1
            assert error.diagnostic["code"] == code and error.diagnostic["type"] == kind
            assert error.diagnostic["retryAfterSeconds"] == 10
            assert error.diagnostic["rateLimits"]["x-ratelimit-reset-tokens"] == "2m5s"
            assert error.diagnostic["requestId"] == "req_234abc"
            assert error.diagnostic["source"] == "openai"
            combined = str(error) + json.dumps(error.diagnostic, ensure_ascii=False)
            assert KEY not in combined and "private dialogue" not in combined
            assert len(calls) == 1

    asyncio.run(run())


@pytest.mark.parametrize("body", ["invalid", "null", '{"error":["bad"]}', '{"error":{"message":9,"code":[]}}'])
def test_malformed_429_is_unknown_even_with_retry_headers(body):
    response = httpx.Response(429, headers={"Retry-After": "40"}, content=body)
    result = diagnostics(response, "gpt-6-luna", "openai")
    assert result["category"] == "unknown_429"
    assert result["type"] is None and result["code"] is None


def test_retry_guidance_parses_seconds_dates_and_exhausted_dimensions():
    now = datetime(2026, 11, 21, 6, 0, 0, tzinfo=timezone.utc)
    assert retry_after_seconds("Sat, 21 Nov 2026 06:00:09 GMT", now) == 9
    assert retry_after_seconds("0.25") == .25
    assert retry_after_seconds("invalid") is None
    response = throttled(**{"x-ratelimit-remaining-requests": "0", "x-ratelimit-reset-requests": "1s250ms",
                            "x-ratelimit-remaining-project-tokens": "0", "x-ratelimit-reset-project-tokens": "3s"})
    assert advised_delay(diagnostics(response, "gpt-6-luna", "openai")) == 3
    invalid = throttled(KEY, KEY, **{"x-request-id": KEY, "x-ratelimit-reset-tokens": KEY, "x-unknown": KEY})
    assert KEY not in str(diagnostics(invalid, KEY, "openai"))


def test_normal_conversation_recovers_from_confirmed_transient_rate_limit():
    async def run():
        calls = []

        def transport(request):
            calls.append(monotonic())
            return throttled(**{"retry-after": "0.05"}) if len(calls) == 1 else success()

        async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as client:
            provider = OpenAIProvider(Settings(api_key=KEY), client)
            reply = await provider.reply([FIRST], INSTRUCTIONS)
            assert reply.text == TEXT and reply.attempts == 2
            assert calls[1] - calls[0] >= .045

    asyncio.run(run())


def test_retry_limit_jitter_fallback_and_shared_long_cooldown(monkeypatch):
    monkeypatch.setattr(providers, "uniform", lambda *_: .001)

    async def run():
        calls = []

        def transport(request):
            calls.append(request)
            return throttled() if len(calls) <= 3 else throttled(**{"retry-after": "90"})

        async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as client:
            provider = OpenAIProvider(Settings(api_key=KEY), client)
            for attempts, total in [(3, 3), (1, 4), (0, 4)]:
                with pytest.raises(ProviderError) as failure:
                    await provider.reply([FIRST], INSTRUCTIONS)
                assert failure.value.category == "rate_limit" and failure.value.attempts == attempts
                assert len(calls) == total
            result = await provider.diagnose()
            assert result["attempts"] == 0 and len(calls) == 4

    asyncio.run(run())


def test_cancel_during_backoff_releases_shared_gate_without_sending_a_retry():
    async def run():
        entered = asyncio.Event()
        calls = []

        def transport(request):
            calls.append(request)
            entered.set()
            return throttled(**{"retry-after": "6"})

        async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as client:
            provider = OpenAIProvider(Settings(api_key=KEY), client)
            task = asyncio.create_task(provider.reply([FIRST], INSTRUCTIONS))
            await entered.wait()
            while not provider.last_diagnostic:
                await asyncio.sleep(0)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            diagnosis = await asyncio.wait_for(provider.diagnose(), timeout=.4)
            assert diagnosis["attempts"] == 0
            assert len(calls) == 1

    asyncio.run(run())


def test_concurrent_requests_do_not_pass_an_existing_rate_limit_backoff():
    async def run():
        pending = asyncio.Event()
        submitted = []

        def transport(request):
            submitted.append(json.loads(request.content)["input"][-1]["content"])
            if len(submitted) == 1:
                pending.set()
                return throttled(**{"retry-after": "0.03"})
            return success()

        async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as client:
            provider = OpenAIProvider(Settings(api_key=KEY), client)
            first = asyncio.create_task(provider.reply([{"role": "user", "content": "first"}], INSTRUCTIONS))
            await pending.wait()
            second = asyncio.create_task(provider.reply([{"role": "user", "content": "second"}], INSTRUCTIONS))
            await asyncio.gather(first, second)
            assert submitted == ["first", "first", "second"]
    asyncio.run(run())


def test_diagnostic_status_and_click_make_one_text_request_without_private_data():
    requests = []

    def transport(request):
        requests.append(json.loads(request.content))
        return throttled(**{"retry-after": "2", "x-request-id": "req_abc123"})

    settings = Settings(api_key=KEY, key_source=".env")
    upstream = httpx.AsyncClient(transport=httpx.MockTransport(transport))
    try:
        with TestClient(create_app(settings, OpenAIProvider(settings, upstream)), base_url=BASE) as client:
            status = client.get("/api/openai/diagnose").json()
            assert status == {"model": "gpt-6-luna", "mode": "openai", "keyLoaded": True,
                              "keySource": ".env", "structuredReplies": True, "lastResponse": None}
            assert not requests
            result = client.post("/api/openai/diagnose", json={})
            assert result.status_code == 200
            assert result.json()["diagnostic"]["category"] == "rate_limit"
            assert result.json()["diagnostic"]["attempts"] == 1
            assert result.json()["diagnostic"]["requestId"] == "req_abc123"
            assert KEY not in result.text
            assert client.get("/api/openai/diagnose").json()["lastResponse"]["code"] == "rate_limit_exceeded"
    finally:
        asyncio.run(upstream.aclose())
    assert len(requests) == 1
    assert requests[0]["input"] == [{"role": "user", "content": "안녕."}]
    assert requests[0]["store"] is False


def test_configured_benchmark_pacing_applies_to_gpt_and_gpt_only_resume():
    class Baseline:
        def __init__(self):
            self.times = []

        async def reply(self, messages, instructions, *, fixed_reply):
            self.times.append(monotonic())
            return DialogueReply(fixed_reply)

    model = Baseline()
    with TestClient(create_app(Settings(mock=True, benchmark_interval_ms=70), model), base_url=BASE) as client:
        first = client.post("/api/jev/benchmark", json={"scenarioId": "positive-01"})
        second = client.post("/api/jev/benchmark", json={"scenarioId": "positive-02", "gptOnly": True})
        assert first.status_code == second.status_code == 200
        assert second.json()["jev"] is None
        assert model.times[1] - model.times[0] >= .06


def test_real_benchmark_transport_has_one_retry_layer():
    scenario = SCENARIOS["positive-01"]
    calls = []

    def transport(request):
        calls.append(request)
        if len(calls) == 1:
            return throttled(**{"retry-after": "0"})
        text = json.dumps({"text": scenario["reply"], "emotion": "joy", "intensity": .7, "durationMs": 2000})
        return httpx.Response(200, json={"status": "completed", "output": [
            {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": text}]},
        ]})

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as client:
            model = OpenAIProvider(Settings(api_key=KEY), client)
            result = await compare_scenario(model, None, scenario, gpt_only=True)
            assert result["llm"]["emotion"] == "joy" and result["llm"]["attempts"] == 2
    asyncio.run(run())
    assert len(calls) == 2
