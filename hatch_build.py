# Copyright (c) 2025-2026 Datalayer, Inc.
#
# BSD 3-Clause License

"""Refuse to package agent-ready without its web report.

The report's page is a JavaScript bundle built by `npm run build` into
`agent_ready/static`. It is not in git, so a build from a bare checkout would
ship a CLI whose `report` command cannot open: this hook stops that build and
says what to run. An editable install (a developer's checkout) is let through,
the CLI itself says what is missing when the report is asked for.
"""

from __future__ import annotations

from pathlib import Path

from hatchling.builders.hooks.plugin.interface import BuildHookInterface

ASSETS = ("report.agent-ready.js", "agent-ready.css")


class WebReportBuildHook(BuildHookInterface):
    PLUGIN_NAME = "custom"

    def initialize(self, version: str, build_data: dict) -> None:
        if version == "editable":
            return
        static = Path(self.root) / "agent_ready" / "static"
        missing = [name for name in ASSETS if not (static / name).is_file()]
        if missing:
            raise RuntimeError(
                "The web report is not built: "
                + ", ".join(str(static / name) for name in missing)
                + " missing. Run `npm install && npm run build` first."
            )
