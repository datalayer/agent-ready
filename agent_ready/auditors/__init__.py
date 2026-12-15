# Copyright (c) 2025-2026 Datalayer, Inc.
#
# BSD 3-Clause License

"""The auditors, and one audit of a site by several of them."""

from __future__ import annotations

import asyncio
from urllib.parse import urlsplit

from agent_ready.auditors.ax import AxAuditor
from agent_ready.auditors.base import Auditor, AuditorUnavailable, Progress
from agent_ready.auditors.native import AgentReadyAuditor
from agent_ready.model import Audit
from agent_ready.probe import normalize_target

#: External auditors, by the name `--with` takes.
EXTERNAL_AUDITORS: dict[str, type] = {"ax": AxAuditor}

__all__ = [
    "EXTERNAL_AUDITORS",
    "AgentReadyAuditor",
    "Auditor",
    "AuditorUnavailable",
    "AxAuditor",
    "external_auditor",
    "run_audit",
]


def external_auditor(name: str) -> Auditor:
    try:
        return EXTERNAL_AUDITORS[name]()
    except KeyError:
        known = ", ".join(sorted(EXTERNAL_AUDITORS))
        raise ValueError(f"No external auditor is named {name!r}. Known: {known}.") from None


async def run_audit(
    url: str,
    *,
    external: list[str] | None = None,
    progress: Progress | None = None,
    auditors: list[Auditor] | None = None,
    public_only: bool | None = None,
) -> Audit:
    """Audit a site: ours first, then each external auditor asked for.

    An external auditor that cannot run does not end the audit: its sentence is
    in `Audit.failures`. Ours failing does. `public_only` is our auditor's
    (`probe.Site`) when `auditors` is not given.
    """
    url = normalize_target(url)
    chosen = auditors or [
        AgentReadyAuditor(public_only=public_only),
        *(external_auditor(n) for n in external or []),
    ]
    audit = Audit(url=url, domain=(urlsplit(url).hostname or "").removeprefix("www."))

    async def run(auditor: Auditor, first: bool):
        try:
            return await auditor.audit(url, progress if first else None)
        except AuditorUnavailable as error:
            if first:
                raise
            return error

    results = await asyncio.gather(*(run(a, index == 0) for index, a in enumerate(chosen)))
    for auditor, result in zip(chosen, results, strict=False):
        if isinstance(result, AuditorUnavailable):
            audit.failures[auditor.id] = str(result)
        else:
            audit.reports.append(result)
    return audit
