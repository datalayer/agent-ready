# Copyright (c) 2025-2026 Datalayer, Inc.
#
# BSD 3-Clause License

"""Usability: can an agent use you?

An agent that found and read a site next wants to act on it: call an API, an
MCP server or a tool the page declares, sign in with scoped permissions, and
get errors it can read. These checks look for each way in, and for what makes
it reliable.
"""

from __future__ import annotations

import asyncio
import json
import re
from typing import Any
from urllib.parse import urljoin, urlsplit

from agent_ready.html import Document, Form
from agent_ready.packages import CLI_WORD, brand_packages, installed_package
from agent_ready.probe import Page, Site
from agent_ready.registry import Outcome, check, failed, not_applicable, passed, warned
from agent_ready.webmcp import UNNAMED_TYPES, description_problem, name_problem

JSON_ACCEPT = "application/json,*/*;q=0.8"
MCP_ACCEPT = "application/json, text/event-stream"
MARKDOWN_ACCEPT = "text/markdown,text/plain;q=0.9,*/*;q=0.5"

OPENAPI_PATHS = [
    "/openapi.json",
    "/openapi.yaml",
    "/api/openapi.json",
    "/api/openapi.yaml",
    "/swagger.json",
    "/api-docs",
    "/.well-known/openapi.json",
]
MCP_CARD_PATHS = ["/.well-known/mcp/server-card.json", "/.well-known/mcp.json"]
OAUTH_PATHS = ["/.well-known/oauth-authorization-server", "/.well-known/openid-configuration"]

#: A made-up path: no site serves it, so it shows how the site answers a miss.
MISSING = "agent-ready-check-7f3a9c"

NO_API = "The site exposes no API."

_DEVELOPER = re.compile(
    r"\b(apis?|developers?|docs|documentation|sdks?|integrations?)\b", re.IGNORECASE
)
_SIGN_IN = re.compile(
    r"\b(log[ -]?in|sign[ -]?in|connexion|se connecter|account|compte|inloggen|anmelden)\b",
    re.IGNORECASE,
)
_YAML_OPENAPI = re.compile(r"^(openapi|swagger)\s*:", re.MULTILINE)
_HTTP_METHODS = ("get", "put", "post", "delete", "patch", "options", "head", "trace")
_SURFACE = "_agent_ready_api_surface"
_LOCAL = re.compile(r"^(localhost|127\.|\[?::1)")


# Shared readings.


def json_body(page: Page) -> Any:
    """The body as JSON whatever the status, or None (HTML is never JSON)."""
    if not page.text or page.is_html:
        return None
    try:
        return json.loads(page.text)
    except ValueError:
        return None


def json_object(page: Page) -> dict[str, Any] | None:
    """The body of a 200 response as a JSON object, or None."""
    if not page.ok:
        return None
    body = json_body(page)
    return body if isinstance(body, dict) else None


def sign_in_links(document: Document) -> list[str]:
    """The hrefs of the anchors that look like a way to sign in."""
    return [
        link.href
        for link in document.anchors
        if _SIGN_IN.search(link.text) or _SIGN_IN.search(link.href)
    ]


def _service_desc_links(page: Page) -> list[str]:
    """`service-desc` targets from a page's head and its Link header."""
    base = page.final_url or page.url
    found = [urljoin(base, link.href) for link in page.document.links_with_rel("service-desc")]
    for target, params in re.findall(r"<([^>]+)>\s*;([^,]*)", page.headers.get("link", "")):
        if "service-desc" in params.lower():
            found.append(urljoin(base, target))
    return found


def _linkset_service_descs(catalog: Any, base: str) -> list[str]:
    linkset = catalog.get("linkset") if isinstance(catalog, dict) else None
    found: list[str] = []
    for entry in linkset if isinstance(linkset, list) else []:
        targets = entry.get("service-desc") if isinstance(entry, dict) else None
        for target in targets if isinstance(targets, list) else []:
            if isinstance(target, dict) and isinstance(target.get("href"), str):
                found.append(urljoin(base, target["href"]))
    return found


def _openapi_of(page: Page) -> tuple[str, dict[str, Any] | None]:
    """("json", document), ("yaml", None) or ("", None) when it is no OpenAPI."""
    if not page.ok or page.is_html:
        return "", None
    body = json_object(page)
    if body is not None:
        if ("openapi" in body or "swagger" in body) and isinstance(body.get("paths"), dict):
            return "json", body
        return "", None
    if _YAML_OPENAPI.search(page.text):
        return "yaml", None
    return "", None


def _card_endpoint(card: dict[str, Any]) -> str:
    for key in ("serverUrl", "url", "endpoint"):
        if isinstance(card.get(key), str) and card[key]:
            return card[key]
    transport = card.get("transport")
    if isinstance(transport, dict) and isinstance(transport.get("endpoint"), str):
        return transport["endpoint"]
    remotes = card.get("remotes")
    if isinstance(remotes, list) and remotes and isinstance(remotes[0], dict):
        url = remotes[0].get("url")
        if isinstance(url, str):
            return url
    return ""


async def _find_api_surface(site: Site) -> dict[str, Any]:
    home = await site.home()
    catalog_page = await site.get(
        "/.well-known/api-catalog", accept="application/linkset+json,application/json;q=0.9"
    )
    catalog = json_object(catalog_page)
    declared = _service_desc_links(home) if home.ok else []
    declared += _linkset_service_descs(catalog, site.origin + "/")
    candidates = list(dict.fromkeys([*declared, *OPENAPI_PATHS]))
    openapi_pages, card_pages = await asyncio.gather(
        asyncio.gather(*(site.get(path, accept=JSON_ACCEPT) for path in candidates)),
        asyncio.gather(*(site.get(path, accept=JSON_ACCEPT) for path in MCP_CARD_PATHS)),
    )

    openapi: Page | None = None
    openapi_format, openapi_doc = "", None
    for page in openapi_pages:
        openapi_format, openapi_doc = _openapi_of(page)
        if openapi_format:
            openapi = page
            break

    card_page = next((page for page in card_pages if json_object(page) is not None), None)
    card = json_object(card_page) if card_page else None
    endpoint = _card_endpoint(card) if card else ""
    mcp_url = site.absolute(urljoin(card_page.url, endpoint)) if card_page and endpoint else ""

    document = home.document if home.ok else Document()
    developer = any(
        _DEVELOPER.search(link.text) or _DEVELOPER.search(link.href) for link in document.anchors
    )
    linkset = catalog.get("linkset") if catalog else None
    catalog_lists = isinstance(linkset, list) and bool(linkset)
    pages = [page for page in [home, catalog_page, openapi, card_page] if page and page.status]
    return {
        "home": home,
        "openapi": openapi,
        "openapi_format": openapi_format,
        "openapi_doc": openapi_doc,
        "catalog": catalog,
        "card_page": card_page,
        "card": card,
        "mcp_url": mcp_url or site.absolute("/mcp"),
        "mcp_declared": bool(mcp_url),
        "developer": developer,
        "has_api": bool(openapi or card or catalog_lists),
        "sign_in": sign_in_links(document),
        "pages": pages,
    }


async def _api_surface(site: Site) -> dict[str, Any]:
    """What the site offers to integrate with, found once per site.

    Keys: `openapi` (the Page or None), `openapi_format` ("json", "yaml" or ""),
    `openapi_doc` (the JSON document or None), `catalog`, `card_page`, `card`,
    `mcp_url` (from the server card, else /mcp), `mcp_declared`, `developer`
    (the homepage links to docs, an API or an SDK), `has_api`, `sign_in`
    (sign-in hrefs of the homepage) and `pages` (the responses read).
    """
    task = getattr(site, _SURFACE, None)
    if task is None:
        task = asyncio.ensure_future(_find_api_surface(site))
        setattr(site, _SURFACE, task)
    return await task


def _no_api(surface: dict[str, Any]) -> bool:
    return not surface["has_api"] and not surface["developer"]


NO_DEVELOPER_PRODUCT = (
    "The site shows no product for developers: no API, documentation, SDK or MCP server."
)


async def developer_product(site: Site) -> bool:
    """Whether developers build on what the site offers.

    True when the site publishes an API description or an MCP server card,
    when its homepage links to documentation, an API or an SDK, or when its
    brand has packages of its own on npm or PyPI. The checks declared for
    developers (`audience="developers"`) apply only then.
    """
    surface = await _api_surface(site)
    if not _no_api(surface):
        return True
    return bool((await brand_packages(site)).found)


def _operations(document: dict[str, Any]) -> list[dict[str, Any]]:
    found = []
    for item in document.get("paths", {}).values():
        if isinstance(item, dict):
            found.extend(
                operation
                for method, operation in item.items()
                if method.lower() in _HTTP_METHODS and isinstance(operation, dict)
            )
    return found


# The OpenAPI description.


@check(
    id="openapi-spec",
    layer="accessibility",
    name="OpenAPI description",
    points=8,
    audience="developers",
    tier="required",
    why="An OpenAPI description tells an agent every call your API accepts, so it can use the "
    "API without guessing.",
    fix="Publish your OpenAPI document at /openapi.json and link it from the homepage with "
    '<link rel="service-desc" href="/openapi.json">.',
    spec="https://spec.openapis.org/oas/latest.html",
    agent_server=True,
)
async def openapi_spec(site: Site) -> Outcome:
    surface = await _api_surface(site)
    page = surface["openapi"]
    if page is None:
        return failed(
            "No OpenAPI document at /openapi.json, /openapi.yaml, /api/openapi.json, "
            "/api/openapi.yaml, /swagger.json, /api-docs or /.well-known/openapi.json, "
            "and none declared as service-desc.",
            evidence=[site.absolute(path) for path in OPENAPI_PATHS[:3]],
        )
    if surface["openapi_format"] == "json":
        count = len(surface["openapi_doc"].get("paths", {}))
        return passed(f"OpenAPI document at {page.url} with {count} paths.", evidence=[page.url])
    return passed(f"OpenAPI document (YAML) at {page.url}.", evidence=[page.url])


@check(
    id="openapi-quality",
    layer="usability",
    name="OpenAPI quality",
    points=4,
    audience="developers",
    tier="recommended",
    why="An agent picks the right call from names and summaries, and recovers from errors only "
    "when the API says what they look like.",
    fix="Give every operation an operationId and a summary, and describe its 4xx responses "
    "(400, 401, 404) in the OpenAPI document.",
    spec="https://spec.openapis.org/oas/latest.html",
)
async def openapi_quality(site: Site) -> Outcome:
    surface = await _api_surface(site)
    document = surface["openapi_doc"]
    if document is None and surface["openapi"] is not None:
        return not_applicable("The OpenAPI document is YAML: its operations are not read.")
    if document is None:
        return failed(
            "No OpenAPI document: an agent has no description of the calls to turn into tools.",
            fix="Publish an OpenAPI document at /openapi.json first.",
            evidence=[site.absolute(OPENAPI_PATHS[0])],
        )
    url = surface["openapi"].url
    operations = _operations(document)
    if not operations:
        return failed(f"The OpenAPI document at {url} describes no operation.", evidence=[url])
    named = sum(
        1
        for operation in operations
        if operation.get("operationId")
        and (operation.get("summary") or operation.get("description"))
    )
    errors = sum(
        1
        for operation in operations
        if isinstance(operation.get("responses"), dict)
        and any(str(code).startswith("4") for code in operation["responses"])
    )
    total = len(operations)
    share = (named + errors) / (2 * total)
    details = (
        f"{named} of {total} operations have an operationId and a summary, "
        f"{errors} of {total} describe a 4xx response, in {url}."
    )
    if share >= 0.8:
        return passed(details, evidence=[url])
    if share < 0.3:
        return failed(details, evidence=[url])
    return warned(details, fraction=share, evidence=[url])


# MCP.


def _mcp_live(page: Page) -> bool:
    if page.status not in (200, 400, 401, 405, 406):
        return False
    return (
        page.content_type in ("application/json", "text/event-stream")
        or "www-authenticate" in page.headers
        or "mcp-session-id" in page.headers
    )


@check(
    id="mcp-server",
    layer="usability",
    name="MCP server",
    points=10,
    audience="developers",
    tier="required",
    why="An MCP server gives agents ready-made tools for your service, which every major agent "
    "can call without custom code.",
    fix="Serve an MCP server over streamable HTTP at /mcp and describe it in "
    "/.well-known/mcp/server-card.json with its name, version, URL and tools.",
    spec="https://modelcontextprotocol.io",
    agent_server=True,
)
async def mcp_server(site: Site) -> Outcome:
    surface = await _api_surface(site)
    url = surface["mcp_url"]
    headers = {"content-type": "application/json"}
    get_page, post_page = await asyncio.gather(
        site.get(url, accept=MCP_ACCEPT, headers=headers),
        site.get(url, accept=MCP_ACCEPT, method="POST", headers=headers),
    )
    live = next((page for page in (post_page, get_page) if _mcp_live(page)), None)
    card_page = surface["card_page"]
    evidence = [card_page.url] if card_page else [site.absolute(MCP_CARD_PATHS[0])]
    evidence.append(url)
    if card_page and live:
        return passed(
            f"A server card at {card_page.url} names {url}, and the endpoint answers "
            f"(HTTP {live.status}).",
            evidence=evidence,
        )
    if card_page:
        return warned(
            f"A server card at {card_page.url}, but {url} does not answer as an MCP endpoint.",
            fix="Make the endpoint the server card names answer MCP requests over streamable HTTP.",
            evidence=evidence,
        )
    if live:
        return warned(
            f"An MCP endpoint answers at {url} (HTTP {live.status}), but no server card "
            "describes it.",
            fix="Describe the server in /.well-known/mcp/server-card.json: name, version, URL "
            "and tools.",
            evidence=evidence,
        )
    package = (await brand_packages(site)).mcp
    if package:
        return warned(
            f"An MCP server is published as a package, {package.label}, but none answers on "
            f"the site: no server card and no endpoint at {url}.",
            fraction=0.8,
            fix="Serve the MCP server over streamable HTTP at /mcp too, and describe it in "
            "/.well-known/mcp/server-card.json, so an agent can connect without installing it.",
            evidence=evidence,
        )
    return failed(f"No MCP server card and no MCP endpoint answering at {url}.", evidence=evidence)


@check(
    id="mcp-server-card-quality",
    layer="usability",
    name="MCP server card quality",
    points=2,
    bonus=True,
    tier="recommended",
    why="A complete server card lets an agent decide to connect, and pick its tools, before it "
    "opens a session.",
    fix="Give the server card a name, a description, a version, the server URL and a tools list "
    "where every tool has a description of at least 20 characters.",
    spec="https://modelcontextprotocol.io",
)
async def mcp_server_card_quality(site: Site) -> Outcome:
    surface = await _api_surface(site)
    card = surface["card"]
    if card is None:
        return not_applicable("The site publishes no MCP server card.")
    url = surface["card_page"].url
    info = card.get("serverInfo") if isinstance(card.get("serverInfo"), dict) else {}
    tools = card.get("tools")
    tools = tools if isinstance(tools, list) else []
    described = [
        tool
        for tool in tools
        if isinstance(tool, dict) and len(str(tool.get("description") or "").strip()) >= 20
    ]
    criteria = {
        "a name": bool(card.get("name") or info.get("name")),
        "a description": bool(card.get("description") or info.get("description")),
        "a version": bool(card.get("version") or info.get("version")),
        "a server URL": bool(_card_endpoint(card)),
        "described tools": bool(tools) and len(described) == len(tools),
    }
    missing = [name for name, met in criteria.items() if not met]
    if not missing:
        return passed(
            f"The server card at {url} is complete, with {len(tools)} described tools.",
            evidence=[url],
        )
    met = len(criteria) - len(missing)
    details = f"The server card at {url} lacks {', '.join(missing)}."
    if tools and len(described) < len(tools):
        details += f" {len(described)} of {len(tools)} tools have a description of 20 characters."
    if met == 0:
        return failed(details, evidence=[url])
    return warned(details, fraction=met / len(criteria), evidence=[url])


# WebMCP.

_WEBMCP_SCRIPT = re.compile(
    r"navigator\.modelContext|document\.modelContext|registerTool\(|provideContext\("
)


def _form_tools(document: Document) -> list[Form]:
    return [form for form in document.forms if form.toolname]


@check(
    id="webmcp",
    layer="usability",
    name="WebMCP tools",
    points=8,
    tier="recommended",
    why="WebMCP lets a browser agent call your page's actions as tools instead of clicking "
    "through them.",
    fix='Declare your main forms as tools with toolname="search_products" and tooldescription '
    "attributes, or register tools with navigator.modelContext in a script.",
    spec="https://github.com/webmachinelearning/webmcp",
)
async def webmcp(site: Site) -> Outcome:
    home = await site.home()
    if not home.ok:
        return failed(f"The homepage {home.url} did not answer.", evidence=[home.url])
    document = home.document
    tools = _form_tools(document)
    if tools:
        names = ", ".join(form.toolname for form in tools)
        return passed(f"The homepage declares form tools: {names}.", evidence=[home.url])
    if any(_WEBMCP_SCRIPT.search(script) for script in document.inline_scripts):
        return passed("A script of the homepage registers WebMCP tools.", evidence=[home.url])
    if any("@mcp-b/" in src or "webmcp" in src.lower() for src in document.scripts_src):
        return passed("The homepage loads a WebMCP library.", evidence=[home.url])
    return failed("The homepage declares no WebMCP tool.", evidence=[home.url])


def _tool_problems(form: Form) -> list[str]:
    # The rules for names and descriptions are those `webmcp-audit` scores a page's tools by.
    problems = [
        problem
        for problem in (name_problem(form.toolname), description_problem(form.tooldescription))
        if problem
    ]
    inputs = [field for field in form.fields if field.get("type", "").lower() not in UNNAMED_TYPES]
    if any(not field.get("name") for field in inputs):
        problems.append("named fields")
    return problems


@check(
    id="webmcp-tool-quality",
    layer="usability",
    name="WebMCP tool quality",
    points=2,
    bonus=True,
    tier="emerging",
    why="An agent chooses a tool from its name and description, and fills it from its field names.",
    fix="Name each form tool with a verb in snake_case (search_products), give it a "
    "tooldescription of a sentence, and a name attribute on every field.",
    spec="https://github.com/webmachinelearning/webmcp",
)
async def webmcp_tool_quality(site: Site) -> Outcome:
    home = await site.home()
    tools = _form_tools(home.document) if home.ok else []
    if not tools:
        return not_applicable("The homepage declares no form tool.")
    weak = {form.toolname: _tool_problems(form) for form in tools}
    weak = {name: problems for name, problems in weak.items() if problems}
    if not weak:
        return passed(
            f"All {len(tools)} form tools are well named and described.", evidence=[home.url]
        )
    lines = "; ".join(f"{name} needs {', '.join(problems)}" for name, problems in weak.items())
    good = len(tools) - len(weak)
    details = f"{good} of {len(tools)} form tools are well named and described: {lines}."
    if good == 0:
        return failed(details, evidence=[home.url])
    return warned(details, fraction=good / len(tools), evidence=[home.url])


# Skills.


def _front_matter_ok(text: str) -> bool:
    lines = text.lstrip("﻿").splitlines()
    if not lines or lines[0].strip() != "---":
        return False
    head = []
    for line in lines[1:]:
        if line.strip() == "---":
            break
        head.append(line)
    else:
        return False
    keys = {line.split(":", 1)[0].strip().lower() for line in head if ":" in line}
    return {"name", "description"} <= keys


@check(
    id="agent-skills",
    layer="accessibility",
    name="Agent skills",
    points=2,
    bonus=True,
    tier="recommended",
    why="A skill teaches an agent how to use your service step by step, in the format agents "
    "load on demand.",
    fix="Publish a SKILL.md with front matter holding name and description, and list it in "
    "/.well-known/agent-skills/index.json.",
    spec="https://agentskills.io",
)
async def agent_skills(site: Site) -> Outcome:
    index_page, skill_lower, skill_upper, other_index = await asyncio.gather(
        site.get("/.well-known/agent-skills/index.json", accept=JSON_ACCEPT),
        site.get("/skill.md", accept=MARKDOWN_ACCEPT),
        site.get("/SKILL.md", accept=MARKDOWN_ACCEPT),
        site.get("/.well-known/skills/index.json", accept=JSON_ACCEPT),
    )
    evidence = [index_page.url, skill_upper.url]
    listed = 0
    for page in (index_page, other_index):
        body = json_body(page) if page.ok else None
        skills = body.get("skills") if isinstance(body, dict) else body
        if isinstance(skills, list) and skills:
            listed = len(skills)
            evidence = [page.url, skill_upper.url]
            break
    skill = next(
        (page for page in (skill_upper, skill_lower) if page.ok and not page.is_html and page.text),
        None,
    )
    if skill is not None and not _front_matter_ok(skill.text):
        return warned(
            f"{skill.url} has no front matter with name and description.",
            fix="Start SKILL.md with front matter: ---, name: ..., description: ..., ---.",
            evidence=[skill.url],
        )
    if listed:
        return passed(f"The skills index lists {listed} skills.", evidence=evidence)
    if skill is not None:
        return passed(f"A skill is served at {skill.url}.", evidence=[skill.url])
    return failed(
        "No skills index at /.well-known/agent-skills/index.json and no /SKILL.md.",
        evidence=evidence,
    )


# OAuth.


PROTECTED_RESOURCE_PATH = "/.well-known/oauth-protected-resource"


def resource_metadata_urls(url: str) -> list[str]:
    """Where RFC 9728 puts a protected resource's metadata: at the endpoint's path, then the root."""
    parts = urlsplit(url)
    origin = f"{parts.scheme}://{parts.netloc}"
    path = parts.path.rstrip("/")
    found = [f"{origin}{PROTECTED_RESOURCE_PATH}{path}"] if path else []
    return [*found, f"{origin}{PROTECTED_RESOURCE_PATH}"]


def issuer_metadata_urls(issuer: str) -> list[str]:
    """Where an authorization server's metadata is: before the issuer's path (RFC 8414), or after
    it (OpenID Connect Discovery)."""
    parts = urlsplit(issuer)
    origin = f"{parts.scheme}://{parts.netloc}"
    path = parts.path.rstrip("/")
    found = [f"{origin}{known}{path}" for known in OAUTH_PATHS]
    return [*found, f"{origin}{path}{OAUTH_PATHS[1]}"] if path else found


async def _protected_resource(site: Site) -> tuple[Page, dict[str, Any] | None]:
    """The metadata of what the site protects: its own, else that of the MCP server its card names.

    A product's MCP server often has a host of its own, and RFC 9728 has the metadata served
    there, never on the website. It counts only when it is that server's: its `resource` must be
    the endpoint the card names, character for character (RFC 9728, section 3.3).
    """
    page = await site.get(PROTECTED_RESOURCE_PATH, accept=JSON_ACCEPT)
    body = json_object(page)
    if body is not None:
        return page, body
    surface = await _api_surface(site)
    if surface["mcp_declared"]:
        endpoint = surface["mcp_url"]
        for url in resource_metadata_urls(endpoint):
            named = await site.get(url, accept=JSON_ACCEPT)
            body = json_object(named)
            if body is not None and body.get("resource") == endpoint:
                return named, body
    return page, None


async def _oauth_metadata(site: Site) -> tuple[Page | None, dict[str, Any] | None]:
    """The authorization server's metadata: on the site, or where its protected resource says.

    Metadata found through a protected resource must name the issuer it was asked for,
    character for character, as RFC 8414 (section 3.3) has a client check.
    """
    pages = await asyncio.gather(*(site.get(path, accept=JSON_ACCEPT) for path in OAUTH_PATHS))
    for page in pages:
        body = json_object(page)
        if body is not None:
            return page, body
    _, resource = await _protected_resource(site)
    servers = resource.get("authorization_servers") if resource else None
    for issuer in servers[:2] if isinstance(servers, list) else []:
        if not isinstance(issuer, str) or not issuer.startswith("https://"):
            continue
        for url in issuer_metadata_urls(issuer):
            page = await site.get(url, accept=JSON_ACCEPT)
            body = json_object(page)
            if body is not None and body.get("issuer") == issuer:
                return page, body
    return None, None


@check(
    id="oauth-metadata",
    layer="usability",
    name="OAuth authorization server",
    points=5,
    audience="developers",
    tier="recommended",
    why="An agent can act for a person only if it can find where to ask for their permission.",
    fix="Publish /.well-known/oauth-authorization-server (RFC 8414) with authorization_endpoint "
    "and token_endpoint.",
    spec="https://www.rfc-editor.org/rfc/rfc8414",
)
async def oauth_metadata(site: Site) -> Outcome:
    page, body = await _oauth_metadata(site)
    if page is None or body is None:
        return failed(
            "No OAuth metadata at /.well-known/oauth-authorization-server or "
            "/.well-known/openid-configuration, and no protected resource of the site names an "
            "authorization server.",
            evidence=[site.absolute(path) for path in OAUTH_PATHS],
        )
    missing = [key for key in ("authorization_endpoint", "token_endpoint") if not body.get(key)]
    if missing:
        return warned(f"{page.url} lacks {' and '.join(missing)}.", evidence=[page.url])
    return passed(f"OAuth metadata at {page.url}.", evidence=[page.url])


@check(
    id="oauth-scopes",
    layer="usability",
    name="Scoped permissions",
    points=5,
    audience="developers",
    tier="recommended",
    why="Scopes let a person give an agent only the access a task needs, and PKCE keeps the "
    "grant safe.",
    fix="List scopes_supported (at least two scopes) and code_challenge_methods_supported "
    'with "S256" in the OAuth metadata.',
    spec="https://www.rfc-editor.org/rfc/rfc8414",
)
async def oauth_scopes(site: Site) -> Outcome:
    page, body = await _oauth_metadata(site)
    resource_page, resource = await _protected_resource(site)
    declared = resource.get("scopes_supported") if resource else None
    if isinstance(declared, list) and declared:
        return passed(
            f"{len(declared)} scope(s) declared for the resource in {resource_page.url}.",
            evidence=[resource_page.url],
        )
    if page is None or body is None:
        return failed(
            "No OAuth metadata, so no scope is declared: an agent cannot ask for only the "
            "access a task needs.",
            evidence=[site.absolute(path) for path in OAUTH_PATHS],
        )
    scopes = body.get("scopes_supported")
    scopes = scopes if isinstance(scopes, list) else []
    methods = body.get("code_challenge_methods_supported")
    s256 = isinstance(methods, list) and "S256" in methods
    evidence = [page.url]
    if len(scopes) >= 2 and s256:
        return passed(f"{len(scopes)} scopes and PKCE with S256, in {page.url}.", evidence=evidence)
    if len(scopes) >= 2:
        return warned(
            f"{len(scopes)} scopes, but no S256 PKCE method, in {page.url}.", evidence=evidence
        )
    if s256:
        return warned(
            f"PKCE with S256, but fewer than two scopes listed, in {page.url}.", evidence=evidence
        )
    return failed(f"No scopes_supported and no S256 PKCE method in {page.url}.", evidence=evidence)


@check(
    id="oauth-protected-resource",
    layer="usability",
    name="Protected resource metadata (RFC 9728)",
    points=2,
    bonus=True,
    tier="recommended",
    why="Protected resource metadata tells an agent which authorization server guards your API, "
    "so it can get a token unaided.",
    fix="Publish /.well-known/oauth-protected-resource with resource and authorization_servers.",
    spec="https://www.rfc-editor.org/rfc/rfc9728",
)
async def oauth_protected_resource(site: Site) -> Outcome:
    page, body = await _protected_resource(site)
    if body is None:
        return failed(
            "No JSON at /.well-known/oauth-protected-resource, on the site or on the MCP server "
            "its card names.",
            evidence=[page.url],
        )
    servers = body.get("authorization_servers")
    if body.get("resource") and isinstance(servers, list) and servers:
        return passed(
            f"{page.url} names {len(servers)} authorization servers.", evidence=[page.url]
        )
    return warned(f"{page.url} lacks resource or authorization_servers.", evidence=[page.url])


# Emerging ways to sign agents in.


@check(
    id="auth-md",
    layer="usability",
    name="auth.md",
    points=2,
    bonus=True,
    tier="emerging",
    why="An auth.md tells an agent in plain words how to get credentials for your service.",
    fix="Publish /auth.md as text/markdown: how an agent signs up, gets a key or a token, and "
    "which scopes exist.",
)
async def auth_md(site: Site) -> Outcome:
    page = await site.get("/auth.md", accept=MARKDOWN_ACCEPT)
    if not page.ok or page.is_html:
        return failed("No /auth.md in markdown.", evidence=[page.url])
    if page.content_type not in ("text/markdown", "text/plain", "text/x-markdown"):
        return warned(
            f"/auth.md is served as {page.content_type or 'no type'}, not markdown.",
            evidence=[page.url],
        )
    size = len(page.text.strip())
    if size < 200:
        return warned(f"/auth.md holds only {size} characters.", evidence=[page.url])
    return passed(f"/auth.md explains authentication ({size} characters).", evidence=[page.url])


@check(
    id="web-bot-auth",
    layer="usability",
    name="Web Bot Auth key directory",
    points=2,
    bonus=True,
    tier="emerging",
    why="A key directory lets agents and sites prove who signs a request, instead of trusting a "
    "user agent string.",
    fix="Publish your signing keys as a JWKS at /.well-known/http-message-signatures-directory.",
    spec="https://datatracker.ietf.org/doc/draft-meunier-http-message-signatures-directory/",
)
async def web_bot_auth(site: Site) -> Outcome:
    page = await site.get(
        "/.well-known/http-message-signatures-directory",
        accept="application/http-message-signatures-directory+json,application/json;q=0.9",
    )
    body = json_object(page)
    keys = body.get("keys") if body else None
    if isinstance(keys, list) and keys:
        return passed(f"{page.url} lists {len(keys)} keys.", evidence=[page.url])
    return failed(
        "No key directory with keys at /.well-known/http-message-signatures-directory.",
        evidence=[page.url],
    )


@check(
    id="poppy",
    layer="usability",
    name="Personal Agent Protocol (poppy.json)",
    points=2,
    bonus=True,
    tier="emerging",
    why="poppy.json tells a person's own agent what your organization offers it and how to "
    "reach you.",
    fix="Publish /.well-known/poppy.json with protocol_version and organization.",
)
async def poppy(site: Site) -> Outcome:
    page = await site.get("/.well-known/poppy.json", accept=JSON_ACCEPT)
    body = json_object(page)
    if body is None:
        return failed("No JSON at /.well-known/poppy.json.", evidence=[page.url])
    missing = [key for key in ("protocol_version", "organization") if not body.get(key)]
    if missing:
        return warned(f"{page.url} lacks {' and '.join(missing)}.", evidence=[page.url])
    return passed(f"{page.url} declares the organization for personal agents.", evidence=[page.url])


# What gets in an agent's way.

_CAPTCHA_SCRIPT = re.compile(r"recaptcha|hcaptcha|turnstile|arkoselabs|funcaptcha|geetest", re.I)
_CAPTCHA_CLASS = re.compile(
    r"""class\s*=\s*["'][^"']*\b(g-recaptcha|h-captcha|cf-turnstile)\b""", re.I
)


def _same_site(host: str, domain: str) -> bool:
    host = host.removeprefix("www.")
    return host == domain or host.endswith("." + domain)


def _captcha_in(page: Page) -> str:
    """The CAPTCHA a page loads, or ""."""
    document = page.document
    for text in [*document.scripts_src, *document.inline_scripts]:
        found = _CAPTCHA_SCRIPT.search(text)
        if found:
            return found.group(0).lower()
    found = _CAPTCHA_CLASS.search(page.text)
    return found.group(1).lower() if found else ""


@check(
    id="no-captcha",
    layer="usability",
    name="No CAPTCHA at the door",
    points=2,
    audience="developers",
    tier="required",
    why="A CAPTCHA stops an agent cold, even one acting for a paying customer.",
    fix="Remove the CAPTCHA from the homepage and sign-in; rate limit instead, and let verified "
    "agents through (Web Bot Auth, signed requests).",
)
async def no_captcha(site: Site) -> Outcome:
    home = await site.home()
    if not home.ok:
        return not_applicable("The homepage did not answer.")
    found = _captcha_in(home)
    if found:
        return failed(f"The homepage loads a CAPTCHA ({found}).", evidence=[home.url])
    base = home.final_url or home.url
    targets = [urljoin(base, href) for href in sign_in_links(home.document)]
    target = next(
        (
            url
            for url in targets
            if url.startswith("http") and _same_site(urlsplit(url).hostname or "", site.domain)
        ),
        None,
    )
    if target is None:
        return passed("The homepage loads no CAPTCHA.", evidence=[home.url])
    sign_in = await site.get(target)
    found = _captcha_in(sign_in) if sign_in.ok else ""
    if found:
        return warned(
            f"The homepage loads no CAPTCHA, but the sign-in page {target} does ({found}).",
            evidence=[home.url, target],
        )
    return passed(
        "Neither the homepage nor the sign-in page loads a CAPTCHA.", evidence=[home.url, target]
    )


_RATE_HEADERS = (
    "ratelimit",
    "ratelimit-policy",
    "x-ratelimit-limit",
    "x-ratelimit-remaining",
    "retry-after",
)


@check(
    id="rate-limit-headers",
    layer="usability",
    name="Rate limit headers",
    points=2,
    bonus=True,
    tier="recommended",
    why="Rate limit headers let an agent slow down before it is blocked, instead of failing "
    "halfway through a task.",
    fix="Send RateLimit and RateLimit-Policy headers (or X-RateLimit-Limit and "
    "X-RateLimit-Remaining) on API responses, and Retry-After on 429.",
    spec="https://datatracker.ietf.org/doc/draft-ietf-httpapi-ratelimit-headers/",
)
async def rate_limit_headers(site: Site) -> Outcome:
    surface = await _api_surface(site)
    if _no_api(surface):
        return not_applicable(NO_API)
    pages: list[Page] = surface["pages"]
    for page in pages:
        names = [name for name in _RATE_HEADERS if name in page.headers]
        if names:
            return passed(f"{page.url} sends {', '.join(names)}.", evidence=[page.url])
    return failed(
        "No rate limit header on the responses read.", evidence=[page.url for page in pages[:4]]
    )


@check(
    id="json-errors",
    layer="usability",
    name="JSON errors from the API",
    points=3,
    audience="developers",
    tier="recommended",
    why="An agent recovers from a failed call only when the error is JSON it can read, not an "
    "HTML page.",
    fix="Answer API errors with a 4xx status and a JSON body (application/problem+json, RFC "
    "9457), on unknown paths too.",
    spec="https://www.rfc-editor.org/rfc/rfc9457",
)
async def json_errors(site: Site) -> Outcome:
    surface = await _api_surface(site)
    targets = [site.absolute(f"/api/{MISSING}")]
    document = surface["openapi_doc"] or {}
    servers = document.get("servers")
    if isinstance(servers, list) and servers and isinstance(servers[0], dict):
        base = urljoin(site.origin + "/", str(servers[0].get("url") or ""))
        if base.startswith(site.origin):
            targets.append(base.rstrip("/") + "/" + MISSING)
    targets = list(dict.fromkeys(targets))
    pages = await asyncio.gather(*(site.get(url, accept="application/json") for url in targets))
    evidence = [page.url for page in pages]
    for page in pages:
        if 400 <= page.status < 500 and "json" in page.content_type:
            return passed(
                f"{page.url} answers {page.status} with {page.content_type}.", evidence=evidence
            )
    for page in pages:
        if 400 <= page.status < 500:
            return warned(
                f"{page.url} answers {page.status}, but as {page.content_type or 'no type'}, "
                "not JSON.",
                evidence=evidence,
            )
    first = pages[0]
    if first.ok:
        return failed(f"{first.url}, a path that does not exist, answers 200.", evidence=evidence)
    answer = f"HTTP {first.status}" if first.status else first.error or "no answer"
    return failed(f"{first.url}, a path that does not exist, answers {answer}.", evidence=evidence)


@check(
    id="agent-friendly-404",
    layer="usability",
    name="Agent-friendly 404",
    points=1,
    tier="recommended",
    why="A 404 in markdown with links to real pages lets an agent find its way back instead of "
    "giving up.",
    fix="When a request asks for text/markdown, answer a missing page with 404 and a short "
    "markdown body linking to the homepage, the sitemap and llms.txt.",
)
async def agent_friendly_404(site: Site) -> Outcome:
    page = await site.get(f"/{MISSING}-page", accept="text/markdown")
    if page.status != 404:
        what = f"HTTP {page.status}" if page.status else page.error or "no answer"
        return failed(f"A page that does not exist answers {what}, not 404.", evidence=[page.url])
    if page.is_html or page.content_type not in ("text/markdown", "text/plain"):
        return failed(
            f"The 404 is {page.content_type or 'untyped'}, not markdown.", evidence=[page.url]
        )
    text = page.text.strip()
    if len(text) < 50 or not re.search(r"\]\(|https?://|(^|\s)/\w", text):
        return warned(
            "The 404 is markdown but says too little to find a way back.", evidence=[page.url]
        )
    return passed("A missing page answers 404 in markdown with links.", evidence=[page.url])


_CORS_FILES = [
    "/.well-known/ai-catalog.json",
    "/.well-known/mcp/server-card.json",
    "/.well-known/agent-card.json",
    "/.well-known/openid-configuration",
    "/.well-known/oauth-authorization-server",
]


@check(
    id="cors-for-agents",
    layer="usability",
    name="Discovery files readable cross-origin",
    points=1,
    bonus=True,
    tier="recommended",
    why="Agents that run in a browser can read your discovery files only when they allow "
    "cross-origin reads.",
    fix="Send Access-Control-Allow-Origin: * on your public /.well-known/ JSON files.",
    spec="https://fetch.spec.whatwg.org/#http-cors-protocol",
)
async def cors_for_agents(site: Site) -> Outcome:
    pages = await asyncio.gather(*(site.get(path, accept=JSON_ACCEPT) for path in _CORS_FILES))
    present = [page for page in pages if json_object(page) is not None]
    if not present:
        return not_applicable("The site publishes none of the well-known discovery files.")
    for page in present:
        if "access-control-allow-origin" in page.headers:
            return passed(f"{page.url} allows cross-origin reads.", evidence=[page.url])
    # Many servers send the header only when the request names an origin.
    asked = await asyncio.gather(
        *(
            site.get(page.url, accept=JSON_ACCEPT, headers={"origin": "https://agent.example"})
            for page in present[:3]
        )
    )
    for page in asked:
        if "access-control-allow-origin" in page.headers:
            return passed(f"{page.url} allows cross-origin reads.", evidence=[page.url])
    return failed(
        f"{len(present)} discovery files, none readable cross-origin.",
        evidence=[page.url for page in present],
    )


# The API itself, and the tools published beside it.

API_PATHS = ["/api", "/api/v1", "/v1", "/graphql"]
_API_WORD = re.compile(r"\b(rest api|graphql|api reference|api key|endpoints?|api)\b", re.I)


def _answers_as_api(page: Page) -> bool:
    """A JSON answer, whatever its status: a 401 or a 404 in JSON is still an API speaking."""
    return bool(page.status) and page.status < 500 and "json" in page.content_type


@check(
    id="public-api",
    layer="usability",
    name="Public API",
    points=8,
    audience="developers",
    tier="required",
    why="An agent acts through an API it can call: a page describing one is not yet a way in.",
    fix="Serve the API on the site's own domain (/api, or api.<your domain>), answering JSON, "
    "and publish its OpenAPI document at /openapi.json.",
)
async def public_api(site: Site) -> Outcome:
    surface = await _api_surface(site)
    openapi = surface["openapi"]
    if openapi is not None:
        return passed(f"The API is described at {openapi.url}.", evidence=[openapi.url])
    addresses = [site.absolute(path) for path in API_PATHS]
    if not _LOCAL.match(site.domain):
        addresses.append(f"https://api.{site.domain}/")
    pages = await asyncio.gather(*(site.get(url, accept=JSON_ACCEPT) for url in addresses))
    for page in pages:
        if _answers_as_api(page):
            return passed(
                f"{page.url} answers JSON (HTTP {page.status}): an API is there to call.",
                evidence=[page.url],
            )
    home = surface["home"]
    described = home.ok and any(
        _API_WORD.search(link.text) or "api" in link.href.lower() for link in home.document.anchors
    )
    if described:
        return warned(
            "The homepage points to an API, but none answers JSON at "
            f"{', '.join(API_PATHS)} or api.{site.domain}, and no OpenAPI document describes it.",
            fraction=0.4,
            evidence=[home.url],
        )
    return failed(
        f"No API answers JSON at {', '.join(API_PATHS)} or api.{site.domain}.",
        evidence=addresses[:3],
    )


@check(
    id="nlweb-ask",
    layer="usability",
    name="NLWeb ask endpoint",
    points=1,
    tier="emerging",
    why="An NLWeb /ask endpoint lets an agent put a question to the site and get its own pages "
    "back as structured results.",
    fix="Serve NLWeb's ask method at /ask: a GET with ?query= answers JSON holding the matching "
    "pages of the site, each with its address.",
    spec="https://github.com/nlweb-ai/NLWeb",
)
async def nlweb_ask(site: Site) -> Outcome:
    page = await site.get("/ask?query=pricing", accept="application/json")
    answer = json_object(page) if page.ok else None
    if answer is None:
        return failed("No /ask endpoint answering JSON.", evidence=[page.url])
    if isinstance(answer.get("results"), list) or "_meta" in answer or "query_id" in answer:
        return passed("/ask answers a question with structured results.", evidence=[page.url])
    return warned(
        "/ask answers JSON, but not in NLWeb's shape (no results, _meta or query_id).",
        evidence=[page.url],
    )


@check(
    id="cli-tool",
    layer="usability",
    name="Command-line tool",
    points=3,
    audience="developers",
    why="Coding agents work in a terminal: a command-line tool is the way in they use first.",
    fix="Publish a command-line tool for the product on npm (@<brand>/cli) or PyPI "
    "(<brand>-cli), with the product's homepage on your domain, and give its install command "
    "where /llms.txt or the homepage names it.",
)
async def cli_tool(site: Site) -> Outcome:
    packages = await brand_packages(site)
    package = packages.cli
    if package:
        return passed(f"A command-line tool is published: {package.label}.")
    if not site.asks_outside:
        return not_applicable("The public registries (npm, PyPI) were not asked.")
    mentions = [await site.home(), await site.get("/llms.txt", accept="text/plain,*/*;q=0.8")]
    # What npm's search does not know, or did not answer, the site may say itself.
    texts = [page.document.lines if page.is_html else page.text.splitlines() for page in mentions]
    for page, lines in zip(mentions, texts, strict=True):
        installed = await installed_package(site, lines) if page.ok else None
        if installed:
            return passed(
                f"A command-line tool is published: {installed.label}, as {page.url} installs it.",
                evidence=[page.url],
            )
    if not packages.asked:
        return not_applicable(
            "npm did not answer, and the site names no package that installs one."
        )
    for page, lines in zip(mentions, texts, strict=True):
        if page.ok and any(CLI_WORD.search(line) for line in lines):
            return warned(
                f"{page.url} mentions a command-line tool, but none of the brand is published "
                "on npm or PyPI.",
                fraction=0.67,
                evidence=[page.url],
            )
    return failed("No command-line tool of the brand found on npm or PyPI.")
