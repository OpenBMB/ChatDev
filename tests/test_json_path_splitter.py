import json

import pytest

from entity.configs.dynamic_base import SplitConfig
from entity.messages import Message, MessageRole
from runtime.node.splitter import create_splitter_from_config


@pytest.mark.parametrize(
    ("path", "payload"),
    [
        ("$.items[*]", {"items": ["one", "two"]}),
        ("$.data.items", {"data": {"items": ["one", "two"]}}),
        ("$[*]", ["one", "two"]),
        ("$", ["one", "two"]),
        ("data.0.items", {"data": [{"items": ["one", "two"]}]}),
        ("items[*]", {"items[*]": ["one", "two"]}),
    ],
)
def test_configured_json_path_splits_each_array_item(path, payload):
    config = SplitConfig.from_dict(
        {"type": "json_path", "config": {"json_path": path}}, path="split"
    )
    message = Message(role=MessageRole.USER, content=json.dumps(payload))

    units = create_splitter_from_config(config).split([message])

    assert [[item.text_content() for item in unit] for unit in units] == [["one"], ["two"]]


@pytest.mark.parametrize(
    ("path", "payloads", "expected"),
    [
        ("$.items[*]", ['{"items":"one"}', '{"items":["two"]}'], ["two"]),
        ("$.items[*]", ['{"items":[]}'], []),
        ("$[*]", ["[]"], []),
        ("$.items[*]", ["{}"], []),
        ("$.items[*]", ["plain text"], ["plain text"]),
        ("items", ["{}"], ["{}"]),
    ],
)
def test_json_path_split_handles_empty_or_unmatched_inputs(path, payloads, expected):
    config = SplitConfig.from_dict(
        {"type": "json_path", "config": {"json_path": path}}, path="split"
    )
    messages = [Message(role=MessageRole.USER, content=text) for text in payloads]

    units = create_splitter_from_config(config).split(messages)

    assert [[item.text_content() for item in unit] for unit in units] == [[text] for text in expected]
