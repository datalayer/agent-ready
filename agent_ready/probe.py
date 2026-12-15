# Copyright (c) 2025-2026 Datalayer, Inc.
#
# BSD 3-Clause License

"""A site, as the checks read it: public files and endpoints, fetched once.

Every check asks the same `Site` for what it needs. A response is fetched once
per address, user agent and `Accept` header, then shared, so forty checks cost
a few dozen requests and the site sees a polite visitor.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urljoin, urlsplit

import httpx

from agent_ready.__version__ import __version__
from agent_ready.html import Document, read_html
from agent_ready.network import GuardedTransport, public_only_by_default

#: What the auditor says it is when no agent is being imitated.
DEFAULT_USER_AGENT = f"Mozilla/5.0 (compatible; agent-ready/{__version__}; +https://github.com/datalayer/agent-ready)"

#: The user agents the main AI vendors publish, by what their bot is for.
TRAINING_BOTS: dict[str, str] = {
    "GPTBot": "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; compatible; GPTBot/1.2; +https://openai.com/gptbot)",
    "ClaudeBot": "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; compatible; ClaudeBot/1.0; +claudebot@anthropic.com)",
    "Google-Extended": "Mozilla/5.0 (compatible; Google-Extended/1.0; +http://www.google.com/bot.html)",
    "CCBot": "CCBot/2.0 (https://commoncrawl.org/faq/)",
    "Bytespider": "Mozilla/5.0 (compatible; Bytespider; spider-feedback@bytedance.com)",
}
SEARCH_BOTS: dict[str, str] = {
    "OAI-SearchBot": "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; compatible; OAI-SearchBot/1.0; +https://openai.com/searchbot)",
    "Claude-SearchBot": "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; compatible; Claude-SearchBot/1.0; +https://www.anthropic.com)",
    "PerplexityBot": "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; compatible; PerplexityBot/1.0; +https://perplexity.ai/perplexitybot)",
}
#: Agents acting for a person who just asked: the visitors a site most wants.
USER_AGENTS: dict[str, str] = {
    "ChatGPT-User": "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; compatible; ChatGPT-User/1.0; +https://openai.com/bot)",
    "Claude-User": "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; compatible; Claude-User/1.0; +Claude-User@anthropic.com)",
    "Perplexity-User": "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; compatible; Perplexity-User/1.0; +https://perplexity.ai/perplexity-user)",
}
AGENT_USER_AGENTS: dict[str, str] = {**USER_AGENTS, **SEARCH_BOTS, **TRAINING_BOTS}

MAX_BODY = 2_000_000
TIMEOUT = 15.0
CONCURRENCY = 8

#: Seconds waited before asking again after a 429, when the site names no delay.
RETRY_WAITS: tuple[float, ...] = (2.0, 5.0, 10.0)
MAX_RETRY_WAIT = 15.0
#: Seconds between requests once a site has answered 429.
SLOW_SPACING = 0.4

#: A path no site has: what answers there is what the site says for a missing page.
MISSING_PATH = "/agent-ready-check-7f3a9c"

#: Set to keep the audit to the site itself: no question to a public registry.
SITE_ONLY_VARIABLE = "AGENT_READY_SITE_ONLY"


@dataclass
class Page:
    """One response, or the reason there is none."""

    url: str
    status: int = 0
    headers: dict[str, str] = field(default_factory=dict)
    text: str = ""
    final_url: str = ""
    #: Statuses of the redirects followed to get here.
    redirects: list[int] = field(default_factory=list)
    error: str = ""
    #: The site answered 200 with what it serves for any page that does not
    #: exist (a redirect to the homepage, a single-page app's shell): the page
    #: asked for is not there, whatever the status says.
    missing: bool = False
    _document: Document | None = field(default=None, repr=False)
    _json: Any = field(default=None, repr=False)

    @property
    def ok(self) -> bool:
        return 200 <= self.status < 300 and not self.missing

    @property
    def fingerprint(self) -> str:
        """What the page says, to tell two answers with the same content apart from two pages."""
        return " ".join((self.document.text if self.is_html else self.text).split())

    @property
    def content_type(self) -> str:
        return self.headers.get("content-type", "").split(";")[0].strip().lower()

    @property
    def is_html(self) -> bool:
        head = self.text[:500].lstrip().lower()
        return "html" in self.content_type or head.startswith(("<!doctype html", "<html"))

    @property
    def document(self) -> Document:
        if self._document is None:
            self._document = read_html(self.text) if self.text else Document()
        return self._document

    def json(self) -> Any:
        """The body as JSON, or None when it is not JSON."""
        if self._json is None and self.ok and self.text:
            try:
                self._json = json.loads(self.text)
            except ValueError:
                self._json = None
        return self._json


@dataclass
class RobotsGroup:
    agents: list[str]
    rules: list[tuple[str, str]]  # ("allow" | "disallow", path)


@dataclass
class Robots:
    """robots.txt, read far enough to say whether a named bot may come in."""

    found: bool = False
    text: str = ""
    groups: list[RobotsGroup] = field(default_factory=list)
    sitemaps: list[str] = field(default_factory=list)
    #: Any other `Name: value` line (Content-Signal, schemamap, …), lowercased.
    extras: dict[str, list[str]] = field(default_factory=dict)

    def names(self, agent: str) -> bool:
        """Whether a group is written for this bot by name."""
        return any(
            agent.lower() in (name.lower() for name in group.agents) for group in self.groups
        )

    def allows(self, agent: str, path: str = "/") -> bool:
        """Whether the bot may fetch the path: longest matching rule wins."""
        named = [g for g in self.groups if agent.lower() in (a.lower() for a in g.agents)]
        groups = named or [g for g in self.groups if "*" in g.agents]
        best: tuple[int, bool] = (-1, True)
        for group in groups:
            for kind, rule in group.rules:
                if not rule:
                    continue
                pattern = re.escape(rule).replace(r"\*", ".*").replace(r"\$", "$")
                if re.match(pattern, path):
                    size = len(rule)
                    allowed = kind == "allow"
                    if size > best[0] or (size == best[0] and allowed):
                        best = (size, allowed)
        return best[1]


def read_robots(text: str) -> Robots:
    robots = Robots(found=True, text=text)
    group: RobotsGroup | None = None
    last_was_agent = False
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if ":" not in line:
            continue
        name, value = (part.strip() for part in line.split(":", 1))
        key = name.lower()
        if key == "user-agent":
            if group is None or not last_was_agent:
                group = RobotsGroup(agents=[], rules=[])
                robots.groups.append(group)
            group.agents.append(value)
            last_was_agent = True
            continue
        last_was_agent = False
        if key in ("allow", "disallow"):
            if group is not None:
                group.rules.append((key, value))
        elif key == "sitemap":
            robots.sitemaps.append(value)
        else:
            robots.extras.setdefault(key, []).append(value)
    return robots


def _same_address(one: str, other: str) -> bool:
    return one.split("#")[0].rstrip("/") == other.split("#")[0].rstrip("/")


def normalize_target(target: str) -> str:
    """The address to audit, from what a person typed (`example.com`, a URL)."""
    target = target.strip()
    if not target:
        raise ValueError("Give the site to audit, for example https://example.com.")
    if "://" not in target:
        local = target.split("/")[0].split(":")[0] in ("localhost", "127.0.0.1")
        target = ("http://" if local else "https://") + target
    parts = urlsplit(target)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError(f"{target!r} is not a web address: give one like https://example.com.")
    return target


class Site:
    """The site under audit. Checks read it through `get`, `home` and `robots`.

    Every request goes through `network.GuardedTransport`: each response bounded in size and
    time, whatever the mode. With `public_only` (by default `AGENT_READY_PUBLIC_ONLY`), only
    public addresses are fetched, checked after resolution on every redirect hop, and the
    connection is pinned to the address checked. `transport`, when given, is what the guard
    sends through; a `client` given is used as it is, unguarded: its owner bounds it.
    `only_hosts` keeps every request, and every redirect hop, to those host names.
    """

    def __init__(
        self,
        url: str,
        *,
        client: httpx.AsyncClient | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        public_only: bool | None = None,
        only_hosts: Iterable[str] | None = None,
    ) -> None:
        self.url = normalize_target(url)
        parts = urlsplit(self.url)
        self.origin = f"{parts.scheme}://{parts.netloc}"
        self.domain = (parts.hostname or "").removeprefix("www.")
        #: Whether only public addresses are fetched.
        self.public_only = public_only_by_default() if public_only is None else public_only
        self.guard = GuardedTransport(
            transport, public_only=self.public_only, only_hosts=only_hosts
        )
        self._client = client or httpx.AsyncClient(
            transport=self.guard,
            follow_redirects=True,
            timeout=TIMEOUT,
            headers={"accept-language": "en"},
        )
        self._pages: dict[tuple[str, str, str, str], asyncio.Task[Page]] = {}
        self._gate = asyncio.Semaphore(CONCURRENCY)
        self._robots: Robots | None = None
        self.requests = 0
        #: Whether the audit may ask public registries about the site (`outside`).
        self.asks_outside = not os.environ.get(SITE_ONLY_VARIABLE, "").strip()
        self._slow = False
        self._pace = asyncio.Lock()

    async def close(self) -> None:
        await self._client.aclose()

    def absolute(self, path: str) -> str:
        return path if "://" in path else urljoin(self.origin + "/", path.lstrip("/"))

    async def get(
        self,
        path: str,
        *,
        agent: str | None = None,
        accept: str | None = None,
        method: str = "GET",
        headers: dict[str, str] | None = None,
    ) -> Page:
        """Fetch a path of the site (or a full URL), once per distinct request.

        `agent` is a name of `AGENT_USER_AGENTS` (the request then carries that
        bot's user agent) or a full user-agent string.
        """
        url = self.absolute(path)
        user_agent = AGENT_USER_AGENTS.get(agent or "", agent or DEFAULT_USER_AGENT)
        extra = json.dumps(headers or {}, sort_keys=True)
        key = (method, url, user_agent, (accept or "") + extra)
        if key not in self._pages:
            sent = {"user-agent": user_agent, "accept": accept or "text/html,*/*;q=0.8"}
            sent.update(headers or {})
            self._pages[key] = asyncio.ensure_future(self._read(method, url, sent))
        return await self._pages[key]

    async def _read(self, method: str, url: str, headers: dict[str, str]) -> Page:
        """Fetch, then say whether a 200 is only the site's answer for a missing page."""
        page = await self._fetch(method, url, headers)
        probe = self.absolute(MISSING_PATH)
        if method != "GET" or page.status != 200 or url in (probe, self.url):
            return page
        if urlsplit(url).path in ("", "/") or not page.is_html:
            return page
        nowhere = await self.get(MISSING_PATH)
        if nowhere.status != 200 or not nowhere.is_html:
            return page
        same_place = bool(page.redirects) and _same_address(page.final_url, nowhere.final_url)
        if same_place or page.fingerprint == nowhere.fingerprint:
            page.missing = True
        return page

    async def _fetch(self, method: str, url: str, headers: dict[str, str]) -> Page:
        """One request, asked again when the site says the audit itself comes too fast.

        A 429 here is about our own burst of requests, not about agents: the
        audit slows down for the rest of the run and asks again, so a rate
        limit is not read as a site that does not answer.
        """
        page = await self._once(method, url, headers)
        for wait in RETRY_WAITS:
            # A bot challenge also answers 429: waiting does not get past it.
            challenged = "x-vercel-mitigated" in page.headers or "cf-mitigated" in page.headers
            if page.status != 429 or challenged:
                break
            self._slow = True
            asked = page.headers.get("retry-after", "")
            await asyncio.sleep(min(float(asked), MAX_RETRY_WAIT) if asked.isdigit() else wait)
            page = await self._once(method, url, headers)
        return page

    async def _once(self, method: str, url: str, headers: dict[str, str]) -> Page:
        if self._slow:
            # One request at a time, spaced, once the site has asked for it.
            async with self._pace:
                await asyncio.sleep(SLOW_SPACING)
        async with self._gate:
            self.requests += 1
            try:
                async with self._client.stream(method, url, headers=headers) as response:
                    body = b""
                    async for chunk in response.aiter_bytes():
                        body += chunk
                        if len(body) >= MAX_BODY:
                            break
                    encoding = response.encoding or "utf-8"
                    return Page(
                        url=url,
                        status=response.status_code,
                        headers={k.lower(): v for k, v in response.headers.items()},
                        text=body[:MAX_BODY].decode(encoding, errors="replace"),
                        final_url=str(response.url),
                        redirects=[r.status_code for r in response.history],
                    )
            except (httpx.HTTPError, OSError, ValueError, LookupError) as error:
                return Page(url=url, error=f"{type(error).__name__}: {error}".rstrip(": "))

    async def send(
        self,
        path: str,
        payload: Any = None,
        *,
        method: str = "POST",
        headers: dict[str, str] | None = None,
        accept: str = "application/json",
        max_bytes: int = MAX_BODY,
        seconds: float = TIMEOUT,
        enough: Callable[[bytes], bool] | None = None,
    ) -> Page:
        """Send one request with a JSON body, through the same guarded client, and read the answer.

        For a protocol exchange (an MCP session): nothing is cached, since the order of the
        messages is the exchange. The answer is read to `max_bytes` at most, within `seconds`
        in all, and reading stops as soon as `enough(body so far)` says so, which is how an
        event stream the server leaves open is left.
        """
        url = self.absolute(path)
        sent = {"user-agent": DEFAULT_USER_AGENT, "accept": accept, **(headers or {})}
        content = None
        if payload is not None:
            content = json.dumps(payload).encode()
            sent.setdefault("content-type", "application/json")

        async def exchange() -> Page:
            async with self._client.stream(method, url, headers=sent, content=content) as response:
                body = b""
                async for chunk in response.aiter_bytes():
                    body += chunk
                    if len(body) >= max_bytes or (enough is not None and enough(body)):
                        break
                return Page(
                    url=url,
                    status=response.status_code,
                    headers={k.lower(): v for k, v in response.headers.items()},
                    text=body[:max_bytes].decode(response.encoding or "utf-8", errors="replace"),
                    final_url=str(response.url),
                    redirects=[r.status_code for r in response.history],
                )

        async with self._gate:
            self.requests += 1
            try:
                return await asyncio.wait_for(exchange(), seconds)
            except asyncio.TimeoutError:
                return Page(url=url, error=f"Timeout: no answer in {seconds:g} seconds")
            except (httpx.HTTPError, OSError, ValueError, LookupError) as error:
                return Page(url=url, error=f"{type(error).__name__}: {error}".rstrip(": "))

    async def outside(self, url: str, *, accept: str = "application/json") -> Page:
        """Ask a public registry (npm, PyPI) about the site: its name is sent there.

        Off with `AGENT_READY_SITE_ONLY=1`: the page then carries an error, and
        the checks that depend on it say they do not apply.
        """
        if not self.asks_outside:
            return Page(url=url, error=f"Not asked: {SITE_ONLY_VARIABLE} is set")
        return await self.get(url, accept=accept)

    async def home(self) -> Page:
        """The page asked for, as a visitor with no special identity gets it."""
        return await self.get(self.url)

    async def robots(self) -> Robots:
        if self._robots is None:
            page = await self.get("/robots.txt", accept="text/plain,*/*;q=0.8")
            if page.ok and not page.is_html:
                self._robots = read_robots(page.text)
            else:
                self._robots = Robots()
        return self._robots

    async def first(self, paths: list[str], **kwargs: Any) -> Page | None:
        """The first of the paths that answers 200, all asked at once."""
        pages = await asyncio.gather(*(self.get(path, **kwargs) for path in paths))
        return next((page for page in pages if page.ok), None)
