"""Message serialization across workflow nodes."""

from entity.messages import Message, MessageRole, ToolCallPayload, deserialize_messages, serialize_messages


def test_tool_call_metadata_survives_message_round_trip():
    call = ToolCallPayload(
        id="call_1",
        function_name="search",
        arguments='{"query": "weather"}',
        metadata={"gemini_thought_signature_b64": "AQID"},
    )
    message = Message(role=MessageRole.ASSISTANT, content="", tool_calls=[call])

    [restored] = deserialize_messages(serialize_messages([message]))

    assert restored.tool_calls == [call]
    assert "metadata" not in call.to_openai_dict()


def test_tool_call_without_metadata_keeps_existing_shape():
    call = ToolCallPayload(id="call_1", function_name="search", arguments="{}")
    message = Message(role=MessageRole.ASSISTANT, content="", tool_calls=[call])

    assert message.to_dict()["tool_calls"] == [call.to_openai_dict()]
