"""Utilities for loading reusable subgraph YAML definitions."""

from copy import deepcopy
from pathlib import Path
from typing import Any, Dict, Tuple

from entity.configs import ConfigError
from server.settings import YAML_DIR
from utils.exceptions import ValidationError
from utils.io_utils import read_yaml
from utils.workspace_paths import resolve_workspace_config_path

_REPO_ROOT = Path(__file__).resolve().parents[1]
_SUBGRAPH_CACHE: Dict[Path, Dict[str, Any]] = {}


def _resolve_subgraph_path(file_path: str) -> Path:
    yaml_root = (YAML_DIR if YAML_DIR.is_absolute() else _REPO_ROOT / YAML_DIR).resolve()
    try:
        candidate = resolve_workspace_config_path(yaml_root, file_path)
    except ValidationError as exc:
        raise ConfigError(str(exc), path=file_path) from exc
    if candidate.suffix.lower() not in {".yaml", ".yml"}:
        raise ConfigError("subgraph file must be YAML", path=file_path)
    if not candidate.is_file():
        raise ConfigError("subgraph YAML not found", path=str(candidate))
    return candidate


def _load_graph_dict(path: Path) -> Dict[str, Any]:
    data = read_yaml(path)
    if not isinstance(data, dict):
        raise ConfigError("subgraph YAML root must be a mapping", path=str(path))

    graph_block = data.get("graph")
    if graph_block is None:
        graph_block = data

    if not isinstance(graph_block, dict):
        raise ConfigError("subgraph graph section must be a mapping", path=f"{path}.graph")

    vars_block = data.get("vars") if isinstance(data.get("vars"), dict) else {}

    return {"graph": graph_block, "vars": vars_block}


def load_subgraph_config(file_path: str, *, parent_source: str | None = None) -> Tuple[Dict[str, Any], Dict[str, Any], str]:
    """Load a subgraph definition from disk.

    Returns a tuple of (graph_dict, resolved_path).
    """

    resolved_path = _resolve_subgraph_path(file_path)

    if resolved_path not in _SUBGRAPH_CACHE:
        _SUBGRAPH_CACHE[resolved_path] = _load_graph_dict(resolved_path)

    payload = _SUBGRAPH_CACHE[resolved_path]
    graph_dict = deepcopy(payload["graph"])
    vars_dict = dict(payload["vars"])
    return graph_dict, vars_dict, str(resolved_path)


__all__ = ["load_subgraph_config"]
