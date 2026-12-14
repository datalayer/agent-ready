# Copyright (c) 2025-2026 Datalayer, Inc.
#
# BSD 3-Clause License

"""ax as an external auditor: its command, its result mapped, its failures said."""

from __future__ import annotations

import json
import stat
import sys

import pytest

from agent_ready.auditors import AuditorUnavailable, AxAuditor
from agent_ready.auditors.ax import AX_COMMAND_VARIABLE, ax_command, report_from_ax

AX_RESULT = {
    "contractVersion": "1.8.0",
    "domain": "example.com",
    "url": "https://ora.ai/example.com",
    "score": 17,
    "scoreMax": 100,
    "grade": "F",
    "ctaMessage": "You're invisible to agents right now. That's fixable.",
    "scannedAt": "2026-08-13T08:46:58.469Z",
    "durationMs": 5149,
    "analysisStatus": "complete",
    "layers": [
        {
            "id": "discovery",
            "name": "Discovery",
            "score": 4,
            "maxScore": 12,
            "checks": [
                {
                    "id": "ard-catalog",
                    "name": "ARD / ai-catalog",
                    "status": "fail",
                    "score": 0,
                    "maxScore": 3,
                    "maturity": "verified",
                    "tier": "required",
                    "specUrl": "https://agenticresourcediscovery.org/",
                    "details": "No /.well-known/ai-catalog.json",
                    "recommendation": "Publish a catalog.",
                    "estScoreGain": 5.6,
                },
                {"id": "skills", "status": "pending", "score": 0, "maxScore": 1},
            ],
        },
        {"id": "payments", "name": "Payments", "score": 0, "maxScore": 0, "checks": []},
        {"id": "unknown-layer", "checks": []},
    ],
    "topFixes": [
        {
            "id": "ard-catalog",
            "layerId": "discovery",
            "name": "ARD / ai-catalog",
            "estScoreGain": 5.6,
            "bonus": False,
            "recommendation": "Publish a catalog.",
        }
    ],
}


def test_ax_result_is_mapped_onto_our_report():
    report = report_from_ax(AX_RESULT, "https://example.com")
    assert (report.auditor, report.score, report.grade) == ("ax", 17, "F")
    assert report.report_url == "https://ora.ai/example.com"
    assert [layer.id for layer in report.layers] == ["discovery", "payments"]
    discovery, payments = report.layers
    assert round(discovery.percent) == 33 and payments.percent is None
    assert discovery.question == "Can an agent find you?"
    failing, pending = discovery.checks
    assert failing.status == "fail" and failing.est_score_gain == 5.6
    assert pending.status == "na"
    assert report.top_fixes[0].layer == "discovery"
    assert "ora.ai" in report.notes[0]


def test_ax_command_is_the_configured_one(monkeypatch):
    monkeypatch.setenv(AX_COMMAND_VARIABLE, "node /opt/ax/dist/main.cjs")
    assert ax_command() == ["node", "/opt/ax/dist/main.cjs"]


def test_ax_command_says_how_to_get_ax_when_there_is_none(monkeypatch):
    monkeypatch.delenv(AX_COMMAND_VARIABLE, raising=False)
    monkeypatch.setattr("shutil.which", lambda name: None)
    with pytest.raises(AuditorUnavailable, match="ax is not installed"):
        ax_command()


def fake_ax(tmp_path, body: str, code: int = 0) -> str:
    script = tmp_path / "ax"
    script.write_text(
        f"#!{sys.executable}\nimport sys\nsys.stdout.write({body!r})\nsys.exit({code})\n"
    )
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return str(script)


async def test_ax_is_run_and_its_answer_read(tmp_path, monkeypatch):
    monkeypatch.setenv(AX_COMMAND_VARIABLE, fake_ax(tmp_path, json.dumps(AX_RESULT)))
    report = await AxAuditor().audit("example.com")
    assert report.score == 17 and report.url == "https://example.com"


async def test_ax_failing_says_its_own_sentence(tmp_path, monkeypatch):
    envelope = json.dumps({"error": {"code": "RATE_LIMITED", "message": "Too many scans today"}})
    monkeypatch.setenv(AX_COMMAND_VARIABLE, fake_ax(tmp_path, envelope, code=3))
    with pytest.raises(AuditorUnavailable, match=r"Too many scans today\."):
        await AxAuditor().audit("example.com")


async def test_ax_answering_nonsense_is_said(tmp_path, monkeypatch):
    monkeypatch.setenv(AX_COMMAND_VARIABLE, fake_ax(tmp_path, "hello"))
    with pytest.raises(AuditorUnavailable, match="not its JSON result"):
        await AxAuditor().audit("example.com")
