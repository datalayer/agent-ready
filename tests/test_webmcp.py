# Copyright (c) 2025-2026 Datalayer, Inc.
#
# BSD 3-Clause License

"""webmcp-audit: the scoring, the capture over a fake browser, and the command. No Chrome runs."""

from __future__ import annotations

import asyncio
import json
import re
import sys

import pytest
from typer.testing import CliRunner

from agent_ready import webmcp
from agent_ready.cli import app
from agent_ready.webmcp import (
    CRITERIA,
    Capture,
    Cdp,
    Tool,
    capture_page,
    declarative_schema,
    registration_done,
    score_tools,
    tool_problems,
)

runner = CliRunner()
ENV = {"COLUMNS": "200", "NO_COLOR": "1", "TERM": "dumb"}

GOOD_SCHEMA = {
    "type": "object",
    "properties": {
        "query": {"type": "string", "description": "Words to look for."},
        "limit": {"type": "integer", "description": "How many results."},
    },
    "required": ["query"],
}


def good(name: str = "search_products") -> Tool:
    return Tool(name, "Search the catalogue for products by name.", GOOD_SCHEMA)


def plain(text: str) -> str:
    return re.sub(r"\x1b\[[0-9;]*m", "", text)


def test_the_criteria_add_up_to_100():
    assert sum(points for _, points in CRITERIA.values()) == 100


def test_no_tool_scores_0_and_says_so():
    scored = score_tools([])
    assert scored.score == 0 and scored.tools == []
    assert "registers no WebMCP tool" in scored.sentence


def test_a_well_made_tool_scores_100():
    scored = score_tools([good()])
    assert scored.score == 100 and scored.tools[0].problems == []
    assert "each named, described and typed" in scored.sentence


def test_each_criterion_costs_its_points():
    weak = Tool("Products", "Search.", None)
    assert tool_problems(weak) == [
        "a verb-first snake_case name",
        "a description of 20 characters",
        "an input schema",
    ]
    assert score_tools([weak]).score == 40
    untyped = Tool("find_order", "Find an order by its number.", {"properties": {"id": {}}})
    assert tool_problems(untyped) == ["named and typed inputs", "a description on each input"]
    assert score_tools([untyped]).score == 70


def test_a_schema_with_no_inputs_is_complete():
    assert (
        tool_problems(Tool("list_plans", "List the plans and their prices.", {"type": "object"}))
        == []
    )


def test_an_unreadable_schema_is_no_schema():
    tool = Tool("list_plans", "List the plans and their prices.", {"__truncated": True})
    assert tool_problems(tool) == ["an input schema"]


def test_a_duplicate_name_costs_both_tools():
    scored = score_tools([good(), good(), good("get_order")])
    assert [one.points for one in scored.tools] == [90, 90, 100]
    assert scored.score == 93
    assert "1 of them ready" in scored.sentence


def test_a_form_tool_becomes_a_schema():
    schema, unnamed = declarative_schema(
        [
            {"name": "q", "type": "search", "required": True, "paramDescription": "Words."},
            {"name": "size", "type": "select", "options": ["s", "m"], "label": "Size"},
            {"name": "count", "type": "number"},
            {"name": "", "type": "text"},
            {"name": "go", "type": "submit"},
        ]
    )
    assert unnamed == 1
    assert schema == {
        "type": "object",
        "properties": {
            "q": {"type": "string", "description": "Words."},
            "size": {"type": "string", "enum": ["s", "m"], "description": "Size"},
            "count": {"type": "number"},
        },
        "required": ["q"],
    }
    tool = Tool("search_shop", "Search the shop by words and size.", schema, unnamed_inputs=1)
    assert tool_problems(tool) == ["named and typed inputs", "a description on each input"]


def test_the_wait_for_tools_follows_ax():
    assert not registration_done(elapsed=4.9, quiet=4.9, registered=False)
    assert registration_done(elapsed=5.0, quiet=5.0, registered=False)
    assert not registration_done(elapsed=6.0, quiet=1.0, registered=True)
    assert registration_done(elapsed=6.0, quiet=2.0, registered=True)
    assert registration_done(elapsed=12.0, quiet=0.0, registered=True)


def test_chrome_is_launched_headless_on_a_free_port_and_never_with_the_webmcp_flag(monkeypatch):
    monkeypatch.delenv("AGENT_READY_WEBMCP_NO_SANDBOX", raising=False)
    args = webmcp.launch_args("profile")
    assert "--headless=new" in args and "--remote-debugging-port=0" in args
    assert "--user-data-dir=profile" in args and "--no-sandbox" not in args
    assert not any("WebMCP" in arg for arg in args)
    monkeypatch.setenv("AGENT_READY_WEBMCP_NO_SANDBOX", "1")
    assert "--no-sandbox" in webmcp.launch_args("profile")


def test_chrome_path_wins(monkeypatch, tmp_path):
    chrome = tmp_path / "chrome"
    chrome.write_text("")
    monkeypatch.setenv("CHROME_PATH", str(chrome))
    assert webmcp.find_chrome() == str(chrome)
    monkeypatch.setenv("CHROME_PATH", str(tmp_path / "none"))
    assert webmcp.find_chrome() is None


async def test_no_chrome_is_said_not_downloaded(monkeypatch, tmp_path):
    monkeypatch.setenv("CHROME_PATH", str(tmp_path / "none"))
    with pytest.raises(webmcp.WebmcpUnavailable, match="No Chrome was found"):
        async with webmcp.launched_chrome():
            pass


async def test_an_endpoint_that_does_not_answer_is_named():
    assert await webmcp.resolve_endpoint("ws://127.0.0.1:9/devtools/browser/x") == (
        "ws://127.0.0.1:9/devtools/browser/x"
    )
    with pytest.raises(webmcp.WebmcpUnavailable, match="No debuggable Chrome answered at"):
        await webmcp.resolve_endpoint("127.0.0.1:9")


def test_addresses_are_http_and_localhost_is_welcome():
    assert webmcp.normalize_page("localhost:3000") == "http://localhost:3000"
    assert webmcp.normalize_page("https://example.com/a") == "https://example.com/a"
    for bad in ("", "ftp://example.com", "a b"):
        with pytest.raises(ValueError):
            webmcp.normalize_page(bad)


class FakeBrowser:
    """A browser's DevTools websocket: answers the commands the capture sends."""

    def __init__(self, *, native=False, tools=(), forms=(), error_text=""):
        self.native, self.tools, self.forms, self.error_text = (
            native,
            list(tools),
            list(forms),
            error_text,
        )
        self.queue: asyncio.Queue = asyncio.Queue()
        self.methods: list[str] = []
        self.scripts: list[str] = []
        self.sessions = 0

    async def send(self, raw: str) -> None:
        message = json.loads(raw)
        method, params = message["method"], message["params"]
        self.methods.append(method)
        result: dict = {}
        if method == "Target.createBrowserContext":
            result = {"browserContextId": "context"}
        elif method == "Target.createTarget":
            result = {"targetId": "target"}
        elif method == "Target.attachToTarget":
            self.sessions += 1
            result = {"sessionId": f"session-{self.sessions}"}
        elif method == "Browser.getVersion":
            result = {"product": "HeadlessChrome/131.0"}
        elif method == "Page.addScriptToEvaluateOnNewDocument":
            self.scripts.append(params["source"])
        elif method == "Page.navigate":
            if self.error_text:
                result = {"errorText": self.error_text}
            else:
                event = {"method": "Page.domContentEventFired", "params": {}}
                await self.queue.put(json.dumps({**event, "sessionId": message["sessionId"]}))
        elif method == "Runtime.evaluate":
            result = {"result": {"value": self.evaluate(params["expression"])}}
        await self.queue.put(json.dumps({"id": message["id"], "result": result}))

    def evaluate(self, expression: str):
        if expression == webmcp.NATIVE_PROBE:
            return self.native
        if expression == webmcp.FINGERPRINT:
            return f"{len(self.tools)}:0"
        if expression == webmcp.SNAPSHOT:
            return {
                "tools": self.tools,
                "errors": ["duplicate tool name"],
                "provideContextCalls": 0,
            }
        if expression == webmcp.DECLARATIVE_SCAN:
            return {"forms": self.forms}
        return "http://localhost:3000/"

    def __aiter__(self):
        return self

    async def __anext__(self):
        return await self.queue.get()


@pytest.fixture
def quick(monkeypatch):
    monkeypatch.setattr(webmcp, "INITIAL_WAIT", 0.05)
    monkeypatch.setattr(webmcp, "QUIET_WINDOW", 0.02)
    monkeypatch.setattr(webmcp, "POLL", 0.005)


async def test_the_capture_reads_registered_and_declared_tools(quick):
    browser = FakeBrowser(
        tools=[
            {
                "name": "search_products",
                "description": "Search the catalogue for products by name.",
                "inputSchema": GOOD_SCHEMA,
                "source": "registerTool",
                "entryPoint": "toolManager",
            },
            {
                "name": "cart",
                "description": "",
                "source": "provideContext",
                "entryPoint": "document",
            },
        ],
        forms=[
            {
                "toolName": "book_table",
                "toolDescription": "Book a table for a number of people.",
                "fields": [{"name": "people", "type": "number", "paramDescription": "How many."}],
            }
        ],
    )
    cdp = Cdp(browser)
    try:
        capture = await capture_page(cdp, "http://localhost:3000", budget=5)
    finally:
        cdp.close()
    assert [tool.name for tool in capture.tools] == ["search_products", "cart", "book_table"]
    assert [tool.entry_point for tool in capture.tools] == ["toolManager", "provideContext", "form"]
    assert capture.tools[2].via == "declarative"
    assert capture.browser == "HeadlessChrome/131.0" and not capture.native_api
    assert capture.errors == ["duplicate tool name"]
    # The first pass runs with nothing installed, the second with the recorder.
    assert browser.sessions == 2 and len(browser.scripts) == 1
    assert "registerTool" in browser.scripts[0] and "provideContext" in browser.scripts[0]
    assert "toolManager" in browser.scripts[0] and "naturalLanguageProperties" in browser.scripts[0]
    assert browser.methods.count("Target.disposeBrowserContext") == 2


def run_shim(page_script: str) -> dict:
    """The recorder, then a page's script, in Node with a bare window; what it recorded."""
    import shutil
    import subprocess

    node = shutil.which("node")
    if node is None:
        pytest.skip("Node is not installed: the recorder's JavaScript is not run.")
    program = (
        "const window = {navigator: {}, document: {}}; window.window = window;\n"
        "const {navigator, document} = window;\n"
        "const done = [];\n"
        f"{webmcp.SHIM}\n"
        f"{page_script}\n"
        "Promise.allSettled(done).then(settled => console.log(JSON.stringify({\n"
        f"  snapshot: window.{webmcp.CAPTURE_GLOBAL}.snapshot(),\n"
        "  settled: settled.map(one => one.status),\n"
        f"  native: {webmcp.NATIVE_PROBE},\n"
        "})));\n"
    )
    ran = subprocess.run(  # noqa: S603 - Node on a script written here
        [node, "-e", program], capture_output=True, text=True, timeout=30, check=True
    )
    return json.loads(ran.stdout)


def test_the_recorder_reads_the_tool_manager_and_the_model_context_in_both_shapes():
    said = run_shim(
        """
        done.push(window.toolManager.registerTool({
          name: "search_products",
          naturalLanguageProperties: {
            description: "Search the catalogue for products by name.",
            inputSchema: {type: "object", properties: {q: {type: "string"}}},
            outputSchema: {type: "object"},
            annotations: {readOnlyHint: true},
          },
          execute: async () => { throw new Error("never called"); },
        }));
        done.push(document.modelContext.registerTool({
          name: "book_table",
          description: "Book a table for a number of people.",
          inputSchema: {type: "object", properties: {}},
          annotations: {consequentialHint: true},
          execute: async () => { throw new Error("never called"); },
        }));
        done.push(navigator.modelContext.registerTool({
          name: "get_menu",
          naturalLanguageProperties: {description: "Read today's menu, with prices."},
          execute: async () => "",
        }));
        """
    )
    tools = {tool["name"]: tool for tool in said["snapshot"]["tools"]}
    assert said["settled"] == ["fulfilled"] * 3 and said["native"] is True
    assert [
        tools[name]["entryPoint"] for name in ("search_products", "book_table", "get_menu")
    ] == [
        "toolManager",
        "document",
        "navigator",
    ]
    assert tools["search_products"]["shape"] == "naturalLanguageProperties"
    assert tools["search_products"]["description"] == "Search the catalogue for products by name."
    assert tools["search_products"]["inputSchema"]["properties"] == {"q": {"type": "string"}}
    assert tools["search_products"]["annotations"] == {"readOnlyHint": True}
    assert tools["book_table"]["shape"] == "flat"
    assert tools["book_table"]["description"] == "Book a table for a number of people."
    assert tools["book_table"]["annotations"] == {"consequentialHint": True}
    assert tools["get_menu"]["description"] == "Read today's menu, with prices."


def test_the_recorder_follows_a_signal_and_never_calls_a_tool():
    said = run_shim(
        """
        const gone = new AbortController();
        done.push(window.toolManager.registerTool(
          {name: "pay_order", naturalLanguageProperties: {description: "Pay the open order."},
           execute: async () => ""}, {signal: gone.signal}));
        gone.abort();
        const never = new AbortController();
        never.abort(new Error("aborted before"));
        done.push(window.toolManager.registerTool(
          {name: "send_form", execute: async () => ""}, {signal: never.signal}));
        done.push(window.toolManager.registerTool({name: "", execute: async () => ""}));
        done.push(document.modelContext.executeTool({name: "pay_order"}));
        done.push(window.toolManager.registerTool({name: "list_orders", execute: async () => ""}));
        """
    )
    assert said["settled"] == ["fulfilled", "rejected", "rejected", "rejected", "fulfilled"]
    # Unregistered by its signal, refused by an aborted one, refused with no name: one tool left.
    assert [tool["name"] for tool in said["snapshot"]["tools"]] == ["list_orders"]
    assert said["snapshot"]["errors"] == ["a tool was registered with no name"]


async def test_a_page_that_does_not_load_is_said(quick):
    cdp = Cdp(FakeBrowser(error_text="net::ERR_CONNECTION_REFUSED"))
    try:
        with pytest.raises(webmcp.PageUnreachable, match="ERR_CONNECTION_REFUSED"):
            await capture_page(cdp, "http://localhost:3000", budget=5)
    finally:
        cdp.close()


def capture_of(tools, native=False) -> Capture:
    return Capture(
        "http://localhost:3000",
        final_url="http://localhost:3000/",
        tools=tools,
        native_api=native,
        browser="HeadlessChrome/131.0",
        seconds=1.2,
    )


def test_the_command_prints_the_score_and_gates_on_it(monkeypatch):
    async def audit_page(url, *, endpoint=None, budget=30.0):
        assert url == "http://localhost:3000" and endpoint is None
        return capture_of([good(), Tool("Thing", "Short.", None)])

    monkeypatch.setattr(webmcp, "audit_page", audit_page)
    result = runner.invoke(app, ["webmcp-audit", "localhost:3000"], env=ENV)
    output = plain(result.output)
    assert result.exit_code == 0, output
    assert "70/100" in output and "1 of them ready" in output
    assert "needs a verb-first snake_case name" in output
    result = runner.invoke(app, ["webmcp-audit", "localhost:3000", "--min-score", "80"], env=ENV)
    assert result.exit_code == 1


def test_the_command_as_json(monkeypatch):
    async def audit_page(url, *, endpoint=None, budget=30.0):
        assert endpoint == "localhost:9222" and budget == 10
        return capture_of([], native=True)

    monkeypatch.setattr(webmcp, "audit_page", audit_page)
    result = runner.invoke(
        app,
        [
            "webmcp-audit",
            "http://localhost:3000",
            "--json",
            "--chrome-endpoint",
            "localhost:9222",
            "--timeout",
            "10",
        ],
        env=ENV,
    )
    assert result.exit_code == 0
    data = json.loads(result.stdout)
    assert data["score"] == 0 and data["tools"] == [] and data["nativeApi"] is True
    assert "registers no WebMCP tool" in data["sentence"]


def test_without_websockets_the_command_says_what_to_install(monkeypatch):
    monkeypatch.setitem(sys.modules, "websockets", None)
    result = runner.invoke(app, ["webmcp-audit", "localhost:3000"], env=ENV)
    assert result.exit_code == 2
    assert "pip install 'datalayer_agent_ready[webmcp]'" in plain(result.output)


def test_a_failed_capture_exits_with_3_and_an_unloaded_page_with_2(monkeypatch):
    async def failing(url, **_):
        raise webmcp.CaptureFailed("The browser closed.")

    monkeypatch.setattr(webmcp, "audit_page", failing)
    assert runner.invoke(app, ["webmcp-audit", "localhost:3000"], env=ENV).exit_code == 3

    async def unloaded(url, **_):
        raise webmcp.PageUnreachable("Chrome could not load it.")

    monkeypatch.setattr(webmcp, "audit_page", unloaded)
    assert runner.invoke(app, ["webmcp-audit", "localhost:3000"], env=ENV).exit_code == 2
