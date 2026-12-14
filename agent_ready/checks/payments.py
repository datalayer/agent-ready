# Copyright (c) 2025-2026 Datalayer, Inc.
#
# BSD 3-Clause License

"""Payments: can an agent pay you?

An agent that can find, read and use a site may also buy from it: pay per
request, check out a cart for a person, or read a price. Almost all of these
are bonus points: a site that sells nothing online loses nothing here.
"""

from __future__ import annotations

import asyncio
import re
from typing import Any
from urllib.parse import urljoin

from agent_ready.checks.usability import JSON_ACCEPT, _api_surface, json_body, json_object
from agent_ready.probe import Page, Site
from agent_ready.registry import Outcome, check, failed, not_applicable, passed, warned

_X402_MENTION = re.compile(r"\bx402\b", re.IGNORECASE)
_SELLING = re.compile(
    r"\b(pricing|plans|tarifs?|shop|store|boutique|cart|checkout|panier|winkel)\b", re.IGNORECASE
)
_PRICING = re.compile(r"\b(pricing|plans|tarifs?|prices?|prix)\b", re.IGNORECASE)
_OFFER_TYPES = {"Offer", "AggregateOffer", "Product"}
_PRICE_KEYS = ("price", "priceSpecification", "lowPrice")


async def _json_at(site: Site, paths: list[str]) -> tuple[Page | None, dict[str, Any] | None]:
    """The first of the paths answering a JSON object, asked at once."""
    pages = await asyncio.gather(*(site.get(path, accept=JSON_ACCEPT) for path in paths))
    for page in pages:
        body = json_object(page)
        if body is not None:
            return page, body
    return None, None


async def _payment_required(site: Site) -> list[Page]:
    """The 402 answers among the responses read: the homepage and the API surface."""
    surface = await _api_surface(site)
    return [page for page in surface["pages"] if page.status == 402]


@check(
    id="x402",
    layer="payments",
    name="x402 pay-per-request",
    points=3,
    bonus=True,
    tier="recommended",
    why="x402 lets an agent pay for a request on the spot with HTTP 402, with no account or "
    "subscription first.",
    fix="Answer paid endpoints with 402 and an x402 body (x402Version, accepts), and describe "
    "them at /.well-known/x402.",
    spec="https://www.x402.org",
)
async def x402(site: Site) -> Outcome:
    page, _ = await _json_at(site, ["/.well-known/x402", "/.well-known/x402.json"])
    if page is not None:
        return passed(f"x402 is described at {page.url}.", evidence=[page.url])
    for answer in await _payment_required(site):
        body = json_body(answer)
        headers = answer.headers
        if (isinstance(body, dict) and ("accepts" in body or "x402Version" in body)) or (
            "payment-required" in headers or "x-payment-required" in headers
        ):
            return passed(
                f"{answer.url} answers 402 with an x402 payment request.", evidence=[answer.url]
            )
    home = await site.home()
    llms = await site.get("/llms.txt", accept="text/plain,text/markdown;q=0.9,*/*;q=0.5")
    evidence = [site.absolute("/.well-known/x402"), home.url, llms.url]
    for source in (llms, home):
        if not source.ok:
            continue
        text = source.text if source is llms and not llms.is_html else source.document.text
        if _X402_MENTION.search(text):
            return warned(
                f"{source.url} mentions x402, but no /.well-known/x402 and no 402 answer "
                "were found.",
                evidence=evidence,
            )
    return failed("No sign of x402.", evidence=evidence)


@check(
    id="mpp",
    layer="payments",
    name="Machine Payments Protocol (MPP)",
    points=2,
    bonus=True,
    tier="emerging",
    why="MPP lets an agent pay a machine-priced request through a standard HTTP payment challenge.",
    fix="Answer paid requests with 402 and a WWW-Authenticate: Payment challenge, and describe "
    "the offer at /.well-known/mpp.",
)
async def mpp(site: Site) -> Outcome:
    page, _ = await _json_at(site, ["/.well-known/mpp", "/.well-known/mpp.json"])
    if page is not None:
        return passed(f"MPP is described at {page.url}.", evidence=[page.url])
    for answer in await _payment_required(site):
        challenge = answer.headers.get("www-authenticate", "")
        if challenge.lower().startswith("payment"):
            return passed(
                f"{answer.url} answers 402 with a Payment challenge.", evidence=[answer.url]
            )
    return failed(
        "No /.well-known/mpp and no 402 Payment challenge.",
        evidence=[site.absolute("/.well-known/mpp")],
    )


@check(
    id="ucp",
    layer="payments",
    name="Universal Commerce Protocol (UCP)",
    points=3,
    bonus=True,
    tier="recommended",
    why="A UCP profile tells a shopping agent which commerce services and capabilities your store "
    "offers.",
    fix="Publish your UCP profile at /.well-known/ucp, with its services and capabilities.",
    spec="https://ucp.dev",
)
async def ucp(site: Site) -> Outcome:
    page, body = await _json_at(site, ["/.well-known/ucp"])
    if page is None or body is None:
        return failed(
            "No UCP profile at /.well-known/ucp.", evidence=[site.absolute("/.well-known/ucp")]
        )
    if any(key in body for key in ("ucp", "services", "capabilities")):
        return passed(f"A UCP profile at {page.url}.", evidence=[page.url])
    return warned(
        f"{page.url} is JSON but holds no ucp, services or capabilities.", evidence=[page.url]
    )


@check(
    id="acp",
    layer="payments",
    name="Agentic Commerce Protocol (ACP)",
    points=3,
    bonus=True,
    tier="recommended",
    why="ACP lets an assistant check out a cart on a person's behalf, inside the conversation.",
    fix="Implement the ACP checkout endpoints (checkout_sessions) in your API and publish a "
    "product feed, described at /.well-known/acp.",
    spec="https://www.agenticcommerce.dev",
)
async def acp(site: Site) -> Outcome:
    page, _ = await _json_at(
        site, ["/.well-known/acp", "/.well-known/agentic-commerce", "/.well-known/acp.json"]
    )
    if page is not None:
        return passed(f"ACP is described at {page.url}.", evidence=[page.url])
    surface = await _api_surface(site)
    document = surface["openapi_doc"] or {}
    checkout = [path for path in document.get("paths", {}) if "checkout_sessions" in str(path)]
    if checkout:
        url = surface["openapi"].url
        return passed(
            f"The OpenAPI document at {url} has ACP checkout paths ({checkout[0]}).", evidence=[url]
        )
    return failed(
        "No /.well-known/acp and no checkout_sessions path in an OpenAPI document.",
        evidence=[site.absolute("/.well-known/acp")],
    )


@check(
    id="ap2",
    layer="payments",
    name="Agent Payments Protocol (AP2)",
    points=2,
    bonus=True,
    tier="emerging",
    why="AP2 lets agents carry a person's signed payment mandate, so a merchant knows the "
    "purchase was authorized.",
    fix="Declare the AP2 extension in your A2A agent card (capabilities.extensions) or describe "
    "it at /.well-known/ap2.",
    spec="https://ap2-protocol.org",
)
async def ap2(site: Site) -> Outcome:
    card_page, card = await _json_at(
        site, ["/.well-known/agent-card.json", "/.well-known/agent.json"]
    )
    if card_page is not None and card is not None:
        capabilities = card.get("capabilities")
        extensions = capabilities.get("extensions") if isinstance(capabilities, dict) else None
        for extension in extensions if isinstance(extensions, list) else []:
            uri = extension.get("uri") if isinstance(extension, dict) else None
            if isinstance(uri, str) and "ap2" in uri.lower():
                return passed(
                    f"The agent card at {card_page.url} declares AP2 ({uri}).",
                    evidence=[card_page.url],
                )
    page, _ = await _json_at(site, ["/.well-known/ap2"])
    if page is not None:
        return passed(f"AP2 is described at {page.url}.", evidence=[page.url])
    evidence = [site.absolute("/.well-known/agent-card.json"), site.absolute("/.well-known/ap2")]
    return failed("No AP2 extension in an agent card and no /.well-known/ap2.", evidence=evidence)


def _priced(json_ld: list[dict[str, Any]]) -> bool:
    """Whether an Offer, AggregateOffer or Product carries a price, nested ones included."""

    def has_price(node: Any) -> bool:
        if isinstance(node, dict):
            if any(node.get(key) not in (None, "", []) for key in _PRICE_KEYS):
                return True
            return any(has_price(value) for value in node.values())
        if isinstance(node, list):
            return any(has_price(item) for item in node)
        return False

    def walk(node: Any) -> bool:
        if isinstance(node, dict):
            declared = node.get("@type")
            types = declared if isinstance(declared, list) else [declared]
            if any(name in _OFFER_TYPES for name in types if isinstance(name, str)) and has_price(
                node
            ):
                return True
            return any(walk(value) for value in node.values())
        if isinstance(node, list):
            return any(walk(item) for item in node)
        return False

    return walk(json_ld)


@check(
    id="product-offers",
    layer="accessibility",
    name="Prices as structured data",
    points=1,
    bonus=True,
    tier="recommended",
    why="An agent compares and quotes your prices only when they are structured data, not "
    "text in a design.",
    fix="Add schema.org Product and Offer JSON-LD with price and priceCurrency to the homepage "
    "and the pricing page.",
    spec="https://schema.org/Offer",
)
async def product_offers(site: Site) -> Outcome:
    home = await site.home()
    anchors = home.document.anchors if home.ok else []
    selling = [link for link in anchors if _SELLING.search(link.text) or _SELLING.search(link.href)]
    base = home.final_url or home.url
    linked = next(
        (
            urljoin(base, link.href)
            for link in anchors
            if (_PRICING.search(link.text) or _PRICING.search(link.href))
            and urljoin(base, link.href).startswith(site.origin)
        ),
        None,
    )
    pricing = await site.get("/pricing")
    pricing_ok = pricing.ok and pricing.is_html
    if not selling and not pricing_ok:
        return not_applicable("The site shows no sign of selling online.")
    pages = [page for page in (home, pricing) if page.ok]
    if linked and linked != pricing.url:
        linked_page = await site.get(linked)
        if linked_page.ok:
            pages.append(linked_page)
    evidence = [page.url for page in pages]
    for page in pages:
        if _priced(page.document.json_ld):
            return passed(f"{page.url} gives prices as structured data.", evidence=evidence)
    return failed(
        "The site sells or shows prices, but no page read has an Offer or Product with a price "
        "in JSON-LD.",
        evidence=evidence,
    )
