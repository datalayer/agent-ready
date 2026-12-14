# Copyright (c) 2025-2026 Datalayer, Inc.
#
# BSD 3-Clause License

"""An auditor: anything that reads a site and returns a `Report`.

Ours runs its own checks. An external auditor (ax, for now) is run as its own
tool and its result mapped onto the same `Report`, so one command can show
several readings of the same site side by side.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Protocol

from agent_ready.model import Report

#: Called as work advances: `(done, total, what)`.
Progress = Callable[[int, int, str], None]


class AuditorUnavailable(RuntimeError):
    """The auditor could not run. The message is a sentence for the reader."""


class Auditor(Protocol):
    #: The name on the command line (`--with ax`).
    id: str
    #: The name a reader sees.
    name: str
    #: Where the site's address is sent, when the audit leaves this machine.
    sends_to: str

    async def audit(self, url: str, progress: Progress | None = None) -> Report: ...
