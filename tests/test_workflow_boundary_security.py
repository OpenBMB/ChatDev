"""Regression coverage for workflow YAML, environment, and memory paths."""

from pathlib import Path
from unittest.mock import Mock

import pytest
import yaml
from fastapi import FastAPI
from fastapi.testclient import TestClient

from entity.configs import ConfigError
from entity.configs.node.memory import BlackboardMemoryConfig, FileMemoryConfig, FileSourceConfig, SimpleMemoryConfig
from runtime import sdk
from runtime.node.agent.memory.blackboard_memory import BlackboardMemory
from runtime.node.agent.memory.file_memory import FileMemory
from runtime.node.agent.memory.simple_memory import SimpleMemory
from server.routes import execute_sync
from utils.exceptions import SecurityError, ValidationError
from utils.vars_resolver import resolve_design_placeholders, resolve_mapping_with_vars
from utils.workspace_paths import resolve_workspace_config_path
from workflow import subgraph_loader
from workflow.graph import GraphExecutor


def _symlink_if_supported(link: Path, target: Path, **kwargs) -> bool:
    try:
        link.symlink_to(target, **kwargs)
    except OSError as exc:
        if getattr(exc, "winerror", None) == 1314:
            return False
        raise
    return True


@pytest.fixture
def yaml_dir(tmp_path, monkeypatch):
    root = tmp_path / "yaml_instance"
    root.mkdir()
    for module in (sdk, execute_sync, subgraph_loader):
        monkeypatch.setattr(module, "YAML_DIR", root)
    return root


@pytest.mark.parametrize("resolver", [sdk._resolve_yaml_path, execute_sync._resolve_yaml_path])
@pytest.mark.parametrize("value", ["../outside.yaml", "nested/workflow.yaml", r"..\outside.yaml", "workflow.txt"])
def test_workflow_paths_reject_invalid_filenames(yaml_dir, resolver, value):
    with pytest.raises((SecurityError, ValidationError)):
        resolver(value)


@pytest.mark.parametrize("resolver", [sdk._resolve_yaml_path, execute_sync._resolve_yaml_path])
def test_workflow_paths_reject_absolute_and_symlink_escapes(yaml_dir, tmp_path, resolver):
    outside = tmp_path / "outside.yaml"
    outside.write_text("graph: {}")
    link = yaml_dir / "linked.yaml"
    linked = _symlink_if_supported(link, outside)
    for path in (outside, *([link] if linked else [])):
        with pytest.raises(SecurityError, match="escapes"):
            resolver(path)
    assert resolver("safe.yaml") == yaml_dir / "safe.yaml"


@pytest.mark.parametrize("resolver", [sdk._resolve_yaml_path, execute_sync._resolve_yaml_path])
def test_outside_absolute_non_yaml_path_is_security_error(yaml_dir, tmp_path, resolver):
    with pytest.raises(SecurityError, match="escapes"):
        resolver(tmp_path / "outside.txt")


@pytest.mark.parametrize("accept", ["application/json", "text/event-stream"])
def test_http_rejects_outside_yaml_before_loading(yaml_dir, tmp_path, monkeypatch, accept):
    outside = tmp_path / "outside.yaml"
    outside.write_text("graph: {}")
    loader = Mock(side_effect=AssertionError("Config must not load"))
    monkeypatch.setattr(sdk, "load_config", loader)
    monkeypatch.setattr(execute_sync, "load_config", loader)
    app = FastAPI()
    app.include_router(execute_sync.router)
    with TestClient(app) as client:
        response = client.post(
            "/api/workflow/run", headers={"Accept": accept},
            json={"yaml_file": str(outside), "task_prompt": "test"},
        )
    if accept == "text/event-stream":
        assert "event: error" in response.text
        assert "event: completed" not in response.text
    else:
        assert response.status_code == 403
    loader.assert_not_called()


def test_subgraph_paths_stay_within_yaml_dir(yaml_dir, tmp_path):
    nested = yaml_dir / "subgraphs"
    nested.mkdir()
    valid = nested / "child.yaml"
    valid.write_text("graph: {id: child}")
    outside = tmp_path / "outside.yaml"
    outside.write_text("graph: {id: outside}")
    linked = _symlink_if_supported(yaml_dir / "linked.yaml", outside)
    graph, _, source = subgraph_loader.load_subgraph_config("subgraphs/child.yaml", parent_source=str(valid))
    assert graph["id"] == "child"
    assert source == str(valid)
    assert subgraph_loader.load_subgraph_config(str(valid))[2] == str(valid)
    (yaml_dir / "notes.txt").write_text("graph: {id: text}")
    for path in (str(outside), "../outside.yaml", "notes.txt", *(["linked.yaml"] if linked else [])):
        with pytest.raises(ConfigError):
            subgraph_loader.load_subgraph_config(path, parent_source=str(valid))


@pytest.mark.parametrize("filename", [
    "demo_sub_graph_path.yaml", "react.yaml", "reflexion_product.yaml",
])
def test_shipped_nested_subgraphs_load(filename):
    parent = Path(__file__).resolve().parents[1] / "yaml_instance" / filename
    payload = yaml.safe_load(parent.read_text(encoding="utf-8"))
    paths = [node["config"]["config"]["path"] for node in payload["graph"]["nodes"]
             if node["type"] == "subgraph"]
    assert paths
    for path in paths:
        graph, _, source = subgraph_loader.load_subgraph_config(path, parent_source=str(parent))
        assert graph["nodes"]
        assert Path(source).is_file()


@pytest.mark.parametrize("value", ["${PRIVATE_TOKEN}", "prefix ${PRIVATE_TOKEN}", "${API_KEY}"])
def test_workflow_text_cannot_interpolate_secrets(value):
    data = {"vars": {}, "graph": {"nodes": [{"config": {"content": value}}]}}
    with pytest.raises(ConfigError, match="not allowed"):
        resolve_design_placeholders(data, env_lookup={"PRIVATE_TOKEN": "secret", "API_KEY": "key"})


def test_root_vars_cannot_alias_secret_environment_values():
    data = {"vars": {"leak": "${PRIVATE_TOKEN}"}, "graph": {"content": "${leak}"}}
    with pytest.raises(ConfigError, match="not allowed"):
        resolve_design_placeholders(data, env_lookup={"PRIVATE_TOKEN": "secret"})


def test_unknown_environment_name_is_rejected_in_api_key_field():
    data = {"vars": {}, "graph": {"nodes": [{"config": {"api_key": "${PRIVATE_TOKEN}"}}]}}
    with pytest.raises(ConfigError, match="not allowed"):
        resolve_design_placeholders(data, env_lookup={"PRIVATE_TOKEN": "secret"})


@pytest.mark.parametrize("data", [
    {"vars": {"config": {"api_key": "${API_KEY}"}}, "graph": {}},
    {"vars": {}, "graph": {"nodes": [{"config": {"params": {"config": {"api_key": "${API_KEY}"}}}}]}},
    {"vars": {}, "graph": {"memory": [{"params": {"config": {"api_key": "${API_KEY}"}}}]}},
])
def test_credentials_cannot_resolve_in_vars_or_params(data):
    with pytest.raises(ConfigError, match="not allowed"):
        resolve_design_placeholders(data, env_lookup={"API_KEY": "secret"})


def test_credentials_resolve_only_in_structural_config_fields():
    data = {"graph": {"nodes": [{"config": {"api_key": "${API_KEY}"}}],
                      "memory": [{"config": {"api_key": "${MEM0_API_KEY}",
                                             "embedding": {"api_key": "${API_KEY}"}}}]}}
    resolve_design_placeholders(data, env_lookup={"API_KEY": "provider-key", "MEM0_API_KEY": "mem0-key"})
    assert data["graph"]["nodes"][0]["config"]["api_key"] == "provider-key"
    assert data["graph"]["memory"][0]["config"]["api_key"] == "mem0-key"
    assert data["graph"]["memory"][0]["config"]["embedding"]["api_key"] == "provider-key"

    inline = {"graph": {"nodes": [{"config": {"config": {
        "nodes": [{"config": {"api_key": "${API_KEY}"}}],
    }}}]}}
    resolve_design_placeholders(inline, env_lookup={"API_KEY": "provider-key"})
    assert inline["graph"]["nodes"][0]["config"]["config"]["nodes"][0]["config"]["api_key"] == "provider-key"

    nested = {"nodes": [{"config": {"api_key": "${API_KEY}"}}]}
    resolve_mapping_with_vars(nested, env_lookup={"API_KEY": "provider-key"},
                              vars_map={}, path="subgraph[parent].subgraph[child]")
    assert nested["nodes"][0]["config"]["api_key"] == "provider-key"


def test_legitimate_config_placeholders_still_resolve():
    data = {"vars": {"prompt": "Hello"}, "graph": {"nodes": [{"config": {
        "name": "${MODEL_NAME}", "base_url": "${BASE_URL}",
        "api_key": "${API_KEY}", "content": "${prompt}",
    }}]}}
    resolve_design_placeholders(data, env_lookup={
        "MODEL_NAME": "model", "BASE_URL": "https://example.test", "API_KEY": "key",
    })
    config = data["graph"]["nodes"][0]["config"]
    assert config == {"name": "model", "base_url": "https://example.test",
                      "api_key": "key", "content": "Hello"}
    with pytest.raises(ConfigError, match="not allowed"):
        resolve_mapping_with_vars({"content": "${PRIVATE_TOKEN}"},
                                  env_lookup={"PRIVATE_TOKEN": "secret"}, vars_map={})

    mem0 = {"graph": {"memory": [{"config": {"api_key": "${MEM0_API_KEY}"}}]}}
    resolve_design_placeholders(mem0, env_lookup={"MEM0_API_KEY": "mem0-key"})
    assert mem0["graph"]["memory"][0]["config"]["api_key"] == "mem0-key"


def _store(config):
    store = Mock(name="store")
    store.name = "docs"
    store.as_config.side_effect = lambda expected: config if isinstance(config, expected) else None
    return store


def _executor(tmp_path, store):
    executor = GraphExecutor.__new__(GraphExecutor)
    executor.graph = Mock(directory=tmp_path / "workspace")
    executor.graph.directory.mkdir()
    executor.graph.config.get_memory_config.return_value = [store]
    executor.global_memories = {}
    executor.log_manager = Mock()
    return executor


@pytest.mark.parametrize("kind", ["simple", "blackboard", "index", "source"])
@pytest.mark.parametrize("escape", ["absolute", "traversal", "symlink"])
def test_graph_rejects_escaping_memory_paths(tmp_path, monkeypatch, kind, escape):
    outside = tmp_path / "outside"
    outside.mkdir()
    executor = _executor(tmp_path, None)
    link = executor.graph.directory / "linked"
    if escape == "symlink" and not _symlink_if_supported(link, outside, target_is_directory=True):
        pytest.skip("Windows symlink privilege is unavailable")
    path = {"absolute": str(outside / "data.json"),
            "traversal": "../outside/data.json", "symlink": "linked/data.json"}[escape]
    if kind == "simple":
        config = SimpleMemoryConfig(memory_path=path, path="memory.simple")
    elif kind == "blackboard":
        config = BlackboardMemoryConfig(memory_path=path, path="memory.blackboard")
    else:
        config = FileMemoryConfig(
            index_path=path if kind == "index" else "index.json",
            file_sources=[FileSourceConfig(source_path=path if kind == "source" else "docs", path="memory.file_sources[0]")],
            path="memory.file",
        )
    executor.graph.config.get_memory_config.return_value = [_store(config)]
    factory = Mock(side_effect=AssertionError("Memory must not start"))
    monkeypatch.setattr("workflow.graph.MemoryFactory.create_memory", factory)
    with pytest.raises(ValidationError):
        executor._build_global_memories()
    factory.assert_not_called()
    assert list(outside.iterdir()) == []


def test_memory_paths_resolve_inside_workspace(tmp_path, monkeypatch):
    config = FileMemoryConfig(
        index_path="index/store.json",
        file_sources=[FileSourceConfig(source_path="docs/input.txt", path="memory.file_sources[0]")],
        path="memory.file",
    )
    executor = _executor(tmp_path, _store(config))
    memory = Mock()
    monkeypatch.setattr("workflow.graph.MemoryFactory.create_memory", Mock(return_value=memory))
    executor._build_global_memories()
    root = executor.graph.directory
    assert config.index_path == str(root / "index/store.json")
    assert config.file_sources[0].source_path == str(root / "docs/input.txt")
    assert memory.workspace_root == root
    memory.load.assert_called_once_with()


def test_simple_memory_auto_path_resolves_inside_workspace(tmp_path, monkeypatch):
    config = SimpleMemoryConfig(memory_path="auto", path="memory.simple")
    executor = _executor(tmp_path, _store(config))
    memory = Mock()
    monkeypatch.setattr("workflow.graph.MemoryFactory.create_memory", Mock(return_value=memory))
    executor._build_global_memories()
    assert config.memory_path == str(executor.graph.directory / "memory_docs.json")
    assert memory.workspace_root == executor.graph.directory


@pytest.mark.parametrize("configured", [None, "auto"])
def test_blackboard_memory_auto_path_resolves_inside_workspace(tmp_path, monkeypatch, configured):
    config = BlackboardMemoryConfig(memory_path=configured, path="memory.blackboard")
    executor = _executor(tmp_path, _store(config))
    memory = Mock()
    monkeypatch.setattr("workflow.graph.MemoryFactory.create_memory", Mock(return_value=memory))
    executor._build_global_memories()
    assert config.memory_path == str(executor.graph.directory / "blackboard_memory.json")
    assert memory.workspace_root == executor.graph.directory


def test_graph_preserves_memory_path_validation_error(tmp_path, monkeypatch):
    executor = _executor(tmp_path, _store(BlackboardMemoryConfig(memory_path="memory.json", path="memory.blackboard")))
    memory = Mock()
    memory.load.side_effect = ValidationError("Memory path changed")
    monkeypatch.setattr("workflow.graph.MemoryFactory.create_memory", Mock(return_value=memory))
    with pytest.raises(ValidationError, match="Memory path changed"):
        executor._build_global_memories()


def test_workspace_config_path_resolves_relative_and_absolute_candidates(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    target = root / "memory.json"
    assert resolve_workspace_config_path(root, "nested/../memory.json") == target
    assert resolve_workspace_config_path(root, target) == target
    with pytest.raises(ValidationError):
        resolve_workspace_config_path(root, "../outside.json")


def test_file_memory_rechecks_symlinked_source_and_index(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("secret")
    source = root / "docs"
    if not _symlink_if_supported(source, outside, target_is_directory=True):
        pytest.skip("Windows symlink privilege is unavailable")
    memory = FileMemory(_store(FileMemoryConfig(
        index_path=str(root / "index.json"),
        file_sources=[FileSourceConfig(source_path=str(source), path="memory.file_sources[0]")],
        path="memory.file",
    )))
    memory.workspace_root = root
    with pytest.raises(ValidationError):
        memory._scan_files(memory.file_sources[0])
    assert _symlink_if_supported(root / "index.json", outside / "secret.txt")
    with pytest.raises(ValidationError):
        memory.save()
    assert (outside / "secret.txt").read_text() == "secret"


def test_simple_memory_rechecks_symlinked_output(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    outside = tmp_path / "outside.json"
    outside.write_text("original")
    if not _symlink_if_supported(root / "memory.json", outside):
        pytest.skip("Windows symlink privilege is unavailable")
    memory = SimpleMemory(_store(SimpleMemoryConfig(memory_path=str(root / "memory.json"), path="memory.simple")))
    memory.workspace_root = root
    with pytest.raises(ValidationError):
        memory.save()
    assert outside.read_text() == "original"


@pytest.mark.parametrize("operation", ["load", "save"])
def test_blackboard_memory_rechecks_symlinked_path(tmp_path, operation):
    root = tmp_path / "workspace"
    root.mkdir()
    outside = tmp_path / "outside.json"
    outside.write_text("original")
    path = root / "memory.json"
    path.write_text("[]")
    memory = BlackboardMemory(_store(BlackboardMemoryConfig(memory_path=str(path), path="memory.blackboard")))
    memory.workspace_root = root
    path.unlink()
    if not _symlink_if_supported(path, outside):
        pytest.skip("Windows symlink privilege is unavailable")
    with pytest.raises(ValidationError):
        getattr(memory, operation)()
    assert outside.read_text() == "original"
