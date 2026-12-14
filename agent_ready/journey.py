# Copyright (c) 2025-2026 Datalayer, Inc.
#
# BSD 3-Clause License

"""A journey: the fetches an agent makes on a site, replayed and recorded.

An agent sent to a site with a question reads robots.txt, the homepage, the
files written for it, then the pages that look like the answer. This replays
that route as one named agent, with no model behind it: it shows what the agent
is served at each step (let in or turned away, how much it can read, how long
it waits), which is where most journeys end.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urljoin, urlsplit

from agent_ready.probe import AGENT_USER_AGENTS, Page, Site

#: Where each kind of question is usually answered, by words in a link.
INTENTS: dict[str, tuple[str, tuple[str, ...]]] = {
    "pricing": ("What does it cost?", ("pricing", "plans", "tarif", "prix", "prijzen", "preise")),
    "docs": ("How do I integrate it?", ("docs", "documentation", "developers", "api", "sdk")),
    "contact": ("How do I reach them?", ("contact", "support", "help")),
    "about": ("Who are they?", ("about", "company", "a-propos", "over-ons", "team")),
    "signup": (
        "How do I start?",
        ("signup", "sign-up", "register", "get-started", "start", "join"),
    ),
}


@dataclass
class Step:
    what: str
    url: str
    status: int
    outcome: str  # "read" | "empty" | "blocked" | "missing" | "error"
    chars: int
    seconds: float
    note: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {**self.__dict__, "seconds": round(self.seconds, 2)}


#: Statuses with which a site refuses an agent: the journey is then `blocked`.
REFUSALS = (401, 403, 429)

#: The verdicts, in ax's vocabulary.
VERDICTS = ("satisfied", "partial", "unsatisfied", "not_gradable")


@dataclass
class Journey:
    url: str
    agent: str
    #: The intent followed, or "" when none could be picked.
    intent: str
    question: str
    #: "satisfied" | "partial" | "unsatisfied" | "not_gradable"
    verdict: str
    sentence: str
    steps: list[Step] = field(default_factory=list)
    #: The site answered the agent 401, 403 or 429 on its way.
    blocked: bool = False
    #: No intent was asked for: this one is the first the homepage links to.
    picked: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "url": self.url,
            "agent": self.agent,
            "intent": self.intent or None,
            "intentPicked": self.picked,
            "question": self.question,
            "verdict": self.verdict,
            "blocked": self.blocked,
            "sentence": self.sentence,
            "steps": [step.to_dict() for step in self.steps],
        }


def _outcome(page: Page, *, minimum: int = 200) -> tuple[str, int, str]:
    if page.error:
        return "error", 0, page.error
    if page.status in (*REFUSALS, 503):
        return "blocked", 0, f"Turned away with {page.status}."
    if not page.ok:
        return "missing", 0, f"Answered {page.status}."
    chars = len(page.document.text) if page.is_html else len(page.text)
    if chars < minimum:
        return "empty", chars, "Almost nothing to read without running JavaScript."
    return "read", chars, ""


def _answer_link(home: Page, base: str, words: tuple[str, ...]) -> str:
    """The first link of the homepage, on its own host, whose address or text has one of `words`."""
    host = urlsplit(base).netloc
    for anchor in home.document.anchors:
        url = urljoin(base, anchor.href).split("#")[0]
        haystack = (urlsplit(url).path + " " + anchor.text).lower()
        if urlsplit(url).netloc == host and any(word in haystack for word in words):
            return url
    return ""


async def run_journey(
    site: Site, *, agent: str = "ChatGPT-User", intent: str | None = None
) -> Journey:
    """Replay the route of `agent` looking for the answer to `intent`.

    With no intent, the first of `INTENTS` whose answer page the homepage links
    to is followed, and the journey says it was picked.
    """
    if agent not in AGENT_USER_AGENTS:
        raise ValueError(f"No agent is named {agent!r}. Known: {', '.join(AGENT_USER_AGENTS)}.")
    if intent is not None and intent not in INTENTS:
        raise ValueError(f"No intent is named {intent!r}. Known: {', '.join(INTENTS)}.")
    steps: list[Step] = []
    chosen = {"intent": intent or "", "picked": False}

    def ended(verdict: str, sentence: str) -> Journey:
        question = INTENTS[chosen["intent"]][0] if chosen["intent"] else ""
        return Journey(
            site.url,
            agent,
            str(chosen["intent"]),
            question,
            verdict,
            sentence,
            steps,
            blocked=any(step.status in REFUSALS for step in steps),
            picked=bool(chosen["picked"]),
        )

    async def step(what: str, path: str, *, minimum: int = 200, accept: str | None = None) -> Page:
        started = time.monotonic()
        page = await site.get(path, agent=agent, accept=accept)
        outcome, chars, note = _outcome(page, minimum=minimum)
        steps.append(
            Step(what, page.url, page.status, outcome, chars, time.monotonic() - started, note)
        )
        return page

    robots = await site.robots()
    await step("Read robots.txt", "/robots.txt", minimum=1, accept="text/plain,*/*;q=0.8")
    if robots.found and not robots.allows(agent, "/"):
        steps[-1].note = f"robots.txt tells {agent} to stay out."
        return ended("unsatisfied", f"{agent} is told to stay out by robots.txt, and leaves.")

    home = await step("Open the homepage", site.url)
    first = steps[-1]
    if first.outcome == "error" or (first.outcome == "blocked" and first.status == 503):
        return ended(
            "not_gradable",
            f"{site.url} did not answer {agent} ({first.note}), so there is nothing to grade.",
        )
    if first.outcome in ("blocked", "missing"):
        return ended(
            "unsatisfied",
            f"{agent} does not get past the homepage. It answers from other sources.",
        )
    await step("Look for llms.txt", "/llms.txt", minimum=100, accept="text/plain,*/*;q=0.8")
    await step(
        "Look for the catalog", "/.well-known/ai-catalog.json", minimum=2, accept="application/json"
    )

    base = home.final_url or site.url
    if intent is None:
        for name, (_, words) in INTENTS.items():
            if _answer_link(home, base, words):
                chosen.update(intent=name, picked=True)
                break
        if not chosen["intent"]:
            return ended(
                "unsatisfied",
                "Nothing in the homepage's first HTML leads to pricing, docs, contact, "
                "about or signup. The agent guesses, or goes elsewhere.",
            )
    question, words = INTENTS[str(chosen["intent"])]
    target = _answer_link(home, base, words)
    if not target:
        return ended(
            "unsatisfied",
            f"Nothing in the homepage's first HTML leads to the answer to “{question}”. "
            "The agent guesses, or goes elsewhere.",
        )
    await step(f"Follow the link to the answer ({chosen['intent']})", target)
    last = steps[-1]
    if last.outcome == "read":
        return ended(
            "satisfied",
            f"{agent} reaches a page it can read for “{question}” in {len(steps)} fetches.",
        )
    return ended(
        "partial", f"{agent} finds where the answer should be, and cannot read it. {last.note}"
    )
