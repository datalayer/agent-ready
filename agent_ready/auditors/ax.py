# Copyright (c) 2025-2026 Datalayer, Inc.
#
# BSD 3-Clause License

"""ax, Ora's open source auditor, as an external auditor.

ax is a client of Ora's hosted audit: running it sends the site's address to
ora.ai, which does the scanning and the scoring. It is run as its own tool
(`ax audit <url> --json`) and its answer is mapped onto our `Report`.

The command is `ax` when it is on the PATH, else `npx --yes ax`. Set
`AGENT_READY_AX` to run another one (a checkout, a pinned version).
"""

from __future__ import annotations

import asyncio
import json
import os
import shlex
import shutil
from typing import Any

from agent_ready.auditors.base import AuditorUnavailable, Progress
from agent_ready.model import LAYER_IDS, CheckResult, Fix, LayerResult, Report
from agent_ready.probe import normalize_target
from agent_ready.scoring import LAYERS

AX_COMMAND_VARIABLE = "AGENT_READY_AX"
TIMEOUT = 300.0
_STATUSES = {"pass": "pass", "fail": "fail", "warning": "warning", "error": "error"}


def ax_command() -> list[str]:
    """The command that runs ax here, or a sentence saying how to get one."""
    configured = os.environ.get(AX_COMMAND_VARIABLE, "").strip()
    if configured:
        return shlex.split(configured)
    if shutil.which("ax"):
        return ["ax"]
    if shutil.which("npx"):
        return ["npx", "--yes", "ax"]
    raise AuditorUnavailable(
        "ax is not installed: install Node.js (ax runs with npx), "
        f"or set {AX_COMMAND_VARIABLE} to the command that runs it."
    )


def report_from_ax(result: dict[str, Any], url: str) -> Report:
    """Ora's audit result, as a `Report`."""
    layers = []
    for layer in result.get("layers") or []:
        layer_id = layer.get("id")
        if layer_id not in LAYER_IDS:
            continue
        name, _, question = LAYERS[layer_id]
        checks = []
        for check in layer.get("checks") or []:
            checks.append(
                CheckResult(
                    id=check["id"],
                    name=check.get("name") or check["id"],
                    layer=layer_id,
                    status=_STATUSES.get(check.get("status"), "na"),
                    score=float(check.get("score") or 0),
                    max_score=float(check.get("maxScore") or 0),
                    details=check.get("details") or "",
                    recommendation=check.get("recommendation") or "",
                    tier=check.get("tier") or "recommended",
                    bonus=bool(check.get("bonus")) or check.get("maturity") == "emerging",
                    spec_url=check.get("specUrl") or "",
                    na_reason=check.get("naReason") or "",
                    est_score_gain=float(check.get("estScoreGain") or 0),
                )
            )
        earned = float(layer.get("score") or 0)
        possible = float(layer.get("maxScore") or 0)
        layers.append(
            LayerResult(
                id=layer_id,
                name=name,
                question=question,
                # Ora publishes no layer weights with a result.
                weight=0,
                score=earned,
                max_score=possible,
                percent=None if possible <= 0 else 100 * min(1.0, earned / possible),
                checks=checks,
            )
        )
    fixes = [
        Fix(
            id=fix["id"],
            layer=fix.get("layerId") or "discovery",
            name=fix.get("name") or fix["id"],
            est_score_gain=float(fix.get("estScoreGain") or 0),
            bonus=bool(fix.get("bonus")),
            recommendation=fix.get("recommendation") or "",
        )
        for fix in result.get("topFixes") or []
    ]
    notes = ["Scanned and scored by Ora's hosted audit (ora.ai), through the ax CLI."]
    if result.get("servedFromCache"):
        notes.append("Ora answered from an earlier scan of this site.")
    if result.get("analysisStatus") == "partial":
        notes.append("Ora had not finished every check when it answered.")
    return Report(
        auditor="ax",
        auditor_name="ax (Ora)",
        auditor_version=str(result.get("contractVersion") or ""),
        url=url,
        final_url=result.get("finalUrl") or "",
        domain=result.get("domain") or "",
        score=round(float(result.get("score") or 0)),
        score_max=int(result.get("scoreMax") or 100),
        grade=result.get("grade") or "",
        verdict=result.get("ctaMessage") or "",
        summary=result.get("agenticSummary") or "",
        scanned_at=result.get("scannedAt") or "",
        duration_ms=int(result.get("durationMs") or 0),
        layers=layers,
        top_fixes=fixes,
        notes=notes,
        report_url=result.get("url") or "",
    )


def _error_sentence(output: str, fallback: str) -> str:
    """ax's own error message, from its JSON envelope when there is one."""
    try:
        error = json.loads(output).get("error") or {}
        if isinstance(error, dict) and error.get("message"):
            return str(error["message"])
    except (ValueError, AttributeError):
        pass
    return fallback


class AxAuditor:
    """Ora's ax, run beside our audit."""

    id = "ax"
    name = "ax (Ora)"
    sends_to = "ora.ai"

    async def audit(self, url: str, progress: Progress | None = None) -> Report:
        url = normalize_target(url)
        command = [*ax_command(), "audit", url, "--json"]
        if progress:
            progress(0, 1, "ax audit, on ora.ai")
        try:
            process = await asyncio.create_subprocess_exec(
                *command,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
        except OSError as error:
            raise AuditorUnavailable(f"ax could not be started ({command[0]}): {error}.") from error
        try:
            stdout, stderr = await asyncio.wait_for(process.communicate(), TIMEOUT)
        except asyncio.TimeoutError as error:
            process.kill()
            raise AuditorUnavailable(f"ax gave no answer in {round(TIMEOUT)} seconds.") from error
        output = stdout.decode(errors="replace").strip()
        if process.returncode not in (0, 1):
            tail = stderr.decode(errors="replace").strip().splitlines()[-1:] or ["no message"]
            raise AuditorUnavailable(
                "ax did not audit the site: " + _error_sentence(output, tail[0]).rstrip(".") + "."
            )
        try:
            result = json.loads(output)
        except ValueError as error:
            raise AuditorUnavailable(
                "ax answered something that is not its JSON result."
            ) from error
        if not isinstance(result, dict) or "layers" not in result:
            raise AuditorUnavailable(
                "ax did not audit the site: "
                + _error_sentence(output, "no result").rstrip(".")
                + "."
            )
        if progress:
            progress(1, 1, "ax audit, on ora.ai")
        return report_from_ax(result, url)
