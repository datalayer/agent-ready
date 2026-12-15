# Copyright (c) 2025-2026 Datalayer, Inc.
#
# BSD 3-Clause License

"""Accessibility: can an agent read you?

Once an agent knows the site, it must get in and read it: no bot wall, the
content in the first HTML, a version written for it (llms.txt, markdown), and
honest status codes.
"""

from __future__ import annotations

import asyncio
import re
from typing import Any
from urllib.parse import urljoin, urlsplit

from agent_ready.probe import MISSING_PATH, USER_AGENTS, Page, Site
from agent_ready.registry import Outcome, check, failed, not_applicable, passed, warned

#: The agents sent to the homepage to see whether the door opens for them.
DOOR_AGENTS: tuple[str, ...] = (*USER_AGENTS, "GPTBot", "ClaudeBot")

BLOCKED_STATUSES = frozenset({401, 403, 429, 503})
CHALLENGE_MARKERS: tuple[str, ...] = (
    "cf-browser-verification",
    "challenge-platform",
    "vercel security checkpoint",
    "just a moment...",
    "access denied",
    "captcha",
)
#: A challenge page is small; a real page may mention these words in passing.
CHALLENGE_MAX_SIZE = 5000

#: A path no site serves, to see what a missing page answers.

_TEXT_ACCEPT = "text/plain,text/markdown,*/*;q=0.8"

_TRUST_PAGES: dict[str, re.Pattern[str]] = {
    "about": re.compile(
        r"about|a-propos|à propos|a propos|qui-sommes-nous|qui sommes-nous|over-ons|over ons"
        r"|ueber-uns|uber-uns|über uns|quienes-somos|quiénes somos|sobre-nosotros|sobre nosotros",
        re.IGNORECASE,
    ),
    "contact": re.compile(r"contact|kontakt|contacto", re.IGNORECASE),
    "privacy": re.compile(
        r"privacy|confidentialit|vie-privee|vie privée|vie privee|datenschutz|privacidad"
        r"|privacyverklaring|legal|mentions-legales|mentions légales",
        re.IGNORECASE,
    ),
}
_PRICING = re.compile(r"pricing|prices|plans|tarif|prix|preise|precios|prijzen", re.IGNORECASE)
_PRICE = re.compile(
    r"[$€£¥]\s?\d|\d[\d.,]*\s?[$€£¥]"
    r"|\b(?:USD|EUR|GBP|CHF|CAD|AUD|JPY|INR)\s?\d|\d[\d.,]*\s?(?:USD|EUR|GBP|CHF|CAD|AUD)\b"
    r"|\bfree\b|\bgratuit\b|\bgratis\b|\bkostenlos\b",
    re.IGNORECASE,
)
_DOCS_HREF = re.compile(
    r"(?:^|[/.\-_])(?:docs?|developers?|api|documentation|sdk|integrations)(?:[/.\-_?#]|$)",
    re.IGNORECASE,
)
_DOCS_TEXT = re.compile(
    r"\b(?:docs|documentation|developers?|api|sdk|integrations)\b", re.IGNORECASE
)
_MD_LINK = re.compile(r"\[[^\]\n]+\]\([^)\s]+[^)]*\)")


async def _home(site: Site) -> Page | None:
    """The homepage when it answers, else None (site-reachable says why)."""
    page = await site.home()
    return page if page.ok else None


def _blocked(page: Page) -> str:
    """Why the response turns an agent away, or an empty string when it does not."""
    if page.error:
        return page.error
    if page.headers.get("cf-mitigated", "").lower() == "challenge":
        return "a Cloudflare challenge"
    if page.headers.get("x-vercel-mitigated"):
        return "a Vercel challenge"
    if page.status in BLOCKED_STATUSES:
        return f"status {page.status}"
    if len(page.text) < CHALLENGE_MAX_SIZE:
        body = page.text.lower()
        marker = next((m for m in CHALLENGE_MARKERS if m in body), "")
        if marker:
            return f"a challenge page ({marker!r})"
    return ""


def _same_site(site: Site, url: str) -> bool:
    host = (urlsplit(url).hostname or "").removeprefix("www.")
    return host == site.domain or host.endswith("." + site.domain)


def _fetchable(site: Site, base: str, href: str) -> str:
    """The absolute address of a link worth fetching on the site, else ''."""
    if href.startswith(("mailto:", "tel:", "javascript:", "#")):
        return ""
    url = urljoin(base, href).split("#", 1)[0]
    if urlsplit(url).scheme not in ("http", "https") or not _same_site(site, url):
        return ""
    return url


def _links_matching(site: Site, home: Page, *patterns: re.Pattern[str]) -> list[str]:
    """The homepage's links to other pages of the site whose href or text matches."""
    base = home.final_url or home.url
    found: list[str] = []
    for anchor in home.document.anchors:
        if any(p.search(anchor.href) or p.search(anchor.text) for p in patterns):
            url = _fetchable(site, base, anchor.href)
            if url and url not in found and url.rstrip("/") != base.rstrip("/"):
                found.append(url)
    return found


def _text_of(page: Page) -> str:
    return page.document.text if page.is_html else page.text


async def _llms_txt(site: Site) -> Page | None:
    """llms.txt as text, at the root or under /.well-known, else None."""
    for path in ("/llms.txt", "/.well-known/llms.txt"):
        page = await site.get(path, accept=_TEXT_ACCEPT)
        if page.ok and not page.is_html:
            return page
    return None


def _has_offer(page: Page) -> bool:
    """Whether the page's JSON-LD declares an Offer or a price."""
    if not page.is_html:
        return False
    stack: list[Any] = list(page.document.json_ld)
    while stack:
        node = stack.pop()
        if isinstance(node, dict):
            kinds = node.get("@type")
            kinds = kinds if isinstance(kinds, list) else [kinds]
            if {"Offer", "AggregateOffer"} & {k for k in kinds if isinstance(k, str)}:
                return True
            if node.get("price") not in (None, "") or node.get("lowPrice") not in (None, ""):
                return True
            stack.extend(node.values())
        elif isinstance(node, list):
            stack.extend(node)
    return False


@check(
    id="site-reachable",
    layer="accessibility",
    name="Site reachable",
    points=1,
    tier="required",
    why="An agent that cannot load the homepage can do nothing else on the site.",
    fix="Make the homepage answer 200 to a plain HTTP client, with no login or script required.",
)
async def site_reachable(site: Site) -> Outcome:
    page = await site.home()
    if page.ok:
        return passed(f"The homepage answers {page.status}.", evidence=[page.url])
    challenge = _blocked(page) if not page.error else ""
    if challenge.startswith("a "):
        return failed(
            f"The homepage answers a plain request with {challenge} (status {page.status}): "
            "a client that runs no JavaScript, as most agents, does not get in from here.",
            evidence=[page.url],
        )
    reason = page.error or f"status {page.status}"
    return failed(f"The homepage does not answer ({reason}).", evidence=[page.url])


@check(
    id="bot-detection",
    layer="accessibility",
    name="Not blocked by bot detection",
    points=2,
    tier="required",
    why="A bot wall that stops AI agents hides the whole site from the people who sent them.",
    fix=(
        "Allow the verified AI agents (ChatGPT-User, Claude-User, Perplexity-User, GPTBot, "
        "ClaudeBot) in the bot protection settings of your CDN or firewall."
    ),
)
async def bot_detection(site: Site) -> Outcome:
    home = await site.home()
    if not home.ok:
        return not_applicable("The homepage does not answer even a plain visitor.")
    pages = await asyncio.gather(*(site.get(site.url, agent=agent) for agent in DOOR_AGENTS))
    reasons = [(agent, _blocked(page)) for agent, page in zip(DOOR_AGENTS, pages, strict=False)]
    blocked = [f"{agent} ({reason})" for agent, reason in reasons if reason]
    evidence = [home.url]
    if not blocked:
        return passed(
            f"All {len(DOOR_AGENTS)} AI agents tried get the homepage.", evidence=evidence
        )
    if len(blocked) == len(DOOR_AGENTS):
        return failed(
            f"Every AI agent tried is turned away: {', '.join(blocked)}.", evidence=evidence
        )
    return warned(
        f"Some AI agents are turned away: {', '.join(blocked)}.",
        fraction=1 - len(blocked) / len(DOOR_AGENTS),
        evidence=evidence,
    )


@check(
    id="user-agents-allowed",
    layer="accessibility",
    name="User-initiated agents allowed",
    points=1,
    tier="required",
    why="ChatGPT-User, Claude-User and Perplexity-User fetch a page because a person asked.",
    fix=(
        "Remove the robots.txt Disallow rules on / that apply to ChatGPT-User, Claude-User "
        "or Perplexity-User."
    ),
    spec="https://www.rfc-editor.org/rfc/rfc9309",
)
async def user_agents_allowed(site: Site) -> Outcome:
    robots = await site.robots()
    evidence = [site.absolute("/robots.txt")]
    if not robots.found:
        page = await site.get("/robots.txt", accept="text/plain,*/*;q=0.8")
        if page.status == 200 and page.is_html:
            return not_applicable("/robots.txt answers an HTML page: it states no rule to read.")
        return passed(
            "There is no /robots.txt: nothing forbids user-initiated agents.", evidence=evidence
        )
    blocked = [agent for agent in USER_AGENTS if not robots.allows(agent, "/")]
    if not blocked:
        return passed("/robots.txt lets every user-initiated agent in.", evidence=evidence)
    if len(blocked) == len(USER_AGENTS):
        return failed(f"/robots.txt blocks {', '.join(blocked)} on /.", evidence=evidence)
    return warned(
        f"/robots.txt blocks {', '.join(blocked)} on /.",
        fraction=1 - len(blocked) / len(USER_AGENTS),
        evidence=evidence,
    )


def _heading_skip(headings: list[tuple[int, str]]) -> str:
    """The first place the heading levels skip one going down (`h1 to h3`), or ""."""
    previous = 0
    for level, _ in headings:
        if previous and level > previous + 1:
            return f"h{previous} to h{level}"
        previous = level
    return ""


@check(
    id="content-in-html",
    layer="accessibility",
    name="Content in the first HTML",
    points=5,
    tier="required",
    why="Most agents never run JavaScript: they read only the HTML the server sends.",
    fix=(
        "Render the homepage on the server (SSR or static generation) so the first HTML holds "
        "an <h1> and the page's main text."
    ),
)
async def content_in_html(site: Site) -> Outcome:
    home = await _home(site)
    if home is None:
        return not_applicable("The homepage could not be read.")
    document = home.document
    has_h1 = bool(document.h1)
    size = len(document.text)
    has_text = size >= 500
    if has_h1 and has_text:
        skip = _heading_skip(document.headings)
        if skip:
            return warned(
                f"The first HTML has an <h1> and {size} characters of text, but its headings "
                f"skip from {skip}: the outline an agent reads is broken.",
                fraction=0.67,
                fix="Order the headings without skipping a level: h1, then h2, then h3.",
                evidence=[home.url],
            )
        return passed(
            f"The first HTML has an <h1> and {size} characters of text.", evidence=[home.url]
        )
    if has_h1 or has_text:
        missing = "no <h1>" if not has_h1 else f"only {size} characters of text"
        return warned(f"The first HTML has {missing}.", evidence=[home.url])
    return failed(
        f"The first HTML has no <h1> and only {size} characters of text: the page is likely "
        "built by JavaScript, which agents do not run.",
        evidence=[home.url],
    )


@check(
    id="content-efficiency",
    layer="accessibility",
    name="Content-to-markup ratio",
    points=1,
    bonus=True,
    tier="recommended",
    why="Agents pay for every token they read, and markup is tokens with no content in them.",
    fix=(
        "Trim the homepage's markup: move inline styles and scripts to files, drop unused "
        "wrappers and large inline SVGs, so the text is at least 5% of the HTML."
    ),
)
async def content_efficiency(site: Site) -> Outcome:
    home = await _home(site)
    if home is None:
        return not_applicable("The homepage could not be read.")
    size = len(home.text.encode())
    if size < 1000:
        return not_applicable("The homepage HTML is under 1000 bytes.")
    ratio = len(home.document.text.encode()) / size
    details = f"Text is {ratio:.1%} of the homepage's {size} bytes of HTML."
    if ratio >= 0.05:
        return passed(details, evidence=[home.url])
    if ratio >= 0.02:
        return warned(details, evidence=[home.url])
    return failed(details, evidence=[home.url])


@check(
    id="page-size",
    layer="accessibility",
    name="Page fits an agent's context",
    points=1,
    tier="recommended",
    why="A page larger than an agent's context window is cut off or skipped.",
    fix="Keep the homepage HTML under 400 000 characters, about 100 000 tokens.",
)
async def page_size(site: Site) -> Outcome:
    home = await _home(site)
    if home is None:
        return not_applicable("The homepage could not be read.")
    size = len(home.text)
    details = f"The homepage HTML is {size} characters, about {size // 4} tokens."
    if size < 400_000:
        return passed(details, evidence=[home.url])
    if size <= 1_000_000:
        return warned(details, evidence=[home.url])
    return failed(details, evidence=[home.url])


@check(
    id="llms-txt",
    layer="accessibility",
    name="llms.txt",
    points=1,
    tier="required",
    why="llms.txt gives an agent a short, clean map of the site's most useful content.",
    fix=(
        "Publish /llms.txt as plain text: a # title, a one-paragraph summary and markdown "
        "links to your key pages."
    ),
    spec="https://llmstxt.org",
    agent_server=True,
)
async def llms_txt(site: Site) -> Outcome:
    page = await _llms_txt(site)
    if page is None:
        root = await site.get("/llms.txt", accept=_TEXT_ACCEPT)
        evidence = [root.url, site.absolute("/.well-known/llms.txt")]
        if root.ok and root.is_html:
            return failed(
                "/llms.txt answers with an HTML page, not a text file.", evidence=evidence
            )
        return failed("No /llms.txt (nor /.well-known/llms.txt).", evidence=evidence)
    size = len(page.text.strip())
    if size < 100:
        return warned(
            f"{page.url} has only {size} characters: too little to guide an agent.",
            evidence=[page.url],
        )
    return passed(f"{page.url} has {size} characters.", evidence=[page.url])


@check(
    id="llms-txt-format",
    layer="accessibility",
    name="llms.txt format",
    points=2,
    tier="recommended",
    why="A well-formed llms.txt is read by agents as a list of links, not as a blob of text.",
    fix=(
        "Start llms.txt with a `# Title` line, list at least three key pages as markdown "
        "links `[Name](url)`, and keep it under 30 000 characters."
    ),
    spec="https://llmstxt.org",
)
async def llms_txt_format(site: Site) -> Outcome:
    page = await _llms_txt(site)
    if page is None:
        return failed(
            "The site has no llms.txt to format.",
            fix="Publish /llms.txt first: a `# Title` line, a summary and markdown links.",
            evidence=[site.absolute("/llms.txt")],
        )
    text = page.text.lstrip("﻿").lstrip()
    links = len(_MD_LINK.findall(text))
    rules = {
        "starts with a # heading": text.startswith("# "),
        f"has at least 3 markdown links ({links} found)": links >= 3,
        f"stays under 30 000 characters ({len(text)})": len(text) < 30_000,
    }
    met = [rule for rule, ok in rules.items() if ok]
    unmet = [rule for rule, ok in rules.items() if not ok]
    if not unmet:
        return passed(f"{page.url} {', '.join(met)}.", evidence=[page.url])
    details = f"{page.url} does not meet: {'; '.join(unmet)}."
    if met:
        return warned(details, fraction=len(met) / len(rules), evidence=[page.url])
    return failed(details, evidence=[page.url])


@check(
    id="llms-full-txt",
    layer="accessibility",
    name="llms-full.txt",
    points=1,
    bonus=True,
    tier="recommended",
    why="llms-full.txt hands an agent the whole documentation in one fetch.",
    fix="Publish /llms-full.txt: the full text of your documentation as one markdown file.",
    spec="https://llmstxt.org",
)
async def llms_full_txt(site: Site) -> Outcome:
    page = await site.get("/llms-full.txt", accept=_TEXT_ACCEPT)
    if page.ok and not page.is_html:
        return passed(f"/llms-full.txt has {len(page.text)} characters.", evidence=[page.url])
    return failed("No /llms-full.txt as text.", evidence=[page.url])


@check(
    id="markdown-negotiation",
    layer="accessibility",
    name="Markdown on request",
    points=1,
    bonus=True,
    tier="recommended",
    why="Markdown costs an agent far fewer tokens than the same page in HTML.",
    fix=(
        "Answer `Accept: text/markdown` requests with a markdown version of the page "
        "(Content-Type: text/markdown), or serve it at /index.md."
    ),
)
async def markdown_negotiation(site: Site) -> Outcome:
    asked = await site.get(site.url, accept="text/markdown")
    if asked.ok and asked.content_type == "text/markdown":
        return passed(
            "The homepage answers markdown when asked for text/markdown.", evidence=[asked.url]
        )
    index = await site.get("/index.md", accept="text/markdown,text/plain;q=0.9")
    if index.ok and (index.content_type == "text/markdown" or not index.is_html):
        return passed("/index.md serves the homepage as markdown.", evidence=[index.url])
    return failed(
        "The homepage answers HTML even when asked for markdown, and /index.md does not answer.",
        evidence=[asked.url, index.url],
    )


@check(
    id="markdown-alternate",
    layer="accessibility",
    name="Markdown alternate link",
    points=1,
    bonus=True,
    tier="recommended",
    why="An alternate link tells an agent where the markdown version of the page is.",
    fix='Add <link rel="alternate" type="text/markdown" href="/index.md"> to the <head>.',
)
async def markdown_alternate(site: Site) -> Outcome:
    home = await _home(site)
    if home is None:
        return not_applicable("The homepage could not be read.")
    for link in home.document.links_with_rel("alternate"):
        if link.type.lower() == "text/markdown":
            return passed(
                f"The homepage links its markdown version at {link.href}.", evidence=[home.url]
            )
    return failed("The homepage has no markdown alternate link.", evidence=[home.url])


_PAGE_PATH = re.compile(r"/[^/.?#]+/?$")


@check(
    id="markdown-url-fallback",
    layer="accessibility",
    name="Markdown at the page's address plus .md",
    points=2,
    tier="emerging",
    why="An agent that cannot send an Accept header still gets a page as markdown by adding "
    ".md to its address.",
    fix="Serve each page as markdown at its address followed by .md (/pricing.md for /pricing), "
    "as text/markdown.",
)
async def markdown_url_fallback(site: Site) -> Outcome:
    home = await _home(site)
    if home is None:
        return not_applicable("The homepage could not be read.")
    base = home.final_url or home.url
    inner = [
        url
        for url in (_fetchable(site, base, anchor.href) for anchor in home.document.anchors)
        if url and "?" not in url and _PAGE_PATH.search(urlsplit(url).path)
    ]
    if not inner:
        return not_applicable("The homepage links to no other page of the site.")
    address = inner[0].rstrip("/") + ".md"
    page = await site.get(address, accept="text/markdown,text/plain;q=0.9")
    if page.ok and not page.is_html and page.text.strip():
        return passed(f"{address} serves the page as markdown.", evidence=[page.url])
    return failed(
        f"{address} does not answer markdown (the page is {inner[0]}).", evidence=[address]
    )


@check(
    id="pricing-md",
    layer="accessibility",
    name="pricing.md",
    points=2,
    tier="emerging",
    why="A pricing.md gives an agent comparing offers your plans and prices in one small file.",
    fix="Publish /pricing.md as text/markdown: each plan, its price and currency, and what it "
    "includes.",
)
async def pricing_md(site: Site) -> Outcome:
    page = await site.get("/pricing.md", accept="text/markdown,text/plain;q=0.9")
    if not page.ok or page.is_html:
        return failed("No /pricing.md in markdown.", evidence=[page.url])
    if _PRICE.search(page.text):
        return passed("/pricing.md names what the offer costs.", evidence=[page.url])
    return warned(
        "/pricing.md answers, but names no price.",
        fix="Write each plan's price and currency in /pricing.md, or that it is free.",
        evidence=[page.url],
    )


@check(
    id="trust-pages",
    layer="accessibility",
    name="About, contact and privacy pages",
    points=1,
    tier="required",
    why="Agents check who runs a site and how to reach them before they trust or recommend it.",
    fix=(
        "Publish about, contact and privacy pages and link them from the homepage, for "
        "example in the footer."
    ),
)
async def trust_pages(site: Site) -> Outcome:
    home = await _home(site)
    if home is None:
        return not_applicable("The homepage could not be read.")
    found: list[str] = []
    missing: list[str] = []
    evidence = [home.url]
    for kind, pattern in _TRUST_PAGES.items():
        # The first link of the kind, then the usual path: two requests at most.
        tried = [*_links_matching(site, home, pattern)[:1], site.absolute(f"/{kind}")]
        page = await site.first(list(dict.fromkeys(tried)))
        if page is None:
            missing.append(kind)
        else:
            found.append(kind)
            evidence.append(page.url)
    if not missing:
        return passed("About, contact and privacy pages are all reachable.", evidence=evidence)
    details = f"Reachable: {', '.join(found) or 'none'}. Not found: {', '.join(missing)}."
    if found:
        return warned(details, fraction=len(found) / len(_TRUST_PAGES), evidence=evidence)
    return failed(details, evidence=evidence)


@check(
    id="pricing-readable",
    layer="accessibility",
    name="Pricing an agent can read",
    points=3,
    tier="recommended",
    why="An agent comparing offers for a person skips a site whose prices it cannot read.",
    fix=(
        "Write the prices in the pricing page's HTML as text (amount and currency), and add "
        "schema.org Offer markup with price and priceCurrency."
    ),
    spec="https://schema.org/Offer",
)
async def pricing_readable(site: Site) -> Outcome:
    home = await _home(site)
    if home is None:
        return not_applicable("The homepage could not be read.")
    if _has_offer(home):
        return passed("The homepage's JSON-LD carries an Offer with a price.", evidence=[home.url])
    linked = _links_matching(site, home, _PRICING)[:2]
    paths = [site.absolute("/pricing"), site.absolute("/pricing.md")]
    pages = [await site.get(address) for address in dict.fromkeys([*linked, *paths])]
    reached = [page for page in pages if page.ok]
    if not linked and not reached:
        return failed(
            "No pricing page and no price found: the homepage links to none, and /pricing "
            "does not answer.",
            fix="Publish what your offer costs, or that it is free, on a /pricing page written "
            "as text, with schema.org Offer markup.",
            evidence=[home.url],
        )
    for page in reached:
        if _has_offer(page):
            return passed(f"{page.url} carries a schema.org Offer.", evidence=[page.url])
        if _PRICE.search(_text_of(page)):
            return passed(f"{page.url} names a price in its first HTML.", evidence=[page.url])
    if not reached:
        return failed(
            "The homepage links to a pricing page that does not answer.",
            evidence=[home.url, *linked],
        )
    return failed(
        f"{reached[0].url} names no price in its first HTML: prices may be loaded by "
        "JavaScript or missing.",
        evidence=[page.url for page in reached],
    )


@check(
    id="docs-reachable",
    layer="accessibility",
    name="Documentation reachable",
    points=4,
    audience="developers",
    tier="recommended",
    why="Agents that build with a product read its documentation first, and only what loads.",
    fix=(
        "Serve the documentation at /docs (or link it from the homepage) as server-rendered "
        "HTML or markdown that answers 200 without JavaScript."
    ),
)
async def docs_reachable(site: Site) -> Outcome:
    home = await _home(site)
    if home is None:
        return not_applicable("The homepage could not be read.")
    linked = _links_matching(site, home, _DOCS_HREF, _DOCS_TEXT)[:2]
    paths = ["/docs", "/developers", "/api", "/documentation"]
    candidates = dict.fromkeys([*linked, *(site.absolute(path) for path in paths)])
    pages = [await site.get(address) for address in candidates]
    reached = [page for page in pages if page.ok]
    if not linked and not reached:
        return not_applicable("Nothing on the homepage points to a developer product.")
    for page in reached:
        size = len(_text_of(page))
        if size >= 500:
            return passed(
                f"{page.url} answers with {size} characters of documentation.",
                evidence=[page.url],
            )
    if reached:
        return warned(
            f"{reached[0].url} answers, but with under 500 characters of text in its first HTML.",
            evidence=[page.url for page in reached[:3]],
        )
    return failed(
        "The homepage links to documentation that does not answer.",
        evidence=[home.url, *linked],
    )


_MARKDOWN_LINK = re.compile(r"\]\((https?://[^)\s]+|/[^)\s]*)\)")
LLMS_LINKS_PROBED = 5


@check(
    id="llms-txt-links",
    layer="accessibility",
    name="llms.txt links resolve",
    points=2,
    tier="recommended",
    why="An agent follows the links of llms.txt: a dead one sends it nowhere, with your word "
    "that something is there.",
    fix="Remove or repair the links of /llms.txt that do not answer 200.",
    spec="https://llmstxt.org",
)
async def llms_txt_links(site: Site) -> Outcome:
    page = await _llms_txt(site)
    if page is None:
        return not_applicable("The site has no llms.txt: no link to follow.")
    links = list(dict.fromkeys(_MARKDOWN_LINK.findall(page.text)))[:LLMS_LINKS_PROBED]
    if not links:
        return not_applicable("llms.txt has no link to follow.")
    addresses = [urljoin(page.url, link) for link in links]
    pages = await asyncio.gather(*(site.get(address, accept=_TEXT_ACCEPT) for address in addresses))
    dead = [address for address, answer in zip(addresses, pages, strict=True) if not answer.ok]
    if not dead:
        return passed(
            f"All {len(addresses)} links followed from llms.txt answer.", evidence=[page.url]
        )
    details = (
        f"{len(dead)} of {len(addresses)} links followed from llms.txt do not answer: {dead[0]}"
    )
    if len(dead) < len(addresses):
        return warned(details + ".", evidence=dead[:3])
    return failed(details + ".", evidence=dead[:3])


_WHEN_TO_USE = re.compile(
    r"when to use|when not to use|use (this|it|the \w+) (when|for|to)\b|use cases?\b",
    re.IGNORECASE,
)
INSTRUCTION_PATHS = ["/AGENTS.md", "/agents.md", "/llms.txt", "/.well-known/llms.txt"]


@check(
    id="agent-instructions",
    layer="accessibility",
    name="Instructions for agents",
    points=1,
    tier="recommended",
    why="An agent chooses a product when it is told when the product is the right one: "
    "what it is for, and what it is not for.",
    fix="Say when to use your product, and when not to, in /llms.txt or /AGENTS.md, under a "
    "`## When to use` heading.",
)
async def agent_instructions(site: Site) -> Outcome:
    pages = await asyncio.gather(
        *(site.get(path, accept=_TEXT_ACCEPT) for path in INSTRUCTION_PATHS)
    )
    for page in pages:
        if page.ok and not page.is_html and _WHEN_TO_USE.search(page.text):
            return passed(f"{page.url} says when to use the product.", evidence=[page.url])
    home = await _home(site)
    if home is not None and re.search(r"when to use", home.document.text, re.IGNORECASE):
        return warned(
            "The homepage says when to use the product, but no file written for agents "
            "(/llms.txt, /AGENTS.md) does.",
            fraction=0.67,
            evidence=[home.url],
        )
    return failed(
        "No file written for agents says when to use the product: "
        f"{', '.join(INSTRUCTION_PATHS[:3])}.",
        evidence=[site.absolute(path) for path in INSTRUCTION_PATHS[:3]],
    )


@check(
    id="developer-portal",
    layer="accessibility",
    name="Developer portal",
    points=5,
    audience="developers",
    why="A developer portal is where an agent starts when it builds with a product: one place "
    "for the documentation, the API and the keys.",
    fix="Serve a developer portal at /docs or /developers, linked from the homepage, that "
    "answers 200 without JavaScript.",
)
async def developer_portal(site: Site) -> Outcome:
    home = await _home(site)
    if home is None:
        return not_applicable("The homepage could not be read.")
    linked = _links_matching(site, home, _DOCS_HREF, _DOCS_TEXT)[:2]
    paths = ["/docs", "/developers", "/developer", "/api", "/documentation"]
    candidates = dict.fromkeys([*linked, *(site.absolute(path) for path in paths)])
    pages = [await site.get(address) for address in candidates]
    reached = next((page for page in pages if page.ok), None)
    if reached:
        return passed(f"A developer portal answers at {reached.url}.", evidence=[reached.url])
    return failed(
        "No developer portal: the homepage links to none that answers, and /docs, "
        "/developers and /api do not answer.",
        evidence=[home.url, *linked],
    )


@check(
    id="real-404",
    layer="usability",
    name="Real status codes",
    points=1,
    tier="required",
    why="An agent trusts the status code: a missing page answering 200 reads as real content.",
    fix=(
        "Answer 404 (or 410) for pages that do not exist, including in the single-page app's "
        "catch-all route, instead of 200 or a redirect to the homepage."
    ),
    spec="https://www.rfc-editor.org/rfc/rfc9110#name-404-not-found",
)
async def real_404(site: Site) -> Outcome:
    page = await site.get(MISSING_PATH)
    evidence = [page.url]
    if page.status in (404, 410):
        return passed(f"A made-up path answers {page.status}.", evidence=evidence)
    if page.error:
        return failed(f"A made-up path does not answer ({page.error}).", evidence=evidence)
    if page.ok and page.redirects:
        return warned(
            f"A made-up path redirects to {page.final_url}, which answers {page.status}.",
            evidence=evidence,
        )
    if page.ok:
        return failed(
            f"A made-up path answers {page.status} (a soft 404): an agent reads that as a "
            "successful fetch.",
            evidence=evidence,
        )
    if 400 <= page.status < 500:
        return warned(f"A made-up path answers {page.status}, not 404.", evidence=evidence)
    return failed(f"A made-up path answers {page.status}, not 404.", evidence=evidence)


@check(
    id="redirect-hygiene",
    layer="accessibility",
    name="Clean redirects",
    points=1,
    tier="recommended",
    why="Each redirect costs an agent a round trip, and some agents give up on meta refreshes.",
    fix=(
        "Serve the homepage in at most two redirects, with HTTP redirects (301 or 308) rather "
        'than <meta http-equiv="refresh">.'
    ),
)
async def redirect_hygiene(site: Site) -> Outcome:
    home = await _home(site)
    if home is None:
        return not_applicable("The homepage could not be read.")
    hops = len(home.redirects)
    problems = []
    if hops > 2:
        problems.append(f"{hops} redirects")
    if "refresh" in home.document.http_equiv:
        problems.append('a <meta http-equiv="refresh">')
    if problems:
        return failed(f"Reaching the homepage takes {' and '.join(problems)}.", evidence=[home.url])
    return passed(f"The homepage is reached in {hops} redirect(s).", evidence=[home.url])


@check(
    id="https",
    layer="accessibility",
    name="HTTPS",
    points=1,
    tier="required",
    why="Agents and the people behind them should not send or read data over plain HTTP.",
    fix="Serve the site over HTTPS and redirect every http:// request to https://.",
)
async def https(site: Site) -> Outcome:
    host = urlsplit(site.url).hostname or ""
    if host in ("localhost", "127.0.0.1"):
        return not_applicable("The target is a local address.")
    home = await site.home()
    final = home.final_url or site.url
    if urlsplit(final).scheme == "https":
        return passed(f"The site is served over HTTPS ({final}).", evidence=[final])
    return failed(f"The site ends on {final}, over plain HTTP.", evidence=[final])
