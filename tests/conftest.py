# Copyright (c) 2025-2026 Datalayer, Inc.
#
# BSD 3-Clause License

"""A site made of a dictionary, for the checks' tests: no network."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import httpx
import pytest

from agent_ready.probe import Site

Route = Any  # a body, a (status, body), a (status, headers, body) or a callable(request)


def respond(route: Route, request: httpx.Request) -> httpx.Response:
    if callable(route):
        return route(request)
    status, headers, body = 200, {}, route
    if isinstance(route, tuple) and len(route) == 2:
        status, body = route
    elif isinstance(route, tuple):
        status, headers, body = route
    if isinstance(body, (dict, list)):
        return httpx.Response(status, headers=headers, json=body)
    if "content-type" not in {key.lower() for key in headers}:
        kind = "text/html" if str(body).lstrip().startswith("<") else "text/plain"
        headers = {**headers, "content-type": kind}
    return httpx.Response(status, headers=headers, text=str(body))


@pytest.fixture
def make_site() -> Callable[..., Site]:
    """`make_site({"/": "<html>…", "/robots.txt": (404, "")})`: a `Site` to check.

    A path not in the routes answers 404. `"*"` is the route of every other
    path. `site.seen` lists the requests made, as `(method, path, user-agent)`.
    """

    def make(routes: dict[str, Route], url: str = "https://example.com") -> Site:
        seen: list[tuple[str, str, str]] = []

        def handler(request: httpx.Request) -> httpx.Response:
            path = request.url.path + (
                f"?{request.url.query.decode()}" if request.url.query else ""
            )
            seen.append((request.method, path, request.headers.get("user-agent", "")))
            route = routes.get(path, routes.get(request.url.path, routes.get("*")))
            if route is None:
                return httpx.Response(404, headers={"content-type": "text/html"}, text="Not found")
            return respond(route, request)

        site = Site(url, transport=httpx.MockTransport(handler))
        site.seen = seen  # type: ignore[attr-defined]
        return site

    return make


@pytest.fixture
def make_transport() -> Callable[..., httpx.MockTransport]:
    """`make_transport(routes)`: the same dictionary site, as an httpx transport."""

    def make(routes: dict[str, Route]) -> httpx.MockTransport:
        def handler(request: httpx.Request) -> httpx.Response:
            route = routes.get(request.url.path, routes.get("*"))
            if route is None:
                return httpx.Response(404, headers={"content-type": "text/html"}, text="Not found")
            return respond(route, request)

        return httpx.MockTransport(handler)

    return make


HOME = (
    """<!doctype html><html lang="en"><head><title>Acme | Widgets</title>
<meta name="description" content="Acme makes widgets for teams.">
<link rel="canonical" href="https://example.com/">
<meta property="og:title" content="Acme"><meta property="og:image" content="/a.png">
<script type="application/ld+json">{"@type": "Organization", "name": "Acme",
"sameAs": ["https://github.com/acme"]}</script></head>
<body><h1>Widgets for teams</h1><p>"""
    + "Acme builds widgets. " * 60
    + """</p>
<a href="/pricing">Pricing</a> <a href="/docs">Docs</a> <a href="/about">About us</a>
<a href="/contact">Contact</a> <a href="/privacy">Privacy</a> <a href="/llms.txt">llms.txt</a>
</body></html>"""
)

PAGE = "<html><head><title>Page</title></head><body><h1>Page</h1><p>" + "Words here. " * 80
PAGE += "From $49 a month.</p></body></html>"


@pytest.fixture
def good_site() -> dict[str, Route]:
    """A small site that does the basics right."""
    return {
        "/": HOME,
        "/robots.txt": "User-agent: *\nAllow: /\n\nUser-agent: GPTBot\nAllow: /\n"
        "Sitemap: https://example.com/sitemap.xml\n",
        "/sitemap.xml": (
            200,
            {"content-type": "application/xml"},
            "<urlset><url><loc>https://example.com/</loc><lastmod>2026-11-01</lastmod></url></urlset>",
        ),
        "/llms.txt": "# Acme\n\n> Widgets for teams.\n\n- [Docs](https://example.com/docs)\n"
        "- [Pricing](https://example.com/pricing)\n- [About](https://example.com/about)\n"
        + "More about Acme. "
        * 10,
        "/pricing": PAGE,
        "/docs": PAGE,
        "/about": PAGE,
        "/contact": PAGE,
        "/privacy": PAGE,
    }


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    """A 429 in a test is asked again at once: no test sleeps."""
    from agent_ready import probe

    monkeypatch.setattr(probe, "RETRY_WAITS", (0.0,))
    monkeypatch.setattr(probe, "SLOW_SPACING", 0.0)
