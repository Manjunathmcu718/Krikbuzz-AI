import asyncio
import json
import logging
from unittest.mock import Mock

import httpx
import pytest

from app.config import Settings
from app.llm import LLMClient

pytestmark = pytest.mark.anyio


@pytest.fixture
def settings():
    # Explicit values keep these tests independent of the developer's .env.
    return Settings(
        _env_file=None, database_url="unused", jwt_secret="unused",
        admin_email="test@example.com", admin_password="unused",
        gemini_api_key="secret-one", gemini_model="test-gemini",
        mistral_api_key="secret-two", mistral_model="test-mistral",
        openrouter_api_key="secret-three", openrouter_model="test/router",
        groq_api_key="", groq_model="",
    )


async def test_gemini_failure_then_mistral_success(settings, caplog):
    requests = []

    def handler(request):
        requests.append(request)
        if len(requests) == 1:
            return httpx.Response(429, text="private error body")
        return httpx.Response(200, json={"choices": [{"message": {"content": "ALLOW"}}]})

    caplog.set_level(logging.INFO)
    fallback = Mock(return_value="local")
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        result = await LLMClient(settings, http).complete(
            "classify", "private message", temperature=0, fallback=fallback
        )
    assert result == "ALLOW"
    fallback.assert_not_called()
    gemini, mistral = requests
    assert str(gemini.url) == (
        "https://generativelanguage.googleapis.com/v1beta/models/test-gemini:generateContent"
    )
    assert gemini.headers["x-goog-api-key"] == "secret-one"
    assert json.loads(gemini.content)["generationConfig"]["temperature"] == 0
    assert str(mistral.url) == "https://api.mistral.ai/v1/chat/completions"
    assert mistral.headers["authorization"] == "Bearer secret-two"
    assert json.loads(mistral.content)["model"] == "test-mistral"
    assert json.loads(mistral.content)["temperature"] == 0
    assert "gemini HTTP 429" in caplog.text and "mistral answered" in caplog.text
    assert "secret-" not in caplog.text and "private" not in caplog.text


async def test_all_providers_fail_then_local_fallback(settings, monkeypatch, caplog):
    hosts = []

    async def handler(request):
        hosts.append(request.url.host)
        if len(hosts) == 1:
            await asyncio.sleep(1)
        if len(hosts) == 2:
            raise httpx.ConnectError("do not log secret-two")
        return httpx.Response(503)

    monkeypatch.setattr("app.llm.PROVIDER_TIMEOUT", 0.03)
    fallback = Mock(return_value="No match data available.")
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        result = await LLMClient(settings, http).complete("system", "question", fallback=fallback)
    assert hosts == ["generativelanguage.googleapis.com", "api.mistral.ai", "openrouter.ai"]
    assert "gemini timeout" in caplog.text and "secret-two" not in caplog.text
    assert result == "No match data available."
    fallback.assert_called_once_with()


async def test_invalid_answers_continue_to_openrouter(settings):
    requests = []

    def handler(request):
        requests.append(request)
        if len(requests) == 1:
            return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "?"}]}}]})
        if len(requests) == 2:
            return httpx.Response(200, json={"choices": []})
        return httpx.Response(200, json={"choices": [{"message": {"content": "BLOCK: threat"}}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        answer = await LLMClient(settings, http).complete(
            "classify", "message", fallback=lambda: "ALLOW", validate=lambda s: s.startswith("BLOCK")
        )
    assert answer == "BLOCK: threat"
    assert str(requests[2].url) == "https://openrouter.ai/api/v1/chat/completions"
    assert requests[2].headers["authorization"] == "Bearer secret-three"
    assert json.loads(requests[2].content)["model"] == "test/router"


async def test_partial_configuration_and_broken_callback_do_not_crash(settings, caplog):
    settings.gemini_model = settings.mistral_api_key = settings.openrouter_model = ""
    request = Mock()
    fallback = Mock(side_effect=ValueError("private callback data"))
    async with httpx.AsyncClient(transport=httpx.MockTransport(request)) as http:
        result = await LLMClient(settings, http).complete("system", "question", fallback=fallback)
    request.assert_not_called()
    assert result == ""
    assert "private callback data" not in caplog.text

@pytest.mark.parametrize("status", [429, 503])
async def test_transient_status_cools_down_provider(settings, status):
    requests = []
    def handler(request):
        requests.append(request)
        return httpx.Response(status)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = LLMClient(settings, http)
        client.providers = (("gemini", "key", "model"),)
        assert await client.complete("sys", "prompt", fallback=lambda: "local") == "local"
        assert await client.complete("sys", "prompt", fallback=lambda: "local") == "local"
        assert len(requests) == 1
        client.cooldowns["gemini"] = 0
        assert await client.complete("sys", "prompt", fallback=lambda: "local") == "local"
        assert len(requests) == 2


async def test_retry_after_and_groq_fallback(settings):
    calls = []
    settings.groq_api_key, settings.groq_model = "test", "example-model"
    settings.mistral_api_key = settings.openrouter_api_key = ""

    def handler(request):
        calls.append(request.url.host)
        if request.url.host == "api.groq.com":
            assert request.url.path == "/openai/v1/chat/completions"
            return httpx.Response(200, json={"choices": [{"message": {"content": "OK"}}]})
        return httpx.Response(429, headers={"Retry-After": "75"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = LLMClient(settings, http)
        before = asyncio.get_running_loop().time()
        for _ in range(2):
            assert await client.complete("sys", "q", fallback=lambda: "local") == "OK"
        assert client.cooldowns["gemini"] >= before + 75
        assert calls == ["generativelanguage.googleapis.com", "api.groq.com", "api.groq.com"]


async def test_busy_provider_falls_through_without_queuing(settings):
    from app.llm import MAX_IN_FLIGHT

    client = LLMClient(settings, None)
    client.in_flight["gemini"] = MAX_IN_FLIGHT

    async def request(name, *args):
        assert name == "mistral"
        return "OK"

    client._request = request
    assert await client.complete("sys", "q", fallback=lambda: "local") == "OK"
    assert client.in_flight["mistral"] == 0


async def test_structured_quota_delay_and_header_precedence():
    from app.llm import retry_delay

    info = {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "8.25s"}
    response = httpx.Response(429, json={"error": {"details": [info]}})
    assert retry_delay(response) == 8.25
    response.headers["Retry-After"] = "41"
    assert retry_delay(response) == 41
    assert retry_delay(httpx.Response(429, text="no details")) == 30
