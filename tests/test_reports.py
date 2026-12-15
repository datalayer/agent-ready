# Copyright (c) 2025-2026 Datalayer, Inc.
#
# BSD 3-Clause License

"""The reports a person reads: markdown, the fix prompt, the web page and its server."""

from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request

import pytest

from agent_ready.auditors import AgentReadyAuditor, run_audit
from agent_ready.auditors.ax import report_from_ax
from agent_ready.model import Audit
from agent_ready.render import comparison_report, fix_prompt, markdown_report
from agent_ready.web import ReportServer, WebReportNotBuilt
from agent_ready.web.pages import BUNDLE, report_page
from agent_ready.web.server import page_data


@pytest.fixture
async def audit(make_transport, good_site) -> Audit:
    return await run_audit(
        "example.com", auditors=[AgentReadyAuditor(transport=make_transport(good_site))]
    )


def test_markdown_report_reads_top_down(audit):
    text = markdown_report(audit)
    lines = text.splitlines()
    assert lines[0] == "# Agent readiness of example.com"
    assert f"**{audit.primary.score} / 100 · grade {audit.primary.grade}**" in text
    order = [text.index(part) for part in ("| Layer |", "### Fix these first", "### Discovery")]
    assert order == sorted(order)
    for layer in ("Discovery", "Accessibility", "Usability", "Payments"):
        assert f"| {layer} |" in text
    assert "`openapi-spec`" in text
    assert "agent-ready audit https://example.com" in text


def test_markdown_report_adds_a_second_reading_and_a_failed_one(audit):
    ax = report_from_ax(
        {
            "domain": "example.com",
            "score": 17,
            "grade": "F",
            "layers": [],
            "topFixes": [],
            "url": "https://ora.ai/example.com",
        },
        audit.url,
    )
    audit.reports.append(ax)
    audit.failures["other"] = "It is not installed."
    text = markdown_report(audit)
    assert "## Second reading: ax (Ora)" in text
    assert "**17 / 100 · grade F**" in text
    assert "Full report: https://ora.ai/example.com" in text
    readings = text[text.index("## The readings") : text.index("## Datalayer")]
    assert f"| Datalayer | **{audit.primary.score} / 100** | {audit.primary.grade} |" in readings
    assert "| ax (Ora) | **17 / 100** | F | – | – | – | – |" in readings
    assert "| other | not available |" in readings
    assert "other did not run: It is not installed." in readings


def test_one_reading_has_no_readings_table(audit):
    assert "## The readings" not in markdown_report(audit)


def other_site(audit: Audit, domain: str, score: int) -> Audit:
    other = Audit.from_dict(audit.to_dict())
    other.domain, other.url = domain, f"https://{domain}"
    other.reports[0].domain, other.reports[0].score = domain, score
    return other


def test_the_comparison_ranks_the_sites_and_says_where_they_differ(audit):
    low = other_site(audit, "low.example", 12)
    low.reports[0].layers[0].checks[0].status = (
        "fail" if audit.primary.layers[0].checks[0].status == "pass" else "pass"
    )
    low.reports.append(
        report_from_ax({"domain": "low.example", "score": 7, "grade": "F", "layers": []}, low.url)
    )
    text = comparison_report([low, audit])
    assert text.startswith("# Agent readiness compared: 2 sites")
    # Ours and its layers together; the other auditor's score is the last column.
    assert (
        "| # | Site | Datalayer | Discovery | Accessibility | Usability | Payments | ax (Ora) |"
        in text
    )
    assert text.index("| 1 | [example.com](example.com/report.md)") < text.index(
        "| 2 | [low.example](low.example/report.md) | **12"
    )
    assert next(line for line in text.splitlines() if "low.example/report.md" in line).endswith(
        "| 7 (F) |"
    )
    differ = text[text.index("## Where they differ") :]
    assert audit.primary.layers[0].checks[0].name in differ
    assert "agent-ready audit https://low.example https://example.com" in text


def test_fix_prompt_names_the_top_fixes_in_order(audit):
    report = audit.primary
    prompt = fix_prompt(report)
    positions = [prompt.index(f"`{fix.id}`") for fix in report.top_fixes]
    assert positions == sorted(positions)
    assert "do not invent facts" in prompt


def test_fix_prompt_for_chosen_checks(audit):
    prompt = fix_prompt(audit.primary, ["openapi-spec"])
    assert "`openapi-spec`" in prompt and "`mcp-server`" not in prompt
    assert fix_prompt(audit.primary, ["site-reachable"]).startswith("Nothing to fix")
    with pytest.raises(ValueError, match="No such check in this report: nope"):
        fix_prompt(audit.primary, ["nope"])


def test_the_page_carries_the_audit_and_cannot_be_broken_out_of(audit):
    audit.primary.summary = "</script><script>alert(1)</script>"
    page = report_page(page_data([audit]), "Agent readiness of <example>")
    assert "</script><script>alert(1)" not in page
    assert "<title>Agent readiness of &lt;example></title>" in page
    start = page.index('type="application/json">') + len('type="application/json">')
    data = json.loads(page[start : page.index("</script>", start)])
    reports = data["audits"][0]["reports"]
    assert reports[0]["summary"] == "</script><script>alert(1)</script>"
    assert reports[0]["fixPrompt"].startswith("Make example.com")
    assert data["version"]
    assert f'src="/{BUNDLE}"' in page


def test_the_server_says_when_the_web_report_is_not_built(audit, tmp_path):
    with pytest.raises(WebReportNotBuilt, match="npm run build"):
        ReportServer([audit], static=tmp_path)


@pytest.fixture
def served(audit, tmp_path):
    (tmp_path / BUNDLE).write_text("// the bundle")
    scans = []

    def rescan() -> list[Audit]:
        scans.append(1)
        again = Audit.from_dict(audit.to_dict())
        again.reports[0].score = 99
        return [again]

    server = ReportServer([audit], rescan=rescan, static=tmp_path)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server, scans
    server.shutdown()
    server.server_close()


def get(url: str, **headers: str) -> tuple[int, str, str]:
    request = urllib.request.Request(url, headers=headers)  # noqa: S310 - localhost
    try:
        with urllib.request.urlopen(request, timeout=5) as response:  # noqa: S310
            return response.status, response.headers["Content-Type"], response.read().decode()
    except urllib.error.HTTPError as error:
        return error.code, "", ""


def test_the_server_serves_the_page_the_reports_and_the_bundle(served):
    server, _ = served
    status, kind, page = get(server.url)
    assert status == 200 and kind.startswith("text/html")
    assert "agent-ready-data" in page
    status, kind, body = get(server.url + "report.md")
    assert status == 200 and kind.startswith("text/markdown")
    assert body.startswith("# Agent readiness of example.com")
    status, kind, body = get(server.url + "report.json")
    assert status == 200 and json.loads(body)["domain"] == "example.com"
    assert get(server.url + BUNDLE)[2] == "// the bundle"


def test_the_reports_download_as_files_named_after_the_site(served):
    from agent_ready.web.server import download_name

    server, _ = served
    for path, name in (
        ("report.md", "agent-ready-example.com.md"),
        ("report.json", "agent-ready-example.com.json"),
    ):
        with urllib.request.urlopen(server.url + path, timeout=5) as response:  # noqa: S310 - localhost
            assert response.headers["Content-Disposition"] == f'attachment; filename="{name}"'
    with urllib.request.urlopen(server.url, timeout=5) as response:  # noqa: S310 - localhost
        assert response.headers["Content-Disposition"] is None
    audit = server.audits[0]
    assert download_name([audit, audit], "md") == "agent-ready-comparison.md"


def test_the_server_audits_again_when_its_page_asks(served):
    server, scans = served
    request = urllib.request.Request(server.url + "audit", method="POST")  # noqa: S310
    with urllib.request.urlopen(request, timeout=5) as response:  # noqa: S310
        data = json.loads(response.read())
    assert scans == [1] and data["audits"][0]["reports"][0]["score"] == 99
    assert json.loads(get(server.url + "report.json")[2])["reports"][0]["score"] == 99


def test_the_server_refuses_another_sites_page(served):
    server, scans = served
    assert get(server.url, Host="evil.example")[0] == 403
    request = urllib.request.Request(  # noqa: S310
        server.url + "audit", method="POST", headers={"Origin": "https://evil.example"}
    )
    with pytest.raises(urllib.error.HTTPError) as refused:
        urllib.request.urlopen(request, timeout=5)  # noqa: S310
    assert refused.value.code == 403 and scans == []


def test_the_server_serves_a_comparison_and_each_sites_report(audit, tmp_path):
    (tmp_path / BUNDLE).write_text("// the bundle")
    server = ReportServer([audit, other_site(audit, "low.example", 12)], static=tmp_path)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        page = get(server.url)[2]
        assert "<title>☰ Agent readiness of 2 sites</title>" in page
        comparison = get(server.url + "report.md")[2]
        assert comparison.startswith("# Agent readiness compared: 2 sites")
        assert "[low.example](/report.md?site=low.example)" in comparison
        assert get(server.url + "report.md?site=low.example")[2].startswith(
            "# Agent readiness of low.example"
        )
        assert len(json.loads(get(server.url + "report.json")[2])["audits"]) == 2
        assert json.loads(get(server.url + "report.json?site=low.example")[2])["domain"] == (
            "low.example"
        )
        assert get(server.url + "report.md?site=nope")[0] == 404
    finally:
        server.shutdown()
        server.server_close()


def test_the_reports_list_the_files_with_their_state_and_why(audit):
    from agent_ready.model import SiteFile

    audit.files = [
        SiteFile(
            "/llms.txt", "drafted", "Drafted: a map | of the site.", "https://example.com/llms.txt"
        ),
        SiteFile("/robots.txt", "published", "You already publish one."),
        SiteFile("/openapi.json", "not_drafted", "No API was found to describe."),
    ]
    text = markdown_report(audit)
    assert "## The files agents look for" in text
    assert "| `/llms.txt` | drafted | Drafted: a map \\| of the site. |" in text
    assert "| `/openapi.json` | not drafted | No API was found to describe. |" in text
    data = page_data([audit])["audits"][0]
    assert [one["state"] for one in data["files"]] == ["drafted", "published", "not_drafted"]
    assert Audit.from_dict(audit.to_dict()).files == audit.files
    broken = audit.to_dict()
    broken["files"][0]["state"] = "maybe"
    with pytest.raises(ValueError, match="not 'maybe'"):
        Audit.from_dict(broken)
    audit.files = []
    assert "## The files agents look for" not in markdown_report(audit)
