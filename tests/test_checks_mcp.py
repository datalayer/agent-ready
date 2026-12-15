# Copyright (c) 2025-2026 Datalayer, Inc.
#
# BSD 3-Clause License

"""The live MCP session: what an agent meets when it connects. No network: the server is a function."""

from __future__ import annotations

import json

import httpx

import agent_ready.checks.mcp  # noqa: F401 - importing declares the checks
from agent_ready.checks import mcp
from agent_ready.checks.mcp import challenge_of, mcp_session, schema_problem
from agent_ready.probe import Page
from agent_ready.registry import CATALOGUE

HOME = "<html><head><title>Acme</title></head><body><a href='/docs'>Docs</a></body></html>"
CARD = {"name": "acme", "version": "1.0.0", "serverUrl": "/mcp"}
LIVE = [
    "mcp-handshake",
    "mcp-server-identity",
    "mcp-tools-listed",
    "mcp-tool-descriptions",
    "mcp-tool-schemas",
    "mcp-tool-names",
    "mcp-tool-annotations",
    "mcp-auth-challenge",
]

GOOD_TOOLS = [
    {
        "name": "search_items",
        "description": "Search the catalogue by keyword and return the matching items.",
        "inputSchema": {
            "type": "object",
            "properties": {"query": {"type": "string", "description": "What to look for."}},
            "required": ["query"],
        },
        "annotations": {"readOnlyHint": True},
    },
    {
        "name": "delete_item",
        "description": "Delete one item of the catalogue, for good.",
        "inputSchema": {
            "type": "object",
            "properties": {"id": {"type": "string"}},
            "required": ["id"],
        },
        "annotations": {"readOnlyHint": False, "destructiveHint": True},
    },
]


def reply(request_id, result=None, error=None, status=200, headers=None, sse=False):
    message = {"jsonrpc": "2.0", "id": request_id}
    message.update({"error": error} if error is not None else {"result": result})
    if sse:
        return httpx.Response(
            status,
            headers={"content-type": "text/event-stream", **(headers or {})},
            text=f": hello\n\nevent: message\ndata: {json.dumps(message)}\n\n",
        )
    return httpx.Response(status, headers=headers or {}, json=message)


class Server:
    """An MCP server of one era, recording every call it gets."""

    def __init__(self, tools=None, *, era="current", info=None, sse=False, session_id=""):
        self.tools = GOOD_TOOLS if tools is None else tools
        self.era = era
        self.info = {"name": "acme-mcp", "version": "2.1.0"} if info is None else info
        self.sse = sse
        self.session_id = session_id
        self.calls: list[tuple[str, str, dict]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.method != "POST":
            self.calls.append((request.method, "", dict(request.headers)))
            return httpx.Response(405 if request.method == "GET" else 200)
        body = json.loads(request.content or b"{}")
        method = body.get("method", "")
        self.calls.append(("POST", method, dict(request.headers)))
        if not method:
            return httpx.Response(400, json={"error": "bad request"})
        if "id" not in body:
            return httpx.Response(202)
        request_id = body["id"]
        if self.era == "current":
            return self.current(request, body, method, request_id)
        return self.handshake(request, body, method, request_id)

    def current(self, request, body, method, request_id):
        meta = body.get("params", {}).get("_meta", {})
        version = meta.get("io.modelcontextprotocol/protocolVersion")
        if request.headers.get("mcp-protocol-version") != version:
            return reply(
                request_id, error={"code": -32020, "message": "Header mismatch"}, status=400
            )
        if request.headers.get("mcp-method") != method:
            return reply(
                request_id, error={"code": -32020, "message": "Header mismatch"}, status=400
            )
        if method == "server/discover":
            return reply(
                request_id,
                {
                    "resultType": "complete",
                    "supportedVersions": ["2026-07-28"],
                    "capabilities": {"tools": {}},
                    "_meta": {"io.modelcontextprotocol/serverInfo": self.info},
                    "instructions": "Search and manage the Acme catalogue.",
                    "ttlMs": 0,
                    "cacheScope": "public",
                },
                sse=self.sse,
            )
        if method == "tools/list":
            return reply(request_id, {"resultType": "complete", "tools": self.tools}, sse=self.sse)
        return reply(request_id, error={"code": -32601, "message": "Method not found"}, status=404)

    def handshake(self, request, body, method, request_id):
        if method == "initialize":
            headers = {"mcp-session-id": self.session_id} if self.session_id else {}
            return reply(
                request_id,
                {
                    "protocolVersion": "2025-06-18",
                    "capabilities": {"tools": {}},
                    "serverInfo": self.info,
                },
                headers=headers,
                sse=self.sse,
            )
        if self.session_id and request.headers.get("mcp-session-id") != self.session_id:
            return httpx.Response(400, text="Bad Request: Missing session ID")
        if method == "tools/list":
            return reply(request_id, {"tools": self.tools}, sse=self.sse)
        return httpx.Response(400, text="Bad Request: Server not initialized")

    def methods(self) -> list[str]:
        return [method or verb for verb, method, _ in self.calls if method or verb != "POST"]


def routes(server, **more):
    return {"/": HOME, "/.well-known/mcp/server-card.json": CARD, "/mcp": server, **more}


async def run_all(site) -> dict:
    try:
        return {check_id: await CATALOGUE[check_id].run(site) for check_id in LIVE}
    finally:
        await site.close()


def test_the_live_checks_are_declared():
    for check_id in LIVE:
        spec = CATALOGUE[check_id]
        assert spec.layer == "usability" and spec.audience == "developers"
        assert spec.spec.startswith("https://modelcontextprotocol.io/specification/")
        assert spec.why.endswith(".") and spec.fix.endswith(".")


# A site without MCP.


async def test_a_site_without_mcp_is_not_judged(make_site):
    site = make_site({"/": HOME})
    outcomes = await run_all(site)
    assert {outcome.status for outcome in outcomes.values()} == {"na"}
    assert all(outcome.na_reason == mcp.NO_MCP for outcome in outcomes.values())
    # Nothing but the probe `mcp-server` makes anyway: no session is tried.
    assert [seen for seen in site.seen if seen[0] == "POST"] == [("POST", "/mcp", site.seen[0][2])]


# The current revision: no handshake.


async def test_a_current_server_is_read_without_a_handshake(make_site):
    server = Server()
    outcomes = await run_all(make_site(routes(server)))
    assert server.methods()[-2:] == ["server/discover", "tools/list"]
    assert "initialize" not in server.methods()
    assert outcomes["mcp-handshake"].status == "pass"
    assert "server/discover" in outcomes["mcp-handshake"].details
    assert "2026-07-28" in outcomes["mcp-handshake"].details
    assert outcomes["mcp-server-identity"].status == "pass"
    assert "acme-mcp" in outcomes["mcp-server-identity"].details
    for check_id in LIVE[2:7]:
        assert outcomes[check_id].status == "pass", check_id
    assert outcomes["mcp-auth-challenge"].status == "na"


async def test_the_requests_carry_what_the_revision_asks(make_site):
    server = Server()
    await run_all(make_site(routes(server)))
    _, _, headers = next(call for call in server.calls if call[1] == "tools/list")
    assert headers["mcp-protocol-version"] == "2026-07-28"
    assert headers["mcp-method"] == "tools/list"
    assert "application/json" in headers["accept"] and "text/event-stream" in headers["accept"]
    assert headers["content-type"] == "application/json"
    assert "authorization" not in headers


async def test_no_tool_is_ever_called(make_site):
    for server in (Server(), Server(era="handshake", session_id="abc")):
        await run_all(make_site(routes(server)))
        assert "tools/call" not in server.methods()
        assert set(server.methods()) <= {
            "server/discover",
            "initialize",
            "notifications/initialized",
            "tools/list",
            "DELETE",
            "GET",
        }


async def test_an_answer_as_an_event_stream_is_read(make_site):
    outcomes = await run_all(make_site(routes(Server(sse=True))))
    assert outcomes["mcp-handshake"].status == "pass"
    assert outcomes["mcp-tools-listed"].status == "pass"
    assert "2 tools" in outcomes["mcp-tools-listed"].details


# An earlier revision: initialize.


async def test_an_earlier_server_is_read_through_initialize(make_site):
    server = Server(era="handshake", session_id="s-1")
    outcomes = await run_all(make_site(routes(server)))
    assert server.methods()[-5:] == [
        "server/discover",
        "initialize",
        "notifications/initialized",
        "tools/list",
        "DELETE",
    ]
    listing = next(call for call in server.calls if call[1] == "tools/list")[2]
    assert listing["mcp-session-id"] == "s-1"
    assert listing["mcp-protocol-version"] == "2025-06-18"
    ended = server.calls[-1]
    assert ended[0] == "DELETE" and ended[2]["mcp-session-id"] == "s-1"
    assert outcomes["mcp-handshake"].status == "pass"
    assert "initialize" in outcomes["mcp-handshake"].details
    assert "2025-06-18" in outcomes["mcp-handshake"].details
    assert outcomes["mcp-tools-listed"].status == "pass"


async def test_a_current_server_naming_only_earlier_revisions_gets_initialize(make_site):
    earlier = Server(era="handshake")

    def server(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content or b"{}")
        if body.get("method") == "server/discover":
            data = {"supported": ["2025-06-18"], "requested": "2026-07-28"}
            error = {"code": -32022, "message": "Unsupported protocol version", "data": data}
            return reply(body["id"], error=error, status=400)
        return earlier(request)

    outcomes = await run_all(make_site(routes(server)))
    assert outcomes["mcp-handshake"].status == "pass"
    assert earlier.methods()[:1] == ["initialize"]


async def test_a_server_of_revisions_not_read_fails_with_their_names(make_site):
    def server(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content or b"{}")
        data = {"supported": ["2031-01-01"], "requested": "2026-07-28"}
        error = {"code": -32022, "message": "Unsupported protocol version", "data": data}
        return reply(body.get("id"), error=error, status=400)

    outcomes = await run_all(make_site(routes(server)))
    assert outcomes["mcp-handshake"].status == "fail"
    assert "2031-01-01" in outcomes["mcp-handshake"].details
    assert outcomes["mcp-tools-listed"].status == "fail"
    assert outcomes["mcp-tool-descriptions"].status == "na"


# A session that does not open.


async def test_a_declared_endpoint_that_is_no_mcp_fails_the_session(make_site):
    outcomes = await run_all(make_site(routes((404, "Not found"))))
    assert outcomes["mcp-handshake"].status == "fail"
    assert "HTTP 404" in outcomes["mcp-handshake"].details
    assert outcomes["mcp-tools-listed"].status == "fail"
    assert outcomes["mcp-server-identity"].status == "na"
    assert outcomes["mcp-tool-schemas"].na_reason == mcp.NO_SESSION
    assert outcomes["mcp-auth-challenge"].status == "na"


async def test_a_server_that_never_answers_is_left_at_the_cap(make_site, monkeypatch):
    monkeypatch.setattr(mcp, "REQUEST_SECONDS", 0.05)

    async def slow(request: httpx.Request) -> httpx.Response:
        import asyncio

        await asyncio.sleep(5)
        return httpx.Response(200, json={})

    site = make_site({"/": HOME, "/.well-known/mcp/server-card.json": CARD})
    site.guard._shared = httpx.MockTransport(
        lambda request: (
            slow(request)
            if request.url.path == "/mcp" and request.method == "POST" and request.content
            else site_handler(request)
        )
    )
    site_handler = make_site(
        {"/": HOME, "/.well-known/mcp/server-card.json": CARD}
    ).guard._shared.handler
    outcomes = await run_all(site)
    assert outcomes["mcp-handshake"].status == "fail"
    assert "no answer" in outcomes["mcp-handshake"].details


async def test_an_oversized_tools_list_is_not_read(make_site, monkeypatch):
    monkeypatch.setattr(mcp, "MAX_BYTES", 2_000)
    many = [{**GOOD_TOOLS[0], "name": f"tool_{index}"} for index in range(200)]
    outcomes = await run_all(make_site(routes(Server(many))))
    assert outcomes["mcp-handshake"].status == "pass"
    assert outcomes["mcp-tools-listed"].status == "fail"
    assert "2 kB" in outcomes["mcp-tools-listed"].details


async def test_only_the_first_tools_are_examined(make_site, monkeypatch):
    monkeypatch.setattr(mcp, "MAX_TOOLS", 3)
    many = [{**GOOD_TOOLS[0], "name": f"tool_{index}"} for index in range(10)]
    site = make_site(routes(Server(many)))
    session = await mcp_session(site)
    outcomes = await run_all(site)
    assert (len(session.tools), session.listed) == (3, 10)
    assert "the first 3 of 10 tools were examined" in outcomes["mcp-tool-names"].details


# What the tools say.


async def test_tools_without_descriptions_schemas_or_hints_lose_their_share(make_site):
    tools = [
        GOOD_TOOLS[0],
        {"name": "do it", "description": "Does.", "inputSchema": {"type": "string"}},
        {"name": "search_items", "inputSchema": None},
        {"name": "x" * 129, "description": "Long enough to say what it does."},
    ]
    outcomes = await run_all(make_site(routes(Server(tools))))
    descriptions = outcomes["mcp-tool-descriptions"]
    assert descriptions.status == "warning" and descriptions.fraction == 0.5
    assert "do it" in descriptions.details
    schemas = outcomes["mcp-tool-schemas"]
    assert schemas.status == "fail" and "1 of 4" in schemas.details
    assert 'not "object"' in schemas.details
    names = outcomes["mcp-tool-names"]
    # A space, a name used twice (both), and 129 characters: none is well formed.
    assert names.status == "fail" and "0 of 4" in names.details
    hints = outcomes["mcp-tool-annotations"]
    assert hints.status == "fail" and "1 of 4" in hints.details


async def test_a_server_with_no_tool_fails_the_listing_only(make_site):
    outcomes = await run_all(make_site(routes(Server([]))))
    assert outcomes["mcp-tools-listed"].status == "fail"
    assert outcomes["mcp-tool-descriptions"].status == "na"


async def test_a_server_without_a_name_fails_identity(make_site):
    outcomes = await run_all(make_site(routes(Server(info={}))))
    assert outcomes["mcp-server-identity"].status == "fail"
    outcomes = await run_all(make_site(routes(Server(info={"name": "acme"}))))
    assert outcomes["mcp-server-identity"].status == "warning"


def test_schema_problem_reads_what_a_model_fills():
    assert schema_problem({"type": "object", "additionalProperties": False}) == ""
    assert schema_problem({"type": "object", "properties": {"a": {"$ref": "#/$defs/a"}}}) == ""
    assert schema_problem(None) == "no inputSchema"
    assert schema_problem({"properties": {}}) == 'the root type is not "object"'
    assert schema_problem({"type": "object", "properties": {"a": {}}}) == "a has no type"
    assert "required" in schema_problem({"type": "object", "required": "a"})
    assert "does not declare" in schema_problem(
        {"type": "object", "properties": {"a": {"type": "string"}}, "required": ["b"]}
    )


def test_spec_names_are_accepted_as_the_specification_writes_them():
    for name in ("getUser", "DATA_EXPORT_v2", "admin.tools.list", "search-web"):
        assert mcp.TOOL_NAME.fullmatch(name)
    for name in ("", "two words", "a,b", "é"):
        assert not mcp.TOOL_NAME.fullmatch(name)


# A server that asks for sign-in.


def refusing(header: str | None):
    headers = {"www-authenticate": header} if header else {}

    def server(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, headers=headers, json={"error": "unauthorized"})

    return server


METADATA = {
    "resource": "https://example.com/mcp",
    "authorization_servers": ["https://auth.example.com"],
}


async def test_a_challenge_naming_its_resource_metadata_passes(make_site):
    header = (
        'Bearer resource_metadata="https://example.com/.well-known/oauth-protected-resource",'
        ' scope="items:read"'
    )
    site = make_site(
        routes(refusing(header), **{"/.well-known/oauth-protected-resource": METADATA})
    )
    outcomes = await run_all(site)
    challenge = outcomes["mcp-auth-challenge"]
    assert challenge.status == "pass" and "scope" in challenge.details
    assert outcomes["mcp-handshake"].status == "na"
    for check_id in LIVE[2:7]:
        assert outcomes[check_id].na_reason == mcp.SIGN_IN


async def test_a_challenge_naming_an_empty_document_warns(make_site):
    header = 'Bearer resource_metadata="https://example.com/.well-known/oauth-protected-resource"'
    site = make_site(
        routes(refusing(header), **{"/.well-known/oauth-protected-resource": {"resource": "x"}})
    )
    assert (await run_all(site))["mcp-auth-challenge"].status == "warning"


async def test_metadata_only_at_the_well_known_address_warns(make_site):
    site = make_site(
        routes(refusing("Bearer"), **{"/.well-known/oauth-protected-resource/mcp": METADATA})
    )
    challenge = (await run_all(site))["mcp-auth-challenge"]
    assert challenge.status == "warning"
    assert "/.well-known/oauth-protected-resource/mcp" in challenge.details


async def test_a_bare_401_fails_as_opaque(make_site):
    challenge = (await run_all(make_site(routes(refusing(None)))))["mcp-auth-challenge"]
    assert challenge.status == "fail" and "no WWW-Authenticate" in challenge.details
    challenge = (await run_all(make_site(routes(refusing('Basic realm="x"')))))[
        "mcp-auth-challenge"
    ]
    assert challenge.status == "fail"


def test_challenge_of_reads_bearer_parameters():
    page = Page(
        url="u",
        headers={"www-authenticate": 'Bearer error="x", scope=a, resource_metadata="https://h/p"'},
    )
    assert challenge_of(page) == {"error": "x", "scope": "a", "resource_metadata": "https://h/p"}
    assert challenge_of(Page(url="u", headers={"www-authenticate": "Bearer"})) == {}
    assert challenge_of(Page(url="u", headers={"www-authenticate": "Basic realm=x"})) is None
    assert challenge_of(Page(url="u")) is None


# Public-only applies to the server's address.


async def test_public_only_refuses_a_card_naming_a_local_endpoint():
    from agent_ready.probe import Site

    posted: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            posted.append(str(request.url))
        if request.url.path == "/.well-known/mcp/server-card.json":
            return httpx.Response(200, json={**CARD, "serverUrl": "http://127.0.0.1:9000/mcp"})
        return httpx.Response(200, headers={"content-type": "text/html"}, text=HOME)

    async def resolve(host: str, port: int) -> list[str]:
        return ["93.184.216.34"]

    site = Site("https://example.com", transport=httpx.MockTransport(handler), public_only=True)
    site.guard._resolve = resolve
    outcomes = await run_all(site)
    assert posted == []
    assert outcomes["mcp-handshake"].status == "fail"
    assert "127.0.0.1" not in outcomes["mcp-handshake"].details.replace(
        "http://127.0.0.1:9000/mcp", ""
    )
