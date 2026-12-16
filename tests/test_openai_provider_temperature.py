"""Tests for OpenAIProvider temperature payload handling."""

from types import SimpleNamespace

from entity.messages import Message, MessageRole
from runtime.node.agent.providers.openai_provider import OpenAIProvider


def _make_provider(params=None):
    config = SimpleNamespace(
        base_url="https://example.com/v1",
        api_key="test-key",
        name="claude-sonnet-5-5",
        provider="openai",
        params=params or {},
    )
    return OpenAIProvider(config)


def test_build_payloads_omit_temperature_when_unconfigured():
    provider = _make_provider(params={})
    messages = [Message(role=MessageRole.USER, content="hello")]

    responses_payload = provider._build_request_payload(messages, tool_specs=None, raw_params={})
    chat_payload = provider._build_chat_payload(messages, tool_specs=None, raw_params={})

    assert "temperature" not in responses_payload
    assert "temperature" not in chat_payload


def test_build_payloads_include_temperature_when_configured():
    provider = _make_provider(params={"temperature": 0.3})
    messages = [Message(role=MessageRole.USER, content="hello")]

    responses_payload = provider._build_request_payload(
        messages, tool_specs=None, raw_params={"temperature": 0.3}
    )
    chat_payload = provider._build_chat_payload(
        messages, tool_specs=None, raw_params={"temperature": 0.3}
    )

    assert responses_payload["temperature"] == 0.3
    assert chat_payload["temperature"] == 0.3


def test_build_payloads_omit_temperature_when_explicitly_none():
    provider = _make_provider(params={"temperature": 0.7})
    messages = [Message(role=MessageRole.USER, content="hello")]

    responses_payload = provider._build_request_payload(
        messages, tool_specs=None, raw_params={"temperature": None}
    )
    chat_payload = provider._build_chat_payload(
        messages, tool_specs=None, raw_params={"temperature": None}
    )

    assert "temperature" not in responses_payload
    assert "temperature" not in chat_payload
