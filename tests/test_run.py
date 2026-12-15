# Copyright (c) 2025-2026 Datalayer, Inc.
#
# BSD 3-Clause License

"""`agent ready run`: plans, prompts, grading and the commands, with a fake agent (never a real CLI)."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from agent_ready import run as runs
from agent_ready.cli import app
from agent_ready.run import Agent, Check, SetRequest

runner = CliRunner()
ENV = {"COLUMNS": "200", "NO_COLOR": "1", "TERM": "dumb"}

#: The fake agent: answers from the prompt it is given, and judges as a judge is asked to.
FAKE = r"""
import json, os, sys, time
prompt = sys.argv[1]
log = os.environ.get("FAKE_LOG")
if log:
    with open(log, "a") as handle:
        handle.write(json.dumps({"argv": sys.argv[1:], "cwd": os.getcwd()}) + "\n")
if prompt.startswith("Grade an answer"):
    print("Here is my verdict: " + json.dumps({"pass": "$49" in prompt, "why": "It names the price."}))
    sys.exit(0)
mode = os.environ.get("FAKE_AGENT", "answer")
if mode == "fail":
    print("crashed", file=sys.stderr)
    sys.exit(3)
if mode == "sleep":
    time.sleep(5)
if "Use Example" in prompt or "Start at" in prompt:
    print("The team plan costs $49 a month: https://example.com/pricing.")
else:
    print("It probably costs something. I did not look it up.")
"""


def plain(text: str) -> str:
    return re.sub(r"\x1b\[[0-9;]*m", "", text)


def fake_agent(script: Path, ident: str = "fake") -> Agent:
    return Agent(
        ident,
        f"Fake {ident}",
        sys.executable,
        lambda prompt, folder: [str(script), prompt],
        lambda stdout, folder: stdout.strip() or None,
    )


@pytest.fixture
def script(tmp_path) -> Path:
    path = tmp_path / "fake_agent.py"
    path.write_text(FAKE)
    return path


@pytest.fixture
def agents(monkeypatch, script):
    """The registry: the fake agent, a fake judge, and an agent not installed."""
    registry = {
        "fake": fake_agent(script),
        "judge": fake_agent(script, "judge"),
        "absent": Agent(
            "absent", "Absent", "agent-ready-no-such-agent", lambda p, f: [p], lambda o, f: o
        ),
    }
    monkeypatch.setattr(runs, "AGENTS", registry)
    return registry


@pytest.fixture
def here(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    return tmp_path


# Plans and prompts.


def test_levels_add_one_fixed_sentence_each():
    request = SetRequest(
        site="example.com",
        goals=["Find the price of the team plan"],
        levels=["need", "brand", "docs", "exact"],
        docs="https://example.com/docs",
        exact="https://example.com/pricing",
    )
    planned, notes = runs.plan(request, agents=["a", "b"])
    assert notes == [] and len(planned) == 8
    prompts = {one.level: one.prompt.split("\n\n")[0] for one in planned}
    assert prompts == {
        "need": "Find the price of the team plan",
        "brand": "Find the price of the team plan. Use Example.",
        "docs": "Find the price of the team plan. Use Example. Its documentation is at https://example.com/docs.",
        "exact": "Find the price of the team plan. Start at https://example.com/pricing.",
    }
    assert all(one.prompt.endswith(runs.ANSWER_LINE) for one in planned)


def test_a_level_without_its_address_and_a_goal_naming_the_brand_are_skipped_and_said():
    request = SetRequest(
        site="linear.app",
        goals=["Find Linear's pricing", "Find how to import issues"],
        levels=["need", "brand", "docs"],
        repeat=2,
    )
    planned, notes = runs.plan(request, agents=["a"])
    assert notes == [
        "No --docs URL, so the docs level is skipped. Add --docs <url>.",
        "Goal 1: the goal names Linear, so the need level is skipped. "
        "Write the goal without it to include that level.",
    ]
    assert [(one.goal, one.level) for one in planned if one.repeat == 1] == [
        (1, "brand"),
        (2, "need"),
        (2, "brand"),
    ]
    assert len(planned) == 6


def test_the_limits_of_a_set(agents):
    too_many = SetRequest(
        site="example.com",
        goals=["a", "b", "c", "d", "e"],
        levels=["need", "brand", "exact"],
        exact="https://example.com/",
        agents=["fake", "judge", "absent"],
        repeat=10,
    )
    assert any("over the 200" in problem for problem in runs.check_request(too_many))
    with pytest.raises(ValueError):
        SetRequest(site="example.com", goals=["a"] * 6)
    with pytest.raises(ValueError):
        SetRequest(site="example.com", goals=["a"], repeat=11)
    unknown = SetRequest(site="example.com", goals=["a"], agents=["nobody", "fake", "fake"])
    assert runs.check_request(unknown) == [
        "No agent is named 'nobody'. Agents: fake, judge, absent.",
        "An agent is named twice: name each once.",
    ]


def test_a_check_is_goal_name_and_instructions():
    check = runs.parse_check("2:price=Gives the price, per month")
    assert (check.goal, check.name, check.instructions) == (
        2,
        "price",
        "Gives the price, per month",
    )
    for bad in ("price=Gives", "1:price", "1:a,b=c"):
        with pytest.raises(ValueError):
            runs.parse_check(bad)


def test_a_goal_never_starts_with_a_dash():
    with pytest.raises(ValueError, match="dash"):
        runs.RunRequest(goal="--dangerously-skip-permissions", site="example.com")


# Grading.


def test_cited_addresses_on_the_site_count_and_others_do_not():
    answer = (
        "See https://example.com/pricing. Also www.example.com/docs/api, "
        "https://docs.example.com/start and https://other.com/example.com."
    )
    assert runs.cited_urls(answer, "example.com") == [
        "https://example.com/pricing",
        "www.example.com/docs/api",
        "https://docs.example.com/start",
    ]


def test_the_verdict_rules():
    yes, no, unknown = {"pass": True}, {"pass": False}, {"pass": None}
    assert runs.verdict(False, True, []) == "not_gradable"
    assert runs.verdict(True, True, []) == "satisfied"
    assert runs.verdict(True, True, [yes, unknown]) == "satisfied"
    assert runs.verdict(True, False, []) == "partial"
    assert runs.verdict(True, True, [yes, no]) == "partial"
    assert runs.verdict(True, True, [no]) == "unsatisfied"
    assert runs.verdict(True, False, [no, no]) == "unsatisfied"


def test_a_judge_verdict_is_read_from_its_json():
    assert runs.verdict_of('Sure: {"pass": true, "why": "ok"} done') == {"pass": True, "why": "ok"}
    assert runs.verdict_of('{"other": 1} then {"pass": false}') == {"pass": False, "why": ""}
    assert runs.verdict_of("yes it passes") is None


def test_the_judge_is_another_installed_agent(agents):
    assert runs.judge_of("fake").id == "judge"
    assert runs.judge_of("judge").id == "fake"
    alone = {"fake": agents["fake"], "absent": agents["absent"]}
    assert runs.judge_of("fake", alone).id == "fake"
    assert runs.judge_of("fake", {"absent": agents["absent"]}) is None


def test_with_no_judge_a_check_is_not_gradable(agents):
    checks = [Check(name="price", instructions="Gives the price")]
    graded = runs.grade_checks(
        "goal", "answer", checks, graded="fake", timeout=10, agents={"absent": agents["absent"]}
    )
    assert graded[0]["pass"] is None and graded[0]["judge"] is None


# Running.


def test_the_prompt_is_one_argument_in_a_fresh_folder_with_the_environment(
    agents, tmp_path, monkeypatch
):
    log = tmp_path / "log.jsonl"
    monkeypatch.setenv("FAKE_LOG", str(log))
    prompt = "Find it.\n\nWith 'quotes' and $(no shell) `here`."
    done = runs.execute(agents["fake"], prompt, timeout=30)
    assert done.exit_code == 0 and done.answer
    seen = json.loads(log.read_text())
    assert seen["argv"] == [prompt]
    assert Path(seen["cwd"]).name.startswith("agent-ready-run-")
    assert not Path(seen["cwd"]).exists()


def test_a_failing_or_slow_agent_is_not_gradable(agents, monkeypatch):
    monkeypatch.setenv("FAKE_AGENT", "fail")
    record = runs.run_one(
        agents["fake"], "Find it.", goal="Find it.", domain="example.com", checks=[], timeout=30
    )
    assert record["verdict"] == "not_gradable" and record["exitCode"] == 3
    assert "crashed" in record["error"]
    monkeypatch.setenv("FAKE_AGENT", "sleep")
    done = runs.execute(agents["fake"], "Find it.", timeout=1)
    assert done.exit_code is None and done.answer is None and "within 1 seconds" in done.error


# The commands.


def test_one_run_is_graded_saved_and_read_back(agents, here):
    result = runner.invoke(
        app,
        [
            "run",
            "Find the team plan's price",
            "--domain",
            "example.com",
            "--agent",
            "fake",
            "--check",
            "price=Gives the price per month",
            "--json",
        ],
        env=ENV,
    )
    assert result.exit_code == 0, result.output
    data = json.loads(result.stdout)
    record = data["runs"][0]
    assert data["kind"] == "run" and data["site"] == "example.com"
    # The single run names the site, not the brand: the fake answers without citing it,
    # and the judge finds no price in the answer.
    assert record["verdict"] == "unsatisfied" and record["visited"] is False
    assert record["checks"][0]["judge"] == "judge" and record["checks"][0]["pass"] is False
    folder = here / "agent-ready-runs" / data["id"]
    assert (
        (folder / "runs" / "1" / "prompt.txt").read_text().startswith("Find the team plan's price.")
    )
    assert (folder / "runs" / "1" / "answer.txt").read_text().startswith("It probably costs")
    assert json.loads((folder / "runs" / "1" / "run.json").read_text())["exitCode"] == 0

    view = runner.invoke(app, ["run", "view", data["id"]], env=ENV)
    assert view.exit_code == 0 and "unsatisfied" in plain(view.output)
    spec = runner.invoke(app, ["run", "view", data["id"], "--spec"], env=ENV)
    again = yaml.safe_load(spec.stdout)
    assert again["goal"] == "Find the team plan's price" and again["agent"] == "fake"
    assert runner.invoke(app, ["run", "set", "view", data["id"]], env=ENV).exit_code == 2


def test_a_run_whose_agent_does_not_answer_exits_with_1(agents, here, monkeypatch):
    monkeypatch.setenv("FAKE_AGENT", "fail")
    result = runner.invoke(app, ["run", "Find it", "--domain", "example.com"], env=ENV)
    assert result.exit_code == 1
    assert "not_gradable" in plain(result.output)


def test_print_body_runs_nothing(agents, here):
    result = runner.invoke(
        app,
        ["run", "Find it", "--domain", "example.com", "--agent", "fake", "--print-body"],
        env=ENV,
    )
    assert result.exit_code == 0
    body = json.loads(result.stdout)
    assert body["request"]["site"] == "example.com"
    assert body["prompt"].startswith("Find it. The site is example.com.")
    assert body["command"][-1] == body["prompt"]
    assert not (here / "agent-ready-runs").exists()


def test_a_run_needs_an_installed_agent(agents, here):
    result = runner.invoke(
        app, ["run", "Find it", "--domain", "example.com", "--agent", "absent"], env=ENV
    )
    assert result.exit_code == 2 and "not installed" in plain(result.output)
    result = runner.invoke(
        app, ["run", "Find it", "--domain", "example.com", "--agent", "nobody"], env=ENV
    )
    assert result.exit_code == 2 and "No agent is named 'nobody'" in plain(result.output)


def test_agents_lists_which_are_installed(agents):
    result = runner.invoke(app, ["run", "agents", "--json"], env=ENV)
    listing = {one["id"]: one["path"] for one in json.loads(result.stdout)["agents"]}
    assert listing["fake"] == sys.executable and listing["absent"] is None


def test_init_validate_and_schema(agents, here, monkeypatch):
    monkeypatch.setattr(runs, "AGENTS", {**agents, "claude-code": agents["fake"]})
    assert runner.invoke(app, ["run", "init"], env=ENV).exit_code == 0
    assert runner.invoke(app, ["run", "init"], env=ENV).exit_code == 2
    assert runner.invoke(app, ["run", "init", "run.txt"], env=ENV).exit_code == 2
    assert runner.invoke(app, ["run", "init", "--set"], env=ENV).exit_code == 0
    result = runner.invoke(app, ["run", "validate", "-f", "set.yaml", "--json"], env=ENV)
    data = json.loads(result.stdout)
    assert result.exit_code == 0 and data["valid"] and data["kind"] == "set" and data["runs"] == 8
    (here / "bad.yaml").write_text("goal: ''\nsite: nowhere\nrepeat: 3\n")
    result = runner.invoke(app, ["run", "validate", "-f", "bad.yaml"], env=ENV)
    assert result.exit_code == 2
    output = plain(result.output)
    assert "goal: " in output and "repeat: extra inputs are not permitted." in output
    assert runner.invoke(app, ["run", "-f", "set.yaml"], env=ENV).exit_code == 2
    schema = json.loads(runner.invoke(app, ["run", "schema"], env=ENV).stdout)
    assert {"goal", "site", "agent", "checks", "timeout"} <= set(schema["properties"])
    schema = json.loads(runner.invoke(app, ["run", "schema", "--set"], env=ENV).stdout)
    assert {"goals", "levels", "repeat"} <= set(schema["properties"])


def test_the_starter_run_file_validates_with_its_agent_known(agents, here, monkeypatch):
    monkeypatch.setattr(runs, "AGENTS", {**agents, "claude-code": agents["absent"]})
    runner.invoke(app, ["run", "init"], env=ENV)
    result = runner.invoke(app, ["run", "validate", "-f", "run.yaml"], env=ENV)
    assert result.exit_code == 0, result.output
    assert "not installed here" in plain(result.output)


def test_a_set_asks_and_needs_yes_without_a_terminal(agents, here):
    result = runner.invoke(
        app, ["run", "set", "create", "Find the price", "--domain", "example.com"], env=ENV
    )
    assert result.exit_code == 2
    output = plain(result.output)
    assert "Runs: 1 (a set may start at most 200)" in output and "--yes" in output
    assert not (here / "agent-ready-runs").exists()


def test_a_set_runs_every_goal_level_and_agent_and_reports(agents, here):
    result = runner.invoke(
        app,
        [
            "run",
            "set",
            "create",
            "Find the team plan's price",
            "Find how to sign up",
            "--domain",
            "example.com",
            "--agents",
            "fake,judge",
            "--levels",
            "need,brand,docs",
            "--repeat",
            "2",
            "--check",
            "1:price=Gives the price per month",
            "--yes",
        ],
        env=ENV,
    )
    output = plain(result.output)
    assert result.exit_code == 0, output
    assert "No --docs URL, so the docs level is skipped" in output
    assert "run 16 of 16" in output
    assert "Goal 1: Find the team plan's price" in output
    # need: the fake answers without citing the site; brand: it cites it and names $49.
    assert re.search(r"Need only\s+│?\s*0 of 2\s+│?\s*0 of 2", output)
    assert re.search(r"Brand named\s+│?\s*2 of 2\s+│?\s*2 of 2", output)
    assert "never cited the site" in output
    assert runs.EARLY in " ".join(output.split())
    [saved] = (here / "agent-ready-runs").iterdir()
    listing = json.loads(runner.invoke(app, ["run", "set", "list", "--json"], env=ENV).stdout)
    assert listing["sets"][0]["id"] == saved.name and listing["sets"][0]["runs"] == 16
    view = json.loads(
        runner.invoke(app, ["run", "set", "view", saved.name, "--json"], env=ENV).stdout
    )
    by = {(one["goal"], one["level"], one["agent"], one["repeat"]): one for one in view["runs"]}
    assert by[(1, "brand", "fake", 1)]["checks"][0]["pass"] is True
    assert by[(1, "brand", "fake", 1)]["verdict"] == "satisfied"
    assert by[(1, "need", "judge", 2)]["verdict"] == "unsatisfied"
    assert by[(2, "need", "fake", 1)]["verdict"] == "partial"
    assert runner.invoke(app, ["run", "view", saved.name], env=ENV).exit_code == 2
    text = runner.invoke(app, ["run", "set", "view", saved.name], env=ENV)
    assert text.exit_code == 0 and "Brand named" in plain(text.output)


def test_a_cell_shows_a_rate_from_five_graded_runs():
    cell = runs.Cell(satisfied=3, graded=5)
    assert cell.text() == "60% (3 of 5)"
    assert runs.Cell(satisfied=1, graded=4).text() == "1 of 4"
    assert runs.Cell().text() == "no grade"


# Results: the saved schema and a bundle of them.


def _a_set(here, *extra: str) -> str:
    result = runner.invoke(
        app,
        [
            "run",
            "set",
            "create",
            "Find the team plan's price",
            "--domain",
            "example.com",
            "--agents",
            "fake",
            "--levels",
            "need,brand",
            "--yes",
            *extra,
        ],
        env=ENV,
    )
    assert result.exit_code == 0, result.output
    return sorted(path.name for path in (here / "agent-ready-runs").iterdir())[-1]


def test_a_saved_result_follows_the_versioned_schema(agents, here):
    ident = _a_set(here)
    data = json.loads((here / "agent-ready-runs" / ident / "result.json").read_text())
    assert data["version"] == runs.RESULT_VERSION == 1
    result = runs.RunResult.model_validate(data)
    assert result.kind == "set" and result.levels == ["need", "brand"]
    assert result.dump() == data
    single = runner.invoke(
        app, ["run", "Find the price", "--domain", "example.com", "--json"], env=ENV
    )
    one = runs.RunResult.model_validate(
        {
            **json.loads(single.stdout),
            "runs": [
                {k: v for k, v in record.items() if k not in ("prompt", "answer")}
                for record in json.loads(single.stdout)["runs"]
            ],
        }
    )
    assert one.kind == "run" and one.goals == ["Find the price"] and one.levels == ["run"]


def test_a_result_that_does_not_follow_the_schema_is_never_written(agents, here):
    request = runs.RunRequest(goal="Find it", site="example.com")
    bad = {"id": runs.new_id(), "kind": "run", "createdAt": runs.now(), "site": "example.com"}
    with pytest.raises(ValueError):
        runs.save(here / "nowhere", {**bad, "runs": []}, request)
    assert not (here / "nowhere").exists()


def test_runs_are_bundled_into_one_file_without_answers_unless_asked(agents, here):
    ident = _a_set(here)
    result = runner.invoke(app, ["run", "bundle", ident], env=ENV)
    assert result.exit_code == 0, result.output
    assert "Prompts and answers stayed here" in plain(result.output)
    data = json.loads((here / "agent-ready-results.json").read_text())
    bundle = runs.ResultsBundle.model_validate(data)
    assert data["format"] == "agent-ready-results" and data["version"] == 1
    assert bundle.site == "example.com" and [r.id for r in bundle.results] == [ident]
    assert all(r.prompt is None and r.answer is None for r in bundle.results[0].runs)
    # Never over a file that exists.
    assert runner.invoke(app, ["run", "bundle", ident], env=ENV).exit_code == 2
    shown = runner.invoke(app, ["run", "bundle", "--site", "example.com", "-f", "-", "--answers"])
    assert shown.exit_code == 0, shown.output
    record = json.loads(shown.stdout)["results"][0]["runs"][0]
    assert record["prompt"].startswith("Find the team plan's price") and record["answer"]


def test_a_bundle_is_about_one_site(agents, here):
    first = _a_set(here)
    before = {path.name for path in (here / "agent-ready-runs").iterdir()}
    other = runner.invoke(
        app,
        ["run", "set", "create", "Find it", "--domain", "example.org", "--agents", "fake", "-y"],
        env=ENV,
    )
    assert other.exit_code == 0, other.output
    [second] = {path.name for path in (here / "agent-ready-runs").iterdir()} - before
    result = runner.invoke(app, ["run", "bundle", first, second, "-f", "-"], env=ENV)
    assert result.exit_code == 2 and "one site" in plain(result.output)
    assert runner.invoke(app, ["run", "bundle"], env=ENV).exit_code == 2
    twice = runner.invoke(app, ["run", "bundle", first, first, "-f", "-"], env=ENV)
    assert twice.exit_code == 2 and "named twice" in plain(twice.output)


def test_the_result_and_bundle_schemas_print(agents):
    result = json.loads(runner.invoke(app, ["run", "schema", "--result"], env=ENV).stdout)
    assert {"version", "id", "kind", "site", "goals", "agents", "levels", "runs"} <= set(
        result["properties"]
    )
    bundle = json.loads(runner.invoke(app, ["run", "schema", "--bundle"], env=ENV).stdout)
    assert {"format", "version", "site", "results"} <= set(bundle["properties"])
    assert runner.invoke(app, ["run", "schema", "--set", "--bundle"], env=ENV).exit_code == 2


def _record(**changes):
    record = {
        "n": 1,
        "goal": 1,
        "level": "need",
        "repeat": 1,
        "agent": "claude-code",
        "exitCode": 0,
        "seconds": 3.2,
        "error": "",
        "visited": True,
        "citedUrls": ["https://example.com/pricing"],
        "checks": [],
        "verdict": "satisfied",
    }
    return {**record, **changes}


def _bundle(**changes):
    result = {
        "version": 1,
        "id": "20261215-101500-ab12",
        "kind": "set",
        "createdAt": "2026-12-15T10:15:00+00:00",
        "site": "example.com",
        "goals": ["Find the price"],
        "agents": ["claude-code"],
        "levels": ["need"],
        "repeat": 1,
        "runs": [_record()],
    }
    bundle = {
        "format": "agent-ready-results",
        "version": 1,
        "createdAt": "2026-12-15T10:20:00+00:00",
        "generator": "agent-ready 0.0.7",
        "site": "example.com",
        "results": [result],
    }
    for key, value in changes.items():
        if key in bundle:
            bundle[key] = value
        else:
            result[key] = value
    return bundle


def test_a_hostile_bundle_is_refused_by_the_schema():
    from pydantic import ValidationError

    assert runs.ResultsBundle.model_validate(_bundle()).site == "example.com"
    hostile = [
        _bundle(format="something-else"),
        _bundle(version=2),
        _bundle(extra="field"),
        _bundle(results=[]),
        _bundle(runs=[_record(answer="x" * (runs.MAX_ANSWER + 1))]),
        _bundle(runs=[_record(goal=2)]),
        _bundle(runs=[_record(agent="<script>alert(1)</script>")]),
        _bundle(runs=[_record(verdict="great")]),
        _bundle(runs=[_record(citedUrls=["https://example.com/" + "a" * 3000])]),
        _bundle(runs=[_record(), _record()]),
        _bundle(site="example.org"),
        _bundle(id="../../etc/passwd"),
        _bundle(goals=["x" * 2001]),
        _bundle(createdAt="yesterday"),
    ]
    for data in hostile:
        with pytest.raises(ValidationError):
            runs.ResultsBundle.model_validate(data)
    # Markup in a goal is text: the schema keeps it as it is, whoever shows it escapes it.
    kept = runs.ResultsBundle.model_validate(_bundle(goals=["<script>alert(1)</script>"]))
    assert kept.results[0].goals == ["<script>alert(1)</script>"]
