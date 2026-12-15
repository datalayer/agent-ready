# Copyright (c) 2025-2026 Datalayer, Inc.
#
# BSD 3-Clause License

"""The audit end to end, on sites made of dictionaries: score, layers, fixes."""

from __future__ import annotations

import httpx
import pytest

from agent_ready.auditors import AgentReadyAuditor, AuditorUnavailable, run_audit
from agent_ready.model import Audit, CheckResult
from agent_ready.registry import catalogue
from agent_ready.scoring import DOOR_CAP, DOOR_CHECKS, LAYERS, grade_of, score_checks


def check(id_, layer="discovery", status="pass", score=None, max_score=1.0, bonus=False):
    score = max_score if score is None else score
    return CheckResult(
        id=id_, name=id_, layer=layer, status=status, score=score, max_score=max_score, bonus=bonus
    )


def test_layer_weights_add_up_to_100_and_door_checks_exist():
    assert sum(weight for _, weight, _ in LAYERS.values()) == 100
    ids = {spec.id for spec in catalogue()}
    assert DOOR_CHECKS <= ids


def test_catalogue_is_complete_and_well_written():
    specs = catalogue()
    assert len(specs) >= 50
    assert {spec.layer for spec in specs} == set(LAYERS)
    for spec in specs:
        assert spec.why.endswith("."), spec.id
        assert spec.fix.endswith("."), spec.id
        assert spec.points > 0, spec.id


def test_a_site_passing_everything_scores_100():
    checks = [check(f"c{i}", layer) for i, layer in enumerate(LAYERS)]
    score, layers, fixes, notes = score_checks(checks)
    assert score == 100 and fixes == [] and notes == []
    assert [layer.percent for layer in layers] == [100, 100, 100, 100]


def test_not_applicable_and_missed_bonus_cost_nothing():
    checks = [
        check("a", "discovery"),
        check("b", "discovery", status="na", score=0),
        check("c", "discovery", status="fail", score=0, bonus=True),
    ]
    score, layers, _, _ = score_checks(checks)
    assert score == 100
    assert layers[3].percent is None  # payments: nothing measured, weight given away


def test_an_earned_bonus_adds_and_never_passes_100():
    checks = [
        check("a", "discovery", status="fail", score=0, max_score=2),
        check("b", "discovery", max_score=2),
        check("c", "discovery", score=2, max_score=2, bonus=True),
    ]
    assert score_checks(checks)[0] == 67


def test_a_closed_door_caps_the_score_and_comes_first():
    checks = [
        check("bot-detection", "accessibility", status="fail", score=0, max_score=4),
        check("a", "accessibility", max_score=40),
        check("b", "discovery", status="fail", score=0, max_score=1),
        check("c", "discovery", max_score=30),
    ]
    score, _, fixes, notes = score_checks(checks)
    assert score == DOOR_CAP
    assert fixes[0].id == "bot-detection"
    assert "capped" in notes[0]


def test_a_fix_gain_is_what_the_score_would_gain():
    checks = [
        check("a", "discovery", status="fail", score=0, max_score=1),
        check("b", "discovery", max_score=1),
        check("c", "usability"),
    ]
    score, _, fixes, _ = score_checks(checks)
    gain = fixes[0].est_score_gain
    checks[0].status, checks[0].score = "pass", 1
    assert score_checks(checks)[0] == pytest.approx(score + gain, abs=1)


def test_a_layer_with_little_to_measure_weighs_less():
    alone = [check("a", "discovery"), check("p", "payments", status="fail", score=0, max_score=3)]
    # Payments measured on 3 of its 6 reference points: half its weight of 15.
    assert score_checks(alone)[0] == round(100 * 20 / 27.5)
    full = [*alone, check("x402", "payments", max_score=3, bonus=True)]
    assert score_checks(full)[0] == round(100 * (20 + 7.5) / 35)


def test_grades_follow_the_thresholds():
    assert [grade_of(s) for s in (100, 95, 86, 70, 48, 28, 27, 0)] == [
        "A+",
        "A+",
        "A",
        "B",
        "C",
        "D",
        "F",
        "F",
    ]


async def test_audit_of_a_decent_site(make_transport, good_site):
    audit = await run_audit(
        "example.com", auditors=[AgentReadyAuditor(transport=make_transport(good_site))]
    )
    report = audit.primary
    assert audit.domain == "example.com" and report.url == "https://example.com"
    assert 25 < report.score < 90
    by_id = {c.id: c for c in report.checks}
    assert by_id["site-reachable"].status == "pass"
    assert by_id["llms-txt"].status == "pass"
    assert by_id["openapi-spec"].status == "fail"
    assert not [c.id for c in report.checks if c.status == "error"]
    assert report.top_fixes and all(fix.recommendation for fix in report.top_fixes)
    gains = [fix.est_score_gain for fix in report.top_fixes if not fix.bonus]
    assert gains == sorted(gains, reverse=True)
    assert Audit.from_dict(audit.to_dict()).to_dict() == audit.to_dict()


async def test_audit_of_a_site_that_turns_agents_away(make_transport, good_site):
    def home(request: httpx.Request) -> httpx.Response:
        if "agent-ready" in request.headers["user-agent"]:
            return httpx.Response(200, headers={"content-type": "text/html"}, text=good_site["/"])
        return httpx.Response(403, headers={"content-type": "text/html"}, text="Access Denied")

    audit = await run_audit(
        "https://example.com",
        auditors=[AgentReadyAuditor(transport=make_transport({**good_site, "/": home}))],
    )
    report = audit.primary
    assert report.score <= DOOR_CAP
    assert report.top_fixes[0].id == "bot-detection"
    assert report.grade == "F"


async def test_an_unreachable_site_is_audited_not_crashed(make_transport):
    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route")

    audit = await run_audit(
        "https://example.com", auditors=[AgentReadyAuditor(transport=make_transport({"*": down}))]
    )
    report = audit.primary
    assert report.score <= DOOR_CAP
    assert {c.id: c for c in report.checks}["site-reachable"].status == "fail"


async def test_an_external_auditor_that_cannot_run_is_said_not_fatal(make_transport, good_site):
    class Broken:
        id, name, sends_to = "ax", "ax (Ora)", "ora.ai"

        async def audit(self, url, progress=None):
            raise AuditorUnavailable("ax is not installed.")

    audit = await run_audit(
        "example.com",
        auditors=[AgentReadyAuditor(transport=make_transport(good_site)), Broken()],
    )
    assert len(audit.reports) == 1
    assert audit.failures == {"ax": "ax is not installed."}


async def test_an_unknown_external_auditor_is_refused():
    with pytest.raises(ValueError, match="No external auditor is named 'nope'"):
        await run_audit("example.com", external=["nope"])


@pytest.mark.parametrize("target", ["", "ftp://example.com", "http://"])
async def test_a_target_that_is_not_a_web_address_is_refused(target):
    with pytest.raises(ValueError):
        await run_audit(target)


async def test_a_rate_limit_on_the_audit_itself_is_asked_again(good_site):
    """A 429 for our own burst is not a site that does not answer."""
    import httpx

    from agent_ready.probe import Site

    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        if seen.count(request.url.path) == 1:
            return httpx.Response(429, headers={"retry-after": "0"}, text="Slow down")
        return httpx.Response(200, headers={"content-type": "text/html"}, text="<h1>Home</h1>")

    site = Site("example.com", transport=httpx.MockTransport(handler))
    try:
        page = await site.home()
    finally:
        await site.close()
    assert page.status == 200 and seen == ["/", "/"]


async def test_checks_for_developers_do_not_apply_to_a_site_with_no_developer_product(
    make_transport,
):
    brochure = "<html><head><title>Bakery</title></head><body><h1>Bread</h1></body></html>"
    report = await AgentReadyAuditor(transport=make_transport({"/": brochure})).audit(
        "https://bakery.example"
    )
    checks = {check.id: check for layer in report.layers for check in layer.checks}
    for id_ in ("mcp-server", "public-api", "openapi-spec", "oauth-metadata", "cli-tool"):
        assert checks[id_].status == "na", id_
        assert "no product for developers" in checks[id_].na_reason
    assert checks["webmcp"].status == "fail"  # for every site, as ax counts it


async def test_checks_for_developers_apply_once_documentation_is_linked(make_transport):
    home = "<html><body><h1>Acme</h1><a href='/docs'>Docs</a></body></html>"
    report = await AgentReadyAuditor(transport=make_transport({"/": home})).audit(
        "https://acme.example"
    )
    checks = {check.id: check for layer in report.layers for check in layer.checks}
    assert checks["mcp-server"].status == "fail"
    assert checks["public-api"].status in ("fail", "warning")


#: The checks an agent server closes by itself: what it serves in front of a site.
SERVED = {"robots-txt", "llms-txt", "api-catalog", "mcp-server-card", "openapi-spec", "mcp-server"}


def test_the_catalogue_says_which_checks_an_agent_server_closes():
    assert {spec.id for spec in catalogue() if spec.agent_server} == SERVED
    # What only the site's owner can change is never said to be closed by a server.
    by_id = {spec.id: spec for spec in catalogue()}
    for owner_only in ("pricing-readable", "known-entity", "trust-pages", "org-schema"):
        assert not by_id[owner_only].agent_server


async def test_fixes_say_whether_an_agent_server_closes_them(make_transport, good_site):
    audit = await run_audit(
        "example.com", auditors=[AgentReadyAuditor(transport=make_transport(good_site))]
    )
    report = audit.primary
    for found in report.checks:
        assert found.closed_by_agent_server == (found.id in SERVED), found.id
    for fix in report.top_fixes:
        assert fix.closed_by_agent_server == (fix.id in SERVED), fix.id
    # The site has no OpenAPI description and no MCP server: a served agent closes both.
    by_id = {c.id: c for c in report.checks}
    assert by_id["openapi-spec"].status == "fail" and by_id["openapi-spec"].closed_by_agent_server
    assert report.score_with_agent_server is not None
    assert report.score < report.score_with_agent_server <= 100
    data = report.to_dict()
    assert data["scoreWithAgentServer"] == report.score_with_agent_server
    assert all("closedByAgentServer" in fix for fix in data["topFixes"])
    assert Audit.from_dict(audit.to_dict()).to_dict() == audit.to_dict()


def test_the_score_with_an_agent_server_is_exact_and_leaves_the_checks_as_they_were():
    from agent_ready.scoring import score_with_agent_server

    served = check("mcp-server", layer="usability", status="fail", score=0, max_score=10)
    served.closed_by_agent_server = True
    owner = check("pricing", layer="usability", status="fail", score=0, max_score=10)
    checks = [served, owner, check("ok", layer="usability", max_score=10)]
    score, *_ = score_checks(checks)
    assert score == 33
    assert score_with_agent_server(checks) == 67
    assert (served.status, served.score) == ("fail", 0)
    # Nothing open that a server closes: no second figure.
    assert score_with_agent_server([owner, check("ok", layer="usability")]) is None
