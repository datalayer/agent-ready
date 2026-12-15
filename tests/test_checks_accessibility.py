# Copyright (c) 2025-2026 Datalayer, Inc.
#
# BSD 3-Clause License

"""The Accessibility checks, against sites made of dictionaries."""

from __future__ import annotations

import re

import httpx
import pytest

import agent_ready.checks.accessibility  # noqa: F401 - importing declares the checks
from agent_ready.checks.accessibility import MISSING_PATH
from agent_ready.registry import CATALOGUE, Outcome

ROBOTS = "User-agent: *\nAllow: /\n"
TEXT = "Agents read this page as the server sends it. " * 30  # about 1400 characters
HOME = f"<html><body><h1>Example</h1><p>{TEXT}</p></body></html>"


async def run(make_site, check_id: str, routes: dict, url: str = "https://example.com") -> Outcome:
    site = make_site(routes, url=url)
    try:
        return await CATALOGUE[check_id].run(site)
    finally:
        await site.close()


def by_agent(blocked: tuple[str, ...], answer=(403, "Forbidden")):
    """A homepage route that turns away the user agents containing one of the names."""

    def route(request: httpx.Request) -> httpx.Response:
        agent = request.headers.get("user-agent", "")
        if any(name in agent for name in blocked):
            status, body = answer
            return httpx.Response(status, headers={"content-type": "text/html"}, text=body)
        return httpx.Response(200, headers={"content-type": "text/html"}, text=HOME)

    return route


def test_every_accessibility_check_is_described() -> None:
    checks = [spec for spec in CATALOGUE.values() if spec.layer == "accessibility"]
    ids = [spec.id for spec in checks]
    assert len(ids) == len(set(ids)) == 37
    for spec in checks:
        assert re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", spec.id), spec.id
        assert spec.why and spec.why.endswith("."), spec.id
        assert spec.fix and spec.fix.endswith("."), spec.id
    assert {"site-reachable", "bot-detection"} <= set(ids)


# site-reachable


async def test_site_reachable_passes(make_site) -> None:
    assert (await run(make_site, "site-reachable", {"/": HOME})).status == "pass"


async def test_site_reachable_fails(make_site) -> None:
    outcome = await run(make_site, "site-reachable", {"/": (500, "oops")})
    assert outcome.status == "fail"
    assert "500" in outcome.details


# bot-detection


async def test_bot_detection_passes(make_site) -> None:
    site = make_site({"/": HOME})
    try:
        outcome = await CATALOGUE["bot-detection"].run(site)
        agents = {agent for _, _, agent in site.seen}  # type: ignore[attr-defined]
    finally:
        await site.close()
    assert outcome.status == "pass"
    assert len(agents) == 6  # the plain visitor and five AI agents


async def test_bot_detection_warns_when_some_blocked(make_site) -> None:
    routes = {"/": by_agent(("GPTBot", "ClaudeBot"))}
    outcome = await run(make_site, "bot-detection", routes)
    assert outcome.status == "warning"
    assert outcome.fraction == pytest.approx(3 / 5)
    assert "GPTBot" in outcome.details


async def test_bot_detection_fails_on_challenge_pages(make_site) -> None:
    challenge = (200, "<html><title>Just a moment...</title></html>")
    routes = {"/": by_agent(("-User", "Bot"), answer=challenge)}
    assert (await run(make_site, "bot-detection", routes)).status == "fail"


async def test_bot_detection_reads_the_cloudflare_header(make_site) -> None:
    def route(request: httpx.Request) -> httpx.Response:
        if "compatible;" in request.headers["user-agent"] and "agent-ready" not in str(
            request.headers["user-agent"]
        ):
            return httpx.Response(403, headers={"cf-mitigated": "challenge"}, text="")
        return httpx.Response(200, headers={"content-type": "text/html"}, text=HOME)

    assert (await run(make_site, "bot-detection", {"/": route})).status == "fail"


async def test_bot_detection_ignores_words_in_a_large_page(make_site) -> None:
    home = HOME.replace("</body>", f"<p>captcha {TEXT * 10}</p></body>")
    assert (await run(make_site, "bot-detection", {"/": home})).status == "pass"


async def test_bot_detection_na_when_nobody_gets_in(make_site) -> None:
    assert (await run(make_site, "bot-detection", {"/": (403, "no")})).status == "na"


# user-agents-allowed


async def test_user_agents_allowed_passes(make_site) -> None:
    assert (await run(make_site, "user-agents-allowed", {"/robots.txt": ROBOTS})).status == "pass"


async def test_user_agents_allowed_passes_without_robots(make_site) -> None:
    outcome = await run(make_site, "user-agents-allowed", {})
    assert outcome.status == "pass"
    assert "no /robots.txt" in outcome.details


async def test_user_agents_allowed_warns(make_site) -> None:
    routes = {"/robots.txt": ROBOTS + "\nUser-agent: ChatGPT-User\nDisallow: /\n"}
    outcome = await run(make_site, "user-agents-allowed", routes)
    assert outcome.status == "warning"
    assert outcome.fraction == pytest.approx(2 / 3)


async def test_user_agents_allowed_fails(make_site) -> None:
    routes = {"/robots.txt": "User-agent: *\nDisallow: /\n"}
    assert (await run(make_site, "user-agents-allowed", routes)).status == "fail"


# content-in-html


async def test_content_in_html_passes(make_site) -> None:
    assert (await run(make_site, "content-in-html", {"/": HOME})).status == "pass"


async def test_content_in_html_warns_without_h1(make_site) -> None:
    routes = {"/": f"<html><body><p>{TEXT}</p></body></html>"}
    outcome = await run(make_site, "content-in-html", routes)
    assert outcome.status == "warning"
    assert outcome.fraction == pytest.approx(0.5)


async def test_content_in_html_fails_on_a_javascript_shell(make_site) -> None:
    shell = '<html><body><div id="root"></div><script src="/app.js"></script></body></html>'
    outcome = await run(make_site, "content-in-html", {"/": shell})
    assert outcome.status == "fail"
    assert "JavaScript" in outcome.details


# content-efficiency


async def test_content_efficiency_passes(make_site) -> None:
    assert (await run(make_site, "content-efficiency", {"/": HOME})).status == "pass"


async def test_content_efficiency_fails_on_markup(make_site) -> None:
    style = "<style>" + "a{color:red}" * 2000 + "</style>"
    routes = {"/": f"<html><head>{style}</head><body><h1>Hi</h1></body></html>"}
    assert (await run(make_site, "content-efficiency", routes)).status == "fail"


async def test_content_efficiency_warns_between_two_and_five_percent(make_site) -> None:
    style = "<style>" + "a{color:red}" * 250 + "</style>"
    routes = {"/": f"<html><head>{style}</head><body><p>{'x' * 100}</p></body></html>"}
    assert (await run(make_site, "content-efficiency", routes)).status == "warning"


async def test_content_efficiency_na_on_a_tiny_page(make_site) -> None:
    routes = {"/": "<html><body><h1>Hi</h1></body></html>"}
    assert (await run(make_site, "content-efficiency", routes)).status == "na"


# page-size


async def test_page_size_passes(make_site) -> None:
    assert (await run(make_site, "page-size", {"/": HOME})).status == "pass"


async def test_page_size_warns(make_site) -> None:
    routes = {"/": f"<html><body>{'x' * 500_000}</body></html>"}
    assert (await run(make_site, "page-size", routes)).status == "warning"


async def test_page_size_fails(make_site) -> None:
    routes = {"/": f"<html><body>{'x' * 1_100_000}</body></html>"}
    assert (await run(make_site, "page-size", routes)).status == "fail"


# llms-txt, llms-txt-format, llms-full-txt

LLMS = (
    "# Example\n\n> Example sells widgets and documents them for agents and people alike.\n\n"
    "## Pages\n\n- [Docs](https://example.com/docs)\n- [Pricing](https://example.com/pricing)\n"
    "- [API](https://example.com/api)\n"
)


async def test_llms_txt_passes(make_site) -> None:
    assert (await run(make_site, "llms-txt", {"/llms.txt": LLMS})).status == "pass"


async def test_llms_txt_passes_under_well_known(make_site) -> None:
    outcome = await run(make_site, "llms-txt", {"/.well-known/llms.txt": LLMS})
    assert outcome.status == "pass"


async def test_llms_txt_warns_when_short(make_site) -> None:
    assert (await run(make_site, "llms-txt", {"/llms.txt": "# Example\n"})).status == "warning"


async def test_llms_txt_fails_on_html(make_site) -> None:
    outcome = await run(make_site, "llms-txt", {"/llms.txt": "<!doctype html><html></html>"})
    assert outcome.status == "fail"
    assert "HTML" in outcome.details


async def test_llms_txt_fails_when_missing(make_site) -> None:
    assert (await run(make_site, "llms-txt", {})).status == "fail"


async def test_llms_txt_format_passes(make_site) -> None:
    assert (await run(make_site, "llms-txt-format", {"/llms.txt": LLMS})).status == "pass"


async def test_llms_txt_format_warns(make_site) -> None:
    routes = {"/llms.txt": "Example\n\n" + "No links here, only words. " * 10}
    outcome = await run(make_site, "llms-txt-format", routes)
    assert outcome.status == "warning"
    assert outcome.fraction == pytest.approx(1 / 3)


async def test_llms_txt_format_fails_without_llms_txt(make_site) -> None:
    assert (await run(make_site, "llms-txt-format", {})).status == "fail"


async def test_llms_full_txt_passes(make_site) -> None:
    assert (await run(make_site, "llms-full-txt", {"/llms-full.txt": LLMS})).status == "pass"


async def test_llms_full_txt_fails(make_site) -> None:
    assert (await run(make_site, "llms-full-txt", {})).status == "fail"


# markdown-negotiation, markdown-alternate


async def test_markdown_negotiation_passes_on_accept(make_site) -> None:
    def route(request: httpx.Request) -> httpx.Response:
        if request.headers.get("accept") == "text/markdown":
            return httpx.Response(200, headers={"content-type": "text/markdown"}, text="# Hi")
        return httpx.Response(200, headers={"content-type": "text/html"}, text=HOME)

    assert (await run(make_site, "markdown-negotiation", {"/": route})).status == "pass"


async def test_markdown_negotiation_passes_on_index_md(make_site) -> None:
    routes = {"/": HOME, "/index.md": (200, {"content-type": "text/markdown"}, "# Hi")}
    assert (await run(make_site, "markdown-negotiation", routes)).status == "pass"


async def test_markdown_negotiation_fails(make_site) -> None:
    outcome = await run(make_site, "markdown-negotiation", {"/": HOME})
    assert outcome.status == "fail"
    assert CATALOGUE["markdown-negotiation"].bonus  # as ax counts it: earned, never lost


async def test_markdown_alternate_passes(make_site) -> None:
    home = '<html><head><link rel="alternate" type="text/markdown" href="/index.md"></head></html>'
    assert (await run(make_site, "markdown-alternate", {"/": home})).status == "pass"


async def test_markdown_alternate_fails(make_site) -> None:
    assert (await run(make_site, "markdown-alternate", {"/": HOME})).status == "fail"


# markdown-url-fallback, pricing-md

LINKED = (
    "<html><body><h1>Example</h1><a href='/plans/'>Plans</a><a href='/a.pdf'>A</a></body></html>"
)


async def test_markdown_url_fallback_passes(make_site) -> None:
    routes = {"/": LINKED, "/plans.md": (200, {"content-type": "text/markdown"}, "# Plans")}
    assert (await run(make_site, "markdown-url-fallback", routes)).status == "pass"


async def test_markdown_url_fallback_fails_on_the_html_shell(make_site) -> None:
    outcome = await run(make_site, "markdown-url-fallback", {"/": LINKED, "*": HOME})
    assert outcome.status == "fail"
    assert "/plans.md" in outcome.details
    assert CATALOGUE["markdown-url-fallback"].bonus


async def test_markdown_url_fallback_does_not_apply_without_an_inner_page(make_site) -> None:
    assert (await run(make_site, "markdown-url-fallback", {"/": HOME})).status == "na"


async def test_pricing_md_passes(make_site) -> None:
    routes = {
        "/pricing.md": (200, {"content-type": "text/markdown"}, "# Plans\n\nPro: $20 a month")
    }
    assert (await run(make_site, "pricing-md", routes)).status == "pass"


async def test_pricing_md_warns_without_a_price(make_site) -> None:
    routes = {"/pricing.md": (200, {"content-type": "text/markdown"}, "# Plans\n\nAsk us.")}
    assert (await run(make_site, "pricing-md", routes)).status == "warning"


async def test_pricing_md_fails_on_html_and_when_missing(make_site) -> None:
    assert (await run(make_site, "pricing-md", {"/pricing.md": HOME})).status == "fail"
    assert (await run(make_site, "pricing-md", {})).status == "fail"
    assert CATALOGUE["pricing-md"].bonus


# trust-pages


async def test_trust_pages_passes_through_links(make_site) -> None:
    home = (
        "<html><body><a href='/qui-sommes-nous'>Qui sommes-nous</a>"
        "<a href='/kontakt'>Kontakt</a><a href='/datenschutz'>Datenschutz</a></body></html>"
    )
    routes = {"/": home, "/qui-sommes-nous": HOME, "/kontakt": HOME, "/datenschutz": HOME}
    site = make_site(routes)
    try:
        outcome = await CATALOGUE["trust-pages"].run(site)
        fetched = len(site.seen) - 1  # type: ignore[attr-defined]
    finally:
        await site.close()
    assert outcome.status == "pass"
    assert fetched <= 7  # six pages, and the one probe of a missing path


async def test_trust_pages_passes_at_the_usual_paths(make_site) -> None:
    routes = {"/": HOME, "/about": HOME, "/contact": HOME, "/privacy": HOME}
    assert (await run(make_site, "trust-pages", routes)).status == "pass"


async def test_trust_pages_warns(make_site) -> None:
    outcome = await run(make_site, "trust-pages", {"/": HOME, "/contact": HOME})
    assert outcome.status == "warning"
    assert outcome.fraction == pytest.approx(1 / 3)


async def test_trust_pages_fails(make_site) -> None:
    assert (await run(make_site, "trust-pages", {"/": HOME})).status == "fail"


# pricing-readable


async def test_pricing_readable_passes(make_site) -> None:
    home = "<html><body><a href='/plans'>Plans</a></body></html>"
    plans = "<html><body><h1>Plans</h1><p>Pro: 29 € per month.</p></body></html>"
    routes = {"/": home, "/plans": plans}
    assert (await run(make_site, "pricing-readable", routes)).status == "pass"


async def test_pricing_readable_passes_on_an_offer(make_site) -> None:
    offer = '{"@type": "Product", "offers": {"@type": "Offer", "price": "29"}}'
    page = f'<html><head><script type="application/ld+json">{offer}</script></head></html>'
    routes = {"/": HOME, "/pricing": page}
    assert (await run(make_site, "pricing-readable", routes)).status == "pass"


async def test_pricing_readable_fails_without_a_price(make_site) -> None:
    page = '<html><body><div id="prices"></div><script src="/app.js"></script></body></html>'
    outcome = await run(make_site, "pricing-readable", {"/": HOME, "/pricing": page})
    assert outcome.status == "fail"


async def test_pricing_readable_fails_without_pricing(make_site) -> None:
    assert (await run(make_site, "pricing-readable", {"/": HOME})).status == "fail"


# llms-txt-links


async def test_llms_txt_links_passes(make_site) -> None:
    routes = {"/llms.txt": LLMS, "/docs": "Docs", "/pricing": "Pricing", "/api": "API"}
    assert (await run(make_site, "llms-txt-links", routes)).status == "pass"


async def test_llms_txt_links_warns_on_a_dead_link(make_site) -> None:
    routes = {"/llms.txt": LLMS, "/docs": "Docs", "/pricing": "Pricing"}
    outcome = await run(make_site, "llms-txt-links", routes)
    assert outcome.status == "warning"
    assert "https://example.com/api" in outcome.details


async def test_llms_txt_links_na_without_llms_txt(make_site) -> None:
    assert (await run(make_site, "llms-txt-links", {})).status == "na"


# agent-instructions


async def test_agent_instructions_passes(make_site) -> None:
    routes = {"/llms.txt": LLMS + "\n## When to use\n\nUse Example when you need widgets.\n"}
    assert (await run(make_site, "agent-instructions", routes)).status == "pass"


async def test_agent_instructions_fails_without_guidance(make_site) -> None:
    assert (await run(make_site, "agent-instructions", {"/llms.txt": LLMS})).status == "fail"


# content-in-html, the outline


async def test_content_in_html_warns_when_headings_skip_a_level(make_site) -> None:
    home = f"<html><body><h1>Example</h1><h3>Widgets</h3><p>{'Text. ' * 200}</p></body></html>"
    outcome = await run(make_site, "content-in-html", {"/": home})
    assert outcome.status == "warning"
    assert "h1 to h3" in outcome.details


# user-agents-allowed


async def test_user_agents_allowed_na_when_robots_is_a_page(make_site) -> None:
    routes = {"/robots.txt": "<html><body>The app</body></html>"}
    assert (await run(make_site, "user-agents-allowed", routes)).status == "na"


# developer-portal


async def test_developer_portal_passes_at_docs(make_site) -> None:
    routes = {"/": HOME, "/docs": "<html><body><h1>Documentation</h1></body></html>"}
    outcome = await run(make_site, "developer-portal", routes)
    assert outcome.status == "pass"
    assert outcome.evidence == ["https://example.com/docs"]


async def test_developer_portal_fails_without_one(make_site) -> None:
    assert (await run(make_site, "developer-portal", {"/": HOME})).status == "fail"


def test_developer_portal_is_for_developers() -> None:
    assert CATALOGUE["developer-portal"].audience == "developers"


# docs-reachable


async def test_docs_reachable_passes(make_site) -> None:
    home = "<html><body><a href='/reference'>Documentation</a></body></html>"
    routes = {"/": home, "/reference": HOME}
    assert (await run(make_site, "docs-reachable", routes)).status == "pass"


async def test_docs_reachable_warns_on_a_thin_page(make_site) -> None:
    routes = {"/": HOME, "/docs": "<html><body><div id='root'></div></body></html>"}
    assert (await run(make_site, "docs-reachable", routes)).status == "warning"


async def test_docs_reachable_fails_on_a_dead_link(make_site) -> None:
    home = "<html><body><a href='/developers/start'>Developers</a></body></html>"
    assert (await run(make_site, "docs-reachable", {"/": home})).status == "fail"


async def test_docs_reachable_na_without_a_developer_product(make_site) -> None:
    assert (await run(make_site, "docs-reachable", {"/": HOME})).status == "na"


# real-404


async def test_real_404_passes(make_site) -> None:
    assert (await run(make_site, "real-404", {"/": HOME})).status == "pass"


async def test_real_404_fails_on_a_soft_404(make_site) -> None:
    outcome = await run(make_site, "real-404", {"*": HOME})
    assert outcome.status == "fail"
    assert "soft 404" in outcome.details


async def test_real_404_warns_on_a_redirect(make_site) -> None:
    routes = {"/": HOME, MISSING_PATH: (302, {"location": "/"}, "")}
    assert (await run(make_site, "real-404", routes)).status == "warning"


# redirect-hygiene


async def test_redirect_hygiene_passes(make_site) -> None:
    routes = {"/": (301, {"location": "/en"}, ""), "/en": HOME}
    outcome = await run(make_site, "redirect-hygiene", routes)
    assert outcome.status == "pass"
    assert "1 redirect" in outcome.details


async def test_redirect_hygiene_fails_on_a_chain(make_site) -> None:
    routes = {
        "/": (301, {"location": "/a"}, ""),
        "/a": (302, {"location": "/b"}, ""),
        "/b": (302, {"location": "/c"}, ""),
        "/c": HOME,
    }
    assert (await run(make_site, "redirect-hygiene", routes)).status == "fail"


async def test_redirect_hygiene_fails_on_meta_refresh(make_site) -> None:
    home = '<html><head><meta http-equiv="refresh" content="0; url=/en"></head></html>'
    assert (await run(make_site, "redirect-hygiene", {"/": home})).status == "fail"


# https


async def test_https_passes(make_site) -> None:
    assert (await run(make_site, "https", {"/": HOME})).status == "pass"


async def test_https_fails_on_plain_http(make_site) -> None:
    outcome = await run(make_site, "https", {"/": HOME}, url="http://example.com")
    assert outcome.status == "fail"


async def test_https_na_on_localhost(make_site) -> None:
    outcome = await run(make_site, "https", {"/": HOME}, url="http://localhost:8000")
    assert outcome.status == "na"
