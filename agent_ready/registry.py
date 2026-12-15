# Copyright (c) 2025-2026 Datalayer, Inc.
#
# BSD 3-Clause License

"""The catalogue of checks, and how a check is declared.

A check is an async function taking the `Site` and returning an `Outcome`,
declared with `@check(...)`:

    @check(
        id="llms-txt",
        layer="accessibility",
        name="llms.txt",
        points=2,
        tier="required",
        why="Agents use llms.txt to find a site's most useful content.",
        fix="Publish /llms.txt: a title, a summary and links to your key pages.",
        spec="https://llmstxt.org",
    )
    async def llms_txt(site: Site) -> Outcome:
        page = await site.get("/llms.txt")
        if not page.ok:
            return failed("No /llms.txt.", evidence=[page.url])
        return passed("Found /llms.txt.", evidence=[page.url])
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Literal

from agent_ready.model import LayerId, Status, Tier
from agent_ready.probe import Site


@dataclass
class Outcome:
    """What a check found. `fraction` is the share of its points earned."""

    status: Status
    fraction: float = 0.0
    details: str = ""
    #: Replaces the check's standing fix when the finding calls for another.
    fix: str = ""
    na_reason: str = ""
    evidence: list[str] = field(default_factory=list)


def passed(details: str, *, evidence: list[str] | None = None) -> Outcome:
    return Outcome("pass", 1.0, details, evidence=evidence or [])


def warned(
    details: str,
    *,
    fraction: float = 0.5,
    fix: str = "",
    evidence: list[str] | None = None,
) -> Outcome:
    """Partly there: some of the points, and still something to fix."""
    return Outcome("warning", fraction, details, fix=fix, evidence=evidence or [])


def failed(details: str, *, fix: str = "", evidence: list[str] | None = None) -> Outcome:
    return Outcome("fail", 0.0, details, fix=fix, evidence=evidence or [])


def not_applicable(reason: str) -> Outcome:
    """The check does not apply to this site: it counts neither way."""
    return Outcome("na", 0.0, "", na_reason=reason)


CheckFunction = Callable[[Site], Awaitable[Outcome]]

#: Whom a check is about: every site, or only a product developers build on
#: (an API, documentation, an SDK, an MCP server). A check for developers does
#: not apply to a site with none of these, and counts neither way there.
Audience = Literal["everyone", "developers"]


@dataclass(frozen=True)
class CheckSpec:
    """A check of the catalogue."""

    id: str
    layer: LayerId
    name: str
    points: float
    tier: Tier
    #: Why an agent cares, in a sentence a product owner can read.
    why: str
    #: What to do when the check fails.
    fix: str
    run: CheckFunction
    #: Earned points add to the score; a miss costs nothing.
    bonus: bool = False
    spec: str = ""
    audience: Audience = "everyone"
    #: Serving an agent server on the site closes it (`AGENT_SERVER`), with no other change.
    agent_server: bool = False


#: What "an agent server" is, for every check declared with `agent_server=True`: a server put in
#: front of a site (or mounted in it) that serves the site's discovery files (robots.txt,
#: llms.txt, the API catalog of RFC 9727, an MCP server card), its OpenAPI description, and an
#: MCP server made of its API, every call going through a policy first. A check is declared so
#: only when such a server makes it pass by itself; what only the site's owner can change (its
#: pages, its pricing, its standing elsewhere) is never declared so.
AGENT_SERVER = (
    "A server in front of the site that serves its discovery files (robots.txt, llms.txt, an API "
    "catalog, an MCP server card), its OpenAPI description and an MCP server made of its API."
)


CATALOGUE: dict[str, CheckSpec] = {}


def check(
    *,
    id: str,  # noqa: A002 - the check's id, as every report names it
    layer: LayerId,
    name: str,
    points: float,
    why: str,
    fix: str,
    tier: Tier = "recommended",
    bonus: bool = False,
    spec: str = "",
    audience: Audience = "everyone",
    agent_server: bool = False,
) -> Callable[[CheckFunction], CheckFunction]:
    """Declare a check and add it to the catalogue."""

    def declare(function: CheckFunction) -> CheckFunction:
        if id in CATALOGUE:
            raise ValueError(f"Two checks are named {id!r}.")
        CATALOGUE[id] = CheckSpec(
            id=id,
            layer=layer,
            name=name,
            points=points,
            tier=tier,
            why=why,
            fix=fix,
            run=function,
            bonus=bonus or tier == "emerging",
            spec=spec,
            audience=audience,
            agent_server=agent_server,
        )
        return function

    return declare


def catalogue() -> list[CheckSpec]:
    """Every check, the four layers' modules loaded."""
    import agent_ready.checks  # noqa: F401 - importing declares the checks

    return list(CATALOGUE.values())
