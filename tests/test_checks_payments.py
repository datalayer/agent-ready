# Copyright (c) 2025-2026 Datalayer, Inc.
#
# BSD 3-Clause License

"""The payments checks: can an agent pay you?"""

from __future__ import annotations

import json
import re

import agent_ready.checks.payments  # noqa: F401 - importing declares the checks
from agent_ready.registry import CATALOGUE

BROCHURE = "<html><head><title>Bakery</title></head><body><a href='/about'>About</a></body></html>"
SHOP = "<html><body><a href='/pricing'>Pricing</a><a href='/cart'>Cart</a></body></html>"


def with_json_ld(node: dict) -> str:
    return (
        "<html><head><script type='application/ld+json'>"
        + json.dumps(node)
        + "</script></head><body><a href='/pricing'>Pricing</a></body></html>"
    )


async def run(check_id: str, site):
    try:
        return await CATALOGUE[check_id].run(site)
    finally:
        await site.close()


def test_payments_checks_are_described():
    checks = [spec for spec in CATALOGUE.values() if spec.layer == "payments"]
    ids = [spec.id for spec in checks]
    assert len(ids) == len(set(ids)) == 5
    for spec in checks:
        assert re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", spec.id)
        assert spec.why and spec.why.endswith(".")
        assert spec.fix and spec.fix.endswith(".")
        assert "kept" not in (spec.why + spec.fix).lower()
    # A site that sells nothing online loses no points: the layer counts once a protocol is there.
    assert all(spec.bonus for spec in checks)
    assert CATALOGUE["product-offers"].layer == "accessibility"


# x402.


async def test_x402_passes_with_well_known(make_site):
    site = make_site({"/": BROCHURE, "/.well-known/x402": {"x402Version": 1, "resources": []}})
    assert (await run("x402", site)).status == "pass"


async def test_x402_passes_with_a_402_answer(make_site):
    body = {"x402Version": 1, "accepts": [{"scheme": "exact", "network": "base"}]}
    assert (await run("x402", make_site({"/": (402, body)}))).status == "pass"


async def test_x402_warns_on_a_mention_only(make_site):
    site = make_site({"/": BROCHURE, "/llms.txt": "# Acme\n\nWe accept x402 payments."})
    outcome = await run("x402", site)
    assert outcome.status == "warning"
    assert "llms.txt" in outcome.details


async def test_x402_fails_without_sign(make_site):
    assert (await run("x402", make_site({"/": BROCHURE}))).status == "fail"


# MPP.


async def test_mpp_passes_with_well_known(make_site):
    site = make_site({"/": BROCHURE, "/.well-known/mpp.json": {"methods": ["card"]}})
    assert (await run("mpp", site)).status == "pass"


async def test_mpp_passes_with_payment_challenge(make_site):
    challenge = (402, {"www-authenticate": 'Payment realm="api"'}, "Payment required")
    assert (await run("mpp", make_site({"/": challenge}))).status == "pass"


async def test_mpp_fails_without_sign(make_site):
    assert (await run("mpp", make_site({"/": BROCHURE}))).status == "fail"


# UCP.


async def test_ucp_passes(make_site):
    profile = {"ucp": {"version": "2026-01-11", "services": {}}}
    assert (await run("ucp", make_site({"/.well-known/ucp": profile}))).status == "pass"


async def test_ucp_warns_on_unknown_json(make_site):
    assert (await run("ucp", make_site({"/.well-known/ucp": {"hello": 1}}))).status == "warning"


async def test_ucp_fails_on_html(make_site):
    assert (await run("ucp", make_site({"*": BROCHURE}))).status == "fail"


# ACP.


async def test_acp_passes_with_well_known(make_site):
    site = make_site({"/": BROCHURE, "/.well-known/acp.json": {"feed": "/feed.json"}})
    assert (await run("acp", site)).status == "pass"


async def test_acp_passes_with_openapi_checkout(make_site):
    document = {"openapi": "3.1.0", "paths": {"/checkout_sessions": {"post": {}}}}
    site = make_site({"/": BROCHURE, "/openapi.json": document})
    outcome = await run("acp", site)
    assert outcome.status == "pass"
    assert "checkout_sessions" in outcome.details


async def test_acp_fails_without_sign(make_site):
    assert (await run("acp", make_site({"/": BROCHURE}))).status == "fail"


# AP2.


async def test_ap2_passes_with_agent_card_extension(make_site):
    card = {
        "name": "Acme",
        "capabilities": {
            "extensions": [{"uri": "https://github.com/google-agentic-commerce/ap2/v1"}]
        },
    }
    assert (await run("ap2", make_site({"/.well-known/agent-card.json": card}))).status == "pass"


async def test_ap2_passes_with_well_known(make_site):
    assert (await run("ap2", make_site({"/.well-known/ap2": {"roles": []}}))).status == "pass"


async def test_ap2_fails_with_a_plain_agent_card(make_site):
    card = {"name": "Acme", "capabilities": {"streaming": True}}
    assert (await run("ap2", make_site({"/.well-known/agent.json": card}))).status == "fail"


# Prices.


async def test_product_offers_passes_on_the_homepage(make_site):
    product = {
        "@context": "https://schema.org",
        "@type": "Product",
        "name": "Pro",
        "offers": {"@type": "Offer", "price": "20.00", "priceCurrency": "EUR"},
    }
    assert (await run("product-offers", make_site({"/": with_json_ld(product)}))).status == "pass"


async def test_product_offers_passes_on_the_linked_pricing_page(make_site):
    offer = {"@type": "AggregateOffer", "lowPrice": "0", "priceCurrency": "EUR"}
    home = "<html><body><a href='/plans'>Plans</a></body></html>"
    site = make_site({"/": home, "/plans": with_json_ld(offer)})
    outcome = await run("product-offers", site)
    assert outcome.status == "pass"
    assert "/plans" in outcome.details


async def test_product_offers_fails_when_selling_without_prices(make_site):
    site = make_site({"/": SHOP, "/pricing": "<html><body><p>From 20 EUR.</p></body></html>"})
    assert (await run("product-offers", site)).status == "fail"


async def test_product_offers_ignores_an_offer_without_price(make_site):
    offer = {"@type": "Offer", "name": "Ask us"}
    assert (await run("product-offers", make_site({"/": with_json_ld(offer)}))).status == "fail"


async def test_product_offers_na_when_nothing_is_sold(make_site):
    assert (await run("product-offers", make_site({"/": BROCHURE}))).status == "na"
