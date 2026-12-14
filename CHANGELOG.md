<!--
  ~ Copyright (c) 2025-2026 Datalayer, Inc.
  ~
  ~ BSD 3-Clause License
-->

# Changelog

## 0.0.6

- **Web report**: the audited site is the page's heading, with its address as
  a link. **Markdown** and **JSON** download as files named after the site,
  `agent-ready-<domain>.md` and `agent-ready-<domain>.json`
  (`agent-ready-comparison.…` for several sites), in place of opening in the
  browser.
- **Docs**: how to open the report in a browser, its options (`--port`,
  `--no-open`, `--local`, `--with`, `--out`) and what the page offers.

## 0.0.5

- **`webmcp-audit <url>`**: opens a page in a headless Chrome already
  installed (never downloaded), over the DevTools Protocol, records the WebMCP
  tools it registers (`navigator.modelContext` and `document.modelContext`,
  `registerTool` and `provideContext`) and its `<form toolname>` tools, waiting
  as ax does, and scores them out of 100 on this machine: name, description,
  input schema, typed and described inputs, no duplicate names. `--min-score`,
  `--json`, `--chrome-endpoint`, `--timeout`. Needs the new `webmcp` extra
  (`websockets`). `AGENT_READY_WEBMCP_NO_SANDBOX=1` for containers. The static
  WebMCP tool quality check shares its rules for names and descriptions.
- **`run`**: evaluations with the coding agents installed here (Claude Code,
  Codex, Gemini CLI), each run without a shell, in a temporary folder, with a
  timeout. `run "<goal>" --domain <site>`, `run -f`, `run agents`, `run init`,
  `run validate`, `run schema`, `run view`, and `run set create | list | view`:
  every goal at every level of help (`need`, `brand`, `docs`, `exact`) with
  every agent, repeated, with a preview and a question before launching. Runs
  are graded locally (`satisfied`, `partial`, `unsatisfied`, `not_gradable`)
  from the site's pages the answer cites and a judge agent's verdict on each
  check, and saved under `agent-ready-runs/<id>/`. Adds `pydantic` and
  `pyyaml` to the dependencies.
- **`journey`**: `--intent` is optional (the first intent the homepage links
  to is followed, and said); the verdict is in ax's words (`satisfied`,
  `partial`, `unsatisfied`, `not_gradable`) with a `blocked` flag when the site
  answers 401, 403 or 429; the exit code is 0 whatever the verdict.
- **`generate-files`** matches ax: a file the site already publishes is
  skipped with the reason, robots.txt is an edit (every line left as it is,
  one group added for the AI search crawlers and user-requested agents the `*`
  rules turn away, the site's other rules copied, a Sitemap line only for a
  sitemap that answers, named and training crawlers untouched), an MCP server
  card is drafted for each live MCP server without one (one on another host is
  listed, not written), and `--json` prints one bundle of files and notes.
- **`learn`**: prints the loop from a first audit to a run with a real agent.
- The README compares agent-ready and ax command by command.

## 0.0.4

- **Scored as ax scores**: ax is the reference. Each check that has a
  counterpart in ax now sits in ax's layer with ax's points and bonus flag;
  what ax does not count is a bonus. On six real sites audited both ways, the
  mean distance to ax's score went from 11 points to 5 (deepnote.com 63 and
  63, kaggle.com 55 and 53, themerode.com 29 and 25).
- **Checks for developers**: the checks about an API, its documentation,
  OAuth, an MCP server or a command-line tool apply only to a site with a
  product for developers. A brochure site is no longer scored on them.
- **New checks**: public API, command-line tool, developer portal, SDK on a
  package registry, known entity (Wikidata), Organization schema, llms.txt
  links, instructions for agents.
- **Changed rules**: llms.txt format, pricing, entity links, OAuth and OpenAPI
  quality fail when the thing is missing instead of not applying. Metadata
  counts a canonical link, a language, og:image and og:type. The AI crawler
  policy passes when AI search crawlers are let in, a robots.txt or none. A
  noindex on the homepage fails the search check. Headings that skip a level
  cost a third of the content check. OAuth is followed from the protected
  resource metadata to its authorization server. An MCP server published only
  as a package earns most of its points. Every payment protocol is a bonus.
- The audit asks npm, PyPI and Wikidata about the brand (its name only).
  `AGENT_READY_SITE_ONLY=1` turns that off.
- `tests/test_ax_parity.py` holds the declarations to ax's, and, with
  `AGENT_READY_LIVE=1`, audits the reference sites and holds each score within
  12 points of ax's. A weekly workflow runs it.

## 0.0.3

- **Two readings**: the web report shows our score (Datalayer) and ax's side
  by side, overall and per layer. `agent ready report` asks ax by default;
  `--local` runs ours only. The markdown report opens on the same table when
  ax was asked.
- **Comparison**: `agent ready audit` and `agent ready report` take several
  sites and compare them, in the terminal, in `comparison.md` /
  `comparison.json` and in the web report.
- Our auditor is named Datalayer in the reports.
- **Scoring, closer to what agents need**: a page that does not exist is no
  longer counted as found when the site answers 200 for any path (a redirect
  to the homepage, a single-page app's shell). The files agents look for
  (MCP server card, A2A agent card, API catalog, ARD, Link headers,
  llms-full.txt, markdown on request) now count when missing instead of being
  bonuses. What nearly every site has (HTTPS, a reachable homepage, no
  robots.txt rule against agents) weighs less; llms.txt, markdown, OpenAPI and
  MCP weigh more. Scores drop: on six sites audited both ways, the mean
  distance to ax's score went from 20 points to 8.
- In a comparison, our score and its four layers stand together and the
  other auditors' scores are the last columns.

## 0.0.2

Agent Ready measures a website's readiness for AI agents. The package's earlier
content (team orchestration) is gone: it lives in agent-teams.

- **The audit**: 58 checks in four layers (discovery, accessibility,
  usability, payments), run from this machine over the site's public surface,
  scored out of 100 with a grade, and the fixes ranked by the points each adds.
- **The CLI**, a reactor CLI plugin: `agent-ready`, `agent ready` and
  `datalayer agent ready`, with `audit`, `report`, `fix`, `checks`,
  `generate-files`, `journey`, `skill` and `auditors`.
- **Two reports**: a markdown report (`report.md`, with `report.json`) and a
  web report served locally and opened in the browser, with a prompt to copy
  for a coding agent and an "Audit again" button.
- **External auditors**: `--with ax` adds Ora's ax reading beside ours.
- **Releases**: the wheel carries the web report's JavaScript bundle; the
  build refuses to run without it.
