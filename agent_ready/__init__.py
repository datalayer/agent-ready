# Copyright (c) 2025-2026 Datalayer, Inc.
#
# BSD 3-Clause License

"""Agent Ready: measure and improve a website's readiness for AI agents.

An audit reads a site's public surface in four layers (discovery,
accessibility, usability, payments), scores it out of 100 and ranks what to
fix first. `run_audit` is the library's way in; the CLI is `agent-ready`.
"""

from agent_ready.__version__ import __version__
from agent_ready.model import Audit, CheckResult, Fix, LayerResult, Report

__all__ = ["Audit", "CheckResult", "Fix", "LayerResult", "Report", "__version__", "run_audit"]


def __getattr__(name: str):
    # Imported on first use: the auditors bring httpx and the whole catalogue.
    if name == "run_audit":
        from agent_ready.auditors import run_audit

        return run_audit
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
