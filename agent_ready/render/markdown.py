# Copyright (c) 2025-2026 Datalayer, Inc.
#
# BSD 3-Clause License

"""The audit as a markdown report, and as a prompt for a coding agent.

The report reads top down for two readers: whoever owns the site gets the
score, the verdict and the fixes that count on the first screen; whoever fixes
it gets every check below, with what was found and what to do.
"""

from __future__ import annotations

from collections.abc import Callable

from agent_ready.model import LAYER_IDS, Audit, CheckResult, LayerResult, Report

_MARK = {"pass": "✅", "warning": "⚠️", "fail": "❌", "na": "➖", "error": "❔"}
_ORDER = {"fail": 0, "warning": 1, "error": 2, "pass": 3, "na": 4}


def _cell(text: str) -> str:
    return " ".join(text.replace("|", "\\|").split())


def _gain(points: float, bonus: bool) -> str:
    if points >= 0.05:
        return f"+{points:.1f} pts" + (" (bonus)" if bonus else "")
    return "bonus" if bonus else "no points"


def _layer_line(layer: LayerResult) -> str:
    if layer.percent is None:
        return f"| {layer.name} | {layer.question} | not measured | |"
    passed = sum(1 for check in layer.checks if check.status == "pass")
    counted = sum(1 for check in layer.checks if check.status not in ("na", "error"))
    filled = round(layer.percent / 10)
    bar = "█" * filled + "░" * (10 - filled)
    return f"| {layer.name} | {layer.question} | {bar} {round(layer.percent)}% | {passed} of {counted} |"


def _checks_table(checks: list[CheckResult]) -> list[str]:
    lines = ["| | Check | What we found | What to do |", "|---|---|---|---|"]
    for check in sorted(checks, key=lambda c: (_ORDER[c.status], -c.est_score_gain, c.name)):
        found = check.na_reason if check.status == "na" else check.details
        lines.append(
            f"| {_MARK[check.status]} | **{_cell(check.name)}**<br>`{check.id}` "
            f"| {_cell(found)} | {_cell(check.recommendation)} |"
        )
    return lines


def _report_section(report: Report, *, full: bool) -> list[str]:
    lines = [
        f"**{report.score} / {report.score_max}"
        + (f" · grade {report.grade}" if report.grade else "")
        + "**"
        + (f". {report.verdict}" if report.verdict else ""),
        "",
    ]
    if report.summary:
        lines += [report.summary, ""]
    lines += [f"> {note}" for note in report.notes]
    if report.notes:
        lines.append("")
    lines += [
        "| Layer | The question | Result | Checks passed |",
        "|---|---|---|---|",
        *(_layer_line(layer) for layer in report.layers),
        "",
    ]
    if report.top_fixes:
        lines += ["### Fix these first", ""]
        for index, fix in enumerate(report.top_fixes, 1):
            server = " An agent server on the site closes it." if fix.closed_by_agent_server else ""
            lines.append(
                f"{index}. **{fix.name}** ({_gain(fix.est_score_gain, fix.bonus)}). "
                f"{fix.recommendation}{server}"
            )
        lines.append("")
    if report.score_with_agent_server is not None:
        lines += [
            f"With an agent server on the site (discovery files, an OpenAPI description and an "
            f"MCP server served for it), the score would be {report.score_with_agent_server} "
            f"out of {report.score_max}.",
            "",
        ]
    if not full:
        if report.report_url:
            lines += [f"Full report: {report.report_url}", ""]
        return lines
    for layer in report.layers:
        issues = [check for check in layer.checks if check.status in ("fail", "warning")]
        passed = [check for check in layer.checks if check.status == "pass"]
        other = [check for check in layer.checks if check.status in ("na", "error")]
        lines += [f"### {layer.name}: {layer.question[0].lower()}{layer.question[1:]}", ""]
        if issues:
            lines += [*_checks_table(issues), ""]
        if passed:
            lines += ["Passed: " + ", ".join(check.name for check in passed) + ".", ""]
        if other:
            lines += [
                "Not counted: "
                + "; ".join(
                    f"{check.name} ({(check.na_reason or check.details).rstrip('.')})"
                    for check in other
                )
                + ".",
                "",
            ]
    return lines


def _percent(report: Report | None, layer_id: str) -> str:
    """A layer's result in one auditor's reading, for a table cell."""
    if report is None:
        return "–"
    for layer in report.layers:
        if layer.id == layer_id:
            return "–" if layer.percent is None else f"{round(layer.percent)}%"
    return "–"


def _score(report: Report | None) -> str:
    if report is None:
        return "–"
    return f"{report.score}" + (f" ({report.grade})" if report.grade else "")


def _layer_names(audits: list[Audit]) -> dict[str, str]:
    names = {layer.id: layer.name for audit in audits for layer in audit.primary.layers}
    return {key: names.get(key, key.capitalize()) for key in LAYER_IDS}


def readings_table(audit: Audit) -> list[str]:
    """Every auditor's reading of one site, side by side: the score and the layers."""
    names = _layer_names([audit])
    lines = [
        "| Auditor | Score | Grade | " + " | ".join(names.values()) + " |",
        "|---|---|---|" + "---|" * len(names),
    ]
    for report in audit.reports:
        lines.append(
            f"| {report.auditor_name} | **{report.score} / {report.score_max}** "
            f"| {report.grade or '–'} | "
            + " | ".join(_percent(report, key) for key in names)
            + " |"
        )
    for name in audit.failures:
        lines.append(f"| {name} | not available | – | " + " | ".join("–" for _ in names) + " |")
    for name, sentence in audit.failures.items():
        lines += ["", f"{name} did not run: {sentence}"]
    return lines


def _auditors(audits: list[Audit]) -> dict[str, str]:
    """The auditors that read at least one of the sites, ours first."""
    found: dict[str, str] = {}
    for audit in audits:
        for report in audit.reports:
            found.setdefault(report.auditor, report.auditor_name)
        for name in audit.failures:
            found.setdefault(name, name)
    return found


def _reading(audit: Audit, auditor: str) -> Report | None:
    return next((report for report in audit.reports if report.auditor == auditor), None)


def ranked(audits: list[Audit]) -> list[Audit]:
    """The sites, the readiest first by our score."""
    return sorted(audits, key=lambda audit: (-audit.primary.score, audit.domain))


def _beside(domain: str) -> str:
    return f"{domain}/report.md"


def comparison_report(audits: list[Audit], link: Callable[[str], str] = _beside) -> str:
    """Several sites side by side as one markdown document.

    Each site's own report says the rest: this one ranks them, shows every
    auditor's score for each, the four layers, what each should fix first and
    the checks on which they differ. `link` gives the address of a site's own
    report from its domain: by default the file saved beside this one.
    """
    sites = ranked(audits)
    auditors = _auditors(sites)
    names = _layer_names(sites)
    first = sites[0].primary
    own, own_name = next(iter(auditors.items()))
    others = {key: name for key, name in auditors.items() if key != own}
    lines = [
        f"# Agent readiness compared: {len(sites)} sites",
        "",
        " ".join(
            f"Audited on {first.scanned_at[:10]} with {first.auditor_name} "
            f"{first.auditor_version}".split()
        )
        + ". The readiest site is first; the layers are "
        + f"{first.auditor_name}'s reading"
        + (", and the other auditors' scores are on the right." if others else "."),
        "",
        # Ours and its layers together, then the other auditors' scores, apart on the right.
        "| # | Site | " + " | ".join([own_name, *names.values(), *others.values()]) + " |",
        "|---|---|" + "---|" * (len(auditors) + len(names)),
    ]
    for index, audit in enumerate(sites, 1):
        lines.append(
            f"| {index} | [{audit.domain}]({link(audit.domain)}) | "
            + " | ".join(
                [
                    f"**{_score(audit.primary)}**",
                    *(_percent(audit.primary, key) for key in names),
                    *(_score(_reading(audit, auditor)) for auditor in others),
                ]
            )
            + " |"
        )
    lines += ["", "Scores are out of 100, with the grade in brackets.", ""]
    for audit in sites:
        for name, sentence in audit.failures.items():
            lines += [f"{name} did not run on {audit.domain}: {sentence}", ""]

    lines += ["## What each site should fix first", ""]
    for audit in sites:
        fixes = audit.primary.top_fixes[:3]
        lines.append(f"### {audit.domain} ({audit.primary.score} / {audit.primary.score_max})")
        lines.append("")
        if not fixes:
            lines += ["Nothing stands out to fix.", ""]
            continue
        for index, fix in enumerate(fixes, 1):
            lines.append(f"{index}. **{fix.name}** ({_gain(fix.est_score_gain, fix.bonus)}).")
        lines.append("")

    differing = []
    for key in names:
        rows: dict[str, tuple[str, dict[str, str]]] = {}
        for audit in sites:
            for check in audit.primary.checks:
                if check.layer == key:
                    rows.setdefault(check.id, (check.name, {}))[1][audit.domain] = check.status
        for name, statuses in rows.values():
            if len({statuses.get(audit.domain, "na") for audit in sites}) > 1:
                differing.append((names[key], name, statuses))
    if differing:
        lines += [
            "## Where they differ",
            "",
            "The checks that did not go the same way on every site "
            f"({_MARK['pass']} passed, {_MARK['warning']} partly, {_MARK['fail']} to fix, "
            f"{_MARK['na']} does not apply).",
            "",
            "| Layer | Check | " + " | ".join(audit.domain for audit in sites) + " |",
            "|---|---|" + "---|" * len(sites),
        ]
        for layer_name, name, statuses in differing:
            lines.append(
                f"| {layer_name} | {_cell(name)} | "
                + " | ".join(_MARK[statuses.get(audit.domain, "na")] for audit in sites)
                + " |"
            )
        lines.append("")
    lines += [
        "## How to read this",
        "",
        "Agent readiness is how well an AI agent can find, read, use and pay a site, "
        "in four layers: discovery, accessibility, usability, payments. "
        "Each site's own report, linked in the table, lists every check and what to do. "
        "Audit them again with `agent ready audit "
        + " ".join(audit.url for audit in audits)
        + "`.",
        "",
    ]
    return "\n".join(lines)


def markdown_report(audit: Audit) -> str:
    """The whole audit as one markdown document."""
    main = audit.primary
    lines = [
        f"# Agent readiness of {audit.domain}",
        "",
        " ".join(
            f"Audited {main.url} on {main.scanned_at[:10]} with {main.auditor_name} "
            f"{main.auditor_version}".split()
        )
        + ".",
        "",
    ]
    if len(audit.reports) > 1 or audit.failures:
        lines += ["## The readings", "", *readings_table(audit), "", f"## {main.auditor_name}", ""]
    lines += _report_section(main, full=True)
    for report in audit.reports[1:]:
        lines += [
            f"## Second reading: {report.auditor_name}",
            "",
            *_report_section(report, full=False),
        ]
    if audit.files:
        said = {"drafted": "drafted", "published": "published", "not_drafted": "not drafted"}
        lines += [
            "## The files agents look for",
            "",
            "| File | State | Why |",
            "| --- | --- | --- |",
            *(f"| `{one.path}` | {said[one.state]} | {_cell(one.reason)} |" for one in audit.files),
            "",
            f"`agent ready generate-files {main.url}` writes the drafted ones.",
            "",
        ]
    weights = ", ".join(
        f"{layer.name.lower()} {round(layer.weight)}" for layer in main.layers if layer.weight
    )
    lines += [
        "## How to read this",
        "",
        "Agent readiness is how well an AI agent can find, read, use and pay a site, "
        "in four layers: discovery, accessibility, usability, payments. "
        f"Each check earns points in its layer; the layers weigh {weights} out of 100. "
        "A check that does not apply is left out, and a bonus check only ever adds. "
        "Fix the top of the list, publish, and audit again: "
        f"`agent ready audit {main.url}`.",
        "",
    ]
    return "\n".join(lines)


def fix_prompt(report: Report, check_ids: list[str] | None = None) -> str:
    """A prompt a coding agent can act on: the chosen issues, most valuable first.

    Without ids, the report's top fixes.
    """
    by_id = {check.id: check for check in report.checks}
    ids = check_ids or [fix.id for fix in report.top_fixes]
    unknown = [check_id for check_id in ids if check_id not in by_id]
    if unknown:
        raise ValueError(f"No such check in this report: {', '.join(unknown)}.")
    chosen = [by_id[check_id] for check_id in ids if by_id[check_id].status in ("fail", "warning")]
    if not chosen:
        return f"Nothing to fix on {report.domain}: the chosen checks pass."
    lines = [
        f"Make {report.domain} easier for AI agents to find, read and use.",
        f"An agent-readiness audit of {report.url} scored it {report.score} out of "
        f"{report.score_max}. Fix the following, in this order, in this codebase:",
        "",
    ]
    for index, check in enumerate(chosen, 1):
        lines += [
            f"{index}. {check.name} (`{check.id}`, {check.layer})",
            f"   Found: {check.details or 'nothing'}",
            f"   Do: {check.recommendation}",
        ]
        if check.spec_url:
            lines.append(f"   Spec: {check.spec_url}")
    lines += [
        "",
        "Rules: change only what these fixes need; serve every new file from the site's "
        "own origin at the exact path named; do not invent facts about the product "
        "(read them from the site's existing pages); say which files you added or changed.",
        f"When done, I will run `agent ready audit {report.url}` again to check.",
    ]
    return "\n".join(lines)
