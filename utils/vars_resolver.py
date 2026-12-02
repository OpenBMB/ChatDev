"""Placeholder resolution for design configs."""


import re
from typing import Any, Dict, Mapping, MutableMapping, Sequence

from entity.configs.base import ConfigError, extend_path


_PLACEHOLDER_PATTERN = re.compile(r"\$\{([A-Za-z0-9_]+)\}")
_PLACEHOLDER_ONLY_PATTERN = re.compile(r"^\s*\$\{([A-Za-z0-9_]+)\}\s*$")
# Workflow text may use public settings; credentials are limited to api_key fields.
_PUBLIC_ENV_VARS = frozenset({"MODEL_NAME", "BASE_URL"})
_CREDENTIAL_ENV_VARS = frozenset({"API_KEY", "MEM0_API_KEY"})


def _is_credential_field(location: tuple[str | int, ...], *, subgraph_root: bool) -> bool:
    """Allow credentials only in provider and memory config fields."""
    if "vars" in location or "params" in location:
        return False
    if location[:1] == ("graph",):
        location = location[1:]
    elif not subgraph_root:
        return False

    # Inline subgraphs keep their graph under a node's config.config block.
    while (len(location) >= 4 and location[0] == "nodes"
           and isinstance(location[1], int)
           and location[2:4] == ("config", "config")):
        location = location[4:]

    return (
        len(location) == 4
        and location[0] in {"nodes", "memory"}
        and isinstance(location[1], int)
        and location[2:] == ("config", "api_key")
    ) or (
        len(location) == 5
        and location[0] == "memory"
        and isinstance(location[1], int)
        and location[2:] == ("config", "embedding", "api_key")
    )


class PlaceholderResolver:
    """Resolve ``${VAR}`` placeholders within nested structures."""

    def __init__(self, env_lookup: Mapping[str, Any], root_vars: Mapping[str, Any]):
        self._env_lookup = dict(env_lookup)
        self._raw_root = dict(root_vars or {})
        self._resolved_root: Dict[str, Any] = {}
        self._subgraph_root = False

    @property
    def resolved_root(self) -> Dict[str, Any]:
        # include untouched root vars so undeclared-but-needed entries remain available
        merged = dict(self._raw_root)
        merged.update(self._resolved_root)
        return merged

    def resolve(self, data: MutableMapping[str, Any], *, path: str = "root") -> MutableMapping[str, Any]:
        if not isinstance(data, MutableMapping):
            raise ConfigError("YAML root must be a mapping", path=path)
        self._subgraph_root = re.fullmatch(r"subgraph\[[^\]]+\](?:\.subgraph\[[^\]]+\])*", path) is not None
        self._resolve_value(data, path, stack=(), location=())
        return data

    def _resolve_value(self, value: Any, path: str, *, stack: Sequence[str], location: tuple[str | int, ...]) -> Any:
        if isinstance(value, str):
            return self._resolve_string(value, path, stack, location)
        if isinstance(value, list):
            for idx, item in enumerate(value):
                value[idx] = self._resolve_value(item, extend_path(path, f"[{idx}]"), stack=stack,
                                                 location=location + (idx,))
            return value
        if isinstance(value, MutableMapping):
            for key in list(value.keys()):
                child_path = extend_path(path, str(key))
                value[key] = self._resolve_value(value[key], child_path, stack=stack,
                                                 location=location + (str(key),))
            return value
        return value

    def _resolve_string(self, raw: str, path: str, stack: Sequence[str], location: tuple[str | int, ...]) -> Any:
        only_match = _PLACEHOLDER_ONLY_PATTERN.fullmatch(raw)
        if only_match:
            var_name = only_match.group(1)
            return self._lookup(var_name, path, stack, location, whole_value=True)

        def replacer(match: re.Match[str]) -> str:
            var_name = match.group(1)
            resolved = self._lookup(var_name, path, stack, location, whole_value=False)
            return str(resolved)

        return _PLACEHOLDER_PATTERN.sub(replacer, raw)

    def _lookup(self, name: str, path: str, stack: Sequence[str], location: tuple[str | int, ...], *, whole_value: bool) -> Any:
        if name in self._resolved_root:
            return self._resolved_root[name]
        if name in stack:
            raise ConfigError(f"Detected placeholder cycle referencing '{name}'", path)
        if name in self._raw_root:
            resolved = self._resolve_value(self._raw_root[name], extend_path("vars", name),
                                           stack=stack + (name,), location=("vars", name))
            self._resolved_root[name] = resolved
            return resolved
        if name in self._env_lookup:
            if name in _PUBLIC_ENV_VARS or (
                whole_value
                and name in _CREDENTIAL_ENV_VARS
                and _is_credential_field(location, subgraph_root=self._subgraph_root)
            ):
                return self._env_lookup[name]
            raise ConfigError(f"Environment placeholder '${{{name}}}' is not allowed here", path)
        raise ConfigError(f"Unresolved placeholder '${{{name}}}'", path)


def resolve_design_placeholders(data: MutableMapping[str, Any], *, env_lookup: Mapping[str, Any], path: str = "root") -> Dict[str, Any]:
    """Resolve placeholders in-place and return the resolved root vars."""
    resolver = PlaceholderResolver(env_lookup, data.get("vars") or {})
    resolver.resolve(data, path=path)
    data["vars"] = resolver.resolved_root
    return resolver.resolved_root


def resolve_mapping_with_vars(
    data: MutableMapping[str, Any],
    *,
    env_lookup: Mapping[str, Any],
    vars_map: Mapping[str, Any],
    path: str = "root",
) -> MutableMapping[str, Any]:
    """Resolve placeholders using an explicit vars map without mutating it."""
    resolver = PlaceholderResolver(env_lookup, vars_map)
    return resolver.resolve(data, path=path)
