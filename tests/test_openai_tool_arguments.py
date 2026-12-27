"""Tool arguments must survive both Chat Completions and Responses conversion."""

import json
from types import SimpleNamespace

import pytest

from entity.configs import AgentConfig
from runtime.node.agent.providers.openai_provider import OpenAIProvider


@pytest.mark.parametrize(
    "arguments",
    [
        {"city": "北京", "options": {"nearby": True, "limit": None}},
        {},
        [{"name": "O'Brien"}],
        [],
        '{ "city": "Paris" }',
    ],
)
def test_structured_arguments_round_trip_through_tool_call_and_history(arguments):
    provider = OpenAIProvider(AgentConfig(path="model", provider="openai", base_url="", name="openai"))
    function = SimpleNamespace(name="lookup", arguments=arguments)
    call = SimpleNamespace(id=None, function=function)
    message = SimpleNamespace(content=None, tool_calls=[call])
    response = SimpleNamespace(choices=[SimpleNamespace(message=message)])
    timeline = []

    parsed = provider._deserialize_chat_response(response).tool_calls[0]
    provider._append_chat_response_output(timeline, response)
    replay = timeline[0]["tool_calls"][0]
    responses_call = provider._parse_tool_call({"name": "lookup", "arguments": arguments})

    assert parsed.id == replay["id"]
    assert parsed.arguments == replay["function"]["arguments"] == responses_call.arguments
    if isinstance(arguments, str):
        assert parsed.arguments == arguments
    else:
        assert json.loads(parsed.arguments) == arguments
