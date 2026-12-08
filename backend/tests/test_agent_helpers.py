import json

import httpx
import pytest

from app.agent import (
    Action,
    LlmFailure,
    _assistant_message,
    _tool_message,
    complete_chat,
    complete_chat_once,
    resolve_evidence_ref,
    short_evidence_ref,
)


class _Settings:
    llm_api_key = "test-key"
    llm_base_url = "http://127.0.0.1:9/v1"
    llm_model = "test-model"
    llm_temperature = 0
    llm_timeout_sec = 5


class _FakeResponse:
    def __init__(self, status_code, payload):
        self.status_code = status_code
        self._payload = payload

    def json(self):
        return self._payload


def test_short_evidence_ref_strips_investigation_prefix():
    assert short_evidence_ref("inv_1:s2:1") == "s2:1"
    assert short_evidence_ref("s2:1") == "s2:1"
    assert short_evidence_ref(123) == 123


def test_resolve_evidence_ref_resolves_short_and_unknown():
    known = {"inv_1:s1:1"}
    assert resolve_evidence_ref("inv_1:s1:1", "inv_1", known) == "inv_1:s1:1"
    assert resolve_evidence_ref("s1:1", "inv_1", known) == "inv_1:s1:1"
    assert resolve_evidence_ref("  s1:1  ", "inv_1", known) == "inv_1:s1:1"
    assert resolve_evidence_ref("s9:1", "inv_1", known) is None
    assert resolve_evidence_ref(None, "inv_1", known) is None


def test_assistant_message_includes_tool_call_and_reasoning():
    action = Action("思考", "query_kyc", {"customer_id": "C-1"}, "call_1", reasoning_content="内心活动")
    message = _assistant_message(action)
    assert message["role"] == "assistant"
    assert message["reasoning_content"] == "内心活动"
    call = message["tool_calls"][0]
    assert call["id"] == "call_1"
    assert call["function"]["name"] == "query_kyc"
    assert json.loads(call["function"]["arguments"]) == {"customer_id": "C-1"}


def test_assistant_message_omits_empty_reasoning():
    action = Action("思考", "query_kyc", {}, "call_1")
    assert "reasoning_content" not in _assistant_message(action)


def test_tool_message_shape():
    assert _tool_message(Action("", "query_kyc", {}, "call_1"), "结果") == {
        "role": "tool",
        "tool_call_id": "call_1",
        "content": "结果",
    }


@pytest.mark.asyncio
async def test_complete_chat_once_returns_action(monkeypatch):
    class Client:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def post(self, url, headers, json):
            return _FakeResponse(
                200,
                {
                    "choices": [
                        {
                            "message": {
                                "content": "x",
                                "tool_calls": [
                                    {"id": "c1", "function": {"name": "get_alert_detail", "arguments": '{"alert_id":"AL-004"}'}}
                                ],
                            }
                        }
                    ]
                },
            )

    monkeypatch.setattr("app.agent.httpx.AsyncClient", Client)
    action = await complete_chat_once([], _Settings())
    assert action.tool_name == "get_alert_detail"
    assert action.tool_args == {"alert_id": "AL-004"}


@pytest.mark.asyncio
async def test_complete_chat_once_maps_timeout(monkeypatch):
    class Client:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def post(self, *args, **kwargs):
            raise httpx.TimeoutException("timeout")

    monkeypatch.setattr("app.agent.httpx.AsyncClient", Client)
    with pytest.raises(LlmFailure) as exc_info:
        await complete_chat_once([], _Settings())
    assert exc_info.value.code == "LLM_TIMEOUT"


@pytest.mark.asyncio
async def test_complete_chat_once_maps_http_error(monkeypatch):
    class Client:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def post(self, *args, **kwargs):
            raise httpx.ConnectError("connect")

    monkeypatch.setattr("app.agent.httpx.AsyncClient", Client)
    with pytest.raises(LlmFailure) as exc_info:
        await complete_chat_once([], _Settings())
    assert exc_info.value.code == "LLM_ERROR"


@pytest.mark.asyncio
async def test_complete_chat_once_maps_non_2xx(monkeypatch):
    class Client:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def post(self, *args, **kwargs):
            return _FakeResponse(500, {"error": "boom"})

    monkeypatch.setattr("app.agent.httpx.AsyncClient", Client)
    with pytest.raises(LlmFailure) as exc_info:
        await complete_chat_once([], _Settings())
    assert exc_info.value.code == "LLM_ERROR"


@pytest.mark.asyncio
async def test_complete_chat_retries_then_returns_error_action(monkeypatch):
    calls = []

    async def once(messages, settings):
        calls.append(1)
        raise LlmFailure("LLM_TIMEOUT")

    async def fake_sleep(_):
        pass

    monkeypatch.setattr("app.agent.complete_chat_once", once)
    monkeypatch.setattr("app.agent.asyncio.sleep", fake_sleep)
    action = await complete_chat([], _Settings())
    assert len(calls) == 3
    assert action.error_code == "LLM_TIMEOUT"
    assert action.tool_name is None


@pytest.mark.asyncio
async def test_complete_chat_succeeds_on_retry(monkeypatch):
    attempts = []

    async def once(messages, settings):
        attempts.append(1)
        if len(attempts) == 1:
            raise LlmFailure("LLM_ERROR")
        return Action("ok", "get_alert_detail", {"alert_id": "AL-004"}, "c1")

    async def fake_sleep(_):
        pass

    monkeypatch.setattr("app.agent.complete_chat_once", once)
    monkeypatch.setattr("app.agent.asyncio.sleep", fake_sleep)
    action = await complete_chat([], _Settings())
    assert len(attempts) == 2
    assert action.tool_name == "get_alert_detail"
