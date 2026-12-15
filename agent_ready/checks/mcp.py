# Copyright (c) 2025-2026 Datalayer, Inc.
#
# BSD 3-Clause License

"""A live MCP session: what an agent meets when it connects to the site's MCP server.

The other MCP checks read a server card and see that an endpoint answers. These open a
session, as an agent's client does, over Streamable HTTP, without signing in:

- the server is asked `server/discover`, the way the current revision of the protocol
  (2026-07-28) starts, every request carrying its protocol version, with no handshake;
- a server of an earlier revision does not know that request, so it is then asked
  `initialize` (2025-11-25 and earlier), told `notifications/initialized`, and its session
  ended with a DELETE when it gave one;
- then `tools/list`, once: the first page only.

That is all. **No tool is ever called**: nothing here can change anything on the site.

Every request goes through the site's guarded transport (`Site.send`), so the public-only
mode applies to the server's address as to any other. The caps: `REQUEST_SECONDS` per
request, `SESSION_SECONDS` for the whole session, `MAX_BYTES` per answer, `MAX_TOOLS` tools
examined. An event stream the server leaves open is left as soon as the answer has come.

A site with no MCP server is not failed: every check here says it does not apply. A server
that asks for sign-in is judged on how it asks (`mcp-auth-challenge`), not on tools nobody
could list.
"""

from __future__ import annotations

import asyncio
import json
import re
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

from agent_ready.__version__ import __version__
from agent_ready.checks.usability import MCP_ACCEPT, _api_surface, _mcp_live
from agent_ready.probe import Page, Site
from agent_ready.registry import Outcome, check, failed, not_applicable, passed, warned

#: The revision that asks nothing before the first request, and the ones that shake hands.
MODERN_VERSION = "2026-07-28"
LEGACY_VERSIONS: tuple[str, ...] = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")

#: Seconds one request of the session may take, and the session in all.
REQUEST_SECONDS = 10.0
SESSION_SECONDS = 30.0
#: The most bytes read of one answer (a tools list is the large one).
MAX_BYTES = 512_000
#: The most tools examined; the others are counted and said.
MAX_TOOLS = 50

#: A description shorter than this does not tell a model when to call the tool.
DESCRIPTION_MIN = 20
#: A tool's name, as the specification asks: 1 to 128 of these characters.
TOOL_NAME = re.compile(r"[A-Za-z0-9_.\-]{1,128}")

#: The JSON-RPC errors only a server of the current revision sends.
HEADER_MISMATCH = -32020
MISSING_CLIENT_CAPABILITY = -32021
UNSUPPORTED_VERSION = -32022
MODERN_ERRORS = frozenset({HEADER_MISMATCH, MISSING_CLIENT_CAPABILITY, UNSUPPORTED_VERSION})

SERVER_INFO = "io.modelcontextprotocol/serverInfo"
SPEC = "https://modelcontextprotocol.io/specification/2026-07-28"
SPEC_TOOLS = f"{SPEC}/server/tools"
SPEC_AUTH = f"{SPEC}/basic/authorization/authorization-server-discovery"

NO_MCP = "The site declares no MCP server."
SIGN_IN = "The MCP server asks for sign-in before it lists its tools."
NO_SESSION = "No MCP session could be opened."

_SESSION = "_agent_ready_mcp_session"
_CLIENT = {"name": "agent-ready", "version": __version__}


def _said(value: Any, limit: int = 120) -> str:
    """A server's own words, on one line and short: they go into a report."""
    return " ".join(str(value or "").split())[:limit]


def _messages(page: Page) -> list[dict[str, Any]]:
    """The JSON-RPC messages of an answer: one JSON object, or the events of a stream."""
    text = page.text.strip()
    if not text:
        return []
    if page.content_type != "text/event-stream" and text[:1] in "{[":
        try:
            body = json.loads(text)
        except ValueError:
            return []
        return [
            one for one in (body if isinstance(body, list) else [body]) if isinstance(one, dict)
        ]
    found = []
    for event in re.split(r"\r?\n\r?\n", page.text):
        data = [line[5:].lstrip(" ") for line in event.splitlines() if line.startswith("data:")]
        if not data:
            continue
        try:
            message = json.loads("\n".join(data))
        except ValueError:
            continue
        if isinstance(message, dict):
            found.append(message)
    return found


def _answer(page: Page, request_id: int) -> dict[str, Any] | None:
    """The JSON-RPC response to our request (a result or an error), or None."""
    replies = [one for one in _messages(page) if "result" in one or "error" in one]
    for message in replies:
        if message.get("id") == request_id:
            return message
    # An error for a request the server could not read carries no id.
    return next((one for one in replies if "error" in one and one.get("id") is None), None)


def _error_of(answer: dict[str, Any] | None) -> tuple[int | None, str, Any]:
    error = answer.get("error") if answer else None
    if not isinstance(error, dict):
        return None, "", None
    code = error.get("code")
    return (code if isinstance(code, int) else None), _said(error.get("message")), error.get("data")


def challenge_of(page: Page) -> dict[str, str] | None:
    """The `Bearer` challenge of a `WWW-Authenticate` header, as its parameters; None without one.

    `{}` is a `Bearer` challenge with no parameter.
    """
    header = page.headers.get("www-authenticate", "")
    match = re.search(r"(?:^|,)\s*Bearer\b(.*)", header, re.IGNORECASE | re.DOTALL)
    if not match:
        return None
    return {
        key.lower(): quoted if quoted else bare
        for key, quoted, bare in re.findall(
            r'([A-Za-z_][\w\-]*)\s*=\s*(?:"((?:[^"\\]|\\.)*)"|([^\s,]+))', match.group(1)
        )
    }


@dataclass
class Session:
    """What one unauthenticated session with a site's MCP server showed."""

    url: str = ""
    #: "none" (no server), "open", "sign-in" (it asks for credentials) or "failed".
    state: str = "none"
    #: "current" (per-request metadata, 2026-07-28) or "handshake" (`initialize`).
    era: str = ""
    version: str = ""
    server: dict[str, Any] = field(default_factory=dict)
    instructions: str = ""
    #: The tools examined (`MAX_TOOLS` at most), and how many the first page listed.
    tools: list[Any] = field(default_factory=list)
    listed: int = 0
    #: The server said there are more pages; they are not read.
    more: bool = False
    #: Why there is no session, or no tool list, in a sentence.
    problem: str = ""
    #: The answer that asked for sign-in.
    refusal: Page | None = None
    requests: int = 0

    @property
    def evidence(self) -> list[str]:
        return [self.url] if self.url else []


class _Client:
    """The few requests of one session, counted and capped."""

    def __init__(self, site: Site, url: str) -> None:
        self.site = site
        self.url = url
        self.session = Session(url=url)
        self._ids = 0

    async def request(
        self, method: str, params: dict[str, Any], headers: dict[str, str]
    ) -> tuple[Page, dict[str, Any] | None]:
        self._ids += 1
        request_id = self._ids
        payload = {"jsonrpc": "2.0", "id": request_id, "method": method, "params": params}

        def enough(body: bytes) -> bool:
            # A stream the server leaves open: stop once our answer is in it.
            if not body.lstrip()[:1].isalpha() and not body.startswith(b":"):
                return False
            text = body.decode("utf-8", errors="replace")
            page = Page(url=self.url, headers={"content-type": "text/event-stream"}, text=text)
            return _answer(page, request_id) is not None

        self.session.requests += 1
        page = await self.site.send(
            self.url,
            payload,
            headers=headers,
            accept=MCP_ACCEPT,
            max_bytes=MAX_BYTES,
            seconds=REQUEST_SECONDS,
            enough=enough,
        )
        return page, _answer(page, request_id)

    async def tell(self, method: str, headers: dict[str, str]) -> None:
        self.session.requests += 1
        await self.site.send(
            self.url,
            {"jsonrpc": "2.0", "method": method},
            headers=headers,
            accept=MCP_ACCEPT,
            max_bytes=MAX_BYTES,
            seconds=REQUEST_SECONDS,
        )

    def asks_sign_in(self, page: Page) -> bool:
        if page.status == 401 or (page.status == 403 and "www-authenticate" in page.headers):
            self.session.state = "sign-in"
            self.session.refusal = page
            return True
        return False

    def fail(self, sentence: str) -> Session:
        self.session.state = "failed"
        self.session.problem = sentence
        return self.session

    def _refused(self, what: str, page: Page, answer: dict[str, Any] | None) -> str:
        if page.error:
            return f"{what} got no answer ({_said(page.error, 80)})."
        _, message, _ = _error_of(answer)
        said = f": {message}" if message else ""
        return f"{what} was refused (HTTP {page.status}{said})."

    def _read_tools(self, page: Page, answer: dict[str, Any] | None) -> None:
        session = self.session
        result = answer.get("result") if answer else None
        tools = result.get("tools") if isinstance(result, dict) else None
        if not isinstance(tools, list):
            if len(page.text) >= MAX_BYTES:
                session.problem = (
                    f"tools/list answered more than {MAX_BYTES // 1000} kB: not read further."
                )
            else:
                session.problem = self._refused("tools/list", page, answer)
            return
        session.listed = len(tools)
        session.tools = tools[:MAX_TOOLS]
        session.more = bool(result.get("nextCursor"))

    async def current(self) -> Session | None:
        """The current revision: no handshake. None when the server is of an earlier one."""
        session = self.session

        def meta() -> dict[str, Any]:
            return {
                "_meta": {
                    "io.modelcontextprotocol/protocolVersion": MODERN_VERSION,
                    "io.modelcontextprotocol/clientInfo": _CLIENT,
                    "io.modelcontextprotocol/clientCapabilities": {},
                }
            }

        def headers(method: str) -> dict[str, str]:
            return {"mcp-protocol-version": MODERN_VERSION, "mcp-method": method}

        page, answer = await self.request("server/discover", meta(), headers("server/discover"))
        if self.asks_sign_in(page):
            return session
        if page.error:
            return self.fail(self._refused("The MCP endpoint", page, answer))
        code, _, data = _error_of(answer)
        result = answer.get("result") if answer else None
        if code == UNSUPPORTED_VERSION:
            supported = data.get("supported") if isinstance(data, dict) else None
            supported = [str(one) for one in supported] if isinstance(supported, list) else []
            if any(version in LEGACY_VERSIONS for version in supported):
                return None
            return self.fail(
                "The server speaks only revisions of MCP this audit does not read "
                f"({_said(', '.join(supported), 80) or 'none named'})."
            )
        if code in MODERN_ERRORS:
            return self.fail(self._refused("server/discover", page, answer))
        if not (page.status == 200 and isinstance(result, dict)):
            return None
        session.state, session.era = "open", "current"
        versions = result.get("supportedVersions")
        session.version = (
            MODERN_VERSION
            if not isinstance(versions, list) or MODERN_VERSION in versions
            else _said(versions[0] if versions else "", 20)
        )
        info = (
            result.get("_meta", {}).get(SERVER_INFO)
            if isinstance(result.get("_meta"), dict)
            else None
        )
        session.server = info if isinstance(info, dict) else {}
        session.instructions = _said(result.get("instructions"), 400)
        page, answer = await self.request("tools/list", meta(), headers("tools/list"))
        if not self.asks_sign_in(page):
            self._read_tools(page, answer)
        return session

    async def handshake(self) -> Session:
        """The earlier revisions: `initialize`, `notifications/initialized`, `tools/list`."""
        session = self.session
        page, answer = await self.request(
            "initialize",
            {"protocolVersion": LEGACY_VERSIONS[0], "capabilities": {}, "clientInfo": _CLIENT},
            {},
        )
        if self.asks_sign_in(page):
            return session
        result = answer.get("result") if answer else None
        if not (page.status == 200 and isinstance(result, dict)):
            return self.fail(self._refused("initialize", page, answer))
        version = str(result.get("protocolVersion") or "")
        if version not in LEGACY_VERSIONS:
            return self.fail(
                f"The server answered initialize with a revision this audit does not read "
                f"({_said(version, 20) or 'none'})."
            )
        session.state, session.era, session.version = "open", "handshake", version
        info = result.get("serverInfo")
        session.server = info if isinstance(info, dict) else {}
        session.instructions = _said(result.get("instructions"), 400)
        headers = {"mcp-protocol-version": version}
        session_id = page.headers.get("mcp-session-id", "")
        if session_id:
            headers["mcp-session-id"] = session_id
        try:
            await self.tell("notifications/initialized", headers)
            page, answer = await self.request("tools/list", {}, headers)
            if not self.asks_sign_in(page):
                self._read_tools(page, answer)
        finally:
            if session_id:
                # The session is ours to end, so the server holds nothing for the audit.
                session.requests += 1
                await self.site.send(
                    self.url, method="DELETE", headers=headers, seconds=REQUEST_SECONDS
                )
        return session

    async def run(self) -> Session:
        return await self.current() or await self.handshake()


async def _open_session(site: Site) -> Session:
    surface = await _api_surface(site)
    url = surface["mcp_url"]
    if urlsplit(url).scheme not in ("http", "https"):
        return Session()
    if not surface["mcp_declared"]:
        # No card names an endpoint: a session is tried only where /mcp answers as MCP
        # (the same request `mcp-server` makes, so it is fetched once).
        probe = await site.get(
            url, accept=MCP_ACCEPT, method="POST", headers={"content-type": "application/json"}
        )
        if not _mcp_live(probe):
            return Session()
    client = _Client(site, url)
    try:
        return await asyncio.wait_for(client.run(), SESSION_SECONDS)
    except asyncio.TimeoutError:
        return client.fail(f"The MCP session took more than {SESSION_SECONDS:g} seconds.")


async def mcp_session(site: Site) -> Session:
    """The site's MCP session, opened once per audit and shared by the checks."""
    task = getattr(site, _SESSION, None)
    if task is None:
        task = asyncio.ensure_future(_open_session(site))
        setattr(site, _SESSION, task)
    return await task


def _unlisted(session: Session) -> Outcome | None:
    """Why a check on the tools cannot be made, or None when there are tools to read."""
    if session.state == "none":
        return not_applicable(NO_MCP)
    if session.state == "sign-in":
        return not_applicable(SIGN_IN)
    if session.state == "failed":
        return not_applicable(NO_SESSION)
    if not session.tools:
        return not_applicable("The MCP server lists no tool.")
    return None


def _examined(session: Session) -> str:
    """What the reading leaves out, said in the details."""
    notes = []
    if session.listed > len(session.tools):
        notes.append(f"the first {len(session.tools)} of {session.listed} tools were examined")
    if session.more:
        notes.append("the server has more pages of tools, not read")
    return f" ({'; '.join(notes)})" if notes else ""


def _names(tools: list[Any], limit: int = 5) -> str:
    names = [
        _said(tool.get("name") if isinstance(tool, dict) else "", 40) or "(unnamed)"
        for tool in tools
    ]
    more = f" and {len(names) - limit} more" if len(names) > limit else ""
    return ", ".join(names[:limit]) + more


def _share(good: int, total: int, details: str, session: Session, fix: str = "") -> Outcome:
    """Pass when every tool is right, fail when under a third are, a share of the points between."""
    details += _examined(session)
    if good == total:
        return passed(details, evidence=session.evidence)
    if good / total < 1 / 3:
        return failed(details, fix=fix, evidence=session.evidence)
    return warned(details, fraction=good / total, fix=fix, evidence=session.evidence)


# The session.


@check(
    id="mcp-handshake",
    layer="usability",
    name="MCP session opens",
    points=1,
    bonus=True,
    audience="developers",
    tier="recommended",
    why="An agent's client connects over Streamable HTTP before anything else: when that first "
    "exchange fails, the agent has no tool at all.",
    fix="Serve MCP over Streamable HTTP at the endpoint your server card names: answer "
    "server/discover (2026-07-28) or initialize (earlier revisions) with a JSON-RPC result.",
    spec=f"{SPEC}/basic/transports/streamable-http",
)
async def mcp_handshake(site: Site) -> Outcome:
    session = await mcp_session(site)
    if session.state == "none":
        return not_applicable(NO_MCP)
    if session.state == "failed":
        return failed(f"{NO_SESSION} {session.problem}", evidence=session.evidence)
    if not session.era:
        return not_applicable(SIGN_IN)
    how = "server/discover" if session.era == "current" else "initialize"
    details = f"{session.url} answered {how}, MCP revision {session.version}."
    if session.era == "handshake":
        details += f" The current revision ({MODERN_VERSION}) needs no handshake."
    return passed(details, evidence=session.evidence)


@check(
    id="mcp-server-identity",
    layer="usability",
    name="MCP server identity",
    points=1,
    audience="developers",
    tier="recommended",
    why="A client shows and logs the server's name and version: without them a person cannot "
    "tell which server an agent is connected to.",
    fix="Give the server a name and a version in serverInfo, sent with the answer to "
    "server/discover or initialize.",
    spec=f"{SPEC}/server/discover",
)
async def mcp_server_identity(site: Site) -> Outcome:
    session = await mcp_session(site)
    if session.state == "none":
        return not_applicable(NO_MCP)
    if session.state == "failed":
        return not_applicable(NO_SESSION)
    if session.state == "sign-in" and not session.server:
        return not_applicable(SIGN_IN)
    name = _said(session.server.get("name"), 60)
    version = _said(session.server.get("version"), 30)
    if name and version:
        details = f"The server names itself {name}, version {version}."
        if not session.instructions:
            details += " It sends no instructions: a sentence on what it is for helps a model."
        return passed(details, evidence=session.evidence)
    if name or version:
        missing = "version" if name else "name"
        return warned(
            f"The server gives its {'name' if name else 'version'} "
            f"({name or version}) and no {missing}.",
            evidence=session.evidence,
        )
    return failed("The server gives no name and no version.", evidence=session.evidence)


# The tools.


@check(
    id="mcp-tools-listed",
    layer="usability",
    name="MCP tools listed",
    points=3,
    audience="developers",
    tier="recommended",
    why="tools/list is how an agent learns what it can do on your service: an empty or failing "
    "list leaves it with nothing to call.",
    fix="Answer tools/list with the tools the server offers, each with a name, a description "
    "and an inputSchema.",
    spec=SPEC_TOOLS,
)
async def mcp_tools_listed(site: Site) -> Outcome:
    session = await mcp_session(site)
    if session.state == "none":
        return not_applicable(NO_MCP)
    if session.state == "sign-in":
        return not_applicable(SIGN_IN)
    if session.state == "failed":
        return failed(f"{NO_SESSION} {session.problem}", evidence=session.evidence)
    if session.problem:
        return failed(f"The session opened, and {session.problem}", evidence=session.evidence)
    if not session.tools:
        return failed("tools/list answered with no tool.", evidence=session.evidence)
    return passed(
        f"tools/list gives {session.listed} tools: {_names(session.tools)}{_examined(session)}.",
        evidence=session.evidence,
    )


@check(
    id="mcp-tool-descriptions",
    layer="usability",
    name="MCP tool descriptions",
    points=4,
    audience="developers",
    tier="recommended",
    why="A model picks a tool from its description alone: a tool with none, or a few words, is "
    "called wrongly or never.",
    fix=f"Give every tool a description of at least {DESCRIPTION_MIN} characters: what it does, "
    "and when to use it.",
    spec=SPEC_TOOLS,
)
async def mcp_tool_descriptions(site: Site) -> Outcome:
    session = await mcp_session(site)
    unlisted = _unlisted(session)
    if unlisted:
        return unlisted
    bare = [
        tool
        for tool in session.tools
        if not isinstance(tool, dict)
        or len(str(tool.get("description") or "").strip()) < DESCRIPTION_MIN
    ]
    total = len(session.tools)
    details = (
        f"{total - len(bare)} of {total} tools have a description of {DESCRIPTION_MIN} characters"
    )
    if bare:
        details += f"; without one: {_names(bare)}"
    return _share(total - len(bare), total, details, session)


def schema_problem(schema: Any) -> str:
    """What is wrong with a tool's `inputSchema`, or `""`.

    The specification asks for a JSON Schema object whose root `type` is `object`. Beyond that,
    what is read is what a model needs to fill the call: `properties` an object of schemas,
    `required` a list of names, each declared when `properties` is, and a type (or a
    reference, an enumeration, a composition) on every property.
    """
    if not isinstance(schema, dict):
        return "no inputSchema"
    if schema.get("type") != "object":
        return 'the root type is not "object"'
    properties = schema.get("properties", {})
    if not isinstance(properties, dict):
        return "properties is not an object"
    for name, one in properties.items():
        if isinstance(one, bool):
            continue
        if not isinstance(one, dict):
            return f"the schema of {_said(name, 40)} is not an object"
        if not any(
            key in one for key in ("type", "$ref", "enum", "const", "anyOf", "oneOf", "allOf")
        ):
            return f"{_said(name, 40)} has no type"
    required = schema.get("required", [])
    if not isinstance(required, list) or not all(isinstance(name, str) for name in required):
        return "required is not a list of names"
    undeclared = [name for name in required if name not in properties]
    if "properties" in schema and undeclared:
        return f"required names {_said(undeclared[0], 40)}, which properties does not declare"
    return ""


@check(
    id="mcp-tool-schemas",
    layer="usability",
    name="MCP tool input schemas",
    points=3,
    audience="developers",
    tier="recommended",
    why="The input schema is what a model fills in to call a tool: a missing or loose one makes "
    "the call fail, or go through with the wrong arguments.",
    fix='Give every tool an inputSchema that is a JSON Schema object with "type": "object", '
    "typed properties and the list of required ones; a tool with no parameter takes "
    '{"type": "object", "additionalProperties": false}.',
    spec=SPEC_TOOLS,
)
async def mcp_tool_schemas(site: Site) -> Outcome:
    session = await mcp_session(site)
    unlisted = _unlisted(session)
    if unlisted:
        return unlisted
    problems = [
        (tool, schema_problem(tool.get("inputSchema") if isinstance(tool, dict) else None))
        for tool in session.tools
    ]
    wrong = [(tool, problem) for tool, problem in problems if problem]
    total = len(session.tools)
    details = f"{total - len(wrong)} of {total} tools have a valid input schema"
    if wrong:
        tool, problem = wrong[0]
        details += f"; {_names([tool])}: {problem}"
        if len(wrong) > 1:
            details += f", and {len(wrong) - 1} more"
    return _share(total - len(wrong), total, details, session)


@check(
    id="mcp-tool-names",
    layer="usability",
    name="MCP tool names",
    points=2,
    audience="developers",
    tier="recommended",
    why="A client refuses or mangles a tool whose name has a space or a character it does not "
    "expect, and two tools with one name cannot both be called.",
    fix="Name every tool with 1 to 128 ASCII letters, digits, underscores, hyphens and dots, "
    "each name once in the server.",
    spec=f"{SPEC_TOOLS}#tool-names",
)
async def mcp_tool_names(site: Site) -> Outcome:
    session = await mcp_session(site)
    unlisted = _unlisted(session)
    if unlisted:
        return unlisted
    names = [tool.get("name") if isinstance(tool, dict) else None for tool in session.tools]
    wrong = [
        tool
        for tool, name in zip(session.tools, names, strict=True)
        if not isinstance(name, str) or not TOOL_NAME.fullmatch(name) or names.count(name) > 1
    ]
    total = len(session.tools)
    details = f"{total - len(wrong)} of {total} tool names are well formed and used once"
    if wrong:
        details += f"; not so: {_names(wrong)}"
    return _share(total - len(wrong), total, details, session)


@check(
    id="mcp-tool-annotations",
    layer="usability",
    name="MCP tool annotations",
    points=3,
    audience="developers",
    tier="recommended",
    why="readOnlyHint and destructiveHint let a client run a read without asking and stop "
    "before a deletion: without them every tool is taken for one that may destroy.",
    fix="Give every tool annotations with readOnlyHint (true for a read) and, for a tool that "
    "writes, destructiveHint (true when it can delete or overwrite).",
    spec=SPEC_TOOLS,
)
async def mcp_tool_annotations(site: Site) -> Outcome:
    session = await mcp_session(site)
    unlisted = _unlisted(session)
    if unlisted:
        return unlisted

    def says(tool: Any) -> bool:
        hints = tool.get("annotations") if isinstance(tool, dict) else None
        if not isinstance(hints, dict):
            return False
        return any(isinstance(hints.get(key), bool) for key in ("readOnlyHint", "destructiveHint"))

    silent = [tool for tool in session.tools if not says(tool)]
    total = len(session.tools)
    details = f"{total - len(silent)} of {total} tools say whether they only read or may destroy"
    if silent:
        details += f"; silent: {_names(silent)}"
    return _share(total - len(silent), total, details, session)


# Sign-in.


def _resource_metadata_paths(url: str) -> list[str]:
    """Where RFC 9728 puts a protected resource's metadata: at the endpoint's path, then the root."""
    parts = urlsplit(url)
    origin = f"{parts.scheme}://{parts.netloc}"
    path = parts.path.rstrip("/")
    found = [f"{origin}/.well-known/oauth-protected-resource{path}"] if path else []
    return [*found, f"{origin}/.well-known/oauth-protected-resource"]


async def _names_authorization_server(site: Site, url: str) -> bool:
    page = await site.get(url, accept="application/json,*/*;q=0.8")
    if not page.ok or page.is_html:
        return False
    try:
        document = json.loads(page.text)
    except ValueError:
        return False
    servers = document.get("authorization_servers") if isinstance(document, dict) else None
    return isinstance(servers, list) and any(isinstance(one, str) and one for one in servers)


@check(
    id="mcp-auth-challenge",
    layer="usability",
    name="MCP sign-in challenge",
    points=2,
    audience="developers",
    tier="recommended",
    why="An agent refused with a bare 401 stops there. A challenge that names the resource "
    "metadata tells its client where to sign in, so the person is asked once and the agent "
    "goes on.",
    fix="Answer an MCP request without a token with 401 and "
    'WWW-Authenticate: Bearer resource_metadata="https://<host>/.well-known/'
    'oauth-protected-resource", and serve that document with authorization_servers (RFC 9728).',
    spec=SPEC_AUTH,
)
async def mcp_auth_challenge(site: Site) -> Outcome:
    session = await mcp_session(site)
    if session.state == "none":
        return not_applicable(NO_MCP)
    if session.state == "failed":
        return not_applicable(NO_SESSION)
    refusal = session.refusal
    if session.state != "sign-in" or refusal is None:
        return not_applicable("The MCP server lists its tools without sign-in.")
    challenge = challenge_of(refusal)
    named = (challenge or {}).get("resource_metadata", "")
    evidence = [session.url]
    if challenge is not None and urlsplit(named).scheme in ("http", "https"):
        evidence.append(named)
        if await _names_authorization_server(site, named):
            scope = " and the scope to ask for" if challenge.get("scope") else ""
            return passed(
                f"{session.url} answers {refusal.status} with a Bearer challenge naming its "
                f"resource metadata{scope}, and {named} names an authorization server.",
                evidence=evidence,
            )
        return warned(
            f"{session.url} answers {refusal.status} with a Bearer challenge naming {named}, "
            "but that document names no authorization server.",
            fix="Serve the resource metadata the challenge names as JSON with a non-empty "
            "authorization_servers list (RFC 9728).",
            evidence=evidence,
        )
    for candidate in _resource_metadata_paths(session.url):
        if await _names_authorization_server(site, candidate):
            header = (
                "a challenge with no resource_metadata"
                if challenge is not None
                else ("no Bearer challenge")
            )
            return warned(
                f"{session.url} answers {refusal.status} with {header}; the resource metadata is "
                f"at its well-known address ({candidate}), which a client has to guess.",
                fix="Name the resource metadata in the 401 itself: "
                f'WWW-Authenticate: Bearer resource_metadata="{candidate}".',
                evidence=[*evidence, candidate],
            )
    if challenge is not None:
        return failed(
            f"{session.url} answers {refusal.status} with a Bearer challenge that names no "
            "resource metadata, and none is at its well-known address: a client cannot find "
            "where to sign in.",
            evidence=evidence,
        )
    return failed(
        f"{session.url} answers {refusal.status} with no WWW-Authenticate challenge: an agent "
        "is refused without being told how to sign in.",
        evidence=evidence,
    )
