# Copyright (c) 2025-2026 Datalayer, Inc.
#
# BSD 3-Clause License

"""Our own audit: the catalogue's checks, run from this machine."""

from __future__ import annotations

import asyncio
import time
from datetime import datetime, timezone

import httpx

from agent_ready.__version__ import __version__
from agent_ready.auditors.base import Progress
from agent_ready.checks.usability import NO_DEVELOPER_PRODUCT, developer_product
from agent_ready.model import CheckResult, Report
from agent_ready.probe import Site
from agent_ready.registry import CheckSpec, Outcome, catalogue, not_applicable
from agent_ready.scoring import (
    VERDICTS,
    grade_of,
    score_checks,
    score_with_agent_server,
    summarize,
)


def _result(spec: CheckSpec, outcome: Outcome) -> CheckResult:
    fraction = max(0.0, min(1.0, outcome.fraction))
    return CheckResult(
        id=spec.id,
        name=spec.name,
        layer=spec.layer,
        status=outcome.status,
        score=spec.points * fraction,
        max_score=spec.points,
        details=outcome.details,
        recommendation="" if outcome.status == "pass" else (outcome.fix or spec.fix),
        tier=spec.tier,
        bonus=spec.bonus,
        spec_url=spec.spec,
        na_reason=outcome.na_reason,
        evidence=outcome.evidence,
        closed_by_agent_server=spec.agent_server,
    )


class AgentReadyAuditor:
    """The Datalayer audit: local checks over the site's public surface."""

    id = "agent-ready"
    name = "Datalayer"
    sends_to = ""

    def __init__(
        self,
        transport: httpx.AsyncBaseTransport | None = None,
        *,
        public_only: bool | None = None,
    ) -> None:
        self._transport = transport
        self._public_only = public_only

    async def audit(self, url: str, progress: Progress | None = None) -> Report:
        started = time.monotonic()
        site = Site(url, transport=self._transport, public_only=self._public_only)
        specs = catalogue()
        done = 0

        async def run(spec: CheckSpec) -> CheckResult:
            nonlocal done
            try:
                if spec.audience == "developers" and not await developer_product(site):
                    outcome = not_applicable(NO_DEVELOPER_PRODUCT)
                else:
                    outcome = await spec.run(site)
            except Exception as error:
                outcome = Outcome("error", details=f"The check could not run: {error}.")
            done += 1
            if progress:
                progress(done, len(specs), spec.name)
            return _result(spec, outcome)

        try:
            home = await site.home()
            if site.public_only and home.error.startswith("AddressRefused"):
                raise ValueError(f"{site.url}: {home.error.split(': ', 1)[1]}")
            checks = list(await asyncio.gather(*(run(spec) for spec in specs)))
        finally:
            await site.close()

        score, layers, fixes, notes = score_checks(checks)
        grade = grade_of(score)
        if home.final_url and home.final_url.rstrip("/") != site.url.rstrip("/"):
            notes.append(f"{site.url} redirects to {home.final_url}.")
        failed = [check.id for check in checks if check.status == "error"]
        if failed:
            notes.append(f"Not counted, the check could not run: {', '.join(failed)}.")
        return Report(
            auditor=self.id,
            auditor_name=self.name,
            auditor_version=__version__,
            url=site.url,
            final_url=home.final_url,
            domain=site.domain,
            score=score,
            grade=grade,
            verdict=VERDICTS[grade],
            summary=summarize(score, layers, fixes),
            scanned_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
            duration_ms=round(1000 * (time.monotonic() - started)),
            layers=layers,
            top_fixes=fixes,
            notes=notes,
            score_with_agent_server=score_with_agent_server(checks),
        )
