"""Web tools backed by the AI/ML API Toolbox (https://tools.aimlapi.com).

These functions are an alternative to the Serper/Jina tools in ``web.py``.
They use one AI/ML API key (``AIMLAPI_API_KEY``) for web search, reading a
page as Markdown and taking a screenshot. Nothing changes for workflows that
do not list these functions in their tooling config.
"""

import json
import os
from typing import Annotated, Any, Literal

from utils.function_catalog import ParamMeta

_AIMLAPI_TOOLS_RUN_URL = "https://tools.aimlapi.com/v1/tools/run"
_AIMLAPI_TOOLS_HOST = "tools.aimlapi.com"
_AIMLAPI_KEY_ENV = "AIMLAPI_API_KEY"
_REQUEST_TIMEOUT = 330  # seconds; page rendering on the provider side may take a while
_SEARCH_MAX_COST_USD = 0.05  # tavily/search is priced by result, worst case is ~0.021 USD


def aimlapi_web_search(
    query: Annotated[str, ParamMeta(description="The keyword(s) to search for")],
    max_results: Annotated[int, ParamMeta(description="Number of results to return (1-20)")] = 5,
    topic: Annotated[
        Literal["general", "news", "finance"],
        ParamMeta(description="Search category; use 'news' for current events"),
    ] = "general",
) -> str:
    """
    Search the web through AI/ML API Toolbox (Tavily search) and return ranked results
    with title, link and a content snippet. Requires the AIMLAPI_API_KEY environment variable.
    """
    max_results = max(1, min(int(max_results), 20))
    result = _run_tool(
        "tavily/search",
        {"query": query, "max_results": max_results, "topic": topic},
        max_cost_usd=_SEARCH_MAX_COST_USD,
    )
    if isinstance(result, str):
        return result
    return _format_search_results(result)


def aimlapi_read_webpage(
    url: Annotated[str, ParamMeta(description="Full URL of the page, including http:// or https://")],
) -> str:
    """
    Read a webpage through AI/ML API Toolbox and return its content as clean Markdown.
    Requires the AIMLAPI_API_KEY environment variable.
    """
    result = _run_tool("mrscraper/scrape-markdown", {"url": url})
    if isinstance(result, str):
        return result
    markdown = result.get("markdown")
    if isinstance(markdown, str):
        return markdown
    return json.dumps(result, ensure_ascii=False)


def aimlapi_screenshot(
    url: Annotated[str, ParamMeta(description="Full URL of the page, including http:// or https://")],
    full_page: Annotated[bool, ParamMeta(description="Capture the whole page (True) or only the first screen (False)")] = True,
) -> str:
    """
    Take a screenshot of a webpage through AI/ML API Toolbox and return a temporary
    download link to the PNG image. Requires the AIMLAPI_API_KEY environment variable.
    """
    result = _run_tool(
        "mrscraper/scrape-screenshot",
        {"url": url, "screenshot": "full" if full_page else "top"},
    )
    if isinstance(result, str):
        return result
    image = result.get("image") or {}
    link = image.get("download_link") if isinstance(image, dict) else None
    if not link:
        return json.dumps(result, ensure_ascii=False)
    lines = [f"Screenshot of {url}: {link}"]
    if image.get("content_type"):
        lines.append(f"Content type: {image['content_type']}")
    if image.get("link_expires_at"):
        lines.append(f"Link expires at: {image['link_expires_at']}")
    return "\n".join(lines)


def _run_tool(tool: str, tool_input: dict[str, Any], max_cost_usd: float | None = None) -> dict[str, Any] | str:
    """Run one Toolbox tool. Returns the tool output dict, or an error string for the agent."""
    from urllib.parse import urlsplit

    import requests

    api_key = os.getenv(_AIMLAPI_KEY_ENV)
    if not api_key:
        return f"Error: {_AIMLAPI_KEY_ENV} is not set. Get a key at https://aimlapi.com/app/keys"

    # The key is only ever sent to the fixed Toolbox host over HTTPS.
    parts = urlsplit(_AIMLAPI_TOOLS_RUN_URL)
    if parts.scheme != "https" or parts.hostname != _AIMLAPI_TOOLS_HOST:
        return "Error: refusing to send the AI/ML API key to an unexpected host"

    payload: dict[str, Any] = {"tool": tool, "input": tool_input}
    if max_cost_usd is not None:
        payload["max_cost_usd"] = max_cost_usd

    try:
        response = requests.post(
            _AIMLAPI_TOOLS_RUN_URL,
            json=payload,
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=_REQUEST_TIMEOUT,
            # Never follow redirects: the Authorization header must not leave tools.aimlapi.com.
            allow_redirects=False,
        )
    except requests.RequestException as exc:
        return f"Error: AI/ML API Toolbox request failed: {exc.__class__.__name__}"

    if 300 <= response.status_code < 400:
        return f"Error: unexpected redirect from AI/ML API Toolbox (HTTP {response.status_code})"

    try:
        data = response.json()
    except ValueError:
        return f"Error: AI/ML API Toolbox returned HTTP {response.status_code}: {response.text[:500]}"

    if not isinstance(data, dict):
        return json.dumps(data, ensure_ascii=False)
    if response.status_code >= 400 or "error" in data:
        error = data.get("error") or {}
        message = error.get("message") if isinstance(error, dict) else str(error)
        return f"Error: AI/ML API Toolbox returned HTTP {response.status_code}: {message or response.text[:500]}"
    if data.get("is_error") or data.get("status") not in (None, "completed"):
        return f"Error: tool {tool} finished with status {data.get('status')}: {json.dumps(data.get('output'), ensure_ascii=False)[:500]}"

    output = data.get("output")
    if isinstance(output, dict):
        return output
    return json.dumps(output, ensure_ascii=False)


def _format_search_results(output: dict[str, Any]) -> str:
    """Format a Tavily search output into a numbered Markdown list."""
    lines = []
    if output.get("answer"):
        lines.append("## Answer")
        lines.append(str(output["answer"]))
        lines.append("")
    results = output.get("results") or []
    if results:
        lines.append("## Results")
        for i, item in enumerate(results, 1):
            title = item.get("title") or "No Title"
            link = item.get("url") or "#"
            lines.append(f"{i}. **[{title}]({link})**")
            snippet = item.get("content")
            if snippet:
                lines.append(f"   {snippet}")
    if not lines:
        return "No results found."
    return "\n".join(lines).strip()
