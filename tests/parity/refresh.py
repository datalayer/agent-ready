# Copyright (c) 2025-2026 Datalayer, Inc.
#
# BSD 3-Clause License

"""Ask ax again about the reference sites and rewrite `ax_reference.json`.

    python -m tests.parity.refresh

It sends each site's address to ora.ai, as `agent ready audit --with ax` does.
ax's answer for a site can differ from one call to the next (b19.be read 20, then
34 three times in a row), so each site is read `READINGS` times and the median
reading is kept. A site ax cannot read keeps its earlier reading.
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

from agent_ready.auditors import external_auditor
from agent_ready.auditors.base import AuditorUnavailable

REFERENCE = Path(__file__).with_name("ax_reference.json")
READINGS = 3


async def main() -> None:
    reference = json.loads(REFERENCE.read_text())
    auditor = external_auditor("ax")
    for domain in reference["sites"]:
        try:
            reports = [await auditor.audit(f"https://{domain}") for _ in range(READINGS)]
        except AuditorUnavailable as error:
            sys.stdout.write(f"{domain}: kept, ax could not run ({error})\n")
            continue
        scores = [reading.score for reading in reports]
        report = sorted(reports, key=lambda reading: reading.score)[READINGS // 2]
        layers = {
            layer.id: round(layer.percent) for layer in report.layers if layer.percent is not None
        }
        reference["sites"][domain] = {"score": report.score, "layers": layers}
        reference["axVersion"] = report.auditor_version
        reference["scannedAt"] = report.scanned_at[:10]
        sys.stdout.write(f"{domain}: {report.score} (read {scores})\n")
    REFERENCE.write_text(json.dumps(reference, indent=2) + "\n")


if __name__ == "__main__":
    asyncio.run(main())
