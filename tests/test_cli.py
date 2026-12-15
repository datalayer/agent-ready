# Copyright (c) 2025-2026 Datalayer, Inc.
#
# BSD 3-Clause License

"""The CLI: its three names, its commands, its exit codes, its files."""

from __future__ import annotations

import json
import re
from importlib.metadata import entry_points

import pytest
import typer
from reactor.cli import help_style_violations
from typer.testing import CliRunner

from agent_ready import cli
from agent_ready.auditors import AgentReadyAuditor, run_audit
from agent_ready.cli import app
from agent_ready.reactor_extension import agent_plugin, plugin

runner = CliRunner()
ENV = {"COLUMNS": "200", "NO_COLOR": "1", "TERM": "dumb"}


def plain(text: str) -> str:
    return re.sub(r"\x1b\[[0-9;]*m", "", text)


@pytest.fixture
def offline(monkeypatch, make_transport, good_site):
    """The CLI's audit, on the dictionary site."""

    asked = []

    def audit(urls, external, quiet, public_only=None, files=False):
        import asyncio

        asked.append((list(urls), list(external)))
        MODES.append(public_only)
        FILES.append(files)
        return [
            asyncio.run(
                run_audit(url, auditors=[AgentReadyAuditor(transport=make_transport(good_site))])
            )
            for url in urls
        ]

    monkeypatch.setattr(cli, "_audit", audit)
    return asked


#: The `public_only` each offline audit was asked with.
MODES: list = []
#: Whether each offline audit was asked to draft the site's files too.
FILES: list = []


def test_help_lists_the_commands():
    result = runner.invoke(app, ["--help"], env=ENV)
    assert result.exit_code == 0
    for command in (
        "audit",
        "report",
        "fix",
        "checks",
        "generate-files",
        "journey",
        "learn",
        "run",
        "skill",
        "webmcp-audit",
    ):
        assert command in plain(result.output)


def test_help_follows_the_house_style():
    host = typer.Typer(name="datalayer")
    host.command("other", help="Do the other thing.")(lambda: None)
    plugin()[1].provide_cli(host)
    assert help_style_violations(host) == []


def test_agent_ready_is_a_group_of_the_datalayer_cli():
    host = typer.Typer(name="datalayer")
    host.command("other")(lambda: None)
    plugin()[1].provide_cli(host)
    result = runner.invoke(host, ["agent-ready", "checks", "--layer", "payments"], env=ENV)
    assert result.exit_code == 0 and "x402" in plain(result.output)


def test_ready_is_a_group_of_the_agent_cli():
    host = typer.Typer(name="agent")
    host.command("other")(lambda: None)
    agent_plugin()[1].provide_cli(host)
    result = runner.invoke(host, ["ready", "checks", "--json"], env=ENV)
    assert result.exit_code == 0
    catalogue = json.loads(result.output)
    assert sum(layer["weight"] for layer in catalogue["layers"]) == 100
    assert len(catalogue["checks"]) >= 50


def test_the_entry_points_are_advertised():
    advertised = {
        group: {e.name: e.value for e in entry_points(group=group)}.get("agent-ready")
        for group in ("agent.cli", "datalayer.cli", "datalayer.reactor.cli")
    }
    if not any(advertised.values()):
        pytest.skip("agent-ready is not installed in this environment.")
    assert advertised == {
        "agent.cli": "agent_ready.reactor_extension:agent_plugin",
        "datalayer.cli": "agent_ready.reactor_extension:plugin",
        "datalayer.reactor.cli": "agent_ready.reactor_extension:plugin",
    }


def test_audit_prints_the_report_and_writes_both_files(offline, tmp_path):
    result = runner.invoke(app, ["audit", "example.com", "--out", str(tmp_path)], env=ENV)
    output = plain(result.output)
    assert result.exit_code == 0, output
    assert "Datalayer  example.com" in output and "Fix these first" in output
    folder = tmp_path / "example.com"
    assert (folder / "report.md").read_text().startswith("# Agent readiness of example.com")
    assert json.loads((folder / "report.json").read_text())["domain"] == "example.com"


def test_audit_as_json_saves_nothing(offline, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["audit", "example.com", "--json"], env=ENV)
    assert result.exit_code == 0
    assert json.loads(result.output)["reports"][0]["auditor"] == "agent-ready"
    assert list(tmp_path.iterdir()) == []


def test_audit_under_the_minimum_exits_with_1(offline, tmp_path):
    result = runner.invoke(app, ["audit", "example.com", "--min-score", "99", "--no-save"], env=ENV)
    assert result.exit_code == 1
    assert "under the required minimum 99" in plain(result.output)


def test_a_wrong_address_exits_with_2():
    result = runner.invoke(app, ["audit", "ftp://example.com", "--no-save"], env=ENV)
    assert result.exit_code == 2
    assert "is not a web address" in plain(result.output)


def test_fix_reads_a_saved_report(offline, tmp_path):
    runner.invoke(app, ["audit", "example.com", "--out", str(tmp_path)], env=ENV)
    result = runner.invoke(
        app, ["fix", str(tmp_path / "example.com"), "--check", "openapi-spec"], env=ENV
    )
    assert result.exit_code == 0
    assert "`openapi-spec`" in result.output
    unknown = runner.invoke(app, ["fix", str(tmp_path / "example.com"), "-c", "nope"], env=ENV)
    assert unknown.exit_code == 2


def test_report_says_when_the_web_report_is_not_built(offline, tmp_path, monkeypatch):
    from agent_ready.web import server

    monkeypatch.setattr(server, "STATIC", tmp_path / "nothing")
    monkeypatch.setattr(
        server.ReportServer.__init__,
        "__kwdefaults__",
        {**server.ReportServer.__init__.__kwdefaults__, "static": tmp_path / "nothing"},
    )
    result = runner.invoke(
        app, ["report", "example.com", "--out", str(tmp_path), "--no-open"], env=ENV
    )
    assert result.exit_code == 2
    assert "The web report is not built here" in plain(result.output)
    assert (tmp_path / "example.com" / "report.md").is_file()


def test_several_sites_are_compared(offline, tmp_path):
    result = runner.invoke(
        app, ["audit", "example.com", "example.org", "--out", str(tmp_path)], env=ENV
    )
    output = plain(result.output)
    assert result.exit_code == 0, output
    assert "2 sites compared" in output
    assert "example.com" in output and "example.org" in output
    comparison = (tmp_path / "comparison.md").read_text()
    assert comparison.startswith("# Agent readiness compared: 2 sites")
    assert "(example.org/report.md)" in comparison
    assert len(json.loads((tmp_path / "comparison.json").read_text())["audits"]) == 2
    for domain in ("example.com", "example.org"):
        assert (tmp_path / domain / "report.md").is_file()
        assert (tmp_path / domain / "report.json").is_file()


def test_several_sites_as_json_and_under_the_minimum(offline):
    result = runner.invoke(
        app, ["audit", "example.com", "example.org", "--json", "--min-score", "99"], env=ENV
    )
    assert result.exit_code == 1
    start = result.output.index("{")
    end = result.output.rindex("}") + 1
    assert [a["domain"] for a in json.loads(result.output[start:end])["audits"]] == [
        "example.com",
        "example.org",
    ]
    assert "Under the required minimum 99: example.com" in plain(result.output)


def test_a_site_named_twice_is_refused(offline):
    result = runner.invoke(
        app, ["audit", "example.com", "https://example.com", "--no-save"], env=ENV
    )
    assert result.exit_code == 2
    assert "example.com is there more than once" in plain(result.output)


def test_report_reads_ax_beside_ours_unless_local(offline, tmp_path, monkeypatch):
    from agent_ready.web import WebReportNotBuilt

    def no_server(*args, **kwargs):
        raise WebReportNotBuilt()

    monkeypatch.setattr("agent_ready.web.serve_report", no_server)
    with_ax = runner.invoke(app, ["report", "example.com", "--out", str(tmp_path)], env=ENV)
    assert "ax scans from ora.ai" in plain(with_ax.output)
    runner.invoke(app, ["report", "example.com", "--out", str(tmp_path), "--local"], env=ENV)
    assert [external for _, external in offline] == [["ax"], []]


def test_report_drafts_the_files_the_audit_does_not(offline, tmp_path, monkeypatch):
    monkeypatch.setattr("agent_ready.web.serve_report", lambda audits, **options: None)
    FILES.clear()
    runner.invoke(app, ["audit", "example.com", "--out", str(tmp_path)], env=ENV)
    result = runner.invoke(
        app, ["report", "example.com", "--out", str(tmp_path), "--local", "--no-open"], env=ENV
    )
    assert result.exit_code == 0, plain(result.output)
    assert FILES == [False, True]


async def test_the_files_are_drafted_beside_the_audit(monkeypatch, make_transport, good_site):
    from agent_ready import probe

    real = probe.Site

    def offline_site(url, **options):
        options.pop("public_only", None)
        return real(url, transport=make_transport(good_site), **options)

    monkeypatch.setattr(probe, "Site", offline_site)
    monkeypatch.setattr(
        "agent_ready.auditors.AgentReadyAuditor",
        lambda **options: AgentReadyAuditor(transport=make_transport(good_site)),
    )
    [audit] = await cli._audit_sites(["https://example.com"], [], files=True)
    states = {one.state for one in audit.files}
    assert states <= {"drafted", "published", "not_drafted"} and audit.files
    assert all(one.reason for one in audit.files)
    assert audit.to_dict()["files"][0]["state"] in states


def test_report_opens_saved_reports_together(offline, tmp_path, monkeypatch):
    shown = []
    monkeypatch.setattr(
        "agent_ready.web.serve_report",
        lambda audits, **options: shown.append((audits, options["rescan"])),
    )
    runner.invoke(app, ["audit", "example.com", "example.org", "--out", str(tmp_path)], env=ENV)
    offline.clear()
    result = runner.invoke(app, ["report", str(tmp_path), "--no-open"], env=ENV)
    assert result.exit_code == 0, plain(result.output)
    audits, rescan = shown[0]
    assert [a.domain for a in audits] == ["example.com", "example.org"]
    assert rescan is None and offline == []


def test_skill_prints_and_installs(tmp_path):
    printed = runner.invoke(app, ["skill"], env=ENV)
    assert printed.exit_code == 0 and printed.output.startswith("---\nname: agent-ready\n")
    installed = runner.invoke(app, ["skill", "--install", "--dir", str(tmp_path)], env=ENV)
    assert installed.exit_code == 0
    assert (tmp_path / "agent-ready" / "SKILL.md").read_text().startswith("---\nname: agent-ready")


def test_an_unknown_layer_is_refused():
    result = runner.invoke(app, ["checks", "--layer", "nope"], env=ENV)
    assert result.exit_code == 2 and "No layer is named 'nope'" in plain(result.output)


def test_learn_prints_the_loop_from_the_commands_that_exist():
    result = runner.invoke(app, ["learn", "--json"], env=ENV)
    assert result.exit_code == 0
    steps = json.loads(result.output)["steps"]
    commands = [step["command"].split()[1] for step in steps if step["command"]]
    assert commands == ["audit", "fix", "generate-files", "audit", "journey", "run"]
    assert all(step["does"] and step["does"].endswith(".") for step in steps if step["command"])
    text = plain(runner.invoke(app, ["learn"], env=ENV).output)
    assert "1. Audit the site." in text and 'agent-ready run "<goal>" --domain <site>' in text


def test_journey_says_the_intent_it_picked_and_exits_0_whatever_the_verdict(monkeypatch):
    from agent_ready import journey

    async def run_journey(site, *, agent, intent):
        assert intent is None
        return journey.Journey(
            site.url,
            agent,
            "pricing",
            "What does it cost?",
            "unsatisfied",
            "Turned away.",
            blocked=True,
            picked=True,
        )

    monkeypatch.setattr(journey, "run_journey", run_journey)
    result = runner.invoke(app, ["journey", "example.com"], env=ENV)
    output = plain(result.output)
    assert result.exit_code == 0, output
    assert "No --intent given: pricing, the first the homepage links to." in output
    assert "unsatisfied  blocked  Turned away." in output
    data = json.loads(runner.invoke(app, ["journey", "example.com", "--json"], env=ENV).output)
    assert data["verdict"] == "unsatisfied" and data["blocked"] is True
    assert data["intentPicked"] is True


def test_public_only_reaches_the_audit(offline, tmp_path):
    result = runner.invoke(app, ["audit", "example.com", "--public-only", "--no-save"], env=ENV)
    assert result.exit_code == 0, plain(result.output)
    assert MODES[-1] is True
    result = runner.invoke(app, ["audit", "example.com", "--no-save"], env=ENV)
    assert result.exit_code == 0 and MODES[-1] is None
