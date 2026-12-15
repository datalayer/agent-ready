# Copyright (c) 2025-2026 Datalayer, Inc.
#
# BSD 3-Clause License

"""The audit in a terminal: the score, the four layers, the issues, the fixes."""

from __future__ import annotations

from rich.console import Console
from rich.table import Table
from rich.text import Text

from agent_ready.model import Audit, CheckResult, Report

_GLYPH = {"pass": "✓", "warning": "▲", "fail": "✗", "na": "–", "error": "?"}
_STYLE = {"pass": "green", "warning": "yellow", "fail": "red", "na": "dim", "error": "dim"}


def _color(percent: float) -> str:
    return "green" if percent >= 70 else "yellow" if percent >= 48 else "red"


def _bar(percent: float | None, width: int = 20) -> Text:
    if percent is None:
        return Text("·" * width, style="dim")
    filled = round(width * percent / 100)
    bar = Text("█" * filled, style=_color(percent))
    bar.append("░" * (width - filled), style="dim")
    return bar


def _gain(points: float, bonus: bool) -> str:
    if points >= 0.05:
        return f"+{points:.1f} pts" + (" bonus" if bonus else "")
    return "bonus" if bonus else "—"


def _checks(console: Console, title: str, checks: list[CheckResult], fix: bool) -> None:
    table = Table(title=title, title_justify="left", title_style="bold", expand=True)
    table.add_column("", width=1)
    table.add_column("Check", ratio=2)
    table.add_column("What we found", ratio=3)
    if fix:
        table.add_column("What to do", ratio=4)
    for check in checks:
        found = check.na_reason if check.status == "na" else check.details
        row = [
            Text(_GLYPH[check.status], style=_STYLE[check.status]),
            Text.assemble(check.name, "\n", (check.id, "dim")),
            found,
        ]
        if fix:
            row.append(check.recommendation)
        table.add_row(*row)
    console.print(table)


def print_report(
    console: Console,
    report: Report,
    *,
    show_passing: bool = False,
    show_skipped: bool = False,
    brief: bool = False,
) -> None:
    head = Text.assemble(
        (report.auditor_name, "bold"),
        "  ",
        report.domain,
        "  ",
        (f"{report.score}/{report.score_max}", f"bold {_color(report.score)}"),
    )
    if report.grade:
        head.append(f"  grade {report.grade}", style=_color(report.score))
    console.print(head)
    if report.verdict:
        console.print(report.verdict)
    if report.summary:
        console.print(report.summary, style="dim")
    for note in report.notes:
        console.print(f"! {note}", style="yellow")
    console.print()

    for layer in report.layers:
        passed = sum(1 for check in layer.checks if check.status == "pass")
        counted = sum(1 for check in layer.checks if check.status not in ("na", "error"))
        skipped = len(layer.checks) - counted
        line = Text.assemble((f"{layer.name:<14}", "bold"), _bar(layer.percent), "  ")
        line.append("not measured" if layer.percent is None else f"{round(layer.percent):>3}%")
        line.append(f"  {passed}/{counted} passed", style="dim")
        if skipped:
            line.append(f" · {skipped} not counted", style="dim")
        line.append(f"  {layer.question}", style="dim")
        console.print(line)
    console.print()

    if not brief:
        for layer in report.layers:
            issues = sorted(
                (check for check in layer.checks if check.is_issue),
                key=lambda c: (c.status != "fail", -c.est_score_gain),
            )
            if issues:
                _checks(console, f"{layer.name}: {len(issues)} to fix", issues, fix=True)
            if show_passing:
                passing = [check for check in layer.checks if check.status == "pass"]
                if passing:
                    _checks(console, f"{layer.name}: passed", passing, fix=False)
            if show_skipped:
                skipped_checks = [c for c in layer.checks if c.status in ("na", "error")]
                if skipped_checks:
                    _checks(console, f"{layer.name}: not counted", skipped_checks, fix=False)

    if report.top_fixes:
        console.print("Fix these first", style="bold")
        for index, fix in enumerate(report.top_fixes, 1):
            console.print(
                Text.assemble(
                    f" {index}. ",
                    (fix.name, "bold"),
                    "  ",
                    (_gain(fix.est_score_gain, fix.bonus), "green"),
                    "  ",
                    (fix.id, "dim"),
                    ("  an agent server closes it", "cyan") if fix.closed_by_agent_server else "",
                )
            )
        if report.score_with_agent_server is not None:
            console.print(
                f"With an agent server on the site: {report.score_with_agent_server}"
                f"/{report.score_max}.",
                style="dim",
            )
        console.print()
    if report.report_url:
        console.print(f"Full report: {report.report_url}", style="dim")


def print_audit(
    audit: Audit,
    *,
    console: Console | None = None,
    show_passing: bool = False,
    show_skipped: bool = False,
) -> None:
    """Print ours in full, then each second reading in short."""
    console = console or Console()
    for index, report in enumerate(audit.reports):
        if index:
            console.rule(style="dim")
        print_report(
            console,
            report,
            show_passing=show_passing,
            show_skipped=show_skipped,
            brief=index > 0,
        )
    for name, sentence in audit.failures.items():
        console.print(f"{name}: {sentence}", style="yellow")


def print_comparison(audits: list[Audit], *, console: Console | None = None) -> None:
    """Several sites side by side: every auditor's score, then our four layers."""
    from agent_ready.render.markdown import _auditors, _layer_names, _reading, ranked

    console = console or Console()
    sites = ranked(audits)
    auditors = _auditors(sites)
    names = _layer_names(sites)
    table = Table(title=f"{len(sites)} sites compared", title_justify="left", title_style="bold")
    table.add_column("#", justify="right")
    table.add_column("Site")
    # Ours and its layers together, then the other auditors' scores, apart on the right.
    own, *others = auditors

    def score(audit: Audit, auditor: str) -> Text:
        report = _reading(audit, auditor)
        if report is None:
            return Text("–", style="dim")
        percent = 100 * report.score / report.score_max
        grade = f" {report.grade}" if report.grade else ""
        return Text(f"{report.score}{grade}", style=f"bold {_color(percent)}")

    table.add_column(auditors[own], justify="right")
    for name in names.values():
        table.add_column(name, justify="right")
    for auditor in others:
        table.add_column(auditors[auditor], justify="right")
    for index, audit in enumerate(sites, 1):
        row: list[Text | str] = [str(index), audit.domain, score(audit, own)]
        layers = {layer.id: layer.percent for layer in audit.primary.layers}
        for key in names:
            percent = layers.get(key)
            row.append(
                Text("–", style="dim")
                if percent is None
                else Text(f"{round(percent)}%", style=_color(percent))
            )
        row += [score(audit, auditor) for auditor in others]
        table.add_row(*row)
    console.print(table)
    for audit in sites:
        for name, sentence in audit.failures.items():
            console.print(f"{name} on {audit.domain}: {sentence}", style="yellow")
        fixes = audit.primary.top_fixes[:3]
        if fixes:
            console.print(
                Text.assemble(
                    (audit.domain, "bold"),
                    "  fix first: ",
                    "; ".join(fix.name for fix in fixes),
                )
            )
