# Copyright (c) 2025-2026 Datalayer, Inc.
#
# BSD 3-Clause License

"""Our score is held close to ax's, the reference.

Two guards. The contract, always run: each check that has a counterpart in ax
sits in ax's layer with ax's points, bonus flag and audience, so a change to
one of them is a decision, not an accident. The real sites, run on request
(`AGENT_READY_LIVE=1 python -m pytest tests/test_ax_parity.py`): each
reference site is audited over the network and our score must land within the
tolerance of ax's reading in `parity/ax_reference.json`.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from agent_ready.auditors import AgentReadyAuditor
from agent_ready.registry import catalogue
from agent_ready.scoring import LAYERS

REFERENCE = json.loads((Path(__file__).parent / "parity" / "ax_reference.json").read_text())

D, A, U, P = "discovery", "accessibility", "usability", "payments"

#: Our check: (ax's check, layer, points, bonus, for developers only).
AX_CONTRACT: dict[str, tuple[str, str, float, bool, bool]] = {
    # Discovery
    "ard": ("ard-catalog", D, 1, False, False),
    "robots-ai-policy": ("robots-ai-policy-quality", D, 1, False, False),
    "search-bots-allowed": ("noindex-directives", D, 1, False, False),
    "npm-sdk-package": ("npm-sdk-package", D, 1, False, True),
    "known-entity": ("brand-search-accuracy", D, 3, False, False),
    "ai-catalog": ("ai-catalog-published", D, 1, True, False),
    # Accessibility
    "sitemap": ("sitemap", A, 1, False, False),
    "content-in-html": ("content-no-js", A, 5, False, False),
    "bot-detection": ("bot-detection", A, 2, False, False),
    "user-agents-allowed": ("robots-agent-user-policy", A, 1, False, False),
    "llms-txt": ("llms-txt-exists", A, 1, False, False),
    "llms-txt-format": ("llms-txt-formatting", A, 2, False, False),
    "llms-txt-links": ("llms-txt-links-resolve", A, 2, False, False),
    "structured-data": ("json-ld", A, 2, False, False),
    "pricing-readable": ("pricing-info", A, 3, False, False),
    "docs-reachable": ("public-api-docs", A, 4, False, True),
    "agent-instructions": ("agent-instruction", A, 1, False, False),
    "entity-linking": ("json-ld-entity-linking", A, 1, False, False),
    "metadata": ("metadata-completeness", A, 1, False, False),
    "org-schema": ("org-schema-completeness", A, 1, False, False),
    "trust-pages": ("trust-anchors", A, 1, False, False),
    "redirect-hygiene": ("redirect-hygiene", A, 1, False, False),
    "page-size": ("page-token-budget", A, 1, False, False),
    "https": ("docs-auth-gate", A, 1, False, False),
    "openapi-spec": ("openapi-spec", A, 8, False, True),
    "developer-portal": ("developer-portal", A, 5, False, True),
    "site-reachable": ("agent-crawler-reachability", A, 1, False, False),
    "link-headers": ("link-headers-discovery", A, 1, True, False),
    "a2a-agent-card": ("a2a-agent-card", A, 2, True, False),
    "agent-skills-index": ("agent-discovery-file", A, 2, True, False),
    "mcp-server-card": ("mcp-well-known-discovery", A, 2, True, False),
    "api-catalog": ("api-catalog-rfc9727", A, 2, True, False),
    "markdown-negotiation": ("markdown-negotiation", A, 1, True, False),
    "markdown-alternate": ("markdown-link-alternate", A, 1, True, False),
    "llms-full-txt": ("modular-llms-txt", A, 1, True, False),
    "markdown-url-fallback": ("markdown-url-fallback", A, 2, True, False),
    "pricing-md": ("pricing-md", A, 2, True, False),
    # Usability
    "public-api": ("public-api", U, 8, False, True),
    "oauth-metadata": ("oauth-support", U, 5, False, True),
    "oauth-scopes": ("scoped-permissions", U, 5, False, True),
    "no-captcha": ("onboarding-friction", U, 2, False, True),
    "mcp-server": ("mcp-server", U, 10, False, True),
    "webmcp": ("webmcp", U, 8, False, False),
    "json-errors": ("json-error-responses", U, 3, False, True),
    "cli-tool": ("cli-tool", U, 3, False, True),
    "openapi-quality": ("api-schema-analysis + function-calling-compat", U, 4, False, True),
    "real-404": ("agent-friendly-404, the status", U, 1, False, False),
    "agent-friendly-404": ("agent-friendly-404, the body", U, 1, False, False),
    "oauth-protected-resource": ("oauth-protected-resource", U, 2, True, False),
    "web-bot-auth": ("web-bot-auth-directory", U, 2, True, False),
    "auth-md": ("auth-md", U, 2, True, False),
    "mcp-server-card-quality": ("mcp-server-card", U, 2, True, False),
    "nlweb-ask": ("nlweb-ask", U, 1, True, False),
    # Usability, a live MCP session
    "mcp-handshake": ("mcp-transport-modern", U, 1, True, True),
    "mcp-server-identity": ("mcp-server-identity", U, 1, False, True),
    "mcp-tools-listed": ("mcp-tool-listing", U, 3, False, True),
    "mcp-tool-descriptions": ("mcp-tool-descriptions", U, 4, False, True),
    "mcp-tool-schemas": ("mcp-param-schemas", U, 3, False, True),
    "mcp-tool-names": ("mcp-tool-naming", U, 2, False, True),
    "mcp-tool-annotations": ("mcp-tool-annotations", U, 3, False, True),
    "mcp-auth-challenge": ("mcp-auth-mechanism, the challenge", U, 2, False, True),
}

#: ax's share of the score per layer.
AX_WEIGHTS = {D: 20, A: 30, U: 35, P: 15}


def test_the_layers_weigh_what_ax_gives_them() -> None:
    assert {layer: weight for layer, (_, weight, _) in LAYERS.items()} == AX_WEIGHTS


@pytest.mark.parametrize("check_id", sorted(AX_CONTRACT))
def test_a_check_is_declared_as_its_counterpart_in_ax(check_id: str) -> None:
    ax_check, layer, points, bonus, developers = AX_CONTRACT[check_id]
    spec = {spec.id: spec for spec in catalogue()}[check_id]
    declared = (spec.layer, spec.points, spec.bonus, spec.audience == "developers")
    assert declared == (layer, points, bonus, developers), (
        f"{check_id} differs from ax's {ax_check}"
    )


def test_what_ax_does_not_count_is_a_bonus_here() -> None:
    """A check with no counterpart in ax may add to a score, never take from it."""
    extra = [spec.id for spec in catalogue() if spec.id not in AX_CONTRACT and not spec.bonus]
    assert extra == []


def test_payments_never_costs_a_site_that_takes_none() -> None:
    assert all(spec.bonus for spec in catalogue() if spec.layer == P)


def test_the_reference_is_usable() -> None:
    assert len(REFERENCE["sites"]) >= 5
    assert not set(REFERENCE["sites"]) & set(REFERENCE["notCompared"])
    for reading in REFERENCE["sites"].values():
        assert 0 <= reading["score"] <= 100


# The real sites.

live = pytest.mark.skipif(
    os.environ.get("AGENT_READY_LIVE") != "1",
    reason="Audits real sites over the network: set AGENT_READY_LIVE=1 to run.",
)
_SCORES: dict[str, int] = {}


@live
@pytest.mark.parametrize("domain", sorted(REFERENCE["sites"]))
async def test_a_real_site_scores_close_to_ax(domain: str) -> None:
    report = await AgentReadyAuditor().audit(f"https://{domain}")
    _SCORES[domain] = report.score
    ax = REFERENCE["sites"][domain]["score"]
    gap = abs(report.score - ax)
    assert gap <= REFERENCE["tolerance"], (
        f"{domain}: ours {report.score}, ax {ax} ({REFERENCE['scannedAt']}), {gap} points apart"
    )


@live
def test_the_real_sites_stay_close_on_average() -> None:
    if len(_SCORES) < len(REFERENCE["sites"]):
        pytest.skip("Not every reference site was audited in this run.")
    gaps = [abs(score - REFERENCE["sites"][domain]["score"]) for domain, score in _SCORES.items()]
    mean = sum(gaps) / len(gaps)
    assert mean <= REFERENCE["meanTolerance"], f"Mean distance to ax: {mean:.1f} points"
