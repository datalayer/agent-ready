# Copyright (c) 2025-2026 Datalayer, Inc.
#
# BSD 3-Clause License

"""`agent-ready run …`: evaluations with the coding agents installed on this machine.

Exit codes: 0 done (a set reported, or the launch declined), 1 a run whose
agent did not answer, 2 the command or the request file was wrong.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Optional

import typer
from pydantic import ValidationError
from reactor.cli import Typer
from rich.console import Console
from rich.markup import escape
from rich.table import Table
from typer.core import TyperGroup

from agent_ready import run as runs

console = Console()
errors = Console(stderr=True)


def _fail(sentence: str, code: int = 2) -> typer.Exit:
    errors.print(escape(sentence), style="red")
    return typer.Exit(code)


class _GoalFirst(TyperGroup):
    """`run "<goal>" …` and `run -f file` go to the hidden `start` command; the rest are commands."""

    def parse_args(self, ctx, args):
        if args and args[0] not in self.commands and args[0] not in ctx.help_option_names:
            args = ["start", *args]
        return super().parse_args(ctx, args)


run_app = Typer(
    name="run",
    cls=_GoalFirst,
    help=(
        "Run a goal with a coding agent installed here and grade its answer.\n\n"
        'agent-ready run "<goal>" --domain <site> runs one goal with one agent. '
        "agent-ready run -f run.yaml runs a request file. A set runs several goals, "
        "levels of help, agents and repeats: agent-ready run set create."
    ),
    short_help="Run a goal with a coding agent installed here and grade its answer.",
    no_args_is_help=True,
    # A crash never prints the values a command held (a key, a token).
    pretty_exceptions_show_locals=False,
)
set_app = Typer(
    name="set",
    help="Run every goal at every level of help with every agent, and compare.",
    no_args_is_help=True,
    # A crash never prints the values a command held (a key, a token).
    pretty_exceptions_show_locals=False,
)
run_app.add_typer(set_app, name="set")


def _out_option() -> Path:
    return typer.Option(runs.RUNS_DIR, "--out", "-o", help="The folder runs are saved under.")


def _timeout_option() -> Optional[int]:
    return typer.Option(
        None, "--timeout", min=1, max=3600, help="Seconds an agent may take (default 300)."
    )


def _agents_ready(names: list[str]) -> list[runs.Agent]:
    """The agents named, each installed, or the first installed when none is named."""
    agents = runs.AGENTS
    if not names:
        ready = runs.installed(agents)
        if not ready:
            raise _fail(
                "No coding agent is installed here: agent-ready run agents lists those it can run."
            )
        return ready[:1]
    missing = [name for name in names if not agents[name].path()]
    if missing:
        raise _fail(
            f"{', '.join(missing)} {'is' if len(missing) == 1 else 'are'} not installed here: "
            "agent-ready run agents lists those it can run."
        )
    return [agents[name] for name in names]


def _request(model, data: dict[str, Any]):
    """The request a file and flags make, or exit 2 with a sentence per problem."""
    try:
        request = model.model_validate(data)
    except ValidationError as error:
        for sentence in runs.problems(error):
            errors.print(escape(sentence), style="red")
        raise typer.Exit(2) from error
    found = runs.check_request(request)
    if found:
        for sentence in found:
            errors.print(escape(sentence), style="red")
        raise typer.Exit(2)
    return request


def _document(path: Optional[Path], *, kind: str) -> dict[str, Any]:
    if path is None:
        return {}
    try:
        data = runs.read_document(str(path))
    except ValueError as error:
        raise _fail(str(error)) from error
    if runs.kind_of(data) != kind:
        command = "agent-ready run set create -f" if kind == "run" else "agent-ready run -f"
        raise _fail(f"{path} is a {runs.kind_of(data)}: start it with {command} {path}.")
    return data


def _cites(record: dict[str, Any], site: str) -> str:
    count = len(record["citedUrls"])
    if not count:
        return f"cites no page of {site}"
    return f"cites {count} page{'s' if count > 1 else ''} of {site}"


_STYLES = {"satisfied": "green", "partial": "yellow", "not_gradable": "dim"}


def _verdict(text: str) -> str:
    style = _STYLES.get(text, "red")
    return f"[{style}]{text}[/{style}]"


def _print_checks(record: dict[str, Any]) -> None:
    for check in record["checks"]:
        mark = {True: "[green]✓[/green]", False: "[red]✗[/red]"}.get(check["pass"], "[dim]–[/dim]")
        judge = f" [dim](judged by {check['judge']})[/dim]" if check["judge"] else ""
        console.print(f"  {mark} {escape(check['name'])}  {escape(check['why'])}{judge}")


@run_app.command("start", hidden=True)
def start(
    goal: Optional[str] = typer.Argument(None, help="What the agent is asked to do."),
    domain: Optional[str] = typer.Option(
        None, "--domain", "-d", help="The site the goal is about."
    ),
    agent: Optional[str] = typer.Option(
        None, "--agent", "-a", help="The agent, else the first installed."
    ),
    file: Optional[Path] = typer.Option(None, "--file", "-f", help="A request file, YAML or JSON."),
    check: list[str] = typer.Option(
        [], "--check", help="A check as name=instructions, repeatable."
    ),
    timeout: Optional[int] = _timeout_option(),
    print_body: bool = typer.Option(
        False, "--print-body", help="Print the request and run nothing."
    ),
    as_json: bool = typer.Option(False, "--json", help="Print the run as JSON."),
    out: Path = _out_option(),
) -> None:
    """Run one goal with one agent and grade its answer."""
    data = _document(file, kind="run")
    if goal is not None:
        data["goal"] = goal
    if domain is not None:
        data["site"] = domain
    if agent is not None:
        data["agent"] = agent
    if timeout is not None:
        data["timeout"] = timeout
    for spec in check:
        name, _, instructions = spec.partition("=")
        if not instructions:
            raise _fail(f"--check {spec!r} is not name=instructions.")
        data.setdefault("checks", []).append({"name": name.strip(), "instructions": instructions})
    if "goal" not in data or "site" not in data:
        raise _fail('Give a goal and a site: agent-ready run "<goal>" --domain example.com.')
    request = _request(runs.RunRequest, data)
    prompt = runs.run_prompt(request)
    if print_body:
        chosen = runs.AGENTS[request.agent] if request.agent else next(iter(runs.installed()), None)
        typer.echo(
            json.dumps(
                {
                    "request": request.model_dump(exclude_none=True),
                    "prompt": prompt,
                    "command": chosen.argv(prompt, Path("<a temporary folder>"))
                    if chosen
                    else None,
                },
                indent=2,
                ensure_ascii=False,
            )
        )
        return
    chosen = _agents_ready([request.agent] if request.agent else [])[0]
    request.agent = chosen.id
    site = runs.domain_of(request.site)
    if not as_json:
        errors.print(f"{chosen.name} is working on it (up to {request.timeout} s)…", style="dim")
    record = runs.run_one(
        chosen,
        prompt,
        goal=request.goal,
        domain=site,
        checks=request.checks,
        timeout=request.timeout,
        agents=runs.AGENTS,
    )
    ident = runs.new_id()
    result = {
        "id": ident,
        "kind": "run",
        "createdAt": runs.now(),
        "site": site,
        "goals": [request.goal],
        "agents": [chosen.id],
        "levels": ["run"],
        "repeat": 1,
        "notes": [],
        "runs": [{"n": 1, "goal": 1, "level": "run", "repeat": 1, **record}],
    }
    folder = runs.save(out / ident, result, request)
    if as_json:
        typer.echo(json.dumps(runs.load(folder), indent=2, ensure_ascii=False))
    else:
        _print_run(runs.load(folder))
        console.print(f"Saved: {folder}   ·   Next: agent-ready run view {ident}", style="dim")
    if record["verdict"] == "not_gradable":
        raise typer.Exit(1)


def _print_run(result: dict[str, Any]) -> None:
    record = result["runs"][0]
    console.print(
        f"[bold]{record['agent']}[/bold] on {result['site']}  [dim]run {result['id']}[/dim]"
    )
    console.print(
        f"{_verdict(record['verdict'])}  {_cites(record, result['site'])} · "
        f"{record['seconds']:.1f}s · exit {record['exitCode']}"
    )
    if record["error"]:
        console.print(escape(record["error"]), style="yellow")
    _print_checks(record)
    if record["answer"]:
        console.print("\n[bold]Answer[/bold]")
        console.print(escape(record["answer"]))


@run_app.command("agents")
def agents_command(
    as_json: bool = typer.Option(False, "--json", help="The agents as JSON."),
) -> None:
    """List the coding agents a run can use, and which are installed here."""
    listing = [
        {"id": one.id, "name": one.name, "command": one.executable, "path": one.path()}
        for one in runs.AGENTS.values()
    ]
    if as_json:
        typer.echo(json.dumps({"agents": listing}, indent=2))
        return
    table = Table(title="Agents a run can use", title_justify="left")
    for column in ("Agent", "Name", "Command", "Here"):
        table.add_column(column)
    for one in listing:
        here = f"[green]{one['path']}[/green]" if one["path"] else "[dim]not installed[/dim]"
        table.add_row(one["id"], one["name"], one["command"], here)
    console.print(table)


RUN_STARTER = """# A run: one goal, one agent. Check it with: agent-ready run validate -f {file}
# Start it with: agent-ready run -f {file} (a goal typed, --domain and --agent override the fields here).
version: 1
goal: Find how much the team plan costs per month
site: example.com
# One of the agents agent-ready run agents lists; leave it out for the first installed.
agent: claude-code
# Statements a judge agent grades the answer against, at most 5.
checks:
  - name: monthly-price
    instructions: Gives the team plan's price per month, as the site's pricing page states it
# Seconds the agent may take.
timeout: 300
"""

SET_STARTER = """# A set: every goal at every level of help with every agent. Check it with: agent-ready run validate -f {file}
# Start it with: agent-ready run set create -f {file} (flags such as --agents or --repeat override the fields here).
version: 1
site: example.com
goals:
  - Find how much the team plan costs per month
  - Find how to create an API key
# 1 to 4 agents; agent-ready run agents lists them.
agents: [claude-code]
# need: the goal as written. brand: adds "Use <brand>." docs: adds where the documentation is.
# exact: tells the agent where to start. A level whose address is not given is skipped.
levels: [need, brand, docs, exact]
# brand: Example
docs: https://example.com/docs
exact: https://example.com/pricing
# Runs per goal, level and agent, 1 to 10.
repeat: 1
# Checks a judge agent grades the answers to one goal against (goal counted from 1).
checks:
  - goal: 1
    name: monthly-price
    instructions: Gives the team plan's price per month, as the site's pricing page states it
timeout: 300
"""


@run_app.command("init")
def init(
    path: Optional[Path] = typer.Argument(
        None, help="The file to write, run.yaml or set.yaml by default."
    ),
    as_set: bool = typer.Option(False, "--set", help="Write a set's request instead of a run's."),
) -> None:
    """Write a starter request file to edit, never over a file that exists."""
    path = path or Path("set.yaml" if as_set else "run.yaml")
    if path.suffix.lower() not in (".yaml", ".yml"):
        raise _fail(f"agent-ready run init writes YAML: name a .yaml or .yml file, not {path}.")
    text = (SET_STARTER if as_set else RUN_STARTER).format(file=path)
    try:
        with path.open("x", encoding="utf-8") as handle:
            handle.write(text)
    except FileExistsError as error:
        raise _fail(f"{path} already exists, and run init never overwrites a file.") from error
    console.print(f"Wrote {path}: a starter {'set' if as_set else 'run'} to edit.")
    console.print(f"Next: agent-ready run validate -f {path}", style="dim")


@run_app.command("validate")
def validate(
    file: Path = typer.Option(..., "--file", "-f", help="The request file, YAML or JSON."),
    as_set: bool = typer.Option(False, "--set", help="Read it as a set whatever its fields."),
    as_json: bool = typer.Option(False, "--json", help="The result as JSON."),
) -> None:
    """Check a request file and start nothing."""
    try:
        data = runs.read_document(str(file))
    except ValueError as error:
        raise _fail(str(error)) from error
    kind = "set" if as_set else runs.kind_of(data)
    model = runs.SetRequest if kind == "set" else runs.RunRequest
    found: list[str] = []
    notes: list[str] = []
    count = 1
    try:
        request = model.model_validate(data)
    except ValidationError as error:
        found = runs.problems(error)
    else:
        found = runs.check_request(request)
        named = [request.agent] if kind == "run" else request.agents
        notes = [
            f"{name} is not installed here."
            for name in named
            if name in runs.AGENTS and not runs.AGENTS[name].path()
        ]
        if kind == "set" and not found:
            planned, skipped = runs.plan(request, agents=request.agents or ["?"])
            count, notes = len(planned), [*skipped, *notes]
    if as_json:
        typer.echo(
            json.dumps(
                {
                    "valid": not found,
                    "kind": kind,
                    "problems": found,
                    "runs": count if not found else None,
                    "notes": notes,
                },
                indent=2,
            )
        )
    elif not found:
        what = f"a set of {count} runs" if kind == "set" else "a run"
        console.print(f"[green]valid[/green] {file}: {what}.")
        for note in notes:
            console.print(escape(note), style="dim")
    else:
        for sentence in found:
            errors.print(escape(sentence), style="red")
    if found:
        raise typer.Exit(2)


@run_app.command("schema")
def schema_command(
    as_set: bool = typer.Option(False, "--set", help="The schema of a set's request."),
    result: bool = typer.Option(
        False, "--result", help="The schema of a saved result.json (a run or a set)."
    ),
    as_bundle: bool = typer.Option(
        False, "--bundle", help="The schema of a bundle of results (run bundle)."
    ),
) -> None:
    """Print the JSON Schema of a request file, a saved result or a bundle of results."""
    if sum((as_set, result, as_bundle)) > 1:
        raise _fail("Ask for one schema: --set, --result or --bundle.")
    kind = "set" if as_set else "result" if result else "bundle" if as_bundle else "run"
    typer.echo(json.dumps(runs.schema(kind), indent=2))


@run_app.command("bundle")
def bundle_command(
    ids: Optional[list[str]] = typer.Argument(
        None, metavar="[ID]...", help="The runs and sets to bundle, else every one of the site."
    ),
    site: Optional[str] = typer.Option(
        None, "--site", "-d", help="Bundle every run and set of this site."
    ),
    file: Path = typer.Option(
        Path("agent-ready-results.json"),
        "--file",
        "-f",
        help="The bundle to write ('-' prints it).",
    ),
    answers: bool = typer.Option(
        False, "--answers", help="Carry each run's prompt and the agent's answer too."
    ),
    out: Path = _out_option(),
) -> None:
    """Bundle saved runs and sets of one site into one file, to share or upload.

    The bundle follows a versioned schema (agent-ready run schema --bundle). Without
    --answers, the prompts and the agents' answers stay here: it carries the goals, the
    verdicts and the signals.
    """
    if ids:
        folders = [out / ident for ident in ids]
    elif site:
        try:
            folders = runs.saved_results(out, site)
        except ValueError as error:
            raise _fail(str(error)) from error
        if not folders:
            raise _fail(f"No run or set of {site} is saved under {out}.")
        folders = folders[: runs.MAX_BUNDLE_RESULTS]
    else:
        raise _fail("Name the runs and sets to bundle, or the site: --site example.com.")
    try:
        made = runs.bundle(folders, answers=answers)
    except ValueError as error:
        raise _fail(str(error)) from error
    text = json.dumps(made.dump(), indent=2, ensure_ascii=False) + "\n"
    if str(file) == "-":
        typer.echo(text, nl=False)
        return
    if file.exists():
        raise _fail(f"{file} already exists: name another --file, or remove it first.")
    file.write_text(text, encoding="utf-8")
    count = sum(len(result.runs) for result in made.results)
    console.print(
        f"Wrote {file}: {len(made.results)} result(s) of {made.site}, {count} runs, "
        f"{max(1, len(text.encode()) // 1024)} KB."
        + ("" if answers else " Prompts and answers stayed here (--answers to add them).")
    )


def _saved(out: Path, ident: str) -> dict[str, Any]:
    try:
        return runs.load(out / ident)
    except ValueError as error:
        raise _fail(str(error)) from error


@run_app.command("view")
def view(
    ident: str = typer.Argument(..., metavar="ID", help="The run's id, as its folder is named."),
    as_json: bool = typer.Option(False, "--json", help="The run as JSON."),
    spec: bool = typer.Option(False, "--spec", help="Print the request file that runs it again."),
    out: Path = _out_option(),
) -> None:
    """Show a saved run: its verdict, its signals and the agent's answer."""
    result = _saved(out, ident)
    if result["kind"] != "run":
        raise _fail(f"{ident} is a set: agent-ready run set view {ident}.")
    if spec:
        typer.echo((out / ident / "request.yaml").read_text(encoding="utf-8"), nl=False)
    elif as_json:
        typer.echo(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        _print_run(result)


# Sets.


def _split(value: Optional[str]) -> list[str] | None:
    if value is None:
        return None
    return [part.strip() for part in value.split(",") if part.strip()]


def _preview(request: runs.SetRequest, planned, notes, agents: list[str]) -> None:
    site = runs.domain_of(request.site)
    brand = request.brand or runs.brand_of(site)
    errors.print(f"[bold]{site}[/bold]: a set of runs")
    for index, goal in enumerate(request.goals, 1):
        errors.print(f"  Goal {index}: {escape(goal)}")
        for check in request.checks:
            if check.goal == index:
                errors.print(f"    check {escape(check.name)}: {escape(check.instructions)}")
    errors.print(f"  Brand: {escape(brand)}")
    errors.print("  Levels:")
    for level in runs.levels_of(planned):
        sentence = runs.level_sentence(level, brand=brand, docs=request.docs, exact=request.exact)
        what = f'the goal, then "{sentence}"' if sentence else "the goal as written"
        errors.print(f"    {runs.LEVELS[level]:<13} {escape(what)}")
    for note in notes:
        errors.print(f"  {escape(note)}", style="dim")
    errors.print(f"  Agents: {', '.join(agents)}")
    errors.print(f"  Repeats: {request.repeat}")
    errors.print(
        f"  Runs: {len(planned)} (a set may start at most {runs.MAX_RUNS}), one after the other"
    )


@set_app.command("create")
def set_create(
    goals: Optional[list[str]] = typer.Argument(None, help="The goals, 1 to 5."),
    domain: Optional[str] = typer.Option(
        None, "--domain", "-d", help="The site the goals are about."
    ),
    agents: Optional[str] = typer.Option(None, "--agents", help="1 to 4 agents, comma separated."),
    levels: Optional[str] = typer.Option(
        None, "--levels", help="Levels of help, comma separated: need, brand, docs, exact."
    ),
    brand: Optional[str] = typer.Option(
        None, "--brand", help="The brand the brand and docs levels name."
    ),
    docs: Optional[str] = typer.Option(
        None, "--docs", help="The documentation's address, for the docs level."
    ),
    exact: Optional[str] = typer.Option(
        None, "--exact", help="The page to start at, for the exact level."
    ),
    repeat: Optional[int] = typer.Option(
        None, "--repeat", help="Runs per goal, level and agent, 1 to 10."
    ),
    check: list[str] = typer.Option(
        [], "--check", help="A check as N:name=instructions, N the goal."
    ),
    file: Optional[Path] = typer.Option(
        None, "--file", "-f", help="A set's request file, YAML or JSON."
    ),
    timeout: Optional[int] = _timeout_option(),
    yes: bool = typer.Option(False, "--yes", "-y", help="Launch without asking."),
    as_json: bool = typer.Option(False, "--json", help="Print the set as JSON."),
    out: Path = _out_option(),
) -> None:
    """Preview a set of runs, ask, run them one after the other and report.

    Every goal runs at every level of help with every agent, repeat times. It
    asks before launching: --yes skips the question, and is needed when no one
    is at a terminal to answer.
    """
    data = _document(file, kind="set")
    overrides = {
        "goals": list(goals) if goals else None,
        "site": domain,
        "agents": _split(agents),
        "levels": _split(levels),
        "brand": brand,
        "docs": docs,
        "exact": exact,
        "repeat": repeat,
        "timeout": timeout,
    }
    data.update({key: value for key, value in overrides.items() if value is not None})
    if levels is None and "levels" not in data and (brand or docs or exact):
        data["levels"] = list(runs.LEVELS)
    if check:
        try:
            data["checks"] = [
                *data.get("checks", []),
                *(runs.parse_check(spec).model_dump() for spec in check),
            ]
        except ValueError as error:
            raise _fail(str(error)) from error
    if not data.get("goals") or not data.get("site"):
        raise _fail(
            'Give the goals and the site: agent-ready run set create "<goal>" --domain example.com.'
        )
    request = _request(runs.SetRequest, data)
    chosen = _agents_ready(request.agents)
    request.agents = [one.id for one in chosen]
    planned, notes = runs.plan(request, agents=request.agents)
    if not planned:
        raise _fail("The set has no run to start: every level was skipped.")
    _preview(request, planned, notes, request.agents)
    if not yes:
        if not sys.stdin.isatty():
            raise _fail("No terminal to answer the question: pass --yes to launch.")
        if not typer.confirm(f"Launch {len(planned)} runs?", default=False, err=True):
            return
    site = runs.domain_of(request.site)
    checks_of = {index: [c for c in request.checks if c.goal == index] for index in range(1, 6)}
    records = []
    for n, one in enumerate(planned, 1):
        record = runs.run_one(
            runs.AGENTS[one.agent],
            one.prompt,
            goal=request.goals[one.goal - 1],
            domain=site,
            checks=checks_of[one.goal],
            timeout=request.timeout,
            agents=runs.AGENTS,
        )
        records.append(
            {"n": n, "goal": one.goal, "level": one.level, "repeat": one.repeat, **record}
        )
        errors.print(
            f"  run {n} of {len(planned)}: {one.agent}, {runs.LEVELS[one.level]}, goal {one.goal}: "
            f"{_verdict(record['verdict'])} ({record['seconds']:.0f}s)"
        )
    ident = runs.new_id()
    result = {
        "id": ident,
        "kind": "set",
        "createdAt": runs.now(),
        "site": site,
        "brand": request.brand or runs.brand_of(site),
        "goals": request.goals,
        "agents": request.agents,
        "levels": runs.levels_of(planned),
        "repeat": request.repeat,
        "notes": notes,
        "runs": records,
    }
    folder = runs.save(out / ident, result, request)
    if as_json:
        typer.echo(json.dumps(runs.load(folder), indent=2, ensure_ascii=False))
        return
    _print_set(result)
    console.print(f"Saved: {folder}   ·   Next: agent-ready audit {site}", style="dim")


def _print_set(result: dict[str, Any]) -> None:
    console.print(f"[bold]{result['site']}[/bold]  set {result['id']}")
    table_of = runs.cells(result)
    thin = False
    for index, goal in enumerate(result["goals"], 1):
        rows = table_of.get(index, {})
        table = Table(title=f"Goal {index}: {escape(goal)}", title_justify="left")
        table.add_column("Level")
        for agent in result["agents"]:
            table.add_column(agent)
        again = []
        for level in result["levels"]:
            if level not in rows:
                continue
            cells = [rows[level].get(agent, runs.Cell()) for agent in result["agents"]]
            table.add_row(runs.LEVELS[level], *(cell.text() for cell in cells))
            thin = thin or any(cell.graded < runs.RATE_FROM for cell in cells)
            for agent, cell in zip(result["agents"], cells, strict=True):
                if cell.again:
                    again.append(f"  {agent}, {runs.LEVELS[level]}: {'; '.join(cell.again)}")
        console.print(table)
        if again:
            console.print("Look at these runs again:")
            for line in again:
                console.print(escape(line), style="yellow")
    for note in result.get("notes") or []:
        console.print(escape(note), style="dim")
    if thin:
        console.print(runs.EARLY, style="dim")


@set_app.command("view")
def set_view(
    ident: str = typer.Argument(..., metavar="ID", help="The set's id, as its folder is named."),
    as_json: bool = typer.Option(False, "--json", help="The set as JSON."),
    out: Path = _out_option(),
) -> None:
    """Show a saved set's report: one table per goal, levels by agents."""
    result = _saved(out, ident)
    if result["kind"] != "set":
        raise _fail(f"{ident} is a single run: agent-ready run view {ident}.")
    if as_json:
        typer.echo(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        _print_set(result)


@set_app.command("list")
def set_list(
    as_json: bool = typer.Option(False, "--json", help="The sets as JSON."),
    out: Path = _out_option(),
) -> None:
    """List the sets saved here, newest first."""
    found = runs.saved_sets(out)
    if as_json:
        typer.echo(
            json.dumps(
                {
                    "sets": [
                        {key: one[key] for key in ("id", "createdAt", "site", "goals", "agents")}
                        | {"runs": len(one["runs"])}
                        for one in found
                    ]
                },
                indent=2,
                ensure_ascii=False,
            )
        )
        return
    if not found:
        console.print(f"No set is saved under {out}.")
        return
    table = Table()
    for column in ("Set", "Site", "Goals", "Agents", "Runs", "Satisfied"):
        table.add_column(column)
    for one in found:
        satisfied = sum(1 for record in one["runs"] if record["verdict"] == "satisfied")
        table.add_row(
            one["id"],
            one["site"],
            str(len(one["goals"])),
            ", ".join(one["agents"]),
            str(len(one["runs"])),
            str(satisfied),
        )
    console.print(table)
