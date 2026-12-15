# Copyright (c) 2025-2026 Datalayer, Inc.
#
# BSD 3-Clause License

"""What an audit says: checks, grouped in the four layers, and a score.

One shape for every auditor. Ours fills it from its own checks; an external
auditor (ax) is mapped onto it, so the terminal, the markdown report and the
web report draw any of them the same way.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

Status = Literal["pass", "warning", "fail", "na", "error"]
Tier = Literal["required", "recommended", "emerging"]
LayerId = Literal["discovery", "accessibility", "usability", "payments"]

#: The four layers of agent experience, in the order an agent meets them.
LAYER_IDS: tuple[LayerId, ...] = ("discovery", "accessibility", "usability", "payments")

#: A status that counts neither for nor against a site.
UNSCORED: frozenset[str] = frozenset({"na", "error"})


@dataclass
class CheckResult:
    """One check, as it went on one site."""

    id: str
    name: str
    layer: LayerId
    status: Status
    score: float
    max_score: float
    details: str = ""
    recommendation: str = ""
    tier: Tier = "recommended"
    bonus: bool = False
    spec_url: str = ""
    na_reason: str = ""
    #: Points of the overall score this check would add once it passes.
    est_score_gain: float = 0.0
    #: The addresses the check read, for whoever wants to see for themselves.
    evidence: list[str] = field(default_factory=list)
    #: Serving an agent server on the site would make the check pass (`registry.AGENT_SERVER`).
    closed_by_agent_server: bool = False

    @property
    def is_issue(self) -> bool:
        return self.status in ("fail", "warning")

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "layer": self.layer,
            "status": self.status,
            "score": round(self.score, 2),
            "maxScore": self.max_score,
            "details": self.details,
            "recommendation": self.recommendation,
            "tier": self.tier,
            "bonus": self.bonus,
            "specUrl": self.spec_url,
            "naReason": self.na_reason,
            "estScoreGain": round(self.est_score_gain, 1),
            "evidence": list(self.evidence),
            "closedByAgentServer": self.closed_by_agent_server,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any], layer: LayerId | None = None) -> CheckResult:
        return cls(
            id=data["id"],
            name=data.get("name") or data["id"],
            layer=data.get("layer") or layer or "discovery",
            status=data["status"],
            score=float(data.get("score") or 0),
            max_score=float(data.get("maxScore") or 0),
            details=data.get("details") or "",
            recommendation=data.get("recommendation") or "",
            tier=data.get("tier") or "recommended",
            bonus=bool(data.get("bonus")),
            spec_url=data.get("specUrl") or "",
            na_reason=data.get("naReason") or "",
            est_score_gain=float(data.get("estScoreGain") or 0),
            evidence=list(data.get("evidence") or []),
            closed_by_agent_server=bool(data.get("closedByAgentServer")),
        )


@dataclass
class LayerResult:
    """A layer: its question, its checks and what they add up to."""

    id: LayerId
    name: str
    question: str
    #: The layer's share of the overall score, out of 100.
    weight: float
    score: float = 0.0
    max_score: float = 0.0
    #: 0 to 100, or None when nothing in the layer could be measured.
    percent: float | None = None
    checks: list[CheckResult] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "question": self.question,
            "weight": self.weight,
            "score": round(self.score, 2),
            "maxScore": round(self.max_score, 2),
            "percent": None if self.percent is None else round(self.percent),
            "checks": [check.to_dict() for check in self.checks],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> LayerResult:
        return cls(
            id=data["id"],
            name=data.get("name") or data["id"],
            question=data.get("question") or "",
            weight=float(data.get("weight") or 0),
            score=float(data.get("score") or 0),
            max_score=float(data.get("maxScore") or 0),
            percent=data.get("percent"),
            checks=[CheckResult.from_dict(check, data["id"]) for check in data.get("checks") or []],
        )


@dataclass
class Fix:
    """A check worth fixing first, with what it would add to the score."""

    id: str
    layer: LayerId
    name: str
    est_score_gain: float
    bonus: bool
    recommendation: str
    #: Serving an agent server on the site would close it; else only the site's owner can.
    closed_by_agent_server: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "layer": self.layer,
            "name": self.name,
            "estScoreGain": round(self.est_score_gain, 1),
            "bonus": self.bonus,
            "recommendation": self.recommendation,
            "closedByAgentServer": self.closed_by_agent_server,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Fix:
        return cls(
            id=data["id"],
            layer=data.get("layer") or data.get("layerId") or "discovery",
            name=data.get("name") or data["id"],
            est_score_gain=float(data.get("estScoreGain") or 0),
            bonus=bool(data.get("bonus")),
            recommendation=data.get("recommendation") or "",
            closed_by_agent_server=bool(data.get("closedByAgentServer")),
        )


@dataclass
class Report:
    """One auditor's reading of one site."""

    #: The auditor's id (`agent-ready`, `ax`) and the name a reader sees.
    auditor: str
    auditor_name: str
    auditor_version: str
    url: str
    domain: str
    score: int
    grade: str
    verdict: str
    summary: str
    scanned_at: str
    duration_ms: int
    layers: list[LayerResult] = field(default_factory=list)
    top_fixes: list[Fix] = field(default_factory=list)
    #: Sentences a reader needs beside the score (a cap applied, a redirect).
    notes: list[str] = field(default_factory=list)
    final_url: str = ""
    #: Where the auditor's own full report is, when it has one.
    report_url: str = ""
    score_max: int = 100
    #: The score once an agent server serves the site: every open fix it closes passing.
    #: None when it closes none (or the auditor does not say).
    score_with_agent_server: int | None = None

    @property
    def checks(self) -> list[CheckResult]:
        return [check for layer in self.layers for check in layer.checks]

    def to_dict(self) -> dict[str, Any]:
        return {
            "auditor": self.auditor,
            "auditorName": self.auditor_name,
            "auditorVersion": self.auditor_version,
            "url": self.url,
            "finalUrl": self.final_url,
            "domain": self.domain,
            "score": self.score,
            "scoreMax": self.score_max,
            "grade": self.grade,
            "verdict": self.verdict,
            "summary": self.summary,
            "scannedAt": self.scanned_at,
            "durationMs": self.duration_ms,
            "layers": [layer.to_dict() for layer in self.layers],
            "topFixes": [fix.to_dict() for fix in self.top_fixes],
            "notes": list(self.notes),
            "reportUrl": self.report_url,
            "scoreWithAgentServer": self.score_with_agent_server,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Report:
        return cls(
            auditor=data["auditor"],
            auditor_name=data.get("auditorName") or data["auditor"],
            auditor_version=data.get("auditorVersion") or "",
            url=data["url"],
            final_url=data.get("finalUrl") or "",
            domain=data["domain"],
            score=int(data["score"]),
            score_max=int(data.get("scoreMax") or 100),
            grade=data.get("grade") or "",
            verdict=data.get("verdict") or "",
            summary=data.get("summary") or "",
            scanned_at=data.get("scannedAt") or "",
            duration_ms=int(data.get("durationMs") or 0),
            layers=[LayerResult.from_dict(layer) for layer in data.get("layers") or []],
            top_fixes=[Fix.from_dict(fix) for fix in data.get("topFixes") or []],
            notes=list(data.get("notes") or []),
            report_url=data.get("reportUrl") or "",
            score_with_agent_server=data.get("scoreWithAgentServer"),
        )


#: Where a file agents look for stands: drafted, already on the site, or not drafted.
FileState = Literal["drafted", "published", "not_drafted"]


@dataclass(frozen=True)
class SiteFile:
    """One file agents look for, as `agent-ready generate-files` left it: its state and why."""

    path: str
    state: FileState
    reason: str
    #: The address it is to be served at, for a drafted file.
    url: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"path": self.path, "state": self.state, "reason": self.reason, "url": self.url}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SiteFile:
        state = data["state"]
        if state not in ("drafted", "published", "not_drafted"):
            raise ValueError(f"A file's state is drafted, published or not_drafted, not {state!r}.")
        return cls(path=data["path"], state=state, reason=data["reason"], url=data.get("url") or "")


@dataclass
class Audit:
    """The audits of one site: ours and any external auditor asked for."""

    url: str
    domain: str
    reports: list[Report] = field(default_factory=list)
    #: An auditor that could not run, and the sentence saying why.
    failures: dict[str, str] = field(default_factory=dict)
    #: The files agents look for, drafted or not, when they were asked for (the web report).
    files: list[SiteFile] = field(default_factory=list)

    @property
    def primary(self) -> Report:
        return self.reports[0]

    def to_dict(self) -> dict[str, Any]:
        return {
            "url": self.url,
            "domain": self.domain,
            "reports": [report.to_dict() for report in self.reports],
            "failures": dict(self.failures),
            "files": [one.to_dict() for one in self.files],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Audit:
        return cls(
            url=data["url"],
            domain=data["domain"],
            reports=[Report.from_dict(report) for report in data.get("reports") or []],
            failures=dict(data.get("failures") or {}),
            files=[SiteFile.from_dict(one) for one in data.get("files") or []],
        )
