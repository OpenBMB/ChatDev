"""Regression tests for empty text blocks in workflow messages."""

from entity.messages import AttachmentRef, Message, MessageBlock, MessageBlockType
from runtime.node.splitter import RegexSplitter
from utils.task_input import TaskInputBuilder


def test_blank_task_input_does_not_create_regex_matches():
    inputs = TaskInputBuilder.build_from_blocks("", [])
    splitter = RegexSplitter(r"\w+", on_no_match="empty")

    units = splitter.split(inputs)

    assert len(units) == 1
    assert units[0][0].text_content() == ""
    assert units[0][0].metadata["split_no_match"] is True


def test_empty_text_blocks_do_not_add_placeholders_to_mixed_input():
    attachment = MessageBlock(
        MessageBlockType.FILE,
        attachment=AttachmentRef(attachment_id="document", name="report.pdf"),
    )
    (message,) = TaskInputBuilder.build_from_blocks(
        "See report", [MessageBlock.text_block(""), attachment]
    )

    restored = Message.from_dict(message.to_dict())

    assert restored.text_content() == "See report\n[file attachment: report.pdf]"
