# Copyright (c) 2025-2026 Datalayer, Inc.
#
# BSD 3-Clause License

"""Discovery: can an agent find you?

An agent learns a site exists, and what it offers, from robots.txt, sitemaps,
catalogs under /.well-known, structured data and the page's own metadata.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from typing import Any

from agent_ready.packages import brand_entity, brand_packages
from agent_ready.probe import SEARCH_BOTS, Page, Site
from agent_ready.registry import Outcome, check, failed, not_applicable, passed, warned

#: AI bots a robots.txt can name, by the vendors' published names.
AI_BOTS: tuple[str, ...] = (
    "GPTBot",
    "OAI-SearchBot",
    "ChatGPT-User",
    "ClaudeBot",
    "Claude-User",
    "Claude-SearchBot",
    "anthropic-ai",
    "PerplexityBot",
    "Perplexity-User",
    "Google-Extended",
    "Applebot-Extended",
    "CCBot",
    "Bytespider",
    "Meta-ExternalAgent",
    "Amazonbot",
    "cohere-ai",
    "MistralAI-User",
)

#: schema.org types that tell an agent who is behind a site and what it offers.
ENTITY_TYPES: tuple[str, ...] = (
    "Organization",
    "Product",
    "SoftwareApplication",
    "WebSite",
    "LocalBusiness",
    "Service",
)

#: Link relations that point an agent at a description of the site or its API.
DISCOVERY_RELS: tuple[str, ...] = (
    "api-catalog",
    "service-desc",
    "service-doc",
    "describedby",
    "alternate",
)

_ROBOTS_ACCEPT = "text/plain,*/*;q=0.8"
_JSON_ACCEPT = "application/json,*/*;q=0.8"
_REL = re.compile(r'rel\s*=\s*(?:"([^"]*)"|([^\s;,]+))', re.IGNORECASE)


async def _home(site: Site) -> Page | None:
    """The homepage when it answers, else None (site-reachable says why)."""
    page = await site.home()
    return page if page.ok else None


def _link_rels(header: str) -> set[str]:
    """Every relation an RFC 8288 `Link` header names, lowercased."""
    rels: set[str] = set()
    for quoted, bare in _REL.findall(header):
        rels.update((quoted or bare).lower().split())
    return rels


async def _json_at(site: Site, paths: list[str]) -> tuple[Page | None, Any]:
    """The first of the paths answering JSON, with the JSON; else (None, None)."""
    for path in paths:
        page = await site.get(path, accept=_JSON_ACCEPT)
        data = page.json()
        if data is not None:
            return page, data
    return None, None


def _entries(data: Any) -> list[Any]:
    if isinstance(data, dict) and isinstance(data.get("entries"), list):
        return data["entries"]
    return []


def _local(tag: str) -> str:
    """An XML tag without its namespace."""
    return tag.rsplit("}", 1)[-1]


async def _sitemap(site: Site) -> tuple[Page | None, list[ET.Element], str]:
    """The sitemap, its <url> or <sitemap> entries, and what went wrong if none."""
    robots = await site.robots()
    candidates = [*robots.sitemaps[:2], "/sitemap.xml"]
    problem = "No sitemap named in robots.txt, and /sitemap.xml does not answer."
    for address in dict.fromkeys(candidates):
        page = await site.get(address, accept="application/xml,text/xml,*/*;q=0.8")
        if not page.ok:
            continue
        if "<!entity" in page.text[:2000].lower():
            problem = f"{page.url} declares XML entities: it was not read."
            continue
        try:
            # Entity declarations are refused above, so no expansion attack gets here.
            root = ET.fromstring(page.text.lstrip().encode())  # noqa: S314
        except ET.ParseError:
            problem = f"{page.url} answers, but is not valid XML."
            continue
        entries = [node for node in root.iter() if _local(node.tag) in ("url", "sitemap")]
        if entries:
            return page, entries, ""
        problem = f"{page.url} is XML, but lists no <url> or <sitemap> entries."
    return None, [], problem


def _walk(node: Any) -> list[dict[str, Any]]:
    """Every dictionary of a JSON-LD tree."""
    found: list[dict[str, Any]] = []
    if isinstance(node, dict):
        found.append(node)
        for value in node.values():
            found.extend(_walk(value))
    elif isinstance(node, list):
        for item in node:
            found.extend(_walk(item))
    return found


@check(
    id="robots-txt",
    layer="accessibility",
    name="robots.txt",
    points=1,
    bonus=True,
    tier="required",
    why="Every crawler and agent reads robots.txt first to learn what it may fetch.",
    fix="Serve /robots.txt as text/plain with at least one User-agent group and its rules.",
    spec="https://www.rfc-editor.org/rfc/rfc9309",
    agent_server=True,
)
async def robots_txt(site: Site) -> Outcome:
    page = await site.get("/robots.txt", accept=_ROBOTS_ACCEPT)
    if not page.ok:
        reason = page.error or f"status {page.status}"
        return failed(f"/robots.txt does not answer ({reason}).", evidence=[page.url])
    if page.is_html:
        return failed(
            "/robots.txt answers with an HTML page, not a robots file.", evidence=[page.url]
        )
    robots = await site.robots()
    if not robots.groups:
        return failed("/robots.txt exists but has no User-agent group.", evidence=[page.url])
    return passed(f"/robots.txt has {len(robots.groups)} User-agent group(s).", evidence=[page.url])


@check(
    id="robots-ai-policy",
    layer="discovery",
    name="AI crawler policy",
    points=1,
    tier="required",
    why="AI search crawlers build the index assistants answer from: a robots.txt that "
    "turns them away keeps the site out of those answers.",
    fix=(
        "Let OAI-SearchBot, Claude-SearchBot and PerplexityBot in: remove the Disallow rules "
        "on / that apply to them, and name them in their own User-agent groups."
    ),
)
async def robots_ai_policy(site: Site) -> Outcome:
    robots = await site.robots()
    evidence = [site.absolute("/robots.txt")]
    if not robots.found:
        page = await site.get("/robots.txt", accept="text/plain,*/*;q=0.8")
        if page.status == 200 and page.is_html:
            return warned(
                "/robots.txt answers an HTML page instead of rules: crawlers find no rule in "
                "it and read the whole site, so the AI crawler policy is not stated.",
                fix="Serve /robots.txt as plain text.",
                evidence=evidence,
            )
        return passed(
            "There is no /robots.txt: AI search crawlers are allowed by default.",
            evidence=evidence,
        )
    blocked = [bot for bot in SEARCH_BOTS if not robots.allows(bot, "/")]
    if len(blocked) == len(SEARCH_BOTS):
        return failed(f"/robots.txt blocks {', '.join(blocked)} on /.", evidence=evidence)
    if blocked:
        return warned(
            f"/robots.txt blocks {', '.join(blocked)} on /.",
            fraction=1 - len(blocked) / len(SEARCH_BOTS),
            evidence=evidence,
        )
    named = [bot for bot in AI_BOTS if robots.names(bot)]
    signals = robots.extras.get("content-signal", [])
    said = "It names no AI bot: they fall under the generic rules."
    if named:
        said = f"It names {', '.join(named)}."
    elif signals:
        said = f"It has a Content-Signal line ({signals[0]})."
    return passed(
        f"/robots.txt lets the AI search crawlers ({', '.join(SEARCH_BOTS)}) in. {said}",
        evidence=evidence,
    )


_NOINDEX = re.compile(r"\bnoindex\b", re.IGNORECASE)


def _noindex(page: Page) -> str:
    """Where a page asks not to be indexed, or ""."""
    header = page.headers.get("x-robots-tag", "")
    if _NOINDEX.search(header):
        return "X-Robots-Tag header"
    for name in ("robots", "googlebot", "bingbot"):
        if _NOINDEX.search(page.document.meta.get(name, "")):
            return f"{name} meta tag"
    return ""


@check(
    id="search-bots-allowed",
    layer="discovery",
    name="AI search bots allowed",
    points=1,
    tier="required",
    why="AI search bots index the pages that assistants cite; a blocked site is never cited.",
    fix=(
        "Remove the Disallow rules that block OAI-SearchBot, Claude-SearchBot and PerplexityBot "
        "on / in robots.txt."
    ),
)
async def search_bots_allowed(site: Site) -> Outcome:
    robots = await site.robots()
    evidence = [site.absolute("/robots.txt")]
    home = await _home(site)
    hidden = _noindex(home) if home else ""
    if hidden:
        return failed(
            f"The homepage asks not to be indexed ({hidden}): search, AI search included, "
            "leaves it out.",
            fix="Remove the noindex from the homepage's robots meta tag and X-Robots-Tag header.",
            evidence=[home.url] if home else evidence,
        )
    if not robots.found:
        return passed("There is no /robots.txt: nothing blocks AI search bots.", evidence=evidence)
    blocked = [bot for bot in SEARCH_BOTS if not robots.allows(bot, "/")]
    if not blocked:
        return passed("/robots.txt lets every AI search bot in.", evidence=evidence)
    if len(blocked) == len(SEARCH_BOTS):
        return failed(f"/robots.txt blocks {', '.join(blocked)} on /.", evidence=evidence)
    return warned(
        f"/robots.txt blocks {', '.join(blocked)} on /.",
        fraction=1 - len(blocked) / len(SEARCH_BOTS),
        evidence=evidence,
    )


@check(
    id="sitemap",
    layer="accessibility",
    name="Sitemap",
    points=1,
    tier="required",
    why="A sitemap hands an agent the full list of pages instead of leaving it to guess.",
    fix=(
        "Publish /sitemap.xml listing every public page in <url> entries, and name it in "
        "robots.txt with a Sitemap: line."
    ),
    spec="https://www.sitemaps.org/protocol.html",
)
async def sitemap(site: Site) -> Outcome:
    page, entries, problem = await _sitemap(site)
    if page is None:
        return failed(problem, evidence=[site.absolute("/sitemap.xml")])
    return passed(f"{page.url} lists {len(entries)} entries.", evidence=[page.url])


@check(
    id="sitemap-lastmod",
    layer="accessibility",
    name="Sitemap freshness",
    points=1,
    bonus=True,
    tier="recommended",
    why="Dates in the sitemap let an agent fetch only what changed since its last visit.",
    fix="Add a <lastmod> date to each entry of the sitemap, set when the page last changed.",
    spec="https://www.sitemaps.org/protocol.html",
)
async def sitemap_lastmod(site: Site) -> Outcome:
    page, entries, _ = await _sitemap(site)
    if page is None:
        return not_applicable("The site has no sitemap.")
    dated = sum(1 for entry in entries if any(_local(c.tag) == "lastmod" for c in entry))
    details = f"{dated} of {len(entries)} entries of {page.url} carry <lastmod>."
    if dated * 2 >= len(entries):
        return passed(details, evidence=[page.url])
    return failed(details, evidence=[page.url])


@check(
    id="ai-catalog",
    layer="discovery",
    name="AI catalog",
    points=1,
    bonus=True,
    tier="recommended",
    why="An AI catalog lists, in one file, what an agent can do with the site and where.",
    fix=(
        "Publish /.well-known/ai-catalog.json: a JSON object with an `entries` list naming "
        "your agent-facing resources (llms.txt, APIs, MCP servers, agents)."
    ),
)
async def ai_catalog(site: Site) -> Outcome:
    page = await site.get("/.well-known/ai-catalog.json", accept=_JSON_ACCEPT)
    if not page.ok:
        return failed("/.well-known/ai-catalog.json does not answer.", evidence=[page.url])
    entries = _entries(page.json())
    if not entries:
        return failed(
            "/.well-known/ai-catalog.json is not JSON with a non-empty `entries` list.",
            evidence=[page.url],
        )
    return passed(
        f"/.well-known/ai-catalog.json lists {len(entries)} entries.", evidence=[page.url]
    )


@check(
    id="ard",
    layer="discovery",
    name="ARD (Agentic Resource Discovery)",
    points=1,
    tier="recommended",
    why="ARD is an emerging well-known file where agents look up a site's agentic resources.",
    fix="Publish /.well-known/ard.json: a JSON object with an `entries` list of your resources.",
)
async def ard(site: Site) -> Outcome:
    page = await site.get("/.well-known/ard.json", accept=_JSON_ACCEPT)
    if not page.ok:
        return failed("/.well-known/ard.json does not answer.", evidence=[page.url])
    entries = _entries(page.json())
    if not entries:
        return failed(
            "/.well-known/ard.json is not JSON with a non-empty `entries` list.",
            evidence=[page.url],
        )
    return passed(f"/.well-known/ard.json lists {len(entries)} entries.", evidence=[page.url])


@check(
    id="catalog-linked",
    layer="discovery",
    name="Catalog linked from the page",
    points=1,
    bonus=True,
    tier="recommended",
    why="An agent that lands on a page finds the catalog at once when the page points to it.",
    fix=(
        'Add <link rel="describedby" href="/.well-known/ai-catalog.json"> to the <head>, '
        "or send the same as a Link response header."
    ),
    spec="https://www.rfc-editor.org/rfc/rfc8288",
)
async def catalog_linked(site: Site) -> Outcome:
    files = ["/.well-known/ai-catalog.json", "/.well-known/ard.json"]
    pages = [await site.get(path, accept=_JSON_ACCEPT) for path in files]
    if not any(page.json() is not None for page in pages):
        return not_applicable("The site has neither /.well-known/ai-catalog.json nor ard.json.")
    home = await _home(site)
    if home is None:
        return not_applicable("The homepage could not be read.")
    names = ("ai-catalog.json", "ard.json")
    in_head = any(any(n in link.href for n in names) for link in home.document.head_links)
    in_header = any(n in home.headers.get("link", "") for n in names)
    if in_head or in_header:
        where = "its <head>" if in_head else "its Link header"
        return passed(f"The homepage links to the catalog in {where}.", evidence=[home.url])
    return failed(
        "The homepage links to no catalog, in its <head> or a Link header.",
        evidence=[home.url],
    )


@check(
    id="llms-txt-linked",
    layer="accessibility",
    name="llms.txt linked from pages",
    points=1,
    bonus=True,
    tier="recommended",
    why="A link to llms.txt from the page lets an agent switch to the version written for it.",
    fix=(
        'Link /llms.txt from the homepage: a footer link, a <link rel="alternate" '
        'type="text/plain" href="/llms.txt"> in the <head>, or a Link header.'
    ),
    spec="https://llmstxt.org",
)
async def llms_txt_linked(site: Site) -> Outcome:
    llms = await site.get("/llms.txt", accept="text/plain,text/markdown,*/*;q=0.8")
    if not llms.ok or llms.is_html:
        return not_applicable("The site has no /llms.txt.")
    home = await _home(site)
    if home is None:
        return not_applicable("The homepage could not be read.")
    document = home.document
    links = [*document.anchors, *document.head_links]
    if any("llms.txt" in link.href for link in links):
        return passed("The homepage links to llms.txt.", evidence=[home.url, llms.url])
    if "llms.txt" in home.headers.get("link", ""):
        return passed(
            "The homepage names llms.txt in its Link header.", evidence=[home.url, llms.url]
        )
    return failed(
        "/llms.txt exists, but the homepage does not link to it.", evidence=[home.url, llms.url]
    )


@check(
    id="link-headers",
    layer="accessibility",
    name="Link headers",
    points=1,
    bonus=True,
    tier="recommended",
    why="Link headers point an agent to API and content descriptions before it parses any HTML.",
    fix=(
        "Send a Link header on the homepage, for example `Link: </.well-known/api-catalog>; "
        'rel="api-catalog"`, or rel service-desc, service-doc, describedby or alternate.'
    ),
    spec="https://www.rfc-editor.org/rfc/rfc8288",
)
async def link_headers(site: Site) -> Outcome:
    home = await _home(site)
    if home is None:
        return not_applicable("The homepage could not be read.")
    header = home.headers.get("link", "")
    if not header:
        return failed("The homepage sends no Link header.", evidence=[home.url])
    useful = sorted(_link_rels(header) & set(DISCOVERY_RELS))
    if useful:
        return passed(
            f"The homepage's Link header names rel {', '.join(useful)}.", evidence=[home.url]
        )
    return failed(
        "The homepage's Link header names none of api-catalog, service-desc, service-doc, "
        "describedby or alternate.",
        evidence=[home.url],
    )


_ORGANIZATION_TYPES = {"Organization", "Corporation", "LocalBusiness", "NGO", "OnlineBusiness"}


def _organization(json_ld: Any) -> dict[str, Any] | None:
    """The Organization a page's JSON-LD declares, if any."""
    for node in _walk(json_ld):
        kinds = node.get("@type")
        kinds = kinds if isinstance(kinds, list) else [kinds]
        if any(kind in _ORGANIZATION_TYPES for kind in kinds if isinstance(kind, str)):
            return node
    return None


@check(
    id="structured-data",
    layer="accessibility",
    name="Structured data (JSON-LD)",
    points=2,
    tier="required",
    why="JSON-LD tells an agent, without guessing, who runs the site and what it offers.",
    fix=(
        'Add a <script type="application/ld+json"> block to the homepage describing the '
        "Organization and the WebSite (or Product, SoftwareApplication, Service)."
    ),
    spec="https://schema.org",
)
async def structured_data(site: Site) -> Outcome:
    home = await _home(site)
    if home is None:
        return not_applicable("The homepage could not be read.")
    document = home.document
    if not document.json_ld:
        return failed("The homepage has no JSON-LD.", evidence=[home.url])
    types = document.schema_types()
    found = [name for name in ENTITY_TYPES if name in types]
    if found:
        organization = _organization(document.json_ld)
        if organization is not None and not organization.get("description"):
            return warned(
                "The homepage's JSON-LD declares an Organization with no description.",
                fraction=0.75,
                fix="Add a `description` to the Organization in the homepage's JSON-LD.",
                evidence=[home.url],
            )
        return passed(f"The homepage's JSON-LD declares {', '.join(found)}.", evidence=[home.url])
    declared = ", ".join(sorted(types)) or "no type"
    return warned(
        f"The homepage has JSON-LD ({declared}) but none of {', '.join(ENTITY_TYPES)}.",
        evidence=[home.url],
    )


@check(
    id="org-schema",
    layer="accessibility",
    name="Organization schema, complete",
    points=1,
    tier="recommended",
    why="A complete Organization (name, address, logo, how to reach it) lets an agent state "
    "who runs the site without guessing.",
    fix=(
        "Give the Organization in the homepage's JSON-LD a name, a url, a logo, contact "
        "details (contactPoint, email or telephone) and an address."
    ),
    spec="https://schema.org/Organization",
)
async def org_schema(site: Site) -> Outcome:
    home = await _home(site)
    if home is None:
        return not_applicable("The homepage could not be read.")
    organization = _organization(home.document.json_ld)
    if organization is None:
        return failed("The homepage's JSON-LD declares no Organization.", evidence=[home.url])
    wanted = {
        "name": ("name",),
        "url": ("url",),
        "logo": ("logo",),
        "contact details (contactPoint, email or telephone)": (
            "contactPoint",
            "email",
            "telephone",
        ),
        "address": ("address",),
    }
    missing = [
        label for label, keys in wanted.items() if not any(organization.get(k) for k in keys)
    ]
    if not missing:
        return passed("The Organization schema is complete.", evidence=[home.url])
    details = f"The Organization schema is missing: {', '.join(missing)}."
    if len(missing) <= 2:
        return warned(details, evidence=[home.url])
    return failed(details, evidence=[home.url])


@check(
    id="entity-linking",
    layer="accessibility",
    name="Entity links (sameAs)",
    points=1,
    tier="recommended",
    why="sameAs links tie the site to its known profiles, so an agent knows which entity it is.",
    fix=(
        "Add a `sameAs` list to the Organization in the JSON-LD with the URLs of your official "
        "profiles (LinkedIn, GitHub, Wikipedia, Wikidata)."
    ),
    spec="https://schema.org/sameAs",
)
async def entity_linking(site: Site) -> Outcome:
    home = await _home(site)
    if home is None:
        return not_applicable("The homepage could not be read.")
    if not home.document.json_ld:
        return failed(
            "The homepage has no JSON-LD, so nothing ties the site to its known profiles.",
            evidence=[home.url],
        )
    for node in _walk(home.document.json_ld):
        same = node.get("sameAs")
        if same:
            count = len(same) if isinstance(same, list) else 1
            return passed(
                f"The homepage's JSON-LD has sameAs with {count} link(s).", evidence=[home.url]
            )
    return failed("The homepage's JSON-LD has no sameAs.", evidence=[home.url])


@check(
    id="metadata",
    layer="accessibility",
    name="Page metadata",
    points=1,
    tier="required",
    why="A canonical address, a language and a preview let an agent cite and present a page.",
    fix=("Give the homepage a canonical link, an html lang, and og:image and og:type meta tags."),
    spec="https://ogp.me",
)
async def metadata(site: Site) -> Outcome:
    home = await _home(site)
    if home is None:
        return not_applicable("The homepage could not be read.")
    document = home.document
    present = {
        "canonical link": bool(document.links_with_rel("canonical")),
        "html lang": bool(document.lang),
        "og:image": bool(document.meta.get("og:image")),
        "og:type": bool(document.meta.get("og:type")),
    }
    have = [name for name, ok in present.items() if ok]
    missing = [name for name, ok in present.items() if not ok]
    details = f"The homepage has {len(have)} of {len(present)} metadata signals"
    details += f" (missing: {', '.join(missing)})." if missing else "."
    if not missing:
        return passed(details, evidence=[home.url])
    if len(have) >= 2:
        return warned(details, evidence=[home.url])
    return failed(details, evidence=[home.url])


@check(
    id="agent-skills-index",
    layer="accessibility",
    name="Agent skills index",
    points=2,
    bonus=True,
    tier="recommended",
    why="A skills index tells an agent which tasks the site has packaged instructions for.",
    fix=(
        "Publish /.well-known/agent-skills/index.json: JSON with a `skills` list, each skill "
        "with a name, a description and the URL of its SKILL.md."
    ),
)
async def agent_skills_index(site: Site) -> Outcome:
    page = await site.get("/.well-known/agent-skills/index.json", accept=_JSON_ACCEPT)
    if not page.ok:
        return failed("/.well-known/agent-skills/index.json does not answer.", evidence=[page.url])
    data = page.json()
    skills = data.get("skills") if isinstance(data, dict) else data
    if isinstance(skills, list) and skills:
        return passed(
            f"/.well-known/agent-skills/index.json lists {len(skills)} skill(s).",
            evidence=[page.url],
        )
    return failed("/.well-known/agent-skills/index.json lists no skill.", evidence=[page.url])


@check(
    id="mcp-server-card",
    layer="accessibility",
    name="MCP server card",
    points=2,
    bonus=True,
    tier="recommended",
    why="An MCP server card tells an agent where the site's MCP server is, ready to connect.",
    fix=(
        "Publish /.well-known/mcp/server-card.json: JSON with the server's `name` and its "
        "`serverUrl`."
    ),
    agent_server=True,
)
async def mcp_server_card(site: Site) -> Outcome:
    paths = ["/.well-known/mcp/server-card.json", "/.well-known/mcp.json"]
    page, data = await _json_at(site, paths)
    evidence = [site.absolute(path) for path in paths]
    if page is None or not isinstance(data, dict):
        return failed("No MCP server card at /.well-known/mcp/server-card.json.", evidence=evidence)
    info = data.get("serverInfo") if isinstance(data.get("serverInfo"), dict) else {}
    name = data.get("name") or info.get("name")
    places = [data, data.get("transport") if isinstance(data.get("transport"), dict) else {}]
    endpoint = any(place.get(key) for place in places for key in ("serverUrl", "url", "endpoint"))
    if name and endpoint:
        return passed(
            f"{page.url} names the MCP server {name!r} and its endpoint.", evidence=[page.url]
        )
    missing = [part for part, ok in (("name", name), ("serverUrl", endpoint)) if not ok]
    return failed(f"{page.url} lacks {' and '.join(missing)}.", evidence=[page.url])


@check(
    id="a2a-agent-card",
    layer="accessibility",
    name="A2A agent card",
    points=2,
    bonus=True,
    tier="recommended",
    why="An A2A agent card lets another agent find the site's agent and talk to it directly.",
    fix=(
        "Publish /.well-known/agent-card.json: an A2A agent card with at least `name`, `url`, "
        "`description` and `skills`."
    ),
    spec="https://a2a-protocol.org",
)
async def a2a_agent_card(site: Site) -> Outcome:
    paths = ["/.well-known/agent-card.json", "/.well-known/agent.json"]
    page, data = await _json_at(site, paths)
    evidence = [site.absolute(path) for path in paths]
    if page is None or not isinstance(data, dict):
        return failed("No A2A agent card at /.well-known/agent-card.json.", evidence=evidence)
    missing = [key for key in ("name", "url") if not data.get(key)]
    if missing:
        return failed(f"{page.url} lacks {' and '.join(missing)}.", evidence=[page.url])
    return passed(f"{page.url} describes the agent {data['name']!r}.", evidence=[page.url])


@check(
    id="api-catalog",
    layer="accessibility",
    name="API catalog (RFC 9727)",
    points=2,
    bonus=True,
    tier="recommended",
    why="An API catalog lists a site's APIs and their descriptions at one well-known address.",
    fix=(
        "Serve /.well-known/api-catalog as application/linkset+json: a `linkset` list linking "
        "each API to its service-desc and service-doc."
    ),
    spec="https://www.rfc-editor.org/rfc/rfc9727",
    agent_server=True,
)
async def api_catalog(site: Site) -> Outcome:
    page = await site.get(
        "/.well-known/api-catalog", accept="application/linkset+json,application/json;q=0.9"
    )
    if not page.ok:
        return failed("/.well-known/api-catalog does not answer.", evidence=[page.url])
    data = page.json()
    linkset = data.get("linkset") if isinstance(data, dict) else None
    if isinstance(linkset, list):
        return passed(
            f"/.well-known/api-catalog lists {len(linkset)} API(s) in its linkset.",
            evidence=[page.url],
        )
    return failed(
        "/.well-known/api-catalog answers, but not as JSON with a `linkset` list.",
        evidence=[page.url],
    )


@check(
    id="npm-sdk-package",
    layer="discovery",
    name="SDK on a package registry",
    points=1,
    audience="developers",
    why="An agent that writes code looks for the product's package first: it finds the "
    "product there, with its documentation.",
    fix="Publish an SDK for the product on npm under your own scope (@<brand>/...) or on PyPI, "
    "with its homepage on your domain.",
)
async def npm_sdk_package(site: Site) -> Outcome:
    packages = await brand_packages(site)
    if not packages.asked:
        return not_applicable("The public registries (npm, PyPI) were not asked.")
    if packages.found:
        names = ", ".join(package.label for package in packages.found[:3])
        return passed(f"{len(packages.found)} package(s) of the brand found: {names}.")
    return failed("No package of the brand found on npm or PyPI.")


@check(
    id="known-entity",
    layer="discovery",
    name="Known entity",
    points=3,
    tier="recommended",
    why="An assistant asked about a brand checks which entity the name stands for. Wikidata "
    "is the public graph it reads: a brand missing from it is easily mistaken for another, "
    "or not found.",
    fix="Create the organization's Wikidata item, with its official website (P856) set to "
    "your domain, and link it from the `sameAs` of your Organization JSON-LD.",
    spec="https://www.wikidata.org/wiki/Property:P856",
)
async def known_entity(site: Site) -> Outcome:
    entity = await brand_entity(site)
    if not entity.asked:
        return not_applicable("Wikidata was not asked, or did not answer.")
    if entity.id:
        return passed(
            f"Wikidata knows the brand: {entity.id} gives {site.domain} as its official website.",
            evidence=[entity.address],
        )
    return failed(f"No Wikidata entity gives {site.domain} as its official website.")
