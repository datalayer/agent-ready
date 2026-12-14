# Copyright (c) 2025-2026 Datalayer, Inc.
#
# BSD 3-Clause License

"""The Discovery checks, against sites made of dictionaries."""

from __future__ import annotations

import re

import httpx
import pytest

import agent_ready.checks.discovery  # noqa: F401 - importing declares the checks
from agent_ready.registry import CATALOGUE, Outcome

ROBOTS = "User-agent: *\nAllow: /\n"
HOME = "<html><body><h1>Hi</h1></body></html>"


async def run(make_site, check_id: str, routes: dict, url: str = "https://example.com") -> Outcome:
    site = make_site(routes, url=url)
    try:
        return await CATALOGUE[check_id].run(site)
    finally:
        await site.close()


def test_every_discovery_check_is_described() -> None:
    checks = [spec for spec in CATALOGUE.values() if spec.layer == "discovery"]
    ids = [spec.id for spec in checks]
    assert len(ids) == len(set(ids)) == 7
    for spec in checks:
        assert re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", spec.id), spec.id
        assert spec.why and spec.why.endswith("."), spec.id
        assert spec.fix and spec.fix.endswith("."), spec.id


# robots-txt


async def test_robots_txt_passes(make_site) -> None:
    outcome = await run(make_site, "robots-txt", {"/robots.txt": ROBOTS})
    assert outcome.status == "pass"
    assert outcome.evidence


async def test_robots_txt_fails_when_missing(make_site) -> None:
    assert (await run(make_site, "robots-txt", {})).status == "fail"


async def test_robots_txt_fails_when_html(make_site) -> None:
    outcome = await run(make_site, "robots-txt", {"/robots.txt": "<!doctype html><html></html>"})
    assert outcome.status == "fail"
    assert "HTML" in outcome.details


async def test_robots_txt_fails_without_group(make_site) -> None:
    routes = {"/robots.txt": "Sitemap: https://example.com/sitemap.xml\n"}
    assert (await run(make_site, "robots-txt", routes)).status == "fail"


# robots-ai-policy


async def test_robots_ai_policy_passes_naming_a_bot(make_site) -> None:
    routes = {"/robots.txt": ROBOTS + "\nUser-agent: GPTBot\nAllow: /\n"}
    outcome = await run(make_site, "robots-ai-policy", routes)
    assert outcome.status == "pass"
    assert "GPTBot" in outcome.details


async def test_robots_ai_policy_passes_with_content_signal(make_site) -> None:
    routes = {"/robots.txt": ROBOTS + "Content-Signal: search=yes, ai-train=no\n"}
    assert (await run(make_site, "robots-ai-policy", routes)).status == "pass"


async def test_robots_ai_policy_passes_when_silent(make_site) -> None:
    outcome = await run(make_site, "robots-ai-policy", {"/robots.txt": ROBOTS})
    assert outcome.status == "pass"
    assert "names no AI bot" in outcome.details


async def test_robots_ai_policy_passes_without_robots(make_site) -> None:
    # Allowed by default, as ax reads it.
    assert (await run(make_site, "robots-ai-policy", {})).status == "pass"


async def test_robots_ai_policy_warns_when_robots_is_a_page(make_site) -> None:
    routes = {"/robots.txt": "<html><body>The app</body></html>"}
    outcome = await run(make_site, "robots-ai-policy", routes)
    assert outcome.status == "warning"
    assert outcome.fraction == 0.5


async def test_robots_ai_policy_fails_when_search_crawlers_are_blocked(make_site) -> None:
    rules = "".join(
        f"User-agent: {bot}\nDisallow: /\n\n"
        for bot in ("OAI-SearchBot", "Claude-SearchBot", "PerplexityBot")
    )
    assert (await run(make_site, "robots-ai-policy", {"/robots.txt": rules})).status == "fail"


# search-bots-allowed


async def test_search_bots_allowed_passes(make_site) -> None:
    assert (await run(make_site, "search-bots-allowed", {"/robots.txt": ROBOTS})).status == "pass"


async def test_search_bots_allowed_passes_without_robots(make_site) -> None:
    assert (await run(make_site, "search-bots-allowed", {})).status == "pass"


async def test_search_bots_allowed_warns_when_some_blocked(make_site) -> None:
    routes = {"/robots.txt": ROBOTS + "\nUser-agent: PerplexityBot\nDisallow: /\n"}
    outcome = await run(make_site, "search-bots-allowed", routes)
    assert outcome.status == "warning"
    assert outcome.fraction == pytest.approx(2 / 3)
    assert "PerplexityBot" in outcome.details


async def test_search_bots_allowed_fails_when_all_blocked(make_site) -> None:
    routes = {"/robots.txt": "User-agent: *\nDisallow: /\n"}
    assert (await run(make_site, "search-bots-allowed", routes)).status == "fail"


# sitemap, sitemap-lastmod

SITEMAP = """<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url><loc>https://example.com/</loc><lastmod>2026-01-01</lastmod></url>
  <url><loc>https://example.com/a</loc><lastmod>2026-01-02</lastmod></url>
  <url><loc>https://example.com/b</loc></url>
</urlset>"""
SITEMAP_UNDATED = """<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url><loc>https://example.com/</loc></url>
  <url><loc>https://example.com/a</loc></url>
  <url><loc>https://example.com/b</loc><lastmod>2026-01-02</lastmod></url>
</urlset>"""
XML = {"content-type": "application/xml"}


async def test_sitemap_passes_at_the_usual_path(make_site) -> None:
    outcome = await run(make_site, "sitemap", {"/sitemap.xml": (200, XML, SITEMAP)})
    assert outcome.status == "pass"
    assert "3 entries" in outcome.details


async def test_sitemap_passes_when_named_in_robots(make_site) -> None:
    routes = {
        "/robots.txt": ROBOTS + "Sitemap: https://example.com/maps/index.xml\n",
        "/maps/index.xml": (200, XML, SITEMAP),
    }
    outcome = await run(make_site, "sitemap", routes)
    assert outcome.status == "pass"
    assert outcome.evidence == ["https://example.com/maps/index.xml"]


async def test_sitemap_fails_when_missing(make_site) -> None:
    assert (await run(make_site, "sitemap", {})).status == "fail"


async def test_sitemap_fails_on_broken_xml(make_site) -> None:
    outcome = await run(make_site, "sitemap", {"/sitemap.xml": (200, XML, "<urlset><url>")})
    assert outcome.status == "fail"
    assert "not valid XML" in outcome.details


async def test_sitemap_refuses_entities(make_site) -> None:
    body = '<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "b">]><urlset><url/></urlset>'
    outcome = await run(make_site, "sitemap", {"/sitemap.xml": (200, XML, body)})
    assert outcome.status == "fail"


async def test_sitemap_lastmod_passes(make_site) -> None:
    outcome = await run(make_site, "sitemap-lastmod", {"/sitemap.xml": (200, XML, SITEMAP)})
    assert outcome.status == "pass"


async def test_sitemap_lastmod_fails(make_site) -> None:
    routes = {"/sitemap.xml": (200, XML, SITEMAP_UNDATED)}
    assert (await run(make_site, "sitemap-lastmod", routes)).status == "fail"


async def test_sitemap_lastmod_na_without_sitemap(make_site) -> None:
    assert (await run(make_site, "sitemap-lastmod", {})).status == "na"


# ai-catalog, ard, catalog-linked

CATALOG = {"entries": [{"type": "llms.txt", "url": "https://example.com/llms.txt"}]}


async def test_ai_catalog_passes(make_site) -> None:
    routes = {"/.well-known/ai-catalog.json": CATALOG}
    assert (await run(make_site, "ai-catalog", routes)).status == "pass"


async def test_ai_catalog_fails_when_empty(make_site) -> None:
    routes = {"/.well-known/ai-catalog.json": {"entries": []}}
    assert (await run(make_site, "ai-catalog", routes)).status == "fail"


async def test_ai_catalog_fails_when_missing(make_site) -> None:
    assert (await run(make_site, "ai-catalog", {})).status == "fail"


async def test_ard_passes(make_site) -> None:
    assert (await run(make_site, "ard", {"/.well-known/ard.json": CATALOG})).status == "pass"
    assert not CATALOGUE["ard"].bonus


async def test_ard_fails_when_not_json(make_site) -> None:
    routes = {"/.well-known/ard.json": "not json"}
    assert (await run(make_site, "ard", routes)).status == "fail"


async def test_catalog_linked_passes_in_head(make_site) -> None:
    home = '<html><head><link rel="describedby" href="/.well-known/ai-catalog.json"></head></html>'
    routes = {"/": home, "/.well-known/ai-catalog.json": CATALOG}
    assert (await run(make_site, "catalog-linked", routes)).status == "pass"


async def test_catalog_linked_passes_in_link_header(make_site) -> None:
    header = {"link": '</.well-known/ard.json>; rel="describedby"', "content-type": "text/html"}
    routes = {"/": (200, header, HOME), "/.well-known/ard.json": CATALOG}
    assert (await run(make_site, "catalog-linked", routes)).status == "pass"


async def test_catalog_linked_fails(make_site) -> None:
    routes = {"/": HOME, "/.well-known/ai-catalog.json": CATALOG}
    assert (await run(make_site, "catalog-linked", routes)).status == "fail"


async def test_catalog_linked_na_without_catalog(make_site) -> None:
    assert (await run(make_site, "catalog-linked", {"/": HOME})).status == "na"


# llms-txt-linked

LLMS = "# Example\n\n> A site.\n\n- [Docs](https://example.com/docs)\n"


async def test_llms_txt_linked_passes(make_site) -> None:
    home = '<html><body><a href="/llms.txt">For agents</a></body></html>'
    routes = {"/": home, "/llms.txt": LLMS}
    assert (await run(make_site, "llms-txt-linked", routes)).status == "pass"


async def test_llms_txt_linked_fails(make_site) -> None:
    routes = {"/": HOME, "/llms.txt": LLMS}
    assert (await run(make_site, "llms-txt-linked", routes)).status == "fail"


async def test_llms_txt_linked_na_without_llms_txt(make_site) -> None:
    assert (await run(make_site, "llms-txt-linked", {"/": HOME})).status == "na"


# link-headers


async def test_link_headers_passes(make_site) -> None:
    header = {"link": '</.well-known/api-catalog>; rel="api-catalog"', "content-type": "text/html"}
    outcome = await run(make_site, "link-headers", {"/": (200, header, HOME)})
    assert outcome.status == "pass"
    assert "api-catalog" in outcome.details


async def test_link_headers_fails_with_other_rels(make_site) -> None:
    header = {"link": "</style.css>; rel=preload", "content-type": "text/html"}
    assert (await run(make_site, "link-headers", {"/": (200, header, HOME)})).status == "fail"


async def test_link_headers_fails_without_header(make_site) -> None:
    assert (await run(make_site, "link-headers", {"/": HOME})).status == "fail"


# structured-data, entity-linking


def page_with_json_ld(json_ld: str) -> str:
    return f'<html><head><script type="application/ld+json">{json_ld}</script></head></html>'


ORG = (
    '{"@context": "https://schema.org", "@type": "Organization", "name": "Ex", '
    '"description": "Ex makes examples."}'
)
ORG_BARE = '{"@context": "https://schema.org", "@type": "Organization", "name": "Ex"}'
ORG_FULL = (
    '{"@context": "https://schema.org", "@type": "Organization", "name": "Ex", '
    '"url": "https://example.com", "logo": "https://example.com/logo.png", '
    '"email": "hello@example.com", "address": {"@type": "PostalAddress"}}'
)


async def test_structured_data_warns_without_a_description(make_site) -> None:
    outcome = await run(make_site, "structured-data", {"/": page_with_json_ld(ORG_BARE)})
    assert outcome.status == "warning"
    assert outcome.fraction == 0.75


async def test_org_schema_passes_when_complete(make_site) -> None:
    assert (await run(make_site, "org-schema", {"/": page_with_json_ld(ORG_FULL)})).status == "pass"


async def test_org_schema_warns_without_contact_and_address(make_site) -> None:
    json_ld = (
        '{"@type": "Organization", "name": "Ex", "url": "https://example.com", '
        '"logo": "https://example.com/logo.png"}'
    )
    outcome = await run(make_site, "org-schema", {"/": page_with_json_ld(json_ld)})
    assert outcome.status == "warning"
    assert "address" in outcome.details


async def test_org_schema_fails_without_an_organization(make_site) -> None:
    assert (await run(make_site, "org-schema", {"/": HOME})).status == "fail"


ORG_SAME_AS = (
    '{"@context": "https://schema.org", "@type": "Organization", "name": "Ex", '
    '"sameAs": ["https://github.com/example"]}'
)


async def test_structured_data_passes(make_site) -> None:
    routes = {"/": page_with_json_ld(ORG)}
    outcome = await run(make_site, "structured-data", routes)
    assert outcome.status == "pass"
    assert "Organization" in outcome.details


async def test_structured_data_warns_on_other_types(make_site) -> None:
    routes = {"/": page_with_json_ld('{"@type": "BreadcrumbList"}')}
    assert (await run(make_site, "structured-data", routes)).status == "warning"


async def test_structured_data_fails_without_json_ld(make_site) -> None:
    assert (await run(make_site, "structured-data", {"/": HOME})).status == "fail"


async def test_entity_linking_passes(make_site) -> None:
    routes = {"/": page_with_json_ld(ORG_SAME_AS)}
    assert (await run(make_site, "entity-linking", routes)).status == "pass"


async def test_entity_linking_fails(make_site) -> None:
    routes = {"/": page_with_json_ld(ORG)}
    assert (await run(make_site, "entity-linking", routes)).status == "fail"


async def test_entity_linking_fails_without_json_ld(make_site) -> None:
    assert (await run(make_site, "entity-linking", {"/": HOME})).status == "fail"


# metadata

FULL_HEAD = (
    '<html lang="en"><head><title>Example</title>'
    '<meta name="description" content="A site.">'
    '<link rel="canonical" href="https://example.com/">'
    '<meta property="og:type" content="website">'
    '<meta property="og:image" content="https://example.com/og.png">'
    "</head><body></body></html>"
)


async def test_metadata_passes(make_site) -> None:
    outcome = await run(make_site, "metadata", {"/": FULL_HEAD})
    assert outcome.status == "pass"
    assert "4 of 4" in outcome.details


async def test_metadata_warns_with_two_signals(make_site) -> None:
    home = (
        '<html lang="en"><head><title>Example</title>'
        '<link rel="canonical" href="https://example.com/"></head></html>'
    )
    outcome = await run(make_site, "metadata", {"/": home})
    assert outcome.status == "warning"
    assert outcome.fraction == pytest.approx(2 / 4)


async def test_metadata_fails_with_a_title_and_a_description_only(make_site) -> None:
    home = (
        "<html><head><title>Example</title>"
        '<meta name="description" content="A site."></head></html>'
    )
    assert (await run(make_site, "metadata", {"/": home})).status == "fail"


async def test_search_bots_allowed_fails_on_noindex_meta(make_site) -> None:
    home = '<html><head><meta name="robots" content="noindex, nofollow"></head></html>'
    outcome = await run(make_site, "search-bots-allowed", {"/": home})
    assert outcome.status == "fail"
    assert "robots meta tag" in outcome.details


async def test_search_bots_allowed_fails_on_noindex_header(make_site) -> None:
    routes = {"/": (200, {"x-robots-tag": "noindex"}, "<html><body>Hello</body></html>")}
    outcome = await run(make_site, "search-bots-allowed", routes)
    assert outcome.status == "fail"
    assert "X-Robots-Tag" in outcome.details


# npm-sdk-package

NPM_SEARCH = "/-/v1/search"


def npm(*packages: dict) -> dict:
    return {"objects": [{"package": package} for package in packages]}


async def test_npm_sdk_package_passes_under_the_brand_scope(make_site) -> None:
    routes = {NPM_SEARCH: npm({"name": "@example/sdk", "description": "The Example SDK"})}
    outcome = await run(make_site, "npm-sdk-package", routes)
    assert outcome.status == "pass"
    assert "@example/sdk" in outcome.details


async def test_npm_sdk_package_passes_with_a_homepage_on_the_site(make_site) -> None:
    package = {"name": "example-client", "links": {"homepage": "https://docs.example.com/js"}}
    assert (await run(make_site, "npm-sdk-package", {NPM_SEARCH: npm(package)})).status == "pass"


async def test_npm_sdk_package_ignores_a_namesake(make_site) -> None:
    package = {"name": "example", "links": {"homepage": "https://github.com/someone/example"}}
    assert (await run(make_site, "npm-sdk-package", {NPM_SEARCH: npm(package)})).status == "fail"


async def test_npm_sdk_package_na_when_the_registry_is_not_asked(make_site, monkeypatch) -> None:
    monkeypatch.setenv("AGENT_READY_SITE_ONLY", "1")
    site = make_site({NPM_SEARCH: npm({"name": "@example/sdk"})})
    try:
        assert (await CATALOGUE["npm-sdk-package"].run(site)).status == "na"
        assert not site.seen
    finally:
        await site.close()


async def test_metadata_fails(make_site) -> None:
    assert (await run(make_site, "metadata", {"/": HOME})).status == "fail"


async def test_metadata_na_when_home_is_down(make_site) -> None:
    assert (await run(make_site, "metadata", {"/": (500, "oops")})).status == "na"


# agent-skills-index


async def test_agent_skills_index_passes(make_site) -> None:
    routes = {"/.well-known/agent-skills/index.json": {"skills": [{"name": "a"}, {"name": "b"}]}}
    outcome = await run(make_site, "agent-skills-index", routes)
    assert outcome.status == "pass"
    assert "2 skill" in outcome.details


async def test_agent_skills_index_passes_with_a_list(make_site) -> None:
    routes = {"/.well-known/agent-skills/index.json": [{"name": "a"}]}
    assert (await run(make_site, "agent-skills-index", routes)).status == "pass"


async def test_agent_skills_index_fails_when_empty(make_site) -> None:
    routes = {"/.well-known/agent-skills/index.json": {"skills": []}}
    assert (await run(make_site, "agent-skills-index", routes)).status == "fail"


# mcp-server-card


async def test_mcp_server_card_passes(make_site) -> None:
    card = {"name": "example", "serverUrl": "https://example.com/mcp"}
    routes = {"/.well-known/mcp/server-card.json": card}
    assert (await run(make_site, "mcp-server-card", routes)).status == "pass"


async def test_mcp_server_card_passes_at_the_short_path(make_site) -> None:
    routes = {"/.well-known/mcp.json": {"name": "example", "url": "https://example.com/mcp"}}
    assert (await run(make_site, "mcp-server-card", routes)).status == "pass"


async def test_mcp_server_card_fails_without_endpoint(make_site) -> None:
    routes = {"/.well-known/mcp/server-card.json": {"name": "example"}}
    outcome = await run(make_site, "mcp-server-card", routes)
    assert outcome.status == "fail"
    assert "serverUrl" in outcome.details


async def test_mcp_server_card_fails_when_missing(make_site) -> None:
    assert (await run(make_site, "mcp-server-card", {})).status == "fail"


# a2a-agent-card


async def test_a2a_agent_card_passes(make_site) -> None:
    card = {"name": "helper", "url": "https://example.com/a2a"}
    routes = {"/.well-known/agent-card.json": card}
    assert (await run(make_site, "a2a-agent-card", routes)).status == "pass"


async def test_a2a_agent_card_fails_without_url(make_site) -> None:
    routes = {"/.well-known/agent.json": {"name": "helper"}}
    outcome = await run(make_site, "a2a-agent-card", routes)
    assert outcome.status == "fail"
    assert "url" in outcome.details


# api-catalog


async def test_api_catalog_passes(make_site) -> None:
    body = {"linkset": [{"anchor": "https://example.com/api", "service-desc": []}]}
    routes = {"/.well-known/api-catalog": body}
    assert (await run(make_site, "api-catalog", routes)).status == "pass"


async def test_api_catalog_fails_without_linkset(make_site) -> None:
    routes = {"/.well-known/api-catalog": {"apis": []}}
    assert (await run(make_site, "api-catalog", routes)).status == "fail"


async def test_api_catalog_fails_when_missing(make_site) -> None:
    assert (await run(make_site, "api-catalog", {})).status == "fail"


# known-entity

WIKIDATA = "/w/api.php"


def wikidata(website: str | None):
    def route(request: httpx.Request) -> httpx.Response:
        if request.url.params.get("action") == "wbsearchentities":
            found = [{"id": "Q1"}] if website is not None else []
            return httpx.Response(200, json={"search": found})
        claim = {"mainsnak": {"datavalue": {"value": website}}}
        return httpx.Response(200, json={"entities": {"Q1": {"claims": {"P856": [claim]}}}})

    return route


async def test_known_entity_passes(make_site) -> None:
    outcome = await run(make_site, "known-entity", {WIKIDATA: wikidata("https://www.example.com/")})
    assert outcome.status == "pass"
    assert outcome.evidence == ["https://www.wikidata.org/wiki/Q1"]


async def test_known_entity_fails_on_a_namesake(make_site) -> None:
    routes = {WIKIDATA: wikidata("https://example.org/")}
    assert (await run(make_site, "known-entity", routes)).status == "fail"


async def test_known_entity_fails_when_wikidata_knows_nothing(make_site) -> None:
    assert (await run(make_site, "known-entity", {WIKIDATA: wikidata(None)})).status == "fail"


async def test_known_entity_na_when_wikidata_does_not_answer(make_site) -> None:
    assert (await run(make_site, "known-entity", {})).status == "na"
