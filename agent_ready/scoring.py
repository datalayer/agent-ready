# Copyright (c) 2025-2026 Datalayer, Inc.
#
# BSD 3-Clause License

"""From checks to a score out of 100, a grade and the fixes worth doing first.

The rules, all of them:

- Each layer has a weight; the four add up to 100.
- A layer's result is the points its checks earned over the points they could
  earn. A check that does not apply, or could not be run, is left out. A bonus
  check (emerging standards included) adds its points when earned and costs
  nothing when missed.
- A layer with nothing to measure gives its weight to the others. A layer with
  little to measure weighs less: payments counts in full from
  `LAYER_REFERENCE` points measured, and in proportion under that. Its checks
  are all bonuses, so a site that takes no payment from agents has no
  payments layer at all.
- A site that turns agents away at the door is capped at `DOOR_CAP`: nothing
  behind a closed door is of use to an agent.
- A fix's gain is exact: the score with that one check passing, minus the score.
- The score with an agent server is exact too: the score with every open fix an agent
  server closes passing (`registry.AGENT_SERVER`).
"""

from __future__ import annotations

from agent_ready.model import LAYER_IDS, UNSCORED, CheckResult, Fix, LayerId, LayerResult

#: Each layer's share of the score, and the question it answers.
LAYERS: dict[LayerId, tuple[str, float, str]] = {
    "discovery": ("Discovery", 20, "Can an agent find you?"),
    "accessibility": ("Accessibility", 30, "Can an agent read you?"),
    "usability": ("Usability", 35, "Can an agent use you?"),
    "payments": ("Payments", 15, "Can an agent pay you?"),
}

#: The points a layer must have measured to weigh in full.
LAYER_REFERENCE: dict[LayerId, float] = {"payments": 6}

#: The checks that say whether an agent gets in at all, and the cap when not.
DOOR_CHECKS: frozenset[str] = frozenset({"site-reachable", "bot-detection"})
DOOR_CAP = 25

#: Lowest score of each grade.
GRADES: tuple[tuple[int, str], ...] = (
    (95, "A+"),
    (86, "A"),
    (70, "B"),
    (48, "C"),
    (28, "D"),
    (0, "F"),
)

VERDICTS: dict[str, str] = {
    "A+": "Agent-ready: agents find, read and use this site.",
    "A": "Agent-ready, with a few details left.",
    "B": "Agents can work with this site. A few gaps still slow them down.",
    "C": "Agents get part of the way. The top fixes below close most of the gap.",
    "D": "Agents struggle here and often answer from other sources.",
    "F": "Almost invisible to agents right now. That is fixable.",
}

MAX_TOP_FIXES = 6


def grade_of(score: float) -> str:
    return next(grade for floor, grade in GRADES if score >= floor)


def _closes_the_door(check: CheckResult) -> bool:
    return check.id in DOOR_CHECKS and check.status == "fail"


def _layer_points(checks: list[CheckResult]) -> tuple[float, float]:
    """Earned and possible points of a layer's checks."""
    earned = possible = 0.0
    for check in checks:
        if check.status in UNSCORED:
            continue
        if check.bonus and check.score <= 0:
            continue
        earned += check.score
        possible += check.max_score
    return earned, possible


def _total(by_layer: dict[LayerId, list[CheckResult]]) -> float:
    """The score out of 100, before rounding."""
    weighted = weights = 0.0
    for layer in LAYER_IDS:
        earned, possible = _layer_points(by_layer.get(layer, []))
        if possible <= 0:
            continue
        weight = LAYERS[layer][1] * min(1.0, possible / LAYER_REFERENCE.get(layer, possible))
        weighted += weight * min(1.0, earned / possible)
        weights += weight
    score = 100 * weighted / weights if weights else 0.0
    door_closed = any(_closes_the_door(c) for checks in by_layer.values() for c in checks)
    return min(score, DOOR_CAP) if door_closed else score


def score_checks(checks: list[CheckResult]) -> tuple[int, list[LayerResult], list[Fix], list[str]]:
    """The score, the layers, the top fixes and the notes that go with them."""
    by_layer: dict[LayerId, list[CheckResult]] = {layer: [] for layer in LAYER_IDS}
    for check in checks:
        by_layer[check.layer].append(check)
    total = _total(by_layer)

    for check in checks:
        if check.status in UNSCORED or check.score >= check.max_score:
            continue
        before = (check.status, check.score)
        check.status, check.score = "pass", check.max_score
        check.est_score_gain = max(0.0, _total(by_layer) - total)
        check.status, check.score = before

    layers = []
    for layer in LAYER_IDS:
        name, weight, question = LAYERS[layer]
        earned, possible = _layer_points(by_layer[layer])
        layers.append(
            LayerResult(
                id=layer,
                name=name,
                question=question,
                weight=weight,
                score=earned,
                max_score=possible,
                percent=None if possible <= 0 else 100 * min(1.0, earned / possible),
                checks=by_layer[layer],
            )
        )

    issues = [check for check in checks if check.is_issue]
    issues.sort(key=lambda c: (c.bonus, not _closes_the_door(c), -c.est_score_gain, c.id))
    fixes = [
        Fix(
            id=check.id,
            layer=check.layer,
            name=check.name,
            est_score_gain=check.est_score_gain,
            bonus=check.bonus,
            recommendation=check.recommendation,
            closed_by_agent_server=check.closed_by_agent_server,
        )
        for check in issues[:MAX_TOP_FIXES]
    ]

    notes = []
    closed = [check.name for check in checks if _closes_the_door(check)]
    if closed:
        notes.append(
            f"The score is capped at {DOOR_CAP} while agents are turned away at the door "
            f"({', '.join(closed)}). Fix that first: the rest then counts in full."
        )
    return round(total), layers, fixes, notes


def score_with_agent_server(checks: list[CheckResult]) -> int | None:
    """The score once an agent server serves the site, or None when it would not raise it.

    Exact, as a fix's gain is: every failing or warning check an agent server closes
    (`CheckResult.closed_by_agent_server`) passing, the others as they are. A check that does
    not apply, or could not run, stays out.
    """
    closed = [check for check in checks if check.is_issue and check.closed_by_agent_server]
    if not closed:
        return None
    by_layer: dict[LayerId, list[CheckResult]] = {layer: [] for layer in LAYER_IDS}
    for check in checks:
        by_layer[check.layer].append(check)
    before = [(check.status, check.score) for check in closed]
    for check in closed:
        check.status, check.score = "pass", check.max_score
    try:
        served = round(_total(by_layer))
    finally:
        for check, (status, score) in zip(closed, before, strict=True):
            check.status, check.score = status, score
    # Behind a closed door (the cap), nothing a server adds counts: no second figure.
    return served if served > round(_total(by_layer)) else None


def summarize(score: int, layers: list[LayerResult], fixes: list[Fix]) -> str:
    """The audit in a few plain sentences, for whoever owns the site."""
    measured = [layer for layer in layers if layer.percent is not None]
    if not measured:
        return "Nothing could be measured on this site."
    strongest = max(measured, key=lambda layer: layer.percent or 0)
    weakest = min(measured, key=lambda layer: layer.percent or 0)
    parts = [f"This site scores {score} out of 100 for agent readiness."]
    if strongest.id != weakest.id:
        parts.append(
            f"It does best on {strongest.name.lower()} ({round(strongest.percent or 0)}%) "
            f"and worst on {weakest.name.lower()} ({round(weakest.percent or 0)}%)."
        )
    gain = sum(fix.est_score_gain for fix in fixes if not fix.bonus)
    if fixes and gain >= 1:
        names = ", ".join(fix.name for fix in fixes[:3])
        parts.append(f"The fixes that count most: {names}.")
    return " ".join(parts)
