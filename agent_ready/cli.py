# Copyright (c) 2025-2026 Datalayer, Inc.
#
# BSD 3-Clause License

"""The agent-ready CLI: `agent-ready`, `agent ready` and `datalayer agent ready`.

Exit codes: 0 done, 1 the score is under `--min-score`, 2 the command was
wrong, 3 the site or an auditor could not be reached.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Optional

import typer
from reactor.cli import Typer
from rich.console import Console
from rich.markup import escape
from rich.progress import BarColumn, Progress, TextColumn
from rich.table import Table

from agent_ready.run_cli import run_app

app = Typer(
    name="agent-ready",
    help=(
        "Agent readiness: measure how well AI agents can find, read, use and pay a "
        "website, see what to fix first, and draft the files that fix it."
    ),
    short_help="Measure and improve a website's readiness for AI agents.",
    no_args_is_help=True,
    # A crash never prints the values a command held (a key, a token).
    pretty_exceptions_show_locals=False,
)
app.add_typer(run_app, name="run")

console = Console()
errors = Console(stderr=True)

REPORTS_DIR = Path("agent-ready-reports")


def _fail(sentence: str, code: int) -> typer.Exit:
    errors.print(escape(sentence), style="red")
    return typer.Exit(code)


#: Sites audited at the same time when several are compared.
SITES_AT_ONCE = 3


#: `--public-only`, as each command that fetches a site takes it.
PUBLIC_ONLY_HELP = (
    "Fetch only public addresses: refuse loopback, private, link-local and reserved ones, "
    "after resolution, on every redirect (also AGENT_READY_PUBLIC_ONLY=1)."
)


def _public_only_option() -> Optional[bool]:
    return typer.Option(None, "--public-only/--any-address", help=PUBLIC_ONLY_HELP)


async def _site_files(url: str, public_only: Optional[bool]):
    """The files agents look for on the site, drafted or not, each with its state and why."""
    from agent_ready.generate import draft_files
    from agent_ready.probe import Site

    site = Site(url, public_only=public_only)
    try:
        return (await draft_files(site)).site_files()
    except ValueError as error:
        errors.print(f"No files drafted: {error}", style="dim")
        return []
    finally:
        await site.close()


async def _audit_sites(
    urls: list[str],
    external: list[str],
    progress=None,
    public_only: Optional[bool] = None,
    files: bool = False,
):
    """Audit each site, a few at a time. With `files`, draft its files too (the web report)."""
    from agent_ready.auditors import run_audit

    gate = asyncio.Semaphore(SITES_AT_ONCE)

    async def one(index: int, url: str):
        async with gate:
            audit = await run_audit(
                url,
                public_only=public_only,
                external=external,
                progress=progress
                and (lambda done, total, what: progress(index, done, total, what)),
            )
            if files:
                audit.files = await _site_files(audit.url, public_only)
            return audit

    return list(await asyncio.gather(*(one(index, url) for index, url in enumerate(urls))))


def _audit(
    urls: list[str],
    external: list[str],
    quiet: bool,
    public_only: Optional[bool] = None,
    files: bool = False,
):
    """Audit each site, a few at a time, and return the audits in the order asked."""
    from agent_ready.auditors import AuditorUnavailable

    try:
        if quiet:
            return asyncio.run(_audit_sites(urls, external, public_only=public_only, files=files))
        with Progress(
            TextColumn("[bold]Auditing"),
            BarColumn(bar_width=24),
            TextColumn("{task.completed}/{task.total}  [dim]{task.description}"),
            console=errors,
            transient=True,
        ) as bar:
            task = bar.add_task("", total=None)
            seen: dict[int, tuple[int, int]] = {}

            def progress(index: int, done: int, total: int, what: str) -> None:
                seen[index] = (done, total)
                bar.update(
                    task,
                    completed=sum(done for done, _ in seen.values()),
                    total=sum(total for _, total in seen.values()),
                    description=what if len(urls) == 1 else f"{urls[index]}: {what}",
                )

            return asyncio.run(_audit_sites(urls, external, progress, public_only, files))
    except ValueError as error:
        raise _fail(str(error), 2) from error
    except AuditorUnavailable as error:
        raise _fail(str(error), 3) from error


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _save(audits, out: Path) -> tuple[Path, Path]:
    """Write each site's report, and the comparison when there are several.

    Returns the markdown and the JSON a reader opens first.
    """
    from agent_ready.render import comparison_report, markdown_report

    for audit in audits:
        markdown = _write(out / audit.domain / "report.md", markdown_report(audit))
        data = _write(
            out / audit.domain / "report.json",
            json.dumps(audit.to_dict(), indent=2, ensure_ascii=False) + "\n",
        )
    if len(audits) == 1:
        return markdown, data
    return (
        _write(out / "comparison.md", comparison_report(audits)),
        _write(
            out / "comparison.json",
            json.dumps({"audits": [a.to_dict() for a in audits]}, indent=2, ensure_ascii=False)
            + "\n",
        ),
    )


def _saved(target: str):
    """The audits of a saved report (its folder, `report.json` or `comparison.json`), or None."""
    from agent_ready.model import Audit

    path = Path(target)
    if path.is_dir():
        both = [path / "report.json", path / "comparison.json"]
        path = next((one for one in both if one.is_file()), path)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return [Audit.from_dict(one) for one in data.get("audits") or [data]]
    except (ValueError, KeyError, AttributeError) as error:
        raise _fail(f"{path} is not an agent-ready report ({error}).", 2) from error


def _load(
    targets: list[str],
    external: list[str],
    quiet: bool = False,
    public_only: Optional[bool] = None,
    files: bool = False,
):
    """The audits of the targets, in order: saved reports are read, sites audited.

    Returns the audits and the addresses that were audited now.
    """
    loaded = {target: _saved(target) for target in targets}
    urls = [target for target, audits in loaded.items() if audits is None]
    audited = _audit(urls, external, quiet, public_only, files) if urls else []
    fresh = dict(zip(urls, audited, strict=True))
    audits = []
    for target in loaded:
        audits += loaded[target] or [fresh[target]]
    return _once(audits), urls


def _once(audits):
    """The audits, refused when a site is there twice: its files would be written twice."""
    domains = [audit.domain for audit in audits]
    twice = sorted({domain for domain in domains if domains.count(domain) > 1})
    if twice:
        raise _fail(f"{', '.join(twice)} is there more than once: name each site once.", 2)
    return audits


def _with_option() -> list[str]:
    return typer.Option(
        [],
        "--with",
        "-w",
        help="Add an external auditor's reading beside ours (ax). Repeat for several.",
    )


@app.command()
def audit(
    urls: list[str] = typer.Argument(
        ..., help="The site to audit, for example https://example.com. Several are compared."
    ),
    external: list[str] = _with_option(),
    as_json: bool = typer.Option(False, "--json", help="Print the audit as JSON, save nothing."),
    out: Path = typer.Option(
        REPORTS_DIR, "--out", "-o", help="The folder the markdown and JSON reports go to."
    ),
    save: bool = typer.Option(True, "--save/--no-save", help="Write the report files."),
    open_web: bool = typer.Option(False, "--open", help="Open the web report when done."),
    min_score: Optional[int] = typer.Option(
        None, "--min-score", min=0, max=100, help="Exit with 1 when the score is under this."
    ),
    show_passing: bool = typer.Option(False, "--show-passing", help="List the passed checks too."),
    show_skipped: bool = typer.Option(
        False, "--show-skipped", help="List the checks that did not apply too."
    ),
    public_only: Optional[bool] = _public_only_option(),
) -> None:
    """Score a site's readiness for AI agents and list what to fix first.

    With several sites, compare them: one table, then each site's report.
    """
    from agent_ready.render import print_audit, print_comparison
    from agent_ready.web.server import audits_data

    results = _once(_audit(urls, external, quiet=as_json, public_only=public_only))
    if as_json:
        typer.echo(json.dumps(audits_data(results), indent=2, ensure_ascii=False))
    else:
        if len(results) == 1:
            print_audit(
                results[0], console=console, show_passing=show_passing, show_skipped=show_skipped
            )
        else:
            print_comparison(results, console=console)
        if save:
            markdown, data = _save(results, out)
            console.print(f"Report: {markdown}  ·  {data}", style="dim")
        sites = " ".join(urls)
        console.print(
            f"Next: agent-ready report {sites}   (the web report)"
            + (
                f"   ·   agent-ready fix {sites}   (a prompt for your coding agent)"
                if len(results) == 1
                else ""
            ),
            style="dim",
        )
    if open_web and not as_json:
        _serve(
            results,
            urls,
            external,
            out if save else None,
            port=None,
            open_browser=True,
            public_only=public_only,
        )
    if min_score is not None:
        under = [a for a in results if a.primary.score < min_score]
        if len(results) == 1 and under:
            raise _fail(
                f"Score {under[0].primary.score} is under the required minimum {min_score}.", 1
            )
        if under:
            names = ", ".join(f"{a.domain} ({a.primary.score})" for a in under)
            raise _fail(f"Under the required minimum {min_score}: {names}.", 1)


def _serve(results, urls, external, out, *, port, open_browser, public_only=None) -> None:
    """Serve the web report. `urls` are the sites to audit again, when all were audited now."""
    from agent_ready.web import WebReportNotBuilt, serve_report

    def rescan():
        return asyncio.run(_audit_sites(urls, external, public_only=public_only, files=True))

    def saved(audits) -> None:
        if out is not None:
            _save(audits, out)
        scores = ", ".join(f"{a.domain} {a.primary.score}/{a.primary.score_max}" for a in audits)
        console.print(f"Audited again: {scores}", style="dim")

    try:
        serve_report(
            results,
            port=port,
            open_browser=open_browser,
            rescan=rescan if urls else None,
            on_rescan=saved,
            say=lambda sentence: console.print(sentence),
        )
    except WebReportNotBuilt as error:
        raise _fail(str(error), 2) from error


@app.command()
def report(
    targets: list[str] = typer.Argument(
        ...,
        help=(
            "The site to audit, or a saved report (its folder or report.json). "
            "Several are compared."
        ),
    ),
    external: list[str] = typer.Option(
        ["ax"],
        "--with",
        "-w",
        help="The external auditors read beside ours. Repeat for several.",
    ),
    local: bool = typer.Option(
        False, "--local", help="Run our audit only: no external auditor is told the address."
    ),
    out: Path = typer.Option(
        REPORTS_DIR, "--out", "-o", help="The folder the markdown and JSON reports go to."
    ),
    port: Optional[int] = typer.Option(None, "--port", help="The local port, else a free one."),
    open_browser: bool = typer.Option(
        True, "--open/--no-open", help="Open the report in a browser."
    ),
    public_only: Optional[bool] = _public_only_option(),
) -> None:
    """Audit a site and show the report in a web browser.

    The report shows our reading and ax's side by side. With several sites, it
    opens on their comparison.
    """
    from agent_ready.auditors import EXTERNAL_AUDITORS

    external = [] if local else external
    for name in external:
        sends_to = getattr(EXTERNAL_AUDITORS.get(name), "sends_to", "")
        if sends_to and any(_saved(target) is None for target in targets):
            errors.print(
                f"{name} scans from {sends_to}: the address is sent there (--local to skip).",
                style="dim",
            )
    results, urls = _load(targets, external, public_only=public_only, files=True)
    fresh = len(urls) == len(targets)
    if fresh:
        markdown, _ = _save(results, out)
        console.print(f"Markdown report: {markdown}", style="dim")
    for result in results:
        console.print(
            f"{result.domain}  "
            + "  ·  ".join(
                f"{one.auditor_name} {one.score}/{one.score_max}"
                + (f" grade {one.grade}" if one.grade else "")
                for one in result.reports
            )
        )
        for name, sentence in result.failures.items():
            console.print(f"{name}: {sentence}", style="yellow")
    _serve(
        results,
        urls if fresh else [],
        external,
        out if fresh else None,
        port=port,
        open_browser=open_browser,
        public_only=public_only,
    )


@app.command()
def fix(
    target: str = typer.Argument(
        ..., help="The site to audit, or a saved report (its folder or report.json)."
    ),
    check: list[str] = typer.Option(
        [], "--check", "-c", help="A check to fix, by id. Default: the top fixes."
    ),
    public_only: Optional[bool] = _public_only_option(),
) -> None:
    """Print a prompt that tells a coding agent what to fix, most valuable first."""
    from agent_ready.render import fix_prompt

    results, _ = _load([target], [], quiet=True, public_only=public_only)
    try:
        typer.echo(fix_prompt(results[0].primary, check or None))
    except ValueError as error:
        raise _fail(str(error), 2) from error


@app.command()
def checks(
    layer: Optional[str] = typer.Option(
        None, "--layer", "-l", help="Only one layer: discovery, accessibility, usability, payments."
    ),
    as_json: bool = typer.Option(False, "--json", help="The catalogue as JSON."),
) -> None:
    """List every check of the audit, with its layer, points and reason."""
    from agent_ready.model import LAYER_IDS
    from agent_ready.registry import catalogue
    from agent_ready.scoring import LAYERS

    if layer is not None and layer not in LAYER_IDS:
        raise _fail(f"No layer is named {layer!r}. Layers: {', '.join(LAYER_IDS)}.", 2)
    specs = [spec for spec in catalogue() if layer in (None, spec.layer)]
    if as_json:
        typer.echo(
            json.dumps(
                {
                    "layers": [
                        {"id": key, "name": name, "weight": weight, "question": question}
                        for key, (name, weight, question) in LAYERS.items()
                    ],
                    "checks": [
                        {
                            "id": spec.id,
                            "name": spec.name,
                            "layer": spec.layer,
                            "maxScore": spec.points,
                            "tier": spec.tier,
                            "bonus": spec.bonus,
                            "description": spec.why,
                            "recommendation": spec.fix,
                            "specUrl": spec.spec,
                        }
                        for spec in specs
                    ],
                },
                indent=2,
            )
        )
        return
    for key in LAYER_IDS:
        chosen = [spec for spec in specs if spec.layer == key]
        if not chosen:
            continue
        name, weight, question = LAYERS[key]
        table = Table(
            title=f"{name} ({weight} of 100). {question}", title_justify="left", expand=True
        )
        table.add_column("Check", ratio=2)
        table.add_column("Points", justify="right")
        table.add_column("Tier")
        table.add_column("Why an agent cares", ratio=4)
        for spec in chosen:
            table.add_row(
                f"{spec.name}\n[dim]{spec.id}[/dim]",
                f"{spec.points:g}" + (" bonus" if spec.bonus else ""),
                spec.tier,
                spec.why,
            )
        console.print(table)


@app.command("generate-files")
def generate_files(
    url: str = typer.Argument(..., help="The site to draft the files for."),
    out: Path = typer.Option(
        Path("agent-ready-files"), "--out", "-o", help="The folder the drafts are written under."
    ),
    force: bool = typer.Option(False, "--force", help="Replace drafts already there."),
    as_json: bool = typer.Option(False, "--json", help="Print the drafts as JSON, write nothing."),
    public_only: Optional[bool] = _public_only_option(),
) -> None:
    """Draft the files agents look for that the site does not publish yet."""
    from agent_ready.generate import draft_files, write_drafts
    from agent_ready.probe import Site

    async def run():
        site = Site(url, public_only=public_only)
        try:
            return await draft_files(site)
        finally:
            await site.close()

    try:
        drafts = asyncio.run(run())
    except ValueError as error:
        raise _fail(str(error), 3) from error
    if as_json:
        from datetime import datetime, timezone

        read_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        typer.echo(json.dumps(drafts.bundle(read_at), indent=2, ensure_ascii=False))
        return
    try:
        written = write_drafts(drafts, out / drafts.domain, force=force)
    except FileExistsError as error:
        raise _fail(str(error), 2) from error
    for draft, path in zip(drafts.here(), written, strict=True):
        spec = f"{draft.spec.name} {draft.spec.version}".strip()
        console.print(f"[green]wrote[/green] {path}  [dim]{spec}[/dim]")
        for note in draft.notes:
            console.print(f"      {note}", style="dim")
    for draft in drafts.elsewhere():
        console.print(f"[yellow]not written[/yellow] {draft.url}  [dim]{draft.what}[/dim]")
        console.print(
            "      Served from another host, so it is not written here: --json carries its body.",
            style="dim",
        )
        for note in draft.notes:
            console.print(f"      {note}", style="dim")
    for path, left in drafts.not_drafted.items():
        said = "published" if left.state == "published" else "not drafted"
        console.print(f"[yellow]{said}[/yellow] {path}  [dim]{left.reason}[/dim]")
    console.print(
        f"Next: read the drafts, publish each at its path on {drafts.domain}, "
        f"then agent-ready audit {url}",
        style="dim",
    )


@app.command()
def journey(
    url: str = typer.Argument(..., help="The site the agent is sent to."),
    agent: str = typer.Option("ChatGPT-User", "--agent", "-a", help="The agent to go as."),
    intent: Optional[str] = typer.Option(
        None,
        "--intent",
        "-i",
        help="What it looks for (pricing, docs, contact, about, signup), else the first linked.",
    ),
    as_json: bool = typer.Option(False, "--json", help="The journey as JSON."),
    public_only: Optional[bool] = _public_only_option(),
) -> None:
    """Replay the route an agent takes on a site and show where it stops.

    The verdict is satisfied, partial, unsatisfied or not_gradable, and the
    journey is marked blocked when the site answered 401, 403 or 429. The exit
    code is 0 whatever the verdict, and 2 for a wrong command.
    """
    from agent_ready.journey import run_journey
    from agent_ready.probe import Site

    async def run():
        site = Site(url, public_only=public_only)
        try:
            return await run_journey(site, agent=agent, intent=intent)
        finally:
            await site.close()

    try:
        result = asyncio.run(run())
    except ValueError as error:
        raise _fail(str(error), 2) from error
    if as_json:
        typer.echo(json.dumps(result.to_dict(), indent=2, ensure_ascii=False))
    else:
        glyphs = {"read": "[green]✓[/green]", "empty": "[yellow]▲[/yellow]"}
        question = f": “{result.question}”" if result.question else ""
        console.print(f"[bold]{result.agent}[/bold] on {result.url}{question}")
        if result.picked:
            console.print(
                f"No --intent given: {result.intent}, the first the homepage links to.",
                style="dim",
            )
        for index, step in enumerate(result.steps, 1):
            console.print(
                f" {index}. {glyphs.get(step.outcome, '[red]✗[/red]')} {step.what}  "
                f"[dim]{step.status or '—'} · {step.chars} chars · {step.seconds:.1f}s[/dim]"
            )
            console.print(f"      [dim]{step.url}[/dim]")
            if step.note:
                console.print(f"      {step.note}", style="yellow")
        style = {"satisfied": "green", "partial": "yellow", "not_gradable": "dim"}.get(
            result.verdict, "red"
        )
        blocked = "  [red]blocked[/red]" if result.blocked else ""
        console.print(f"[{style}]{result.verdict}[/{style}]{blocked}  {result.sentence}")


@app.command("webmcp-audit")
def webmcp_audit(
    url: str = typer.Argument(..., help="The page to open, localhost included."),
    min_score: Optional[int] = typer.Option(
        None, "--min-score", min=0, max=100, help="Exit with 1 when the score is under this."
    ),
    as_json: bool = typer.Option(False, "--json", help="Print the audit as JSON."),
    chrome_endpoint: Optional[str] = typer.Option(
        None,
        "--chrome-endpoint",
        help="A Chrome you started with --remote-debugging-port, as ws://, http:// or host:port.",
    ),
    timeout: float = typer.Option(
        30.0, "--timeout", min=5.0, max=300.0, help="Seconds the page may take in all."
    ),
) -> None:
    """Open a page in your Chrome, read the WebMCP tools it registers and score them.

    The page is opened headless in a Chrome already installed here (CHROME_PATH,
    else the standard places), on a temporary profile, and nothing is
    downloaded. Each tool is scored on its name, its description and its input
    schema, out of 100. Exit codes: 0 done, 1 under --min-score, 2 a wrong
    command, no Chrome or a page that does not load, 3 a capture that failed.
    """
    from agent_ready import webmcp

    try:
        page = webmcp.normalize_page(url)
    except ValueError as error:
        raise _fail(str(error), 2) from error
    if not as_json:
        errors.print(f"Opening {page} in Chrome…", style="dim")
    try:
        capture = asyncio.run(webmcp.audit_page(page, endpoint=chrome_endpoint, budget=timeout))
    except (webmcp.WebmcpUnavailable, webmcp.PageUnreachable) as error:
        raise _fail(str(error), 2) from error
    except webmcp.CaptureFailed as error:
        raise _fail(f"The capture failed: {error}", 3) from error
    scored = webmcp.score_tools(capture.tools)
    parity = (
        "This Chrome provides WebMCP itself (started with the WebMCP testing flag?): "
        "a plain browser can read the page differently, so leave --chrome-endpoint out."
        if capture.native_api
        else ""
    )
    if as_json:
        typer.echo(
            json.dumps(
                {
                    "url": capture.url,
                    "finalUrl": capture.final_url,
                    "browser": capture.browser,
                    "nativeApi": capture.native_api,
                    "provideContextCalls": capture.provide_context_calls,
                    "registrationErrors": capture.errors,
                    "seconds": round(capture.seconds, 1),
                    **scored.to_dict(),
                },
                indent=2,
                ensure_ascii=False,
            )
        )
    else:
        style = "green" if scored.score >= 80 else "yellow" if scored.score >= 50 else "red"
        console.print(
            f"[bold]{escape(capture.final_url or capture.url)}[/bold]  [{style}]{scored.score}/100[/{style}]"
        )
        console.print(scored.sentence)
        for one in scored.tools:
            mark = "[green]✓[/green]" if not one.problems else "[yellow]▲[/yellow]"
            console.print(
                f" {mark} {escape(one.tool.name)}  [dim]{one.points} · {one.tool.via} · "
                f"{one.tool.entry_point}[/dim]"
            )
            if one.problems:
                console.print(
                    f"      needs {', '.join(one.problems)}", style="yellow", markup=False
                )
        for error in capture.errors:
            console.print(f"Registration: {error}", style="yellow", markup=False)
        console.print(f"{capture.browser} · {capture.seconds:.1f}s", style="dim", markup=False)
        if parity:
            console.print(parity, style="yellow")
        console.print(
            f"Next: fix the tools above, then agent-ready webmcp-audit {url}   ·   "
            f"agent-ready audit {url}   (the whole site)",
            style="dim",
        )
    if parity and as_json:
        errors.print(parity, style="yellow")
    if min_score is not None and scored.score < min_score:
        raise _fail(f"Score {scored.score} is under the required minimum {min_score}.", 1)


#: The loop, from a first audit to a run: (what to do, the command, its arguments).
LEARN_STEPS: list[tuple[str, str, str]] = [
    ("Audit the site", "audit", "<url>"),
    ("Fix what the audit found, in your site's code", "fix", "<url>"),
    ("Draft the files agents look for", "generate-files", "<url>"),
    ("Publish the fixes and the drafts at their paths, then deploy", "", ""),
    ("Audit again, until the score reaches your target", "audit", "<url>"),
    ("Replay an agent's route to an answer", "journey", "<url>"),
    ("Run a real agent on a goal and grade its answer", "run", '"<goal>" --domain <site>'),
]


@app.command()
def learn(
    as_json: bool = typer.Option(False, "--json", help="The steps as JSON."),
) -> None:
    """Print the workflow from a first audit to a run with a real agent."""
    from typer.main import get_command

    commands = get_command(app).commands
    steps = []
    for number, (what, name, arguments) in enumerate(LEARN_STEPS, 1):
        command = commands.get(name)
        line = ""
        if command is not None:
            text = command.short_help or command.help or ""
            line = " ".join(text.strip().split("\n\n")[0].split())
        steps.append(
            {
                "step": number,
                "what": what,
                "command": f"agent-ready {name} {arguments}".strip() if name else None,
                "does": line or None,
            }
        )
    if as_json:
        typer.echo(json.dumps({"steps": steps}, indent=2, ensure_ascii=False))
        return
    typer.echo("From a first audit to a run with a real agent:\n")
    for step in steps:
        typer.echo(f"{step['step']}. {step['what']}.")
        if step["command"]:
            typer.echo(f"   {step['command']}")
            typer.echo(f"   {step['does']}")
    typer.echo("\nEvery command takes --help. agent-ready checks lists what the audit checks.")


@app.command()
def skill(
    install: bool = typer.Option(False, "--install", help="Write the skill for a coding agent."),
    directory: Path = typer.Option(
        Path(".claude/skills"), "--dir", help="The skills folder to install into."
    ),
) -> None:
    """Print or install the skill that teaches a coding agent the audit and fix loop."""
    source = Path(__file__).resolve().parent / "skills" / "agent-ready" / "SKILL.md"
    text = source.read_text(encoding="utf-8")
    if not install:
        typer.echo(text)
        return
    target = directory / "agent-ready" / "SKILL.md"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    console.print(f"[green]installed[/green] {target}")


@app.command()
def auditors() -> None:
    """List the auditors a report can show, and whether each can run here."""
    from agent_ready.auditors import EXTERNAL_AUDITORS, AuditorUnavailable
    from agent_ready.auditors.ax import ax_command

    console.print("[bold]agent-ready[/bold]  ours: local checks from this machine. Always run.")
    for name, auditor in EXTERNAL_AUDITORS.items():
        try:
            state = "ready (" + " ".join(ax_command()) + ")" if name == "ax" else "ready"
        except AuditorUnavailable as error:
            state = str(error)
        console.print(
            f"[bold]{name}[/bold]  external, sends the site's address to {auditor.sends_to}. "
            f"Add it with --with {name}. {state}"
        )


def main() -> None:
    app()


if __name__ == "__main__":
    main()
