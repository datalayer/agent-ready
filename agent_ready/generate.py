# Copyright (c) 2025-2026 Datalayer, Inc.
#
# BSD 3-Clause License

"""Drafts of the files that make a site discoverable by agents.

The drafts are written from what the site already publishes: its title and
description, the pages its homepage links to, and the API, the sign-in and
the MCP servers found on it. Nothing is invented. A draft is a starting
point: the site's owner reads it, completes it and publishes it at the path
it names.

A file is left out, with the sentence saying why, when it cannot be drafted
honestly: the site already publishes it, or nothing was found to put in it.

Each file of the bundle (`Drafts.bundle`) carries its state as data, beside the
sentences for people: `drafted` (its body is here), `published` (the site
already serves it) or `not_drafted` (nothing honest to put in it: the reason
says why). A program reads the state, never the sentence.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal
from urllib.parse import urljoin, urlsplit

from agent_ready.model import FileState, SiteFile
from agent_ready.probe import SEARCH_BOTS, USER_AGENTS, Page, Robots, Site

DOC_WORDS = ("docs", "documentation", "developers", "api", "guide", "help", "faq")
MAX_LINKS = 24
MCP_CARD_PATH = "/.well-known/mcp/server-card.json"


@dataclass(frozen=True)
class Spec:
    """The specification a drafted file follows."""

    name: str
    version: str
    url: str


LLMS_TXT = Spec("llms.txt", "", "https://llmstxt.org/")
ROBOTS_TXT = Spec("Robots Exclusion Protocol", "RFC 9309", "https://www.rfc-editor.org/rfc/rfc9309")
AI_CATALOG = Spec("AI Catalog", "1.0", "https://ai-catalog.io/")
ARD = Spec("Agentic Resource Discovery", "1.0", "https://agenticresourcediscovery.org/")
POPPY = Spec("Personal Agent Protocol", "1.0", "https://personalagentprotocol.org/docs/1.0/spec")
API_CATALOG = Spec("API Catalog", "RFC 9727", "https://www.rfc-editor.org/rfc/rfc9727")
MCP_SERVER_CARD = Spec("MCP Server Card", "draft", "https://modelcontextprotocol.io/")


@dataclass
class Draft:
    """One drafted file: where it goes, what it follows, and what it says."""

    path: str
    media_type: str
    body: str
    what: str
    notes: list[str] = field(default_factory=list)
    spec: Spec = LLMS_TXT
    #: The full address the file is to be served at; a server card can be on another host.
    url: str = ""

    @property
    def content(self) -> dict:
        """The JSON document, or `{}` for a text file."""
        if "json" not in self.media_type:
            return {}
        return json.loads(self.body)


#: Every state a bundle's file can have, in the order a reader meets them.
FILE_STATES: tuple[FileState, ...] = ("drafted", "published", "not_drafted")


@dataclass(frozen=True)
class Left:
    """A file left out of the drafts: the site publishes it, or nothing honest was found for it."""

    state: Literal["published", "not_drafted"]
    #: The sentence saying why, for a person.
    reason: str


@dataclass
class Drafts:
    domain: str
    product_name: str = ""
    files: list[Draft] = field(default_factory=list)
    #: A file not drafted, by path: whether the site already publishes it, and why.
    not_drafted: dict[str, Left] = field(default_factory=dict)

    def published(self, path: str, reason: str = "You already publish one.") -> None:
        """Say the site already serves the file at `path`."""
        self.not_drafted[path] = Left("published", reason)

    def left_out(self, path: str, reason: str) -> None:
        """Say the file at `path` is not drafted: nothing honest was found to put in it."""
        self.not_drafted[path] = Left("not_drafted", reason)

    def here(self) -> list[Draft]:
        """The drafts served from the domain itself: the ones written to disk."""
        return [draft for draft in self.files if _host(draft.url) == _host(f"//{self.domain}")]

    def elsewhere(self) -> list[Draft]:
        """The drafts served from another host: named with their address, never written."""
        here = self.here()
        return [draft for draft in self.files if draft not in here]

    def site_files(self) -> list[SiteFile]:
        """Every file agents look for, in its state, with the sentence saying why."""
        drafted = [
            SiteFile(
                draft.path,
                "drafted",
                f"The site does not publish it yet. {draft.what}",
                draft.url,
            )
            for draft in self.files
        ]
        return drafted + [
            SiteFile(path, left.state, left.reason) for path, left in self.not_drafted.items()
        ]

    def bundle(self, read_at: str | None = None) -> dict:
        """The drafts as one JSON document: every file with its body and its state, and what was
        left out.

        `files` are the drafted ones (`state: drafted`). `skipped` are the others, each with its
        `state` (`published` or `not_drafted`) and its `reason`. `notes` repeats the reasons as
        `<path>: <reason>` sentences, for people.
        """
        return {
            "domain": self.domain,
            "productName": self.product_name,
            "scannedAt": read_at,
            "files": [
                {
                    "path": draft.path,
                    "state": "drafted",
                    "url": draft.url,
                    "spec": {
                        "name": draft.spec.name,
                        "version": draft.spec.version,
                        "url": draft.spec.url,
                    },
                    "mediaType": draft.media_type,
                    "content": draft.content,
                    "body": draft.body,
                    "notes": draft.notes,
                }
                for draft in self.files
            ],
            "skipped": [
                {"path": path, "state": left.state, "reason": left.reason}
                for path, left in self.not_drafted.items()
            ],
            "notes": [f"{path}: {left.reason}" for path, left in self.not_drafted.items()],
        }


def _host(url: str) -> str:
    host = (urlsplit(url).hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


def _blocks_everything(rule: tuple[str, str]) -> bool:
    return rule[0] == "disallow" and rule[1] in ("/", "/*")


def _robots_edit(robots: Robots, sitemap: str) -> tuple[str, list[str]] | None:
    """The site's robots.txt, edited: every line kept, then what lets agents in.

    A group is added for the AI search crawlers and the agents acting for a
    person that the `User-agent: *` rules turn away, with the site's other
    rules copied under it. A crawler the file names is never touched, and
    training crawlers are left to the owner. `None` when nothing is to add.
    """
    wildcard = [rule for group in robots.groups if "*" in group.agents for rule in group.rules]
    turned_away = [
        bot
        for bot in (*USER_AGENTS, *SEARCH_BOTS)
        if not robots.names(bot) and not robots.allows(bot, "/")
    ]
    lines: list[str] = []
    notes: list[str] = []
    if turned_away:
        kept = [rule for rule in wildcard if not _blocks_everything(rule) and rule[1]]
        lines += ["", "# AI search crawlers and agents acting for a person who asked."]
        lines += [f"User-agent: {bot}" for bot in turned_away]
        lines.append("Allow: /")
        lines += [f"{kind.capitalize()}: {path}" for kind, path in kept]
        notes.append(
            f"Your rules for every crawler turn away {', '.join(turned_away)}: the added group "
            "lets them in" + (", with your other rules copied under it." if kept else ".")
        )
    if sitemap and not robots.sitemaps:
        lines += ["", f"Sitemap: {sitemap}"]
        notes.append("A Sitemap line was added for the sitemap the site serves.")
    if not lines:
        return None
    notes.append(
        "Training crawlers and the crawlers your file names are left as they are: your call."
    )
    existing = robots.text.rstrip() if robots.found else "User-agent: *\nAllow: /"
    return existing + "\n" + "\n".join(lines) + "\n", notes


def _mcp_candidates(site: Site, base: str, anchors: list, declared: str) -> list[str]:
    """Where an MCP server may answer: the card's address, /mcp, and the links that name one."""
    found = [declared] if declared else []
    found.append(site.absolute("/mcp"))
    for anchor in anchors:
        url = urljoin(base, anchor.href).split("#")[0]
        parts = urlsplit(url)
        host = (parts.hostname or "").lower()
        if parts.scheme != "https" or not host.endswith(_host(base)):
            continue
        if host.startswith("mcp.") or parts.path.rstrip("/").endswith("/mcp"):
            found.append(url)
    return list(dict.fromkeys(found))


def _json(document: dict) -> str:
    return json.dumps(document, indent=2, ensure_ascii=False) + "\n"


async def draft_files(site: Site) -> Drafts:
    """Read the site and draft its discovery files."""
    drafts = Drafts(domain=site.domain)
    home = await site.home()
    if not home.ok:
        raise ValueError(
            f"{site.url} did not answer ({home.error or home.status}): nothing to draft from."
        )
    document = home.document
    name = (
        document.meta.get("og:site_name")
        or document.title.split("|")[0].split(" - ")[0].strip()
        or site.domain
    )
    description = document.meta.get("description") or document.meta.get("og:description") or ""
    base = home.final_url or site.url
    host = urlsplit(base).netloc

    links: list[tuple[str, str]] = []
    seen: set[str] = set()
    for anchor in document.anchors:
        url = urljoin(base, anchor.href).split("#")[0]
        if urlsplit(url).netloc != host or url in seen or not anchor.text:
            continue
        if urlsplit(url).path in ("", "/") or len(anchor.text) > 80:
            continue
        seen.add(url)
        links.append((anchor.text, url))
    links = links[:MAX_LINKS]
    docs = [(text, url) for text, url in links if any(w in url.lower() for w in DOC_WORDS)]
    pages = [link for link in links if link not in docs]

    # What the site offers to integrate with, read the way the audit reads it.
    from agent_ready.checks.usability import _api_surface, _mcp_live, _oauth_metadata

    surface = await _api_surface(site)
    openapi: Page | None = surface["openapi"]
    card: Page | None = surface["card_page"]
    declared_mcp = surface["mcp_url"] if surface["mcp_declared"] else ""
    _, oauth = await _oauth_metadata(site)
    llms = await site.get("/llms.txt", accept="text/plain,text/markdown,*/*;q=0.8")
    published_llms = llms.ok and not llms.is_html
    sitemap = await site.get("/sitemap.xml", accept="application/xml,text/xml,*/*;q=0.8")
    robots = await site.robots()
    drafts.product_name = name

    # The MCP servers that answer, on the domain or on a host the homepage links to.
    servers: list[str] = []
    for url in _mcp_candidates(site, base, document.anchors, declared_mcp):
        answers = [
            await site.get(url, accept="application/json, text/event-stream", method=method)
            for method in ("POST", "GET")
        ]
        if any(_mcp_live(page) for page in answers):
            servers.append(url)
    mcp_url = declared_mcp or (servers[0] if servers else "")

    def add(path: str, media: str, text: str, what: str, notes: list[str], spec: Spec) -> None:
        drafts.files.append(Draft(path, media, text, what, notes, spec, site.origin + path))

    # llms.txt
    if published_llms:
        drafts.published("/llms.txt")
    else:
        lines = [f"# {name}", ""]
        if description:
            lines += [f"> {description}", ""]
        if docs:
            lines += ["## Docs", "", *(f"- [{text}]({url})" for text, url in docs), ""]
        if pages:
            lines += ["## Pages", "", *(f"- [{text}]({url})" for text, url in pages), ""]
        resources = []
        if openapi:
            resources.append(f"- [OpenAPI description]({openapi.url})")
        resources += [f"- [MCP server]({url})" for url in ([mcp_url] if mcp_url else [])]
        if resources:
            lines += ["## For agents", "", *resources, ""]
        notes = ["Give each link a few words saying what an agent finds there."]
        if not description:
            notes.append("The homepage has no meta description: add the one-line summary by hand.")
        add(
            "/llms.txt",
            "text/markdown",
            "\n".join(lines),
            "The site's guide for agents.",
            notes,
            LLMS_TXT,
        )

    # robots.txt: an edit of the one the site serves, never a replacement of its rules.
    edit = _robots_edit(robots, sitemap.url if sitemap.ok and not sitemap.is_html else "")
    robots_page = await site.get("/robots.txt", accept="text/plain,*/*;q=0.8")
    if edit is None and robots_page.status == 200 and robots_page.is_html:
        # The address answers a web page: a crawler reads that as rules it cannot parse.
        edit = (
            "User-agent: *\nAllow: /\n",
            [
                "Your /robots.txt answers a web page, not a robots file: this one lets every "
                "crawler in, which is what a missing file means.",
                "Add your own rules, and a Sitemap line once the site serves a sitemap.",
            ],
        )
    if edit is None:
        if robots.found:
            drafts.published(
                "/robots.txt",
                "Your robots.txt already lets AI search crawlers and agents acting for a person in.",
            )
        else:
            drafts.left_out(
                "/robots.txt",
                "The site serves no robots.txt, which lets every crawler in, and no sitemap "
                "was found to name in one.",
            )
    else:
        add(
            "/robots.txt",
            "text/plain",
            edit[0],
            "Who may come in, bot by bot.",
            edit[1],
            ROBOTS_TXT,
        )

    # ai-catalog.json and ard.json
    def entry(kind: str, display: str, media: str, url: str, text: str, tags: list[str]) -> dict:
        return {
            "identifier": f"urn:air:{site.domain}:{kind}",
            "displayName": display,
            "type": media,
            "url": url,
            "description": text,
            "tags": tags,
        }

    entries = [
        entry(
            "site:home",
            f"{name} website",
            "text/html",
            site.origin + "/",
            description or f"The {name} website.",
            ["website"],
        ),
        entry(
            "docs:llms",
            f"{name} guide for agents",
            "text/markdown",
            site.origin + "/llms.txt",
            f"What {name} offers and where to read more.",
            ["docs"],
        ),
    ]
    for text, url in docs[:3]:
        entries.append(entry(f"docs:{len(entries)}", text, "text/html", url, text, ["docs"]))
    if openapi:
        entries.append(
            entry(
                "api:openapi",
                f"{name} API",
                "application/openapi+json",
                openapi.url,
                f"The OpenAPI description of the {name} API.",
                ["api"],
            )
        )
    for index, url in enumerate(
        [mcp_url, *(u for u in servers if u != mcp_url)] if mcp_url else []
    ):
        entries.append(
            entry(
                "mcp:server" if index == 0 else f"mcp:server-{index + 1}",
                f"{name} MCP server",
                "application/mcp",
                url,
                f"The {name} MCP server.",
                ["mcp"],
            )
        )
    host_block = {
        "displayName": name,
        "documentationUrl": docs[0][1] if docs else site.origin + "/",
    }
    add(
        "/.well-known/ai-catalog.json",
        "application/json",
        _json({"specVersion": "1.0", "host": host_block, "entries": entries}),
        "The catalog of what agents can use on the site.",
        [
            "Write each description as an agent would search for it.",
            'Link it from every page: <link rel="ai-catalog" href="/.well-known/ai-catalog.json">.',
        ],
        AI_CATALOG,
    )
    trusted = [
        {**item, "trustManifest": {"identity": site.origin, "identityType": "https"}}
        for item in entries
    ]
    add(
        "/.well-known/ard.json",
        "application/json",
        _json({"specVersion": "1.0", "host": host_block, "entries": trusted}),
        "The same catalog with search signals, for registries (ARD).",
        ["Add representative queries to each entry: what people ask that it answers."],
        ARD,
    )

    # poppy.json: what was seen is said in notes, never written into the file, because
    # naming an issuer or an API there is only right once it implements the protocol.
    poppy_notes = ["A skeleton: publish it once the site lets a customer's agent sign in for them."]
    issuer = oauth.get("issuer") if isinstance(oauth, dict) else None
    if isinstance(issuer, str) and issuer:
        poppy_notes.append(
            f"An OAuth authorization server answers at {issuer}: name it as the issuer once it "
            "lets a personal agent sign in for its person."
        )
    if openapi:
        poppy_notes.append(
            f"An API is described at {openapi.url}: list it once it accepts a personal "
            "agent's token."
        )
    add(
        "/.well-known/poppy.json",
        "application/json",
        _json(
            {
                "protocol_version": "1.0",
                "organization": {"name": name, "domain": site.domain},
                "web": {},
            }
        ),
        "How a customer's personal agent acts for them (Personal Agent Protocol).",
        poppy_notes,
        POPPY,
    )

    # api-catalog
    if surface["catalog"]:
        drafts.published("/.well-known/api-catalog")
    elif openapi:
        link = {
            "anchor": site.origin + "/",
            "service-desc": [{"href": openapi.url, "type": "application/openapi+json"}],
        }
        if docs:
            link["service-doc"] = [{"href": docs[0][1], "type": "text/html"}]
        add(
            "/.well-known/api-catalog",
            'application/linkset+json;profile="https://www.rfc-editor.org/info/rfc9727"',
            _json({"linkset": [link]}),
            "Where the API's description is (RFC 9727).",
            ["Serve it with the media type shown, not as plain JSON."],
            API_CATALOG,
        )
    else:
        drafts.left_out(
            "/.well-known/api-catalog", "No OpenAPI description was found on the site to point to."
        )

    # A server card for each MCP server that has none.
    if card:
        drafts.published(MCP_CARD_PATH)
    elif not servers:
        drafts.left_out(MCP_CARD_PATH, "No MCP server was found answering on the site.")
    for url in [] if card else servers:
        origin = "{0.scheme}://{0.netloc}".format(urlsplit(url))
        drafts.files.append(
            Draft(
                MCP_CARD_PATH,
                "application/json",
                _json(
                    {
                        "name": f"{name} MCP server",
                        "description": description or f"The {name} MCP server.",
                        "version": "",
                        "serverUrl": url,
                        "transport": {"type": "streamable-http", "endpoint": url},
                        "tools": [],
                    }
                ),
                f"What the MCP server at {url} is and how to reach it.",
                [
                    "Write the server's version, and list its tools, each with a description "
                    "of a sentence: the server was not asked for them.",
                    "Serve it from the host of the server it describes.",
                ],
                MCP_SERVER_CARD,
                origin + MCP_CARD_PATH,
            )
        )
    return drafts


def write_drafts(drafts: Drafts, out: Path, *, force: bool = False) -> list[Path]:
    """Write the domain's own drafts under `out`, at their site paths.

    Nothing is replaced unasked: when one target exists, none is written. A
    draft served from another host is not written here (`Drafts.elsewhere`).
    """
    root = out.resolve()
    targets = [(draft, root / draft.path.lstrip("/")) for draft in drafts.here()]
    for draft, path in targets:
        if root not in path.resolve().parents:
            raise ValueError(f"Refusing to write outside {root}: {draft.path}")
    existing = [str(path) for _, path in targets if path.exists()]
    if existing and not force:
        raise FileExistsError(
            "Nothing written, these files exist: "
            + ", ".join(existing)
            + ". Pass --force to replace them."
        )
    written = []
    for draft, path in targets:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(draft.body, encoding="utf-8")
        written.append(path)
    return written
