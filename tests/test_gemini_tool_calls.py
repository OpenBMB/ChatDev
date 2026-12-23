import pytest
from google.genai import types

from entity.configs import AgentConfig
from entity.messages import FunctionCallOutputEvent, Message, MessageRole
from runtime.node.agent.providers.gemini_provider import GeminiProvider


@pytest.fixture
def provider():
    return GeminiProvider(AgentConfig(path="model", provider="gemini", base_url="", name="gemini"))


def test_same_function_calls_keep_their_distinct_ids(provider):
    parts = [
        types.Part(function_call=types.FunctionCall(name="weather", id=call_id, args={"city": city}))
        for call_id, city in [("call-1", "Paris"), ("call-2", "Rome")]
    ]
    _, calls = provider._parse_candidate_parts(parts)
    assert [call.id for call in calls] == ["call-1", "call-2"]
    assert [call.function_name for call in calls] == ["weather", "weather"]


@pytest.mark.parametrize("call_id, expected_id", [("call-2", "call-2"), ("weather", None)])
def test_tool_outputs_preserve_distinct_ids_and_omit_name_fallback(provider, call_id, expected_id):
    timeline = [
        FunctionCallOutputEvent(call_id=call_id, function_name="weather", output_text="sunny"),
        Message(
            role=MessageRole.TOOL,
            tool_call_id=call_id,
            metadata={"tool_name": "weather"},
            content="sunny",
        ),
    ]
    contents, _ = provider._build_contents(timeline)

    assert len(contents) == 2
    for content in contents:
        response = content.parts[0].function_response
        assert response.name == "weather"
        assert response.id == expected_id
        assert response.response == {"result": "sunny"}


def test_call_without_id_keeps_function_name_fallback(provider):
    call = provider._build_tool_call_payload(types.FunctionCall(name="weather"))
    assert call.id == "weather"
