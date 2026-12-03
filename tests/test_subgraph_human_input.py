import asyncio
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from utils.attachments import AttachmentStore


def single_node_graph(node):
    return {
        "id": node["id"],
        "nodes": [node],
        "edges": [],
        "start": [node["id"]],
        "end": [node["id"]],
    }


def prompt_graph(depth):
    graph = single_node_graph(
        {
            "id": "reviewer",
            "type": "human",
            "config": {"description": "Review the draft"},
        }
    )
    for i in range(depth):
        graph = single_node_graph(
            {
                "id": f"child_{i}",
                "type": "subgraph",
                "config": {"type": "config", "config": graph},
            }
        )
    return graph


@pytest.mark.parametrize("depth", [0, 1, 2])
def test_web_workflow_routes_human_input_to_its_graph(tmp_path, monkeypatch, depth):
    monkeypatch.chdir(tmp_path)
    from server_main import app

    monkeypatch.setattr("server.state.websocket_manager", None)
    designs = tmp_path / "yaml_instance"
    designs.mkdir()
    graph = prompt_graph(depth)
    outer_node = graph["end"][0]
    graph["nodes"].append(
        {
            "id": "publish",
            "type": "agent",
            "config": {"name": "test", "provider": "openai", "role": "Write report"},
        }
    )
    graph["edges"].append({"from": outer_node, "to": "publish", "trigger": True})
    graph["end"] = ["publish"]
    (designs / "review.yaml").write_text(yaml.safe_dump({"graph": graph}))

    def write_report(executor, _node, inputs):
        # Only the model's work is synthetic; the real workspace hook registers its output.
        (
            executor.context.global_state["python_workspace_root"] / "result.txt"
        ).write_bytes(b"published")
        return inputs

    monkeypatch.setattr(
        "runtime.node.executor.agent_executor.AgentNodeExecutor.execute", write_report
    )

    session_id = "review-session"
    completed = False

    async def bounded_app(scope, receive, send):
        if scope["type"] != "websocket":
            return await app(scope, receive, send)
        try:
            async with asyncio.timeout(10):
                await app(scope, receive, send)
        except TimeoutError:
            await send(
                {
                    "type": "websocket.close",
                    "code": 1011,
                    "reason": "Timed out waiting for the review",
                }
            )
        finally:
            if not completed:
                from server.state import get_websocket_manager

                get_websocket_manager().workflow_run_service.request_cancel(session_id)

    with (
        TestClient(bounded_app) as client,
        client.websocket_connect(f"/ws?session_id={session_id}") as ws,
    ):
        assert ws.receive_json()["data"]["session_id"] == session_id
        start = client.post(
            "/api/workflow/execute",
            json={
                "session_id": session_id,
                "yaml_file": "review.yaml",
                "task_prompt": "draft",
            },
        )
        start.raise_for_status()
        prompts = []
        while True:
            event = ws.receive_json()
            assert event["type"] != "error", event["data"]
            if event["type"] == "human_input_required":
                from server.state import get_websocket_manager

                # Runtime-only records must stay out of the public attachment API.
                active = (
                    get_websocket_manager()
                    .session_store.get_session(session_id)
                    .executor
                )
                transient = active.attachment_store.register_bytes(
                    b"temporary", persist=False
                )
                assert (
                    client.get(
                        f"/api/sessions/{session_id}/artifacts/{transient.ref.attachment_id}"
                    ).status_code
                    == 404
                )
                prompts.append(event["data"]["node_id"])
                assert event["data"]["task_description"] == "Review the draft"
                uploaded = client.post(
                    f"/api/uploads/{session_id}",
                    files={"file": ("review.txt", b"notes")},
                )
                uploaded.raise_for_status()
                attachment_id = uploaded.json()["attachment_id"]
                other = client.post(
                    f"/api/uploads/{session_id}",
                    files={"file": ("later.txt", b"unselected")},
                )
                other.raise_for_status()
                other_id = other.json()["attachment_id"]
                ws.send_json(
                    {
                        "type": "human_input",
                        "data": {"input": "approved", "attachments": [attachment_id]},
                    }
                )
            if event["type"] == "workflow_completed":
                results = event["data"]["results"]
                completed = True
                break

        records = client.get(f"/api/uploads/{session_id}").json()["attachments"]
        assert transient.ref.attachment_id not in records
        artifact_id = next(
            key for key, rec in records.items() if rec["ref"]["name"] == "result.txt"
        )
        for key, content in [
            (attachment_id, b"notes"),
            (other_id, b"unselected"),
            (artifact_id, b"published"),
        ]:
            download = client.get(
                f"/api/sessions/{session_id}/artifacts/{key}", params={"mode": "stream"}
            )
            assert download.status_code == 200, (key, records.keys())
            assert download.content == content
            assert key in records

    assert prompts == ["reviewer"]
    blocks = results[f"node_{outer_node}"]["results"][0]["payload"]["content"]
    assert blocks[0]["text"] == "approved"
    assert blocks[1]["attachment"]["attachment_id"] == attachment_id
    graph_name = f"session_{session_id}" + "".join(
        f"_child_{i}_subgraph" for i in reversed(range(depth))
    )
    store = AttachmentStore(
        tmp_path / "WareHouse" / graph_name / "code_workspace" / "attachments"
    )
    record = store.get(attachment_id)
    assert record is not None
    assert Path(record.ref.local_path).read_bytes() == b"notes"
    if depth:
        assert store.get(other_id) is None


def test_nested_cli_prompt_uses_parent_session_and_child_log(tmp_path):
    from utils.human_prompt import CliPromptChannel, HumanPromptService
    from utils.log_manager import LogManager
    from utils.logger import WorkflowLogger

    parent_log = LogManager(WorkflowLogger("parent", use_structured_logging=False))
    child_log = LogManager(WorkflowLogger("child", use_structured_logging=False))

    def answer(prompt):
        assert "Review the draft" in prompt
        # The root, sibling and child must not present competing prompts.
        assert parent._lock.locked()
        return "approved"

    parent = HumanPromptService(
        log_manager=parent_log, channel=CliPromptChannel(answer), session_id="run"
    )
    child = parent.for_subgraph(child_log, AttachmentStore(tmp_path))
    reply = child.request("reviewer", "Review the draft")

    assert reply.text == "approved"
    assert reply.metadata["session_id"] == "run"
    (interaction,) = child_log.logger.logs
    assert interaction.node_id == "reviewer"
    assert interaction.details["output"] == reply.text
    assert parent_log.logger.logs == []


@pytest.fixture
def active_prompt():
    from server.services.session_execution import SessionExecutionController
    from server.services.session_store import WorkflowSessionStore

    store = WorkflowSessionStore()
    session = store.create_session(
        session_id="run", yaml_file="review.yaml", task_prompt="draft"
    )
    controller = SessionExecutionController(store)
    controller.set_waiting_for_input(session.session_id, "first", {})
    return session, controller


def test_reply_can_arrive_before_workflow_waits(active_prompt):
    from utils.exceptions import ValidationError

    session, controller = active_prompt
    controller.provide_human_input(session.session_id, "reply")
    with pytest.raises(ValidationError):
        controller.provide_human_input(session.session_id, "duplicate")
    assert controller.wait_for_human_input(session.session_id, timeout=1) == "reply"
    with pytest.raises(ValidationError):
        controller.wait_for_human_input(session.session_id, timeout=1)


def test_resolving_a_reply_does_not_close_the_next_prompt(active_prompt):
    session, controller = active_prompt

    def advance_workflow(_future):
        controller.wait_for_human_input(session.session_id, timeout=1)
        controller.set_waiting_for_input(session.session_id, "second", {})

    # Let the consumer advance as soon as the producer resolves the future.
    session.human_input_future.add_done_callback(advance_workflow)
    controller.provide_human_input(session.session_id, "first reply")
    controller.provide_human_input(session.session_id, "second reply")
    assert (
        controller.wait_for_human_input(session.session_id, timeout=1) == "second reply"
    )
