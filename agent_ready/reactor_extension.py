# Copyright (c) 2025-2026 Datalayer, Inc.
#
# BSD 3-Clause License

"""agent-ready as a reactor CLI plugin.

Two hosts, one Typer app:

- the `agent` CLI reads the `agent.cli` group and gets the commands as
  `agent ready …` (so `datalayer agent ready …` too, which runs the `agent` CLI);
- the `datalayer` and `reactor` CLIs read `datalayer.cli` and
  `datalayer.reactor.cli` and get them as `agent-ready …`.
"""

from __future__ import annotations

import typer
from reactor import PluginManifest

from agent_ready.__version__ import __version__

manifest = PluginManifest(
    name="agent-ready",
    version=__version__,
    description=(
        "Agent readiness for the Datalayer CLIs: audit a website for AI agents, "
        "see the report, draft the files that fix it."
    ),
    author="Datalayer",
    emoji="🎯",
    tags=["cli", "agents", "audit", "agent-ready"],
)


class AgentReadyCliExtension:
    """Adds the agent-ready commands to a host CLI, under the name it is given."""

    def __init__(self, name: str) -> None:
        self._name = name

    def provide_cli(self, cli: typer.Typer) -> None:
        # Imported here: a host loads every manifest at start-up, and only the
        # command that runs should pay for its imports.
        from agent_ready.cli import app

        cli.add_typer(app, name=self._name)


def plugin() -> tuple[PluginManifest, AgentReadyCliExtension]:
    """For the `datalayer` and `reactor` CLIs: `datalayer agent-ready …`."""
    return manifest, AgentReadyCliExtension("agent-ready")


def agent_plugin() -> tuple[PluginManifest, AgentReadyCliExtension]:
    """For the `agent` CLI: `agent ready …`."""
    return manifest, AgentReadyCliExtension("ready")
