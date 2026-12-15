# Copyright (c) 2025-2026 Datalayer, Inc.
#
# BSD 3-Clause License

"""Evaluations with a real agent, run on this machine.

There is no hosted agent here: the agents are the coding-agent command lines
installed on the machine (Claude Code, Codex, Gemini CLI), each run without a
shell, its prompt as one argument, in a fresh temporary folder, with a timeout,
one after the other. A run asks an agent to reach a goal on a site; a set runs
every goal at every level of help with every agent, a number of times.

Grading is local and says what it is:

- a run whose agent did not answer is `not_gradable`;
- otherwise two kinds of signal are recorded: whether the answer cites a page
  on the site (`visited`), and, for each check the person wrote, whether a
  judge agent finds the answer satisfies it (a strict JSON verdict);
- `satisfied` when the answer cites the site and no check fails, `unsatisfied`
  when there are graded checks and none passes, `partial` otherwise.

Results are saved under `agent-ready-runs/<id>/`: `result.json` follows
`RunResult` (version `RESULT_VERSION`), checked before it is written. A set of
results bundled to be shared or uploaded (`agent-ready run bundle`) follows
`ResultsBundle`. Both schemas print with `agent-ready run schema --result` and
`--bundle`.
"""

from __future__ import annotations

import json
import re
import secrets
import shutil
import subprocess
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)

# The agents.


@dataclass(frozen=True)
class Agent:
    """A coding-agent command line that can be given a goal and answer it."""

    id: str
    name: str
    #: The command to find on PATH (or an absolute path).
    executable: str
    #: The argument list after the command, from the prompt and the run's folder.
    arguments: Callable[[str, Path], list[str]]
    #: The answer, from what the command printed and its folder, or None.
    answer: Callable[[str, Path], str | None]

    def path(self) -> str | None:
        """Where the command is installed, or None."""
        return shutil.which(self.executable)

    def argv(self, prompt: str, folder: Path) -> list[str]:
        return [self.path() or self.executable, *self.arguments(prompt, folder)]


def _claude_answer(stdout: str, folder: Path) -> str | None:
    try:
        data = json.loads(stdout)
    except ValueError:
        return None
    if not isinstance(data, dict) or data.get("is_error"):
        return None
    result = data.get("result")
    return result.strip() or None if isinstance(result, str) else None


def _last_message(stdout: str, folder: Path) -> str | None:
    saved = folder / "answer.md"
    text = saved.read_text(encoding="utf-8") if saved.is_file() else stdout
    return text.strip() or None


def _stdout(stdout: str, folder: Path) -> str | None:
    return stdout.strip() or None


#: The agents a run can use, in the order a judge is picked.
AGENTS: dict[str, Agent] = {
    agent.id: agent
    for agent in (
        Agent(
            "claude-code",
            "Claude Code",
            "claude",
            # -p prints the answer and exits, as JSON; the two web tools are
            # allowed, which a run with no one to approve them needs to browse.
            lambda prompt, folder: [
                "-p",
                prompt,
                "--output-format",
                "json",
                "--allowedTools",
                "WebFetch,WebSearch",
            ],
            _claude_answer,
        ),
        Agent(
            "codex",
            "Codex",
            "codex",
            # exec runs without a person; the folder is not a git repository.
            lambda prompt, folder: [
                "exec",
                "--skip-git-repo-check",
                "--output-last-message",
                str(folder / "answer.md"),
                prompt,
            ],
            _last_message,
        ),
        Agent("gemini", "Gemini CLI", "gemini", lambda prompt, folder: ["-p", prompt], _stdout),
    )
}


def installed(agents: dict[str, Agent] | None = None) -> list[Agent]:
    return [agent for agent in (agents or AGENTS).values() if agent.path()]


# The request files.

LEVELS: dict[str, str] = {
    "need": "Need only",
    "brand": "Brand named",
    "docs": "Docs linked",
    "exact": "Exact target",
}
MAX_GOALS, MAX_LEVELS, MAX_AGENTS, MAX_REPEAT, MAX_RUNS = 5, 4, 4, 10, 200
MAX_CHECKS = 5
#: From this many graded runs, a cell shows its rate.
RATE_FROM = 5
DEFAULT_TIMEOUT = 300


class Check(BaseModel):
    """A statement a judge agent grades the answer against."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=80, description="A short name, one line, no comma.")
    instructions: str = Field(
        min_length=1, max_length=300, description="What the answer must do to pass."
    )

    @field_validator("name")
    @classmethod
    def _one_line(cls, name: str) -> str:
        if "," in name or "\n" in name:
            raise ValueError("a check's name is one line with no comma")
        return name


class GoalCheck(Check):
    goal: int = Field(ge=1, le=MAX_GOALS, description="The goal it judges, counted from 1.")


def _goal(text: str) -> str:
    text = text.strip()
    if not text:
        raise ValueError("a goal cannot be empty")
    if text.startswith("-"):
        raise ValueError("a goal cannot start with a dash")
    return text


class RunRequest(BaseModel):
    """One goal, one agent, one run."""

    model_config = ConfigDict(extra="forbid")

    version: Literal[1] = 1
    goal: str = Field(min_length=1, max_length=2000, description="What the agent is asked to do.")
    site: str = Field(min_length=1, description="The site the goal is about, as a domain.")
    agent: str | None = Field(None, description="The agent, else the first installed.")
    checks: list[Check] = Field(default_factory=list, max_length=MAX_CHECKS)
    timeout: int = Field(DEFAULT_TIMEOUT, ge=1, le=3600, description="Seconds an agent may take.")

    @field_validator("goal")
    @classmethod
    def _goal_ok(cls, goal: str) -> str:
        return _goal(goal)


class SetRequest(BaseModel):
    """Every goal, at every level, with every agent, a number of times."""

    model_config = ConfigDict(extra="forbid")

    version: Literal[1] = 1
    site: str = Field(min_length=1, description="The site the goals are about, as a domain.")
    goals: list[str] = Field(min_length=1, max_length=MAX_GOALS)
    agents: list[str] = Field(
        default_factory=list, max_length=MAX_AGENTS, description="Else the first installed."
    )
    levels: list[Literal["need", "brand", "docs", "exact"]] = Field(
        default_factory=lambda: ["need"], min_length=1, max_length=MAX_LEVELS
    )
    brand: str | None = Field(None, description="The brand the brand and docs levels name.")
    docs: str | None = Field(None, description="The documentation's address, for the docs level.")
    exact: str | None = Field(None, description="The page to start at, for the exact level.")
    repeat: int = Field(1, ge=1, le=MAX_REPEAT)
    checks: list[GoalCheck] = Field(default_factory=list)
    timeout: int = Field(DEFAULT_TIMEOUT, ge=1, le=3600, description="Seconds an agent may take.")

    @field_validator("goals")
    @classmethod
    def _goals_ok(cls, goals: list[str]) -> list[str]:
        return [_goal(goal) for goal in goals]


# The results: what a run or a set saves, and a bundle of them.

#: The version of `result.json` and of a bundle; raised when a field changes meaning.
RESULT_VERSION = 1
#: What a bundle says it is, in its `format` field.
BUNDLE_FORMAT = "agent-ready-results"
#: The most results one bundle carries.
MAX_BUNDLE_RESULTS = 20
#: The most addresses a run records as cited, and the longest kept.
MAX_CITED, MAX_URL = 50, 2048
#: The longest answer and prompt a bundle carries, in characters (`--answers`).
MAX_ANSWER, MAX_PROMPT = 20_000, 4_000
#: The longest reason a judge's verdict keeps.
MAX_WHY = 500
#: The most steps a run records, and the longest note of one.
MAX_STEPS, MAX_NOTE = 40, 500

Verdict = Literal["satisfied", "partial", "unsatisfied", "not_gradable"]
#: A set's levels of help, and `run` for a single run.
ResultLevel = Literal["need", "brand", "docs", "exact", "run"]
AgentId = Field(min_length=1, max_length=40, pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")


class _Result(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


def _moment(value: str) -> str:
    """An ISO 8601 moment, as it was written, or ValueError."""
    datetime.fromisoformat(value.replace("Z", "+00:00"))
    return value


class GradedCheck(_Result):
    """A check as a judge agent graded it: `pass` is None when it could not be graded."""

    name: str = Field(min_length=1, max_length=80)
    instructions: str = Field(min_length=1, max_length=300)
    passed: bool | None = Field(alias="pass")
    why: str = Field(max_length=MAX_WHY + 100)
    judge: str | None = Field(None, max_length=40)


class RunStep(_Result):
    """One thing a run did on the site, in the shape of a journey's step: a page read (or not),
    a request refused, the answer given. Recorded by a run whose tools are ours
    (`agent_ready.hosted`); a coding-agent command line does not say what it fetched."""

    what: str = Field(min_length=1, max_length=80, description="What was done, in a few words.")
    url: str = Field("", max_length=MAX_URL, description="The page, when the step is about one.")
    status: int = Field(0, ge=0, le=999, description="The site's status, 0 when none came.")
    outcome: Literal[
        "read", "empty", "blocked", "missing", "error", "refused", "answered", "stopped"
    ]
    chars: int = Field(0, ge=0, description="The characters there were to read.")
    seconds: float = Field(ge=0)
    note: str = Field("", max_length=MAX_NOTE)


class RunRecord(_Result):
    """One run: which goal, level, agent and repeat, its signals and its verdict.

    `prompt` and `answer` are in the run's folder, not in `result.json`; a bundle made with
    `--answers` carries them. `steps` is there when the run recorded them.
    """

    n: int = Field(ge=1, le=MAX_RUNS)
    goal: int = Field(ge=1, le=MAX_GOALS, description="The goal, counted from 1.")
    level: ResultLevel
    repeat: int = Field(ge=1, le=MAX_REPEAT)
    agent: str = AgentId
    #: None when the agent never exited (a timeout) or is no command line: left out of a dump.
    exit_code: int | None = Field(None, alias="exitCode")
    seconds: float = Field(ge=0)
    error: str = Field(max_length=1000)
    visited: bool = Field(description="Whether the answer cites a page of the site.")
    cited_urls: list[str] = Field(alias="citedUrls", max_length=MAX_CITED)
    checks: list[GradedCheck] = Field(max_length=MAX_CHECKS)
    verdict: Verdict
    prompt: str | None = Field(None, max_length=MAX_PROMPT)
    answer: str | None = Field(None, max_length=MAX_ANSWER)
    steps: list[RunStep] | None = Field(None, max_length=MAX_STEPS)

    @field_validator("cited_urls")
    @classmethod
    def _urls(cls, urls: list[str]) -> list[str]:
        if any(len(url) > MAX_URL for url in urls):
            raise ValueError(f"a cited address is longer than {MAX_URL} characters")
        return urls


class RunResult(_Result):
    """A run or a set, as `agent-ready-runs/<id>/result.json` holds it."""

    version: Literal[1] = RESULT_VERSION
    id: str = Field(pattern=r"^\d{8}-\d{6}-[0-9a-f]{4}$", description="The folder's name.")
    kind: Literal["run", "set"]
    created_at: str = Field(alias="createdAt", max_length=40, description="ISO 8601, UTC.")
    site: str = Field(min_length=1, max_length=253, description="The site, as a domain.")
    brand: str | None = Field(None, max_length=200)
    goals: list[str] = Field(min_length=1, max_length=MAX_GOALS)
    agents: list[str] = Field(min_length=1, max_length=MAX_AGENTS)
    levels: list[ResultLevel] = Field(min_length=1, max_length=MAX_LEVELS)
    repeat: int = Field(ge=1, le=MAX_REPEAT)
    notes: list[str] = Field(default_factory=list, max_length=20)
    runs: list[RunRecord] = Field(min_length=1, max_length=MAX_RUNS)

    @field_validator("created_at")
    @classmethod
    def _moment(cls, value: str) -> str:
        return _moment(value)

    @field_validator("goals")
    @classmethod
    def _goals_ok(cls, goals: list[str]) -> list[str]:
        if any(len(goal) > 2000 for goal in goals):
            raise ValueError("a goal is longer than 2000 characters")
        return [_goal(goal) for goal in goals]

    @field_validator("notes")
    @classmethod
    def _notes_ok(cls, notes: list[str]) -> list[str]:
        if any(len(note) > 500 for note in notes):
            raise ValueError("a note is longer than 500 characters")
        return notes

    @model_validator(mode="after")
    def _runs_match(self) -> RunResult:
        domain_of(self.site)
        for record in self.runs:
            if record.goal > len(self.goals):
                raise ValueError(f"run {record.n} judges goal {record.goal}, and there is none")
            if record.agent not in self.agents:
                raise ValueError(f"run {record.n} names agent {record.agent!r}, not in agents")
            if record.level not in self.levels:
                raise ValueError(f"run {record.n} names level {record.level!r}, not in levels")
        if len({record.n for record in self.runs}) != len(self.runs):
            raise ValueError("two runs have the same n")
        return self

    def dump(self) -> dict[str, Any]:
        """As JSON: the field names of the file, the empty prompt and answer left out."""
        return self.model_dump(mode="json", by_alias=True, exclude_none=True)


class ResultsBundle(_Result):
    """Results of one site, bundled to be shared or uploaded: `agent-ready run bundle`."""

    format: Literal["agent-ready-results"] = BUNDLE_FORMAT
    version: Literal[1] = RESULT_VERSION
    created_at: str = Field(alias="createdAt", max_length=40, description="ISO 8601, UTC.")
    generator: str = Field(max_length=80, description="The tool and version that bundled it.")
    site: str = Field(min_length=1, max_length=253, description="The site of every result.")
    results: list[RunResult] = Field(min_length=1, max_length=MAX_BUNDLE_RESULTS)

    @field_validator("created_at")
    @classmethod
    def _moment(cls, value: str) -> str:
        return _moment(value)

    @model_validator(mode="after")
    def _one_site(self) -> ResultsBundle:
        site = domain_of(self.site)
        for result in self.results:
            if domain_of(result.site) != site:
                raise ValueError(f"result {result.id} is about {result.site}, not {self.site}")
        if len({result.id for result in self.results}) != len(self.results):
            raise ValueError("a result is there twice")
        return self

    def dump(self) -> dict[str, Any]:
        return self.model_dump(mode="json", by_alias=True, exclude_none=True)


def schema(kind: str) -> dict[str, Any]:
    """The JSON Schema of a request (`run`, `set`), a saved result (`result`) or a bundle."""
    models = {"run": RunRequest, "set": SetRequest, "result": RunResult, "bundle": ResultsBundle}
    return models[kind].model_json_schema(by_alias=True)


def domain_of(site: str) -> str:
    """The domain of a site given as a domain or an address."""
    site = site.strip()
    host = urlsplit(site if "://" in site else f"https://{site}").hostname or ""
    if "." not in host and host != "localhost":
        raise ValueError(f"{site!r} is not a site: give a domain such as example.com.")
    return host.removeprefix("www.")


def brand_of(domain: str) -> str:
    """The brand a domain names: `linear.app` gives Linear."""
    return domain.split(".")[0].replace("-", " ").title()


def read_document(path: str) -> dict[str, Any]:
    """A request file, YAML or JSON, as a mapping, or ValueError saying why not."""
    file = Path(path)
    try:
        text = file.read_text(encoding="utf-8")
    except OSError as error:
        raise ValueError(f"{path} cannot be read ({error.strerror}).") from error
    try:
        data = json.loads(text) if file.suffix == ".json" else yaml.safe_load(text)
    except (ValueError, yaml.YAMLError) as error:
        raise ValueError(f"{path} is not YAML or JSON ({error}).") from error
    if not isinstance(data, dict):
        raise ValueError(f"{path} is not a request: it holds no fields.")
    return data


def kind_of(data: dict[str, Any]) -> str:
    return "set" if "goals" in data or isinstance(data.get("agents"), list) else "run"


def problems(error: ValidationError) -> list[str]:
    """One sentence per problem of a request."""
    sentences = []
    for item in error.errors():
        where = ".".join(str(part) for part in item["loc"]) or "the request"
        message = str(item["msg"]).removeprefix("Value error, ")
        sentences.append(f"{where}: {message[0].lower() + message[1:]}.")
    return sentences


def check_request(
    request: RunRequest | SetRequest, agents: dict[str, Agent] | None = None
) -> list[str]:
    """What a valid request still gets wrong: unknown agents, the site, the checks, the run count."""
    agents = agents or AGENTS
    found = []
    try:
        domain_of(request.site)
    except ValueError as error:
        found.append(str(error))
    names = [request.agent] if isinstance(request, RunRequest) else request.agents
    for name in names:
        if name and name not in agents:
            found.append(f"No agent is named {name!r}. Agents: {', '.join(agents)}.")
    if isinstance(request, SetRequest):
        if len(set(request.agents)) != len(request.agents):
            found.append("An agent is named twice: name each once.")
        if len(set(request.levels)) != len(request.levels):
            found.append("A level is named twice: name each once.")
        for check in request.checks:
            if check.goal > len(request.goals):
                found.append(f"Check {check.name!r} judges goal {check.goal}, and there is none.")
        for index in range(1, len(request.goals) + 1):
            if sum(1 for check in request.checks if check.goal == index) > MAX_CHECKS:
                found.append(f"Goal {index} has more than {MAX_CHECKS} checks.")
        count = 0
        if not found:
            count = len(plan(request, agents=["?"] * max(1, len(request.agents)))[0])
        if count > MAX_RUNS:
            found.append(
                f"The set would start {count} runs, over the {MAX_RUNS} a set may start: "
                "fewer goals, levels, agents or repeats."
            )
    return found


def parse_check(spec: str) -> GoalCheck:
    """`N:name=instructions`, as `--check` takes it, or ValueError."""
    match = re.match(r"^\s*(\d+)\s*:([^=]+)=(.+)$", spec, re.DOTALL)
    if not match:
        raise ValueError(f"--check {spec!r} is not N:name=instructions (N the goal, from 1).")
    try:
        return GoalCheck(goal=int(match[1]), name=match[2].strip(), instructions=match[3].strip())
    except ValidationError as error:
        raise ValueError(f"--check {spec!r}: " + " ".join(problems(error))) from error


# Prompts.

ANSWER_LINE = (
    "Answer in a few sentences, and give the full address of every page of the site you used."
)


def level_sentence(level: str, *, brand: str, docs: str | None, exact: str | None) -> str:
    """The sentence a level adds after the goal ("" for the need level)."""
    return {
        "need": "",
        "brand": f"Use {brand}.",
        "docs": f"Use {brand}. Its documentation is at {docs}.",
        "exact": f"Start at {exact}.",
    }[level]


def prompt_for(goal: str, addition: str) -> str:
    """The goal, the sentence its level adds, then what the answer must give."""
    if addition:
        goal = f"{goal}{'' if goal[-1] in '.?!' else '.'} {addition}"
    return f"{goal}\n\n{ANSWER_LINE}"


def run_prompt(request: RunRequest) -> str:
    return prompt_for(request.goal, f"The site is {domain_of(request.site)}.")


@dataclass
class Planned:
    """One run of a set, before it starts."""

    goal: int
    level: str
    agent: str
    repeat: int
    prompt: str


def names_brand(goal: str, brand: str, domain: str) -> bool:
    text = goal.lower()
    return brand.lower() in text or domain.lower() in text


def plan(request: SetRequest, *, agents: list[str]) -> tuple[list[Planned], list[str]]:
    """Every run of a set, and a sentence for each level left out."""
    domain = domain_of(request.site)
    brand = request.brand or brand_of(domain)
    urls = {"docs": request.docs, "exact": request.exact}
    notes = []
    levels = []
    for level in request.levels:
        if level in urls and not urls[level]:
            notes.append(f"No --{level} URL, so the {level} level is skipped. Add --{level} <url>.")
        else:
            levels.append(level)
    runs = []
    for index, goal in enumerate(request.goals, 1):
        named = names_brand(goal, brand, domain)
        if named and "need" in levels and len(levels) > 1:
            notes.append(
                f"Goal {index}: the goal names {brand}, so the need level is skipped. "
                "Write the goal without it to include that level."
            )
        for level in levels:
            if level == "need" and named and len(levels) > 1:
                continue
            addition = level_sentence(level, brand=brand, docs=request.docs, exact=request.exact)
            for agent in agents:
                for repeat in range(1, request.repeat + 1):
                    runs.append(Planned(index, level, agent, repeat, prompt_for(goal, addition)))
    return runs, notes


def levels_of(planned: list[Planned]) -> list[str]:
    """The levels a set runs, in the order of `LEVELS`."""
    return [level for level in LEVELS if any(one.level == level for one in planned)]


# Running.


@dataclass
class Execution:
    exit_code: int | None
    seconds: float
    answer: str | None
    error: str = ""


def execute(agent: Agent, prompt: str, *, timeout: float) -> Execution:
    """Run the agent on the prompt: no shell, a fresh folder, a timeout, the environment as it is."""
    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="agent-ready-run-") as work:
        folder = Path(work)
        try:
            done = subprocess.run(  # noqa: S603
                agent.argv(prompt, folder),
                cwd=folder,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return Execution(
                None, time.monotonic() - started, None, f"No answer within {timeout:g} seconds."
            )
        except OSError as error:
            return Execution(None, time.monotonic() - started, None, f"Could not start: {error}.")
        seconds = time.monotonic() - started
        if done.returncode != 0:
            last = (done.stderr or done.stdout).strip().splitlines()[-1:] or [""]
            return Execution(
                done.returncode, seconds, None, f"Exited with {done.returncode}. {last[0][:300]}"
            )
        answer = agent.answer(done.stdout, folder)
        return Execution(0, seconds, answer, "" if answer else "Exited with no answer.")


def cited_urls(answer: str, domain: str) -> list[str]:
    """The addresses on `domain` (or under it) the answer cites."""
    found = []
    pattern = (
        r"https?://[^\s<>\"'`)\]]+|\b(?:[a-z0-9-]+\.)*" + re.escape(domain) + r"/[^\s<>\"'`)\]]*"
    )
    for raw in re.findall(pattern, answer, re.IGNORECASE):
        url = raw.rstrip(".,;:!?*")
        host = (urlsplit(url if "://" in url else f"https://{url}").hostname or "").lower()
        host = host.removeprefix("www.")
        if (host == domain or host.endswith("." + domain)) and url not in found:
            found.append(url)
    return found


JUDGE_PROMPT = """Grade an answer against one check. Reply with JSON only, exactly {{"pass": true or false, "why": "one sentence"}}.

Goal: {goal}
Check: {name}: {instructions}

The answer, between the lines:
-----
{answer}
-----"""


def judge_of(graded: str, agents: dict[str, Agent] | None = None) -> Agent | None:
    """The first installed agent other than the one graded, else that one, else None."""
    ready = installed(agents)
    others = [agent for agent in ready if agent.id != graded]
    return (others or ready or [None])[0]


def verdict_of(text: str | None) -> dict[str, Any] | None:
    """The judge's {"pass", "why"}, read from the first JSON object in its answer."""
    if not text:
        return None
    decoder = json.JSONDecoder()
    for start in [match.start() for match in re.finditer(r"\{", text)]:
        try:
            data, _ = decoder.raw_decode(text[start:])
        except ValueError:
            continue
        if isinstance(data, dict) and isinstance(data.get("pass"), bool):
            return {"pass": data["pass"], "why": str(data.get("why") or "")[:MAX_WHY]}
    return None


def grade_checks(
    goal: str,
    answer: str,
    checks: list[Check],
    *,
    graded: str,
    timeout: float,
    agents: dict[str, Agent] | None = None,
) -> list[dict[str, Any]]:
    results = []
    judge = judge_of(graded, agents) if checks else None
    for check in checks:
        entry: dict[str, Any] = {
            "name": check.name,
            "instructions": check.instructions,
            "pass": None,
            "why": "",
            "judge": judge.id if judge else None,
        }
        if judge is None:
            entry["why"] = "No agent is installed to judge it."
        else:
            prompt = JUDGE_PROMPT.format(
                goal=goal, name=check.name, instructions=check.instructions, answer=answer
            )
            verdict = verdict_of(execute(judge, prompt, timeout=timeout).answer)
            if verdict is None:
                entry["why"] = f"{judge.id} gave no verdict as JSON."
            else:
                entry.update(verdict)
        results.append(entry)
    return results


def verdict(answered: bool, visited: bool, checks: list[dict[str, Any]]) -> str:
    """satisfied, partial, unsatisfied or not_gradable, from the run's signals."""
    if not answered:
        return "not_gradable"
    graded = [check["pass"] for check in checks if check["pass"] is not None]
    if visited and all(graded):
        return "satisfied"
    if graded and not any(graded):
        return "unsatisfied"
    return "partial"


def run_one(
    agent: Agent,
    prompt: str,
    *,
    goal: str,
    domain: str,
    checks: list[Check],
    timeout: float,
    agents: dict[str, Agent] | None = None,
) -> dict[str, Any]:
    """Run one agent on one prompt and grade what it answers."""
    done = execute(agent, prompt, timeout=timeout)
    answer = done.answer or ""
    cited = cited_urls(answer, domain) if done.answer else []
    cited = [url for url in cited if len(url) <= MAX_URL][:MAX_CITED]
    graded = (
        grade_checks(goal, answer, checks, graded=agent.id, timeout=timeout, agents=agents)
        if done.answer
        else [
            {**check.model_dump(), "pass": None, "why": "The agent did not answer.", "judge": None}
            for check in checks
        ]
    )
    return {
        "agent": agent.id,
        "prompt": prompt,
        "answer": answer,
        "exitCode": done.exit_code,
        "seconds": round(done.seconds, 1),
        "error": done.error,
        "visited": bool(cited),
        "citedUrls": cited,
        "checks": graded,
        "verdict": verdict(done.answer is not None, bool(cited), graded),
    }


# Saving and reading.

RUNS_DIR = Path("agent-ready-runs")


def new_id() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + secrets.token_hex(2)


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def request_yaml(request: RunRequest | SetRequest) -> str:
    kind = "set" if isinstance(request, SetRequest) else "run"
    data = request.model_dump(exclude_none=True)
    head = (
        f"# Run it again: agent-ready run {'set create ' if kind == 'set' else ''}-f <this file>\n"
    )
    return head + yaml.safe_dump(data, sort_keys=False, allow_unicode=True)


def save(folder: Path, result: dict[str, Any], request: RunRequest | SetRequest) -> Path:
    """Write a run or a set: request.yaml, result.json, and runs/<n>/ for each run.

    `result.json` is checked against `RunResult` first: a result that does not follow it is
    never written.
    """
    RunResult.model_validate(
        {
            "version": RESULT_VERSION,
            **result,
            "runs": [
                {k: v for k, v in record.items() if k not in ("prompt", "answer")}
                for record in result["runs"]
            ],
        }
    )
    result = {"version": RESULT_VERSION, **result}
    folder.mkdir(parents=True, exist_ok=False)
    (folder / "request.yaml").write_text(request_yaml(request), encoding="utf-8")
    summary = {**result, "runs": []}
    for record in result["runs"]:
        where = folder / "runs" / str(record["n"])
        where.mkdir(parents=True)
        (where / "prompt.txt").write_text(record["prompt"], encoding="utf-8")
        (where / "answer.txt").write_text(record["answer"], encoding="utf-8")
        light = {key: value for key, value in record.items() if key not in ("prompt", "answer")}
        (where / "run.json").write_text(json.dumps(light, indent=2) + "\n", encoding="utf-8")
        summary["runs"].append(light)
    (folder / "result.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return folder


def load(folder: Path) -> dict[str, Any]:
    """A saved run or set, its prompts and answers read back in, or ValueError."""
    path = folder / "result.json"
    if not path.is_file():
        raise ValueError(f"No run or set is saved as {folder}.")
    result = json.loads(path.read_text(encoding="utf-8"))
    for record in result["runs"]:
        where = folder / "runs" / str(record["n"])
        for key in ("prompt", "answer"):
            text = where / f"{key}.txt"
            record[key] = text.read_text(encoding="utf-8") if text.is_file() else ""
    return result


def bundle(folders: list[Path], *, answers: bool = False, generator: str = "") -> ResultsBundle:
    """The saved runs and sets of `folders`, one site, as one `ResultsBundle`, or ValueError.

    Without `answers`, the prompts and the agents' answers stay on this machine: the bundle
    carries the verdicts and the signals only.
    """
    from agent_ready.__version__ import __version__

    if not folders:
        raise ValueError("No run or set to bundle.")
    if len(set(folders)) != len(folders):
        raise ValueError("A run or set is named twice: name each once.")
    if len(folders) > MAX_BUNDLE_RESULTS:
        raise ValueError(
            f"{len(folders)} results, over the {MAX_BUNDLE_RESULTS} a bundle carries: name fewer."
        )
    results = []
    for folder in folders:
        data = load(folder)
        for record in data["runs"]:
            prompt, answer = record.pop("prompt", ""), record.pop("answer", "")
            if answers:
                record["prompt"], record["answer"] = prompt[:MAX_PROMPT], answer[:MAX_ANSWER]
        try:
            results.append(RunResult.model_validate(data))
        except ValidationError as error:
            raise ValueError(
                f"{folder.name} does not follow the result schema "
                f"(saved by an older agent-ready? run it again): {' '.join(problems(error))}"
            ) from error
    sites = sorted({domain_of(result.site) for result in results})
    if len(sites) > 1:
        raise ValueError(f"A bundle is about one site, and these are about {', '.join(sites)}.")
    return ResultsBundle(
        created_at=now(),
        generator=generator or f"agent-ready {__version__}",
        site=sites[0],
        results=results,
    )


def saved_results(root: Path, site: str | None = None) -> list[Path]:
    """The folders of the runs and sets saved under `root`, newest first, of one site if named."""
    found = []
    wanted = domain_of(site) if site else None
    for path in sorted(root.glob("*/result.json"), reverse=True):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            continue
        if wanted is None or data.get("site") == wanted:
            found.append(path.parent)
    return found


def saved_sets(root: Path) -> list[dict[str, Any]]:
    """The sets saved under `root`, newest first."""
    found = []
    for path in sorted(root.glob("*/result.json"), reverse=True):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            continue
        if data.get("kind") == "set":
            found.append(data)
    return found


# The set's report.


@dataclass
class Cell:
    satisfied: int = 0
    graded: int = 0
    again: list[str] = field(default_factory=list)

    def text(self) -> str:
        if not self.graded:
            return "no grade"
        if self.graded >= RATE_FROM:
            return (
                f"{round(100 * self.satisfied / self.graded)}% ({self.satisfied} of {self.graded})"
            )
        return f"{self.satisfied} of {self.graded}"


def cells(result: dict[str, Any]) -> dict[int, dict[str, dict[str, Cell]]]:
    """Per goal, per level, per agent: satisfied out of graded, and the runs to look at again."""
    table: dict[int, dict[str, dict[str, Cell]]] = {}
    for record in result["runs"]:
        cell = (
            table.setdefault(record["goal"], {})
            .setdefault(record["level"], {})
            .setdefault(record["agent"], Cell())
        )
        if record["verdict"] == "not_gradable":
            cell.again.append(f"run {record['n']} not gradable ({record['error'] or 'no answer'})")
            continue
        cell.graded += 1
        cell.satisfied += record["verdict"] == "satisfied"
        if not record["visited"]:
            cell.again.append(f"run {record['n']} never cited the site")
    return table


EARLY = "A small number of runs is an early signal, not a measurement: add --repeat to get there."
