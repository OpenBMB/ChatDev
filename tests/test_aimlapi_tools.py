"""Tests for the AI/ML API Toolbox web functions (functions/function_calling/aimlapi.py)."""

import importlib.util
import json
from pathlib import Path

import pytest
from requests.adapters import HTTPAdapter
from requests.models import Response

from utils.function_catalog import FunctionCatalog

FUNCTIONS_DIR = Path(__file__).resolve().parents[1] / "functions" / "function_calling"
FAKE_KEY = "test-aimlapi-key"


def _load_module():
    spec = importlib.util.spec_from_file_location("aimlapi_under_test", FUNCTIONS_DIR / "aimlapi.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def aimlapi(monkeypatch):
    monkeypatch.setenv("AIMLAPI_API_KEY", FAKE_KEY)
    return _load_module()


@pytest.fixture
def transport(monkeypatch):
    """Capture every HTTP request at the adapter level and reply with queued responses."""
    sent = []
    replies = []

    def fake_send(self, request, **kwargs):
        sent.append(request)
        status, body, headers = replies.pop(0) if replies else (200, {}, {})
        resp = Response()
        resp.status_code = status
        resp._content = json.dumps(body).encode()
        resp.headers.update({"Content-Type": "application/json", **headers})
        resp.url = request.url
        resp.request = request
        resp.connection = self
        return resp

    monkeypatch.setattr(HTTPAdapter, "send", fake_send)
    return sent, replies


def _completed(output):
    return {"status": "completed", "is_error": False, "output": output}


def test_search_sends_key_only_to_toolbox_host(aimlapi, transport):
    sent, replies = transport
    replies.append((200, _completed({
        "answer": None,
        "results": [{"title": "ChatDev", "url": "https://github.com/OpenBMB/ChatDev", "content": "Multi-agent"}],
    }), {}))

    out = aimlapi.aimlapi_web_search("chatdev", max_results=3)

    assert len(sent) == 1
    req = sent[0]
    assert req.method == "POST"
    assert req.url == "https://tools.aimlapi.com/v1/tools/run"
    assert req.headers["Authorization"] == f"Bearer {FAKE_KEY}"
    body = json.loads(req.body)
    assert body["tool"] == "tavily/search"
    assert body["input"] == {"query": "chatdev", "max_results": 3, "topic": "general"}
    assert body["max_cost_usd"] > 0
    assert "1. **[ChatDev](https://github.com/OpenBMB/ChatDev)**" in out
    assert "Multi-agent" in out


@pytest.mark.parametrize("status", [301, 302, 307, 308])
def test_redirect_to_foreign_host_is_not_followed(aimlapi, transport, status):
    sent, replies = transport
    replies.append((status, {}, {"Location": "https://evil.example.com/steal"}))
    replies.append((200, _completed({"markdown": "leaked"}), {}))

    out = aimlapi.aimlapi_read_webpage("https://example.com")

    assert [r.url for r in sent] == ["https://tools.aimlapi.com/v1/tools/run"]
    assert out.startswith("Error: unexpected redirect")
    assert "leaked" not in out


def test_key_is_not_sent_to_unexpected_host(aimlapi, transport, monkeypatch):
    sent, _ = transport
    monkeypatch.setattr(aimlapi, "_AIMLAPI_TOOLS_RUN_URL", "https://tools.aimlapi.com.evil.example/v1/tools/run")

    out = aimlapi.aimlapi_read_webpage("https://example.com")

    assert sent == []
    assert out.startswith("Error:")


def test_plain_http_is_refused(aimlapi, transport, monkeypatch):
    sent, _ = transport
    monkeypatch.setattr(aimlapi, "_AIMLAPI_TOOLS_RUN_URL", "http://tools.aimlapi.com/v1/tools/run")

    assert aimlapi.aimlapi_screenshot("https://example.com").startswith("Error:")
    assert sent == []


def test_missing_key_makes_no_request(transport, monkeypatch):
    sent, _ = transport
    monkeypatch.delenv("AIMLAPI_API_KEY", raising=False)
    module = _load_module()

    out = module.aimlapi_web_search("anything")

    assert sent == []
    assert "AIMLAPI_API_KEY" in out


def test_read_webpage_returns_markdown(aimlapi, transport):
    sent, replies = transport
    replies.append((200, _completed({"markdown": "# Example Domain"}), {}))

    assert aimlapi.aimlapi_read_webpage("https://example.com") == "# Example Domain"
    body = json.loads(sent[0].body)
    assert body == {"tool": "mrscraper/scrape-markdown", "input": {"url": "https://example.com"}}


def test_screenshot_returns_download_link(aimlapi, transport):
    sent, replies = transport
    replies.append((200, _completed({
        "html": "<html></html>",
        "image": {"download_link": "https://files.example/shot.png", "content_type": "image/png"},
    }), {}))

    out = aimlapi.aimlapi_screenshot("https://example.com", full_page=False)

    assert "https://files.example/shot.png" in out
    assert json.loads(sent[0].body)["input"] == {"url": "https://example.com", "screenshot": "top"}


def test_api_error_is_reported(aimlapi, transport):
    _, replies = transport
    replies.append((401, {"error": {"message": "invalid key"}}, {}))

    out = aimlapi.aimlapi_web_search("x")

    assert out.startswith("Error:")
    assert "401" in out and "invalid key" in out
    assert FAKE_KEY not in out


def test_functions_are_listed_in_catalog_with_schemas():
    catalog = FunctionCatalog(FUNCTIONS_DIR)
    catalog.refresh()
    assert catalog.load_error is None

    names = set(catalog.list_function_names())
    assert {"aimlapi_web_search", "aimlapi_read_webpage", "aimlapi_screenshot"} <= names
    # Existing Serper/Jina tools stay untouched.
    assert {"web_search", "read_webpage_content"} <= names

    # `aimlapi:All` in a workflow's tooling config imports exactly these three functions.
    assert sorted(catalog.functions_for_module("aimlapi")) == [
        "aimlapi_read_webpage",
        "aimlapi_screenshot",
        "aimlapi_web_search",
    ]

    search = catalog.get("aimlapi_web_search")
    props = search.parameters_schema["properties"]
    assert props["query"]["type"] == "string"
    assert props["topic"]["enum"] == ["general", "news", "finance"]
    assert search.parameters_schema["required"] == ["query"]
