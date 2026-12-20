import pytest

from entity.configs import (
    EdgeConditionConfig,
    FunctionEdgeConditionConfig,
    Node,
    PassthroughConfig,
)
from utils.log_manager import LogManager
from utils.logger import WorkflowLogger
from workflow.cycle_manager import CycleManager
from workflow.executor.cycle_executor import CycleExecutor
from workflow.topology_builder import GraphTopologyBuilder


@pytest.mark.parametrize("self_loop", [False, True])
def test_review_can_retry_before_exiting_outer_cycle(self_loop: bool) -> None:
    nodes = {
        name: Node(
            id=name, path=name, type="passthrough", config=PassthroughConfig(path=name)
        )
        for name in ("plan", "review", "finish")
    }
    edges = [
        {"from": "plan", "to": "review"},
        {"from": "review", "to": "plan"},
        {"from": "review", "to": "finish"},
    ]
    if self_loop:
        edges.append({"from": "review", "to": "review"})
    for edge in edges:
        source, target = nodes[edge["from"]], nodes[edge["to"]]
        condition = EdgeConditionConfig(
            path="condition",
            type="function",
            config=FunctionEdgeConditionConfig(path="config"),
        )
        source.add_successor(target, {"condition_config": condition})
        target.add_predecessor(source)

    manager = CycleManager()
    manager.initialize_cycles(GraphTopologyBuilder.detect_cycles(nodes), nodes)
    (cycle,) = manager.cycles.values()
    cycle.configured_entry_node = "plan"
    order = GraphTopologyBuilder.build_execution_order(nodes, edges)
    visits = []

    def execute(node: Node) -> None:
        visits.append(node.id)
        if node.id == "plan":
            node.find_outgoing_edge("review").triggered = True
        elif node.id == "review":
            retry = self_loop and visits.count("review") == 1
            target = "review" if retry else "finish"
            node.find_outgoing_edge(target).triggered = True

    logger = LogManager(
        WorkflowLogger(use_structured_logging=False, log_to_console=False)
    )
    CycleExecutor(logger, nodes, order, manager, execute).execute()

    assert visits == (
        ["plan", "review", "review", "finish"]
        if self_loop
        else ["plan", "review", "finish"]
    )
