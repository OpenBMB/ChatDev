"""Tests for Gemini tool results built from text messages."""

import pytest

from entity.configs import AgentConfig
from entity.messages import Message, MessageRole
from runtime.node.agent.providers.gemini_provider import GeminiProvider


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ('[{"id": 1}, {"id": 2}]', {"result": [{"id": 1}, {"id": 2}]}),
        ("0", {"result": 0}),
        ("false", {"result": False}),
        ("null", {"result": None}),
        ('"found"', {"result": "found"}),
        ('{"count": 2}', {"count": 2}),
        ("no matches", {"result": "no matches"}),
        ("", {"result": ""}),
    ],
)
def test_gemini_tool_result_is_always_a_mapping(raw, expected):
    provider = GeminiProvider(AgentConfig(path="model", provider="gemini", base_url="", name="gemini"))
    message = Message(
        role=MessageRole.TOOL,
        content=raw,
        metadata={"tool_name": "lookup"},
        tool_call_id="lookup",
    )

    contents, _ = provider._build_contents([message])

    response = contents[0].parts[0].function_response
    assert response.name == "lookup"
    assert response.response == expected
