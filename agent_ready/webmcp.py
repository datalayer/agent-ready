# Copyright (c) 2025-2026 Datalayer, Inc.
#
# BSD 3-Clause License

"""WebMCP: the tools a page registers for agents, read in a real browser and scored.

A page declares WebMCP tools two ways: in its JavaScript or in its markup, with
a `<form toolname=… tooldescription=…>`. In JavaScript the API has two shapes,
and both are read: the draft's `window.toolManager.registerTool(tool, {signal})`,
the fields a model reads (`description`, `inputSchema`, `annotations`) under the
tool's `naturalLanguageProperties`; and the earlier
`navigator.modelContext.registerTool(…)` or `provideContext({tools})` (also on
`document.modelContext`), the same fields on the tool itself. The JavaScript tools exist only once the page runs, so
`webmcp-audit` opens the page in a headless Chrome the user already has, over
the Chrome DevTools Protocol, the way ax does:

- a first pass with nothing installed asks whether the browser itself provides
  `toolManager` or `modelContext` (a Chrome started with the WebMCP testing flag does, and then
  reads every page differently from a plain one);
- a second pass installs a recorder before any page script runs, so a page that
  only registers when `toolManager` or `modelContext` exists does, then waits until the page
  stops registering (5 seconds for a first tool, then 2 quiet seconds, 12 at
  most) and reads the tools and the declarative forms.

The scoring is local and deterministic (`score_tools`), out of 100, and never
calls a tool. The static check of the homepage's form tools shares its rules
for names and descriptions (`name_problem`, `description_problem`).
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx

# Scoring.

#: The verbs a tool name may start with.
VERBS = frozenset(
    "add apply ask book buy calculate cancel check checkout compare contact convert create "
    "delete donate download edit estimate fetch filter find generate get join list login logout "
    "lookup open order pay post query quote rate read register remove report request reserve "
    "review run save schedule search see send set share show sign signup sort start stop "
    "submit subscribe track translate unsubscribe update upload view vote write".split()
)
TOOL_NAME = re.compile(r"^[a-z][a-z0-9]*(?:[_-][a-z0-9]+)*$")
#: Form fields that are buttons, not inputs.
UNNAMED_TYPES = frozenset({"submit", "button", "reset", "image"})
#: The shortest description that says what a tool does.
DESCRIPTION_MIN = 20

#: What a tool is judged on, with its points out of 100.
CRITERIA: dict[str, tuple[str, int]] = {
    "name": ("a verb-first snake_case name", 20),
    "description": (f"a description of {DESCRIPTION_MIN} characters", 20),
    "schema": ("an input schema", 20),
    "typed": ("named and typed inputs", 15),
    "described": ("a description on each input", 15),
    "unique": ("a name no other tool has", 10),
}


def name_problem(name: str) -> str:
    """What a tool's name lacks, or ""."""
    if len(name) < 4 or not TOOL_NAME.match(name) or re.split(r"[_-]", name)[0] not in VERBS:
        return CRITERIA["name"][0]
    return ""


def description_problem(description: str) -> str:
    """What a tool's description lacks, or ""."""
    return "" if len(description.strip()) >= DESCRIPTION_MIN else CRITERIA["description"][0]


@dataclass
class Tool:
    """One WebMCP tool, as the page registered it."""

    name: str
    description: str = ""
    #: The JSON Schema of its input, or None when the page gave none.
    input_schema: Any = None
    #: "imperative" (registered in JavaScript) or "declarative" (a form).
    via: str = "imperative"
    #: "toolManager", "navigator", "document", "provideContext" or "form".
    entry_point: str = "navigator"
    #: Inputs a form has with no name: an agent cannot fill them.
    unnamed_inputs: int = 0
    annotations: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "via": self.via,
            "entryPoint": self.entry_point,
            "inputSchema": self.input_schema,
            "annotations": self.annotations,
        }


def _schema_ok(schema: Any) -> bool:
    if not isinstance(schema, dict) or schema.get("__truncated") or schema.get("__unserializable"):
        return False
    return schema.get("type") == "object" or isinstance(schema.get("properties"), dict)


def _typed(spec: Any) -> bool:
    return isinstance(spec, dict) and any(
        key in spec for key in ("type", "enum", "const", "oneOf", "anyOf", "allOf", "$ref")
    )


def tool_problems(tool: Tool, *, duplicate: bool = False) -> list[str]:
    """What the tool lacks for an agent to choose and fill it, each as a short phrase."""
    problems = [name_problem(tool.name), description_problem(tool.description)]
    if not _schema_ok(tool.input_schema):
        problems.append(CRITERIA["schema"][0])
    else:
        properties = tool.input_schema.get("properties") or {}
        if tool.unnamed_inputs or not all(_typed(spec) for spec in properties.values()):
            problems.append(CRITERIA["typed"][0])
        if not all(
            isinstance(spec, dict) and str(spec.get("description") or "").strip()
            for spec in properties.values()
        ):
            problems.append(CRITERIA["described"][0])
    if duplicate:
        problems.append(CRITERIA["unique"][0])
    return [problem for problem in problems if problem]


@dataclass
class ToolScore:
    tool: Tool
    points: int
    problems: list[str]

    def to_dict(self) -> dict[str, Any]:
        return {**self.tool.to_dict(), "points": self.points, "problems": self.problems}


@dataclass
class WebmcpScore:
    #: Out of 100: the mean of the tools' points, 0 with no tool.
    score: int
    sentence: str
    tools: list[ToolScore] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "score": self.score,
            "scoreMax": 100,
            "sentence": self.sentence,
            "criteria": [
                {"id": key, "what": what, "points": points}
                for key, (what, points) in CRITERIA.items()
            ],
            "tools": [one.to_dict() for one in self.tools],
        }


def score_tools(tools: list[Tool]) -> WebmcpScore:
    """Score the tools a page registers, out of 100: the mean of each tool's points.

    Each tool earns the points of `CRITERIA` it meets. No tool scores 0.
    """
    if not tools:
        return WebmcpScore(0, "The page registers no WebMCP tool, so an agent has none to call.")
    names = [tool.name for tool in tools]
    by_what = dict(CRITERIA.values())
    scored = []
    for tool in tools:
        problems = tool_problems(tool, duplicate=names.count(tool.name) > 1)
        scored.append(
            ToolScore(tool, 100 - sum(by_what[problem] for problem in problems), problems)
        )
    score = round(sum(one.points for one in scored) / len(scored))
    good = sum(1 for one in scored if not one.problems)
    count = f"{len(tools)} WebMCP tool" + ("s" if len(tools) > 1 else "")
    if good == len(tools):
        sentence = f"The page registers {count}, each named, described and typed for an agent."
    else:
        sentence = (
            f"The page registers {count}, {good} of them ready for an agent to choose and fill."
        )
    return WebmcpScore(score, sentence, scored)


def declarative_schema(fields: list[dict[str, Any]]) -> tuple[dict[str, Any], int]:
    """The input schema a form tool offers, from its fields, and how many inputs have no name."""
    properties: dict[str, Any] = {}
    required: list[str] = []
    unnamed = 0
    for one in fields:
        kind = str(one.get("type") or "text").lower()
        if kind in UNNAMED_TYPES or kind == "hidden":
            continue
        name = str(one.get("name") or "")
        if not name:
            unnamed += 1
            continue
        spec: dict[str, Any] = {
            "type": "number"
            if kind in ("number", "range")
            else "boolean"
            if kind == "checkbox"
            else "string"
        }
        options = [str(option) for option in one.get("options") or [] if str(option)]
        if options:
            spec["enum"] = options
        description = str(one.get("paramDescription") or one.get("label") or "").strip()
        if description:
            spec["description"] = description
        properties.setdefault(name, spec)
        if one.get("required") and name not in required:
            required.append(name)
    schema: dict[str, Any] = {"type": "object", "properties": properties}
    if required:
        schema["required"] = required
    return schema, unnamed


# What runs in the page.

CAPTURE_GLOBAL = "__agentReadyWebmcp"

#: Installed before any page script: `toolManager` on window and `modelContext` on navigator
#: and document, recording every tool registered, in the draft's shape (the model's fields under
#: `naturalLanguageProperties`) or the earlier flat one. It never calls a tool, and never throws.
SHIM = """(function () {
  "use strict";
  try {
    var W = window;
    if (W.__GLOBAL__) return;
    var stringify = JSON.stringify, parse = JSON.parse, define = Object.defineProperty;
    var tools = [], errors = [], provideCalls = 0;
    function copy(value) {
      if (value === undefined || value === null) return null;
      try {
        var text = stringify(value, function (k, v) { return typeof v === "function" ? undefined : v; });
        if (typeof text !== "string") return null;
        if (text.length > 65536) return { __truncated: true };
        return parse(text);
      } catch (e) { return { __unserializable: true }; }
    }
    function read(source, key) { try { return source[key]; } catch (e) { return undefined; } }
    function record(tool, source, entryPoint) {
      var name = read(tool, "name");
      if (typeof name !== "string" || !name.trim()) {
        errors.push("a tool was registered with no name");
        throw new TypeError("WebMCP registration rejected: tool name must be a non-empty string");
      }
      var said = read(tool, "naturalLanguageProperties");
      var nested = said !== null && typeof said === "object";
      function field(key) {
        var value = nested ? read(said, key) : undefined;
        return value === undefined || value === null ? read(tool, key) : value;
      }
      var description = field("description");
      tools.push({
        name: name.slice(0, 512),
        description: typeof description === "string" ? description.slice(0, 4096) : "",
        inputSchema: copy(field("inputSchema")),
        annotations: copy(field("annotations")),
        shape: nested ? "naturalLanguageProperties" : "flat",
        source: source,
        entryPoint: entryPoint,
        live: true
      });
      return tools[tools.length - 1];
    }
    function retire(name, source) {
      for (var i = 0; i < tools.length; i++) {
        if (tools[i].live && (name === null || tools[i].name === name) &&
            (source === null || tools[i].source === source)) tools[i].live = false;
      }
    }
    function register(tool, options, entryPoint) {
      var signal = read(options, "signal");
      if (signal && read(signal, "aborted")) return Promise.reject(read(signal, "reason"));
      var entry;
      try { entry = record(tool, "registerTool", entryPoint); } catch (e) {
        if (entryPoint === "toolManager") return Promise.reject(e);
        throw e;
      }
      if (signal && typeof signal.addEventListener === "function") {
        try { signal.addEventListener("abort", function () { entry.live = false; }); } catch (e) {}
      }
      var done = Promise.resolve(undefined);
      done.unregister = function () { entry.live = false; };
      return done;
    }
    function refuse() {
      return Promise.reject(new Error("The audit reads a page's tools and never calls one."));
    }
    function manager() {
      return {
        registerTool: function (tool, options) { return register(tool, options, "toolManager"); },
        waitForToolsUntil: function () {},
        ontoolactivated: null,
        ontoolcancel: null,
        addEventListener: function () {},
        removeEventListener: function () {},
        dispatchEvent: function () { return true; }
      };
    }
    function delegate(entryPoint) {
      return {
        registerTool: function (tool, options) { return register(tool, options, entryPoint); },
        executeTool: refuse,
        ontoolchange: null,
        unregisterTool: function (name) { retire(name, null); },
        provideContext: function (context) {
          provideCalls++;
          retire(null, "provideContext");
          var list = read(context, "tools") || [];
          for (var i = 0; i < list.length; i++) {
            try { record(list[i], "provideContext", entryPoint); } catch (e) { /* recorded */ }
          }
          return Promise.resolve();
        },
        clearContext: function () { retire(null, null); },
        getTools: function () {
          var live = [];
          for (var i = 0; i < tools.length; i++) {
            if (tools[i].live) live.push({ name: tools[i].name, description: tools[i].description });
          }
          return Promise.resolve(live);
        },
        addEventListener: function () {},
        removeEventListener: function () {},
        dispatchEvent: function () { return true; }
      };
    }
    function install(target, property, api, label) {
      try {
        define(target, property, {
          configurable: true, enumerable: true,
          get: function () { return api; }, set: function () {}
        });
      } catch (e) { errors.push("could not install " + property + " on " + label); }
    }
    install(W, "toolManager", manager(), "window");
    install(W.navigator, "modelContext", delegate("navigator"), "navigator");
    install(W.document, "modelContext", delegate("document"), "document");
    define(W, "__GLOBAL__", {
      value: {
        snapshot: function () {
          var live = [];
          for (var i = 0; i < tools.length; i++) if (tools[i].live) live.push(tools[i]);
          return { tools: live, errors: errors.slice(), provideContextCalls: provideCalls };
        },
        count: function () { return tools.length + ":" + provideCalls; }
      },
      writable: false, configurable: false, enumerable: false
    });
  } catch (e) { /* never break the page */ }
})();""".replace("__GLOBAL__", CAPTURE_GLOBAL)

NATIVE_PROBE = "Boolean(window.toolManager || document.modelContext || navigator.modelContext)"
SNAPSHOT = f"(function () {{ try {{ return window.{CAPTURE_GLOBAL}.snapshot(); }} catch (e) {{ return null; }} }})()"
FINGERPRINT = f"(function () {{ try {{ return window.{CAPTURE_GLOBAL}.count(); }} catch (e) {{ return 'none'; }} }})()"

#: The declarative tools: every `form[toolname]`, with its fields.
DECLARATIVE_SCAN = """(function () {
  var forms = [];
  var nodes = document.querySelectorAll("form[toolname]");
  for (var i = 0; i < nodes.length && forms.length < 50; i++) {
    var form = nodes[i];
    var name = form.getAttribute("toolname") || "";
    if (!name.trim()) continue;
    var fields = [];
    var elements = form.elements || [];
    for (var k = 0; k < elements.length && fields.length < 100; k++) {
      var el = elements[k];
      if (["INPUT", "SELECT", "TEXTAREA"].indexOf(el.tagName) < 0) continue;
      var label = "";
      try { if (el.labels && el.labels.length) label = (el.labels[0].textContent || "").trim(); } catch (e) {}
      var options = [];
      if (el.tagName === "SELECT") {
        for (var j = 0; j < el.options.length && j < 100; j++) options.push(el.options[j].value);
      }
      fields.push({
        name: el.getAttribute("name") || "",
        type: el.tagName === "INPUT" ? String(el.type || "text").toLowerCase() : el.tagName.toLowerCase(),
        required: el.hasAttribute("required"),
        paramDescription: el.getAttribute("toolparamdescription") || "",
        label: label.slice(0, 300),
        options: options
      });
    }
    forms.push({ toolName: name.slice(0, 512), toolDescription: (form.getAttribute("tooldescription") || "").slice(0, 4096), fields: fields });
  }
  return { forms: forms };
})()"""

# Waiting for the page: the same budgets as ax's capture, "fast" mode.

NAV_TIMEOUT = 15.0
#: Before the first tool, silence is not quiet: the bundle that registers may not have run.
INITIAL_WAIT = 5.0
#: Once a tool is there, this long with nothing new and the page is done.
QUIET_WINDOW = 2.0
MAX_QUIET_WAIT = 12.0
POLL = 0.25
VIEWPORT = {"width": 1280, "height": 720, "deviceScaleFactor": 1, "mobile": False}


def registration_done(
    *, elapsed: float, quiet: float, registered: bool, limit: float = MAX_QUIET_WAIT
) -> bool:
    """Whether to stop waiting for tools: the ceiling, else the first-tool wait, else the quiet window."""
    if elapsed >= limit:
        return True
    if not registered:
        return elapsed >= min(INITIAL_WAIT, limit)
    return quiet >= QUIET_WINDOW


# The browser.

INSTALL = "pip install 'datalayer_agent_ready[webmcp]'"


class WebmcpUnavailable(Exception):
    """The audit cannot run here: no `websockets`, no Chrome, or no answer from the one named."""


class CaptureFailed(Exception):
    """The browser was there and the capture did not complete."""


class PageUnreachable(Exception):
    """The browser could not load the page."""


def _chrome_candidates() -> list[str]:
    if os.environ.get("CHROME_PATH"):
        return [os.environ["CHROME_PATH"]]
    return [
        "/usr/bin/google-chrome",
        "/usr/bin/google-chrome-stable",
        "/usr/bin/chromium",
        "/usr/bin/chromium-browser",
        "/opt/google/chrome/chrome",
        "/snap/bin/chromium",
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/Applications/Chromium.app/Contents/MacOS/Chromium",
        *(
            str(Path(root) / "Google" / "Chrome" / "Application" / "chrome.exe")
            for root in (
                os.environ.get("PROGRAMFILES"),
                os.environ.get("PROGRAMFILES(X86)"),
                os.environ.get("LOCALAPPDATA"),
            )
            if root
        ),
    ]


def find_chrome() -> str | None:
    """The Chrome to launch: `CHROME_PATH`, else the first standard location that exists."""
    return next((path for path in _chrome_candidates() if Path(path).is_file()), None)


def launch_args(profile: str) -> list[str]:
    """Chrome's flags: headless, a throwaway profile, a free debugging port, never the WebMCP flag."""
    args = [
        "--headless=new",
        "--remote-debugging-port=0",
        f"--user-data-dir={profile}",
        "--disable-gpu",
        "--mute-audio",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-background-networking",
        "--disable-sync",
        "--disable-extensions",
    ]
    if os.environ.get("AGENT_READY_WEBMCP_NO_SANDBOX") == "1":
        args.append("--no-sandbox")
    return [*args, "about:blank"]


@contextlib.asynccontextmanager
async def launched_chrome(timeout: float = 20.0):
    """Start the user's Chrome, headless on a temporary profile, and yield its websocket address."""
    binary = find_chrome()
    if not binary:
        raise WebmcpUnavailable(
            "No Chrome was found: install Google Chrome or Chromium, set CHROME_PATH, "
            "or pass --chrome-endpoint to one started with --remote-debugging-port."
        )
    profile = tempfile.mkdtemp(prefix="agent-ready-webmcp-")
    process = subprocess.Popen(  # noqa: S603
        [binary, *launch_args(profile)],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        active = Path(profile) / "DevToolsActivePort"
        started = time.monotonic()
        while True:
            lines = active.read_text().split() if active.is_file() else []
            if len(lines) >= 2:
                yield f"ws://127.0.0.1:{lines[0]}{lines[1]}"
                break
            if process.poll() is not None:
                raise WebmcpUnavailable(
                    f"Chrome ({binary}) stopped as it started; in a container without a "
                    "sandbox, set AGENT_READY_WEBMCP_NO_SANDBOX=1."
                )
            if time.monotonic() - started > timeout:
                raise WebmcpUnavailable(f"Chrome ({binary}) did not open its debugging port.")
            await asyncio.sleep(0.1)
    finally:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
        shutil.rmtree(profile, ignore_errors=True)


async def resolve_endpoint(endpoint: str) -> str:
    """The browser websocket of `endpoint`: a ws:// address, an http origin or host:port."""
    if endpoint.startswith(("ws://", "wss://")):
        return endpoint
    origin = endpoint if "://" in endpoint else f"http://{endpoint}"
    try:
        async with httpx.AsyncClient(timeout=5) as client:
            answer = await client.get(origin.rstrip("/") + "/json/version")
        return str(answer.json()["webSocketDebuggerUrl"])
    except (httpx.HTTPError, ValueError, KeyError) as error:
        raise WebmcpUnavailable(
            f"No debuggable Chrome answered at {endpoint}: start one with "
            "--remote-debugging-port, or leave --chrome-endpoint out to launch one."
        ) from error


class Cdp:
    """A Chrome DevTools Protocol connection: commands and events over one websocket."""

    def __init__(self, socket: Any) -> None:
        self._socket = socket
        self._next = 0
        self._pending: dict[int, asyncio.Future] = {}
        self._waiters: list[tuple[str, str | None, asyncio.Future]] = []
        self._reader = asyncio.ensure_future(self._read())

    async def _read(self) -> None:
        try:
            async for raw in self._socket:
                message = json.loads(raw)
                if "id" in message:
                    future = self._pending.pop(message["id"], None)
                    if future and not future.done():
                        future.set_result(message)
                    continue
                for waiter in list(self._waiters):
                    method, session, future = waiter
                    if message.get("method") == method and session in (
                        None,
                        message.get("sessionId"),
                    ):
                        self._waiters.remove(waiter)
                        if not future.done():
                            future.set_result(message.get("params") or {})
        except Exception as error:
            for future in self._pending.values():
                if not future.done():
                    future.set_exception(CaptureFailed(f"The browser closed: {error}"))
        else:
            for future in self._pending.values():
                if not future.done():
                    future.set_exception(CaptureFailed("The browser closed the connection."))

    async def call(
        self, method: str, params: dict | None = None, *, session: str | None = None
    ) -> dict:
        self._next += 1
        message: dict[str, Any] = {"id": self._next, "method": method, "params": params or {}}
        if session:
            message["sessionId"] = session
        future = asyncio.get_running_loop().create_future()
        self._pending[self._next] = future
        await self._socket.send(json.dumps(message))
        answer = await future
        if "error" in answer:
            raise CaptureFailed(f"{method}: {answer['error'].get('message', answer['error'])}")
        return answer.get("result") or {}

    def event(self, method: str, session: str | None = None) -> asyncio.Future:
        """A future for the next `method` event of `session`, to await after the command that causes it."""
        future = asyncio.get_running_loop().create_future()
        self._waiters.append((method, session, future))
        return future

    async def evaluate(self, expression: str, *, session: str) -> Any:
        answer = await self.call(
            "Runtime.evaluate",
            {"expression": expression, "returnByValue": True, "awaitPromise": True},
            session=session,
        )
        if answer.get("exceptionDetails"):
            return None
        return (answer.get("result") or {}).get("value")

    def close(self) -> None:
        self._reader.cancel()


@dataclass
class Capture:
    """What a page showed an agent in the browser."""

    url: str
    final_url: str = ""
    tools: list[Tool] = field(default_factory=list)
    #: The browser itself provides `toolManager` or `modelContext` (the WebMCP testing flag).
    native_api: bool = False
    provide_context_calls: int = 0
    errors: list[str] = field(default_factory=list)
    browser: str = ""
    seconds: float = 0.0
    quiet_seconds: float = 0.0


async def _open(cdp: Cdp, url: str, *, shim: bool, deadline: float):
    """A fresh browser context with one page on `url`; returns its context, target and session."""
    context = (await cdp.call("Target.createBrowserContext"))["browserContextId"]
    target = (
        await cdp.call("Target.createTarget", {"url": "about:blank", "browserContextId": context})
    )["targetId"]
    session = (await cdp.call("Target.attachToTarget", {"targetId": target, "flatten": True}))[
        "sessionId"
    ]
    await cdp.call("Page.enable", session=session)
    await cdp.call("Runtime.enable", session=session)
    await cdp.call("Emulation.setDeviceMetricsOverride", VIEWPORT, session=session)
    if shim:
        await cdp.call("Page.addScriptToEvaluateOnNewDocument", {"source": SHIM}, session=session)
    loaded = cdp.event("Page.domContentEventFired", session)
    navigated = await cdp.call("Page.navigate", {"url": url}, session=session)
    if navigated.get("errorText"):
        await _close(cdp, context, target)
        raise PageUnreachable(f"Chrome could not load {url} ({navigated['errorText']}).")
    try:
        await asyncio.wait_for(loaded, max(0.25, min(NAV_TIMEOUT, deadline - time.monotonic())))
    except asyncio.TimeoutError as error:
        await _close(cdp, context, target)
        raise PageUnreachable(f"{url} did not load within {NAV_TIMEOUT:g} seconds.") from error
    return context, target, session


async def _close(cdp: Cdp, context: str, target: str) -> None:
    with contextlib.suppress(CaptureFailed):
        await cdp.call("Target.closeTarget", {"targetId": target})
        await cdp.call("Target.disposeBrowserContext", {"browserContextId": context})


async def capture_page(cdp: Cdp, url: str, *, budget: float = 30.0) -> Capture:
    """Open `url` twice, without and with the recorder, and read the tools it registers."""
    started = time.monotonic()
    deadline = started + budget
    result = Capture(url)
    result.browser = (await cdp.call("Browser.getVersion")).get("product", "")

    context, target, session = await _open(cdp, url, shim=False, deadline=deadline)
    try:
        result.native_api = bool(await cdp.evaluate(NATIVE_PROBE, session=session))
    finally:
        await _close(cdp, context, target)

    context, target, session = await _open(cdp, url, shim=True, deadline=deadline)
    try:
        waiting = time.monotonic()
        limit = max(0.0, min(MAX_QUIET_WAIT, deadline - waiting))
        last, changed, registered = None, waiting, False
        while True:
            fingerprint = await cdp.evaluate(FINGERPRINT, session=session)
            if isinstance(fingerprint, str) and fingerprint[:1] in "123456789":
                registered = True
            now = time.monotonic()
            if fingerprint != last:
                last, changed = fingerprint, now
            if registration_done(
                elapsed=now - waiting, quiet=now - changed, registered=registered, limit=limit
            ):
                break
            await asyncio.sleep(POLL)
        result.quiet_seconds = time.monotonic() - waiting
        snapshot = await cdp.evaluate(SNAPSHOT, session=session) or {}
        declarative = await cdp.evaluate(DECLARATIVE_SCAN, session=session) or {}
        result.final_url = str(await cdp.evaluate("location.href", session=session) or url)
    finally:
        await _close(cdp, context, target)

    for one in snapshot.get("tools") or []:
        result.tools.append(
            Tool(
                name=str(one.get("name") or ""),
                description=str(one.get("description") or ""),
                input_schema=one.get("inputSchema"),
                via="imperative",
                entry_point="provideContext"
                if one.get("source") == "provideContext"
                else str(one.get("entryPoint") or "navigator"),
                annotations=one.get("annotations")
                if isinstance(one.get("annotations"), dict)
                else {},
            )
        )
    for form in declarative.get("forms") or []:
        schema, unnamed = declarative_schema(form.get("fields") or [])
        result.tools.append(
            Tool(
                name=str(form.get("toolName") or ""),
                description=str(form.get("toolDescription") or ""),
                input_schema=schema,
                via="declarative",
                entry_point="form",
                unnamed_inputs=unnamed,
            )
        )
    result.provide_context_calls = int(snapshot.get("provideContextCalls") or 0)
    result.errors = [str(error) for error in snapshot.get("errors") or []]
    result.seconds = time.monotonic() - started
    return result


def normalize_page(url: str) -> str:
    """An http(s) address to open, localhost and any port welcome, or ValueError."""
    target = url.strip()
    if not target or any(char.isspace() for char in target):
        raise ValueError(f"Not an address to audit: {url!r}.")
    target = target if "://" in target else f"http://{target}"
    parts = urlsplit(target)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise ValueError(f"Not an http(s) address to audit: {url!r}.")
    return target


async def audit_page(url: str, *, endpoint: str | None = None, budget: float = 30.0) -> Capture:
    """Open `url` in the user's Chrome (or the one at `endpoint`) and capture its WebMCP tools."""
    try:
        import websockets
    except ImportError as error:
        raise WebmcpUnavailable(f"webmcp-audit needs the websockets package: {INSTALL}.") from error

    async def run(address: str) -> Capture:
        try:
            async with websockets.connect(address, max_size=64 * 2**20) as socket:
                cdp = Cdp(socket)
                try:
                    return await asyncio.wait_for(
                        capture_page(cdp, url, budget=budget), budget + 20
                    )
                finally:
                    cdp.close()
        except (OSError, websockets.exceptions.WebSocketException) as error:
            raise CaptureFailed(f"The browser at {address} did not answer: {error}") from error
        except asyncio.TimeoutError as error:
            raise CaptureFailed(f"The capture of {url} did not finish in time.") from error

    if endpoint:
        return await run(await resolve_endpoint(endpoint))
    async with launched_chrome() as address:
        return await run(address)
