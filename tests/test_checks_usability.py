# Copyright (c) 2025-2026 Datalayer, Inc.
#
# BSD 3-Clause License

"""The usability checks: can an agent use you?"""

from __future__ import annotations

import re

import httpx
import pytest

import agent_ready.checks.usability  # noqa: F401 - importing declares the checks
from agent_ready.checks.usability import developer_product
from agent_ready.registry import CATALOGUE

BROCHURE = "<html><head><title>Bakery</title></head><body><a href='/about'>About</a></body></html>"
DEV_HOME = (
    "<html><head><title>Acme</title></head><body>"
    "<a href='/docs'>Docs</a><a href='/login'>Sign in</a></body></html>"
)
OPENAPI = {
    "openapi": "3.1.0",
    "servers": [{"url": "/v1"}],
    "paths": {
        "/items": {
            "get": {
                "operationId": "listItems",
                "summary": "List items.",
                "responses": {"200": {}, "404": {"description": "Not found."}},
            },
            "post": {
                "operationId": "createItem",
                "summary": "Create an item.",
                "responses": {"201": {}, "400": {"description": "Bad input."}},
            },
        }
    },
}
CARD = {
    "name": "acme",
    "description": "Acme's tools.",
    "version": "1.0.0",
    "serverUrl": "/mcp",
    "tools": [{"name": "search_items", "description": "Search the catalogue by keyword."}],
}


async def run(check_id: str, site):
    try:
        return await CATALOGUE[check_id].run(site)
    finally:
        await site.close()


def test_usability_checks_are_described():
    checks = [spec for spec in CATALOGUE.values() if spec.layer == "usability"]
    ids = [spec.id for spec in checks]
    assert len(ids) == len(set(ids)) == 28
    for spec in checks:
        assert re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", spec.id)
        assert spec.why and spec.why.endswith(".")
        assert spec.fix and spec.fix.endswith(".")
        assert "kept" not in (spec.why + spec.fix).lower()


# OpenAPI.


async def test_openapi_spec_passes_with_json(make_site):
    outcome = await run("openapi-spec", make_site({"/": DEV_HOME, "/openapi.json": OPENAPI}))
    assert outcome.status == "pass"
    assert "1 paths" in outcome.details


async def test_openapi_spec_passes_with_yaml(make_site):
    yaml = "openapi: 3.0.0\ninfo:\n  title: Acme\npaths: {}\n"
    route = (200, {"content-type": "text/yaml"}, yaml)
    site = make_site({"/": DEV_HOME, "/api/openapi.yaml": route})
    outcome = await run("openapi-spec", site)
    assert outcome.status == "pass"


async def test_openapi_spec_follows_service_desc(make_site):
    home = "<html><head><link rel='service-desc' href='/spec/api.json'></head><body></body></html>"
    outcome = await run("openapi-spec", make_site({"/": home, "/spec/api.json": OPENAPI}))
    assert outcome.status == "pass"
    assert "/spec/api.json" in outcome.evidence[0]


async def test_openapi_spec_follows_api_catalog(make_site):
    catalog = {"linkset": [{"anchor": "/v1", "service-desc": [{"href": "/v1/spec.json"}]}]}
    site = make_site({"/": BROCHURE, "/.well-known/api-catalog": catalog, "/v1/spec.json": OPENAPI})
    assert (await run("openapi-spec", site)).status == "pass"


async def test_openapi_spec_fails_without_document(make_site):
    outcome = await run("openapi-spec", make_site({"/": BROCHURE, "*": BROCHURE}))
    assert outcome.status == "fail"


async def test_openapi_quality_passes(make_site):
    outcome = await run("openapi-quality", make_site({"/": DEV_HOME, "/openapi.json": OPENAPI}))
    assert outcome.status == "pass"


async def test_openapi_quality_warns_proportionally(make_site):
    document = {
        "openapi": "3.1.0",
        "paths": {
            "/a": {"get": {"operationId": "a", "summary": "A.", "responses": {"404": {}}}},
            "/b": {"get": {"responses": {"200": {}}}},
        },
    }
    outcome = await run("openapi-quality", make_site({"/": DEV_HOME, "/openapi.json": document}))
    assert outcome.status == "warning"
    assert outcome.fraction == pytest.approx(0.5)


async def test_openapi_quality_fails_when_bare(make_site):
    document = {"openapi": "3.1.0", "paths": {"/a": {"get": {}}, "/b": {"post": {}}}}
    outcome = await run("openapi-quality", make_site({"/": DEV_HOME, "/openapi.json": document}))
    assert outcome.status == "fail"


async def test_openapi_quality_fails_without_a_document(make_site):
    outcome = await run("openapi-quality", make_site({"/": DEV_HOME}))
    assert outcome.status == "fail"


# MCP.


def mcp_endpoint(request: httpx.Request) -> httpx.Response:
    if request.method == "POST":
        return httpx.Response(
            200, headers={"mcp-session-id": "abc"}, json={"jsonrpc": "2.0", "id": 1, "result": {}}
        )
    return httpx.Response(405, headers={"content-type": "application/json"}, json={})


async def test_mcp_server_passes_with_card_and_endpoint(make_site):
    site = make_site(
        {"/": DEV_HOME, "/.well-known/mcp/server-card.json": CARD, "/mcp": mcp_endpoint}
    )
    outcome = await run("mcp-server", site)
    assert outcome.status == "pass"


async def test_mcp_server_warns_with_endpoint_only(make_site):
    outcome = await run("mcp-server", make_site({"/": DEV_HOME, "/mcp": mcp_endpoint}))
    assert outcome.status == "warning"
    assert outcome.fraction == 0.5
    assert "no server card" in outcome.details


async def test_mcp_server_warns_with_card_only(make_site):
    site = make_site({"/": DEV_HOME, "/.well-known/mcp.json": {**CARD, "serverUrl": "/rpc"}})
    outcome = await run("mcp-server", site)
    assert outcome.status == "warning"
    assert "/rpc" in outcome.details


async def test_mcp_server_counts_an_auth_challenge(make_site):
    site = make_site({"/": DEV_HOME, "/mcp": (401, {"www-authenticate": "Bearer"}, "")})
    assert (await run("mcp-server", site)).status == "warning"


async def test_mcp_server_fails_on_html_catch_all(make_site):
    outcome = await run("mcp-server", make_site({"/": BROCHURE, "*": BROCHURE}))
    assert outcome.status == "fail"


async def test_mcp_card_quality_passes(make_site):
    site = make_site({"/": DEV_HOME, "/.well-known/mcp/server-card.json": CARD})
    assert (await run("mcp-server-card-quality", site)).status == "pass"


async def test_mcp_card_quality_warns_on_short_tools(make_site):
    card = {**CARD, "tools": [{"name": "go", "description": "Go."}]}
    site = make_site({"/": DEV_HOME, "/.well-known/mcp/server-card.json": card})
    outcome = await run("mcp-server-card-quality", site)
    assert outcome.status == "warning"
    assert outcome.fraction == pytest.approx(0.8)


async def test_mcp_card_quality_na_without_card(make_site):
    assert (await run("mcp-server-card-quality", make_site({"/": DEV_HOME}))).status == "na"


# WebMCP.

FORM_TOOL = (
    "<html><body><form toolname='search_products' "
    "tooldescription='Search the catalogue by keyword and category.'>"
    "<input name='query'><button type='submit'>Go</button></form></body></html>"
)


async def test_webmcp_passes_with_form_tool(make_site):
    outcome = await run("webmcp", make_site({"/": FORM_TOOL}))
    assert outcome.status == "pass"
    assert "search_products" in outcome.details


async def test_webmcp_passes_with_script(make_site):
    home = "<html><body><script>navigator.modelContext.registerTool({})</script></body></html>"
    assert (await run("webmcp", make_site({"/": home}))).status == "pass"


async def test_webmcp_passes_with_library(make_site):
    home = "<html><head><script src='https://cdn/npm/@mcp-b/global'></script></head></html>"
    assert (await run("webmcp", make_site({"/": home}))).status == "pass"


async def test_webmcp_fails_without_tools(make_site):
    assert (await run("webmcp", make_site({"/": BROCHURE}))).status == "fail"


async def test_webmcp_tool_quality_passes(make_site):
    assert (await run("webmcp-tool-quality", make_site({"/": FORM_TOOL}))).status == "pass"


async def test_webmcp_tool_quality_warns_on_a_weak_tool(make_site):
    weak = "<form toolname='Thing' tooldescription='x'><input></form>"
    site = make_site({"/": FORM_TOOL.replace("</body>", weak + "</body>")})
    outcome = await run("webmcp-tool-quality", site)
    assert outcome.status == "warning"
    assert outcome.fraction == 0.5
    assert "Thing" in outcome.details


async def test_webmcp_tool_quality_na_without_tools(make_site):
    assert (await run("webmcp-tool-quality", make_site({"/": BROCHURE}))).status == "na"


# Skills.

SKILL = "---\nname: acme\ndescription: Use Acme's API to manage items.\n---\n\n# Acme\n"


async def test_agent_skills_passes_with_index(make_site):
    index = {"skills": [{"name": "acme", "url": "/SKILL.md"}]}
    site = make_site({"/.well-known/agent-skills/index.json": index, "/SKILL.md": SKILL})
    assert (await run("agent-skills", site)).status == "pass"


async def test_agent_skills_passes_with_skill_md(make_site):
    site = make_site({"/skill.md": (200, {"content-type": "text/markdown"}, SKILL)})
    assert (await run("agent-skills", site)).status == "pass"


async def test_agent_skills_warns_without_front_matter(make_site):
    site = make_site({"/SKILL.md": "# Acme\n\nHow to use Acme."})
    outcome = await run("agent-skills", site)
    assert outcome.status == "warning"


async def test_agent_skills_fails_when_absent(make_site):
    assert (await run("agent-skills", make_site({"*": BROCHURE}))).status == "fail"


# OAuth.

OAUTH = {
    "issuer": "https://example.com",
    "authorization_endpoint": "https://example.com/authorize",
    "token_endpoint": "https://example.com/token",
    "scopes_supported": ["read", "write"],
    "code_challenge_methods_supported": ["S256"],
}


async def test_oauth_metadata_passes(make_site):
    site = make_site({"/": DEV_HOME, "/.well-known/oauth-authorization-server": OAUTH})
    assert (await run("oauth-metadata", site)).status == "pass"


async def test_oauth_metadata_reads_openid_configuration(make_site):
    site = make_site({"/": DEV_HOME, "/.well-known/openid-configuration": OAUTH})
    assert (await run("oauth-metadata", site)).status == "pass"


async def test_oauth_metadata_fails_with_sign_in_but_no_metadata(make_site):
    assert (await run("oauth-metadata", make_site({"/": DEV_HOME}))).status == "fail"


def test_oauth_metadata_is_for_developers():
    assert CATALOGUE["oauth-metadata"].audience == "developers"


async def test_oauth_scopes_passes(make_site):
    site = make_site({"/.well-known/oauth-authorization-server": OAUTH})
    assert (await run("oauth-scopes", site)).status == "pass"


async def test_oauth_scopes_warns_without_pkce(make_site):
    metadata = {**OAUTH, "code_challenge_methods_supported": ["plain"]}
    site = make_site({"/.well-known/oauth-authorization-server": metadata})
    outcome = await run("oauth-scopes", site)
    assert outcome.status == "warning"
    assert outcome.fraction == 0.5


async def test_oauth_scopes_fails_without_either(make_site):
    metadata = {key: OAUTH[key] for key in ("authorization_endpoint", "token_endpoint")}
    site = make_site({"/.well-known/oauth-authorization-server": metadata})
    assert (await run("oauth-scopes", site)).status == "fail"


async def test_oauth_scopes_fails_without_metadata(make_site):
    assert (await run("oauth-scopes", make_site({}))).status == "fail"


async def test_oauth_protected_resource_passes(make_site):
    metadata = {"resource": "https://example.com/api", "authorization_servers": ["https://a.b"]}
    site = make_site({"/.well-known/oauth-protected-resource": metadata})
    assert (await run("oauth-protected-resource", site)).status == "pass"


async def test_oauth_protected_resource_fails(make_site):
    assert (await run("oauth-protected-resource", make_site({}))).status == "fail"


# Emerging sign-in files.


async def test_auth_md_passes(make_site):
    text = "# Authentication\n\n" + "Get an API key at /settings/keys and send it as Bearer. " * 5
    site = make_site({"/auth.md": (200, {"content-type": "text/markdown"}, text)})
    assert (await run("auth-md", site)).status == "pass"


async def test_auth_md_fails_on_html(make_site):
    assert (await run("auth-md", make_site({"*": BROCHURE}))).status == "fail"


async def test_auth_md_warns_when_short(make_site):
    site = make_site({"/auth.md": (200, {"content-type": "text/markdown"}, "# Auth\nAsk us.")})
    assert (await run("auth-md", site)).status == "warning"


async def test_web_bot_auth_passes(make_site):
    directory = {"keys": [{"kty": "OKP", "crv": "Ed25519", "x": "abc"}]}
    site = make_site({"/.well-known/http-message-signatures-directory": directory})
    assert (await run("web-bot-auth", site)).status == "pass"


async def test_web_bot_auth_fails_on_empty_keys(make_site):
    site = make_site({"/.well-known/http-message-signatures-directory": {"keys": []}})
    assert (await run("web-bot-auth", site)).status == "fail"


async def test_poppy_passes(make_site):
    body = {"protocol_version": "1.0", "organization": {"name": "Acme"}}
    site = make_site({"/.well-known/poppy.json": body})
    assert (await run("poppy", site)).status == "pass"


async def test_poppy_fails_when_absent(make_site):
    assert (await run("poppy", make_site({}))).status == "fail"


async def test_poppy_warns_when_incomplete(make_site):
    site = make_site({"/.well-known/poppy.json": {"protocol_version": "1.0"}})
    assert (await run("poppy", site)).status == "warning"


# What gets in the way.


async def test_no_captcha_passes(make_site):
    site = make_site({"/": DEV_HOME, "/login": "<html><body><form></form></body></html>"})
    outcome = await run("no-captcha", site)
    assert outcome.status == "pass"
    assert any(url.endswith("/login") for url in outcome.evidence)


async def test_no_captcha_fails_on_homepage(make_site):
    home = (
        "<html><head><script src='https://www.google.com/recaptcha/api.js'></script></head></html>"
    )
    assert (await run("no-captcha", make_site({"/": home}))).status == "fail"


async def test_no_captcha_fails_on_class_name(make_site):
    home = "<html><body><div class='cf-turnstile' data-sitekey='x'></div></body></html>"
    assert (await run("no-captcha", make_site({"/": home}))).status == "fail"


async def test_no_captcha_warns_on_sign_in_page(make_site):
    login = "<html><body><div class='h-captcha'></div></body></html>"
    outcome = await run("no-captcha", make_site({"/": DEV_HOME, "/login": login}))
    assert outcome.status == "warning"
    assert outcome.fraction == 0.5


async def test_rate_limit_headers_passes(make_site):
    site = make_site({"/": DEV_HOME, "/openapi.json": (200, {"x-ratelimit-limit": "100"}, OPENAPI)})
    assert (await run("rate-limit-headers", site)).status == "pass"


async def test_rate_limit_headers_fails(make_site):
    site = make_site({"/": DEV_HOME, "/openapi.json": OPENAPI})
    assert (await run("rate-limit-headers", site)).status == "fail"


async def test_rate_limit_headers_na_for_brochure(make_site):
    assert (await run("rate-limit-headers", make_site({"/": BROCHURE}))).status == "na"


async def test_json_errors_passes(make_site):
    problem = (404, {"content-type": "application/problem+json"}, '{"title": "Not found"}')
    site = make_site(
        {"/": DEV_HOME, "/openapi.json": OPENAPI, "/v1/agent-ready-check-7f3a9c": problem}
    )
    outcome = await run("json-errors", site)
    assert outcome.status == "pass"


async def test_json_errors_warns_on_html(make_site):
    outcome = await run("json-errors", make_site({"/": DEV_HOME}))
    assert outcome.status == "warning"


async def test_json_errors_fails_on_200(make_site):
    outcome = await run("json-errors", make_site({"/": DEV_HOME, "*": DEV_HOME}))
    assert outcome.status == "fail"


def test_json_errors_is_for_developers():
    assert CATALOGUE["json-errors"].audience == "developers"


# The developer gate, the API and the packages.

NPM_SEARCH = "/-/v1/search"


def npm(*packages: dict) -> dict:
    return {"objects": [{"package": package} for package in packages]}


async def test_developer_product_false_for_a_brochure(make_site):
    site = make_site({"/": BROCHURE})
    try:
        assert not await developer_product(site)
    finally:
        await site.close()


async def test_developer_product_true_with_docs_linked(make_site):
    site = make_site({"/": DEV_HOME})
    try:
        assert await developer_product(site)
    finally:
        await site.close()


async def test_developer_product_true_with_a_package_of_the_brand(make_site):
    site = make_site({"/": BROCHURE, NPM_SEARCH: npm({"name": "@example/sdk"})})
    try:
        assert await developer_product(site)
    finally:
        await site.close()


async def test_public_api_passes_with_openapi(make_site):
    outcome = await run("public-api", make_site({"/": DEV_HOME, "/openapi.json": OPENAPI}))
    assert outcome.status == "pass"


async def test_public_api_passes_when_a_path_answers_json(make_site):
    site = make_site({"/": DEV_HOME, "/api/v1": (401, {"error": "unauthorized"})})
    outcome = await run("public-api", site)
    assert outcome.status == "pass"
    assert "/api/v1" in outcome.details


async def test_public_api_warns_when_only_described(make_site):
    home = "<html><body><a href='/docs/api'>API reference</a></body></html>"
    outcome = await run("public-api", make_site({"/": home}))
    assert outcome.status == "warning"
    assert outcome.fraction == 0.4


async def test_public_api_fails_without_one(make_site):
    assert (await run("public-api", make_site({"/": BROCHURE}))).status == "fail"


async def test_cli_tool_passes(make_site):
    routes = {"/": DEV_HOME, NPM_SEARCH: npm({"name": "@example/cli", "description": "CLI"})}
    outcome = await run("cli-tool", make_site(routes))
    assert outcome.status == "pass"
    assert "@example/cli" in outcome.details


async def test_cli_tool_fails_with_an_sdk_only(make_site):
    routes = {"/": DEV_HOME, NPM_SEARCH: npm({"name": "@example/sdk", "description": "SDK"})}
    assert (await run("cli-tool", make_site(routes))).status == "fail"


async def test_cli_tool_na_when_the_registry_does_not_answer(make_site):
    assert (await run("cli-tool", make_site({"/": DEV_HOME}))).status == "na"


async def test_cli_tool_warns_when_only_mentioned(make_site):
    home = "<html><body><a href='/docs'>Docs</a><p>Install our CLI.</p></body></html>"
    outcome = await run("cli-tool", make_site({"/": home, NPM_SEARCH: npm()}))
    assert outcome.status == "warning"
    assert outcome.fraction == 0.67


def cli_site(line: str, **registry):
    """A site whose llms.txt names its command-line tool on one line."""
    return {"/": BROCHURE, "/llms.txt": f"# Example\n\n{line}\n", NPM_SEARCH: npm(), **registry}


PYPI_OWNED = {
    "info": {"name": "exa", "summary": "", "project_urls": {"Home": "https://example.com"}}
}


async def test_cli_tool_passes_with_the_package_the_site_installs_it_with(make_site):
    line = "- [CLI](https://example.com/cli): the command-line tool, `pip install exa`"
    outcome = await run("cli-tool", make_site(cli_site(line, **{"/pypi/exa/json": PYPI_OWNED})))
    assert outcome.status == "pass"
    assert "exa (PyPI)" in outcome.details


async def test_cli_tool_passes_with_an_npm_package_that_has_a_command(make_site):
    package = {"name": "exa", "homepage": "https://example.com", "bin": {"exa": "cli.js"}}
    site = make_site(cli_site("The CLI: `npm install -g exa`", **{"/exa/latest": package}))
    assert (await run("cli-tool", site)).status == "pass"
    del package["bin"]
    site = make_site(cli_site("The CLI: `npm install -g exa`", **{"/exa/latest": package}))
    assert (await run("cli-tool", site)).status == "warning"


async def test_cli_tool_does_not_count_the_package_of_somebody_else(make_site):
    other = {"info": {"name": "exa", "project_urls": {"Home": "https://other.net"}}}
    site = make_site(cli_site("The CLI: `pip install exa`", **{"/pypi/exa/json": other}))
    assert (await run("cli-tool", site)).status == "warning"


async def test_cli_tool_does_not_take_an_sdk_for_a_command_line_tool(make_site):
    lines = "We have a CLI.\n\nThe SDK: `pip install exa`"
    site = make_site(cli_site(lines, **{"/pypi/exa/json": PYPI_OWNED}))
    assert (await run("cli-tool", site)).status == "warning"


@pytest.mark.parametrize(
    "body",
    [
        "<p>We have a CLI.</p><p>The SDK: <code>pip install exa</code></p>",
        "<ul><li>We have a CLI</li><li>The SDK: pip install exa</li></ul>",
        "We have a CLI.<br>The SDK: pip install exa",
        "<pre>We have a CLI\npip install exa</pre>",
    ],
)
async def test_cli_tool_reads_a_page_block_by_block(make_site, body):
    home = f"<html><body>{body}</body></html>"
    routes = {"/": home, NPM_SEARCH: npm(), "/pypi/exa/json": PYPI_OWNED}
    assert (await run("cli-tool", make_site(routes))).status == "warning"


async def test_cli_tool_reads_a_block_whole_whatever_is_marked_in_it(make_site):
    home = "<html><body><p>The <b>CLI</b>: <code>pip install <i>exa</i></code></p></body></html>"
    routes = {"/": home, NPM_SEARCH: npm(), "/pypi/exa/json": PYPI_OWNED}
    assert (await run("cli-tool", make_site(routes))).status == "pass"


async def test_an_icon_in_a_sentence_does_not_end_it(make_site):
    home = "<html><body><p>The <a href='/cli'>CLI<svg><path/></svg></a>: <code>pip install <i>exa</i></code></p></body></html>"
    routes = {"/": home, NPM_SEARCH: npm(), "/pypi/exa/json": PYPI_OWNED}
    assert (await run("cli-tool", make_site(routes))).status == "pass"


@pytest.mark.parametrize("command", ["pip install 'exa'", 'pip install "exa"', "uvx 'exa'"])
async def test_a_quoted_package_is_the_package(make_site, command):
    site = make_site(cli_site(f"The CLI: `{command}`", **{"/pypi/exa/json": PYPI_OWNED}))
    assert (await run("cli-tool", site)).status == "pass"


async def test_cli_tool_asks_for_the_named_package_when_npm_search_does_not_answer(make_site):
    routes = cli_site("The CLI: `pip install exa`", **{"/pypi/exa/json": PYPI_OWNED})
    del routes[NPM_SEARCH]
    assert (await run("cli-tool", make_site(routes))).status == "pass"


async def test_cli_tool_asks_nobody_in_site_only_mode(make_site, monkeypatch):
    monkeypatch.setenv("AGENT_READY_SITE_ONLY", "1")
    site = make_site(cli_site("The CLI: `pip install exa`", **{"/pypi/exa/json": PYPI_OWNED}))
    assert (await run("cli-tool", site)).status == "na"
    assert not [path for _, path, _ in site.seen if "pypi" in path or "/-/v1/search" in path]


async def test_cli_tool_takes_a_package_of_one_character(make_site):
    project = {"info": {**PYPI_OWNED["info"], "name": "q"}}
    site = make_site(cli_site("The CLI: `pip install q`", **{"/pypi/q/json": project}))
    assert (await run("cli-tool", site)).status == "pass"
    package = {"name": "q", "homepage": "https://example.com", "bin": {"q": "cli.js"}}
    site = make_site(cli_site("The CLI: `npx q`", **{"/q/latest": package}))
    assert (await run("cli-tool", site)).status == "pass"


async def test_a_package_in_the_brand_github_organization_counts(make_site):
    project = {
        "info": {
            "name": "example",
            "summary": "Example CLI",
            "project_urls": {"Homepage": "https://github.com/Example/example-cli"},
        }
    }
    site = make_site({"/": BROCHURE, NPM_SEARCH: npm(), "/pypi/example/json": project})
    outcome = await run("cli-tool", site)
    assert outcome.status == "pass"
    assert "example" in outcome.details


async def test_oauth_metadata_follows_the_protected_resource(make_site):
    routes = {
        "/.well-known/oauth-protected-resource": {
            "resource": "https://example.com",
            "authorization_servers": ["https://auth.example.com"],
            "scopes_supported": ["read"],
        },
    }

    def handler(request):
        if request.url.host == "auth.example.com" and request.url.path.startswith("/.well-known/"):
            return httpx.Response(200, json={**OAUTH, "issuer": "https://auth.example.com"})
        return httpx.Response(404, text="Not found")

    routes["*"] = handler
    site = make_site(routes)
    assert (await run("oauth-metadata", site)).status == "pass"
    site = make_site(routes)
    assert (await run("oauth-scopes", site)).status == "pass"


def hosted_mcp(resource: str = "https://mcp.example.net/mcp", issuer: str = ""):
    """A site whose card names an MCP server on another host, which guards it with OAuth."""
    named = "https://auth.example.net/oauth"

    def handler(request):
        address = f"{request.url.host}{request.url.path}"
        if address == "mcp.example.net/.well-known/oauth-protected-resource/mcp":
            body = {
                "resource": resource,
                "authorization_servers": [named],
                "scopes_supported": ["read", "write"],
            }
            return httpx.Response(200, json=body)
        if address == "auth.example.net/.well-known/oauth-authorization-server/oauth":
            return httpx.Response(200, json={**OAUTH, "issuer": issuer or named})
        return httpx.Response(404, text="Not found")

    return {
        "/": DEV_HOME,
        "/.well-known/mcp/server-card.json": {**CARD, "serverUrl": "https://mcp.example.net/mcp"},
        "*": handler,
    }


@pytest.mark.parametrize("check_id", ["oauth-metadata", "oauth-scopes", "oauth-protected-resource"])
async def test_oauth_follows_the_mcp_server_the_card_names(make_site, check_id):
    assert (await run(check_id, make_site(hosted_mcp()))).status == "pass"


@pytest.mark.parametrize("check_id", ["oauth-metadata", "oauth-scopes", "oauth-protected-resource"])
@pytest.mark.parametrize(
    "resource", ["https://other.example.net/mcp", "https://mcp.example.net/mcp/"]
)
async def test_oauth_metadata_of_another_resource_does_not_count(make_site, check_id, resource):
    site = make_site(hosted_mcp(resource=resource))
    assert (await run(check_id, site)).status == "fail"


@pytest.mark.parametrize("issuer", ["https://other.example.net", "https://auth.example.net/oauth/"])
async def test_oauth_metadata_of_another_issuer_does_not_count(make_site, issuer):
    site = make_site(hosted_mcp(issuer=issuer))
    assert (await run("oauth-metadata", site)).status == "fail"


async def test_oauth_is_not_looked_for_on_a_host_no_card_names(make_site):
    routes = hosted_mcp()
    del routes["/.well-known/mcp/server-card.json"]
    site = make_site(routes)
    assert (await run("oauth-metadata", site)).status == "fail"


async def test_mcp_server_warns_with_a_package_only(make_site):
    package = {"name": "@example/mcp-server", "description": "MCP server for Example"}
    outcome = await run("mcp-server", make_site({"/": DEV_HOME, NPM_SEARCH: npm(package)}))
    assert outcome.status == "warning"
    assert outcome.fraction == 0.8


async def test_agent_friendly_404_passes(make_site):
    body = "# Not found\n\nThis page does not exist. Try the [homepage](/) or /llms.txt instead."
    site = make_site({"*": (404, {"content-type": "text/markdown"}, body)})
    assert (await run("agent-friendly-404", site)).status == "pass"


async def test_agent_friendly_404_fails_on_html(make_site):
    assert (await run("agent-friendly-404", make_site({}))).status == "fail"


async def test_agent_friendly_404_fails_on_soft_404(make_site):
    assert (await run("agent-friendly-404", make_site({"*": BROCHURE}))).status == "fail"


async def test_cors_for_agents_passes(make_site):
    site = make_site(
        {"/.well-known/agent-card.json": (200, {"access-control-allow-origin": "*"}, {"name": "a"})}
    )
    assert (await run("cors-for-agents", site)).status == "pass"


async def test_cors_for_agents_passes_when_origin_is_echoed(make_site):
    def card(request: httpx.Request) -> httpx.Response:
        origin = request.headers.get("origin")
        headers = {"access-control-allow-origin": origin} if origin else {}
        return httpx.Response(200, headers=headers, json={"name": "a"})

    site = make_site({"/.well-known/agent-card.json": card})
    assert (await run("cors-for-agents", site)).status == "pass"


async def test_cors_for_agents_fails(make_site):
    site = make_site({"/.well-known/openid-configuration": OAUTH})
    assert (await run("cors-for-agents", site)).status == "fail"


async def test_cors_for_agents_na_without_files(make_site):
    assert (await run("cors-for-agents", make_site({}))).status == "na"


async def test_api_surface_is_found_once(make_site):
    from agent_ready.checks.usability import _api_surface

    site = make_site({"/": DEV_HOME, "/openapi.json": OPENAPI})
    try:
        first = await _api_surface(site)
        count = site.requests
        second = await _api_surface(site)
        assert first is second
        assert site.requests == count
        assert first["developer"] and first["has_api"]
        assert first["sign_in"] == ["/login"]
    finally:
        await site.close()


async def test_nlweb_ask_passes(make_site):
    site = make_site({"/ask": {"query_id": "1", "results": [{"url": "https://example.com/a"}]}})
    assert (await run("nlweb-ask", site)).status == "pass"


async def test_nlweb_ask_warns_on_another_json(make_site):
    assert (await run("nlweb-ask", make_site({"/ask": {"answer": "hello"}}))).status == "warning"


async def test_nlweb_ask_fails_on_a_page_and_when_missing(make_site):
    assert (
        await run("nlweb-ask", make_site({"/ask": "<html><body>Ask</body></html>"}))
    ).status == "fail"
    assert (await run("nlweb-ask", make_site({}))).status == "fail"
    assert CATALOGUE["nlweb-ask"].bonus
