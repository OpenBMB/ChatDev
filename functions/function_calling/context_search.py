"""Optional Context.dev web search for function tooling."""

import os
from typing import Annotated

import requests

from utils.function_catalog import ParamMeta


def context_web_search(
    query: Annotated[str, ParamMeta(description="Web search query, 1–500 characters")],
    max_results: Annotated[int, ParamMeta(description="Number of results, 1–100")] = 10,
) -> str:
    """Search the web with Context.dev and return source links and query-relevant Highlights.

    Requires CONTEXT_DEV_API_KEY in the server environment. Search and Highlights
    consume Context.dev credits.
    """
    if (
        not isinstance(query, str)
        or not query.strip()
        or len(query.encode("utf-16-le", errors="surrogatepass")) > 1000
    ):
        return "Context.dev search failed: query must contain 1–500 characters."
    if type(max_results) is not int or not 1 <= max_results <= 100:
        return (
            "Context.dev search failed: max_results must be an integer from 1 to 100."
        )

    api_key = os.getenv("CONTEXT_DEV_API_KEY", "").strip()
    if not api_key:
        return "Context.dev search failed: set CONTEXT_DEV_API_KEY in the server environment."

    try:
        response = requests.post(
            "https://api.context.dev/v1/web/search",
            headers={"Authorization": f"Bearer {api_key}"},
            json={
                "query": query,
                "numResults": max_results,
                "highlightsOptions": {"enabled": True},
            },
            timeout=60,
            allow_redirects=False,
        )
    except requests.RequestException:
        return "Context.dev search failed: request could not be completed."
    if not 200 <= response.status_code < 300:
        return f"Context.dev search failed (HTTP {response.status_code}). Check the API key, credits, or service availability."

    try:
        data = response.json()
    except ValueError:
        return "Context.dev search failed: invalid JSON response."
    if not isinstance(data, dict) or not isinstance(data.get("results"), list):
        return "Context.dev search failed: invalid results response."

    output = (
        ["Partial results returned by Context.dev."]
        if data.get("partial") is True
        else []
    )
    skipped = False
    results = []
    for item in data["results"][:max_results]:
        if not isinstance(item, dict):
            skipped = True
            continue
        url = item.get("url")
        if not isinstance(url, str) or not url.startswith(("https://", "http://")):
            skipped = True
            continue
        title = item.get("title")
        entry = [title if isinstance(title, str) and title else url, url]
        highlights = item.get("highlights")
        passages = []
        if isinstance(highlights, dict) and highlights.get("code") == "SUCCESS":
            values = highlights.get("highlights")
            if isinstance(values, list):
                passages = [
                    value
                    for value in values
                    if isinstance(value, str) and value.strip()
                ]
        if passages:
            entry.append("Highlights:\n" + "\n".join(passages))
        else:
            entry.append("Highlights unavailable.")
            description = item.get("description")
            if isinstance(description, str) and description:
                entry.append("Description: " + description)
        results.append("\n".join(entry))

    if skipped:
        output.append("Some malformed results were skipped.")
    if not results:
        output.append(
            "No results found."
            if not data["results"]
            else "Context.dev search failed: invalid result entries."
        )
    return "\n\n".join(output + results)
