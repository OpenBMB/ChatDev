# MCP Tooling Guide

MCP tooling is split into two explicit modes: **Remote (HTTP)** and **Local (stdio)**. They map to `tooling.type: mcp_remote` and `tooling.type: mcp_local`. The legacy `type: mcp` schema is no longer supported.

## 1. Mode overview
| Mode | Tooling type | When to use | Key fields |
| --- | --- | --- | --- |
| Remote | `mcp_remote` | A hosted HTTP(S) MCP server (FastMCP, Claude Desktop Connector, custom gateways) | `server`, `headers`, `timeout` |
| Local | `mcp_local` | A local executable that speaks MCP over stdio (Blender MCP, CLI tools, etc.) | `command`, `args`, `cwd`, `env`, timeouts |

## 2. `McpRemoteConfig`
| Field | Description |
| --- | --- |
| `server` | Required. MCP HTTP(S) endpoint, e.g. `https://api.example.com/mcp`. |
| `headers` | Optional. Extra HTTP headers such as `Authorization`. |
| `timeout` | Optional per-request timeout (seconds). |

**YAML example**
```yaml
nodes:
  - id: remote_mcp
    type: agent
    config:
      tooling:
        type: mcp_remote
        config:
          server: https://mcp.mycompany.com/mcp
          headers:
            Authorization: Bearer ${MY_MCP_TOKEN}
          timeout: 15
```
DevAll connects to the URL for each list/call request and passes `headers`. If the server is unreachable, an error is raised immediately—there is no local fallback.

## 3. `McpLocalConfig` fields
`mcp_local` declares the process arguments directly under `config`:
- `command` / `args`: executable and arguments (e.g., `uvx blender-mcp`).
- `cwd`: optional working directory.
- `env` / `inherit_env`: environment overrides.
- `startup_timeout`: max seconds to wait for `wait_for_log`.
- `wait_for_log`: regex matched against stdout to mark readiness.

**YAML example**
```yaml
nodes:
  - id: local_mcp
    type: agent
    config:
      tooling:
        type: mcp_local
        config:
          command: uvx
          args:
            - blender-mcp
          cwd: ${REPO_ROOT}
          wait_for_log: "MCP ready"
          startup_timeout: 8
```
DevAll keeps the process alive and relays MCP frames over stdio.

## 4. FastMCP sample server
`mcp_example/mcp_server.py`:
```python
from fastmcp import FastMCP
import random

mcp = FastMCP("Company Simple MCP Server", debug=True)

@mcp.tool
def rand_num(a: int, b: int) -> int:
    return random.randint(a, b)

if __name__ == "__main__":
    mcp.run()
```
Launch:
```bash
uv run fastmcp run mcp_example/mcp_server.py --transport streamable-http --port 8010
```
- Remote mode: set `server` to `http://127.0.0.1:8010/mcp`.
- Local mode: run the script with `transport=stdio` and point `command` to that invocation.

### Would a second worker fix late invoice exports?

[This demo](../../../../../yaml_instance/demo_mcp_worker_capacity.yaml) uses `mcp_remote` over loopback. You launch the stdio tool yourself, so workflow code execution can stay disabled. The planner replays three synthetic timings. It starts no jobs.

Use a trusted checkout with the project dependencies, npm 11 and Node 24.24+ on 24.x or 26.15.1+ on 26.x. Review [the command](../../../../../mcp_example/worker_planner.json) first. It lets npx download and run `@primitivesystemsdev/first-worker@0.88.0` without another prompt. From the repository root, start the proxy on an unused loopback port. Stop if it fails to bind.

```bash
uv run --frozen fastmcp run mcp_example/worker_planner.json --transport http --host 127.0.0.1 --port 8011 --path /mcp
```

In a second terminal at the repository root, check the tool directly without a model or account.

```bash
uv run --frozen fastmcp call http://127.0.0.1:8011/mcp compare_worker_counts \
  --auth none --timeout 60 \
  --input-json '{"source":"timings","deadlineMs":90000,"maxWorkers":2,"jobs":[{"arrivalMs":0,"runMs":90000},{"arrivalMs":0,"runMs":40000},{"arrivalMs":30000,"runMs":60000}]}'
```

One worker misses two deadlines. Two workers meet all three. The last export finishes at second 100, only 70 seconds after it arrived.

To try the workflow, set `MODEL_NAME` to a tool-capable model served locally at `http://127.0.0.1:11434/v1` with an OpenAI-compatible API. The dummy key `local` assumes no authentication.

```bash
uv run --frozen python run.py --path yaml_instance/demo_mcp_worker_capacity.yaml --name invoices
```

Enter `90`. Run again with `--name invoices75` and enter `75`. Even with two workers, the 90-second export runs too long. Check the result by changing `deadlineMs` to `75000` in the direct call. Stop the proxy with Ctrl+C in the first terminal.

## 5. Security & operations
- **Network exposure**: Remote mode should sit behind HTTPS + ACL/API keys. Local mode still has access to the host filesystem, so keep the script sandboxed.
- **Resource cleanup**: Local mode processes are terminated by DevAll; make sure they gracefully handle SIGTERM/SIGKILL.
- **Logs**: Emit a clear readiness line that matches `wait_for_log` to debug startup issues.
- **Auth**: Remote mode handles tokens via `headers`; Local mode can receive secrets via `env` (never commit them).
- **Multi-session**: If the MCP server is single-tenant, cap concurrency (e.g., `max_concurrency=1`) and share the same YAML config.

## 6. Debugging checklist
1. Remote: ping the HTTP endpoint via curl or `fastmcp client`. Local: run the binary manually and confirm the readiness log.
2. Start DevAll (optionally with `--reload`) and observe backend logs for tool discovery.
3. When calls fail, inspect the Web UI tool traces or the structured logs under `logs/`.
