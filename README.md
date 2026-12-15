<!--
  ~ Copyright (c) 2025-2026 Datalayer, Inc.
  ~
  ~ BSD 3-Clause License
-->

[![Datalayer](https://images.datalayer.io/legacy/datalayer-25.svg)](https://datalayer.ai)

[![Become a Sponsor](https://img.shields.io/static/v1?label=Become%20a%20Sponsor&message=%E2%9D%A4&logo=GitHub&style=flat&color=1ABC9C)](https://github.com/sponsors/datalayer)

# 🎯 Agent Ready

[![PyPI - Version](https://img.shields.io/pypi/v/datalayer-agent-ready)](https://pypi.org/project/datalayer-agent-ready)

Agents now read the web for people. Agent Ready measures how well an AI agent
can **find**, **read**, **use** and **pay** your website, scores it out of 100,
and tells you what to fix first.

```bash
pip install datalayer_agent_ready

agent-ready audit https://example.com
```

Our audit runs from your machine: it reads the site's public pages and files,
as an agent does, and sends nothing anywhere else (the web report also asks
ax, an external auditor, unless you pass `--local`: see below). A site on `localhost` is
audited like any other.

The same commands are `agent ready …` when the
[`agent` CLI](https://agent-runtimes.datalayer.tech) is installed, and
`datalayer agent ready …` with the Datalayer CLI.

## What you get

| Command | What it does |
| --- | --- |
| `agent ready audit <url>` | Scores the site, lists the issues by layer and the fixes that count most. Writes `report.md` and `report.json`. |
| `agent ready audit <url> <url> …` | Compares several sites: one ranked table, `comparison.md` and `comparison.json`, and each site's own report. |
| `agent ready report <url> …` | Audits, then opens the report in your browser: our score beside ax's, layers, fixes, every check, a prompt to copy for your coding agent, and an **Audit again** button. Several sites open on their comparison. |
| `agent ready fix <url>` | Prints a prompt that tells a coding agent what to fix, most valuable first. |
| `agent ready generate-files <url>` | Drafts the files agents look for that the site does not publish yet: `llms.txt`, a `robots.txt` edit, `ai-catalog.json`, `ard.json`, `poppy.json`, the API catalog and MCP server cards. |
| `agent ready journey <url>` | Replays the route an agent takes (robots.txt, homepage, llms.txt, the page with the answer), shows where it stops and gives a verdict. |
| `agent ready webmcp-audit <url>` | Opens a page in your Chrome, reads the WebMCP tools it registers and scores them out of 100. |
| `agent ready run "<goal>" --domain <site>` | Runs a goal with a coding agent installed here (Claude Code, Codex, Gemini CLI) and grades its answer. |
| `agent ready run set create "<goal>" … --domain <site>` | Runs every goal at every level of help with every agent, and reports by level and agent. |
| `agent ready run bundle <id> …` | Bundles saved runs and sets of one site into one file that follows a versioned schema, to share or upload. |
| `agent ready learn` | Prints the workflow from a first audit to a run with a real agent. |
| `agent ready checks` | Lists every check with its layer, points and reason. |
| `agent ready skill --install` | Installs the skill that teaches a coding agent the audit and fix loop. |
| `agent ready auditors` | Lists the auditors a report can show. |

## The four layers

| Layer | The question | Weight | Examples of checks |
| --- | --- | --- | --- |
| Discovery | Can an agent find you? | 20 | AI search crawlers let in, no noindex, a Wikidata entity, an SDK on npm or PyPI |
| Accessibility | Can an agent read you? | 30 | not blocked by bot detection, content in the first HTML, llms.txt, structured data, pricing, documentation, OpenAPI |
| Usability | Can an agent use you? | 35 | a public API, MCP server, a live MCP session (tools listed, described, typed, annotated), WebMCP tools, OAuth, a command-line tool, JSON errors, real 404s |
| Payments | Can an agent pay you? | 15 | x402, MPP, UCP, ACP, AP2 |

A check that does not apply to your site is left out. The checks about an API,
its documentation, OAuth, an MCP server or a command-line tool apply only to a
site with a product for developers: one that links to documentation or an API,
publishes an OpenAPI document or an MCP server card, or has packages of its
own on npm or PyPI. A bonus check (emerging standards and every payment
protocol included) adds points when earned and costs nothing when missed. A
site that turns agents away at the door is capped at 25: fix that first.

Three questions leave the site: npm and PyPI are asked for the brand's
packages, and Wikidata for an entity whose official website is the site. Only
the brand's name (`example` of `example.com`) is sent. Set
`AGENT_READY_SITE_ONLY=1` to ask nothing outside the site; the checks that
need those answers then do not apply.

## What an agent server closes

An agent server is a server put in front of a site (or mounted in it) that
serves the site's discovery files (`robots.txt`, `llms.txt`, an RFC 9727 API
catalog, an MCP server card), its OpenAPI description, and an MCP server made
of its API. The open-source
[`datalayer_agent_server`](https://pypi.org/project/datalayer_agent_server/)
is one. Six checks pass by serving one, with no other change to the site:
`robots-txt`, `llms-txt`, `api-catalog`, `mcp-server-card`, `openapi-spec` and
`mcp-server`. The rest (the site's pages, its pricing, its standing elsewhere)
only the site's owner can change.

Each check and each fix of a report says so as data, `closedByAgentServer`,
and the report gives the score the site would have with one,
`scoreWithAgentServer`: exact, every open fix an agent server closes passing.
It is `null` when that would not raise the score (nothing to close, or the
site turns agents away at the door). The terminal and the markdown report mark
those fixes and print the figure:

```text
Fix these first
 1. MCP server  +8.8 pts  mcp-server  an agent server closes it
 2. ARD (Agentic Resource Discovery)  +7.8 pts  ard
 …
 5. OpenAPI description  +6.6 pts  openapi-spec  an agent server closes it
With an agent server on the site: 53/100.
```

## Fetch only public addresses

```bash
agent ready audit https://example.com --public-only
AGENT_READY_PUBLIC_ONLY=1 agent ready report https://example.com
```

Every response the audit reads is bounded, whatever the mode: it asks for no
compression, decodes a gzip or deflate answer a piece at a time and refuses
any other encoding, counts the bytes before and after decoding and stops at
2.1 MB (a redirect's body included), and gives each request 30 seconds in all.

`--public-only` (on `audit`, `report`, `fix`, `generate-files` and `journey`;
`AGENT_READY_PUBLIC_ONLY=1` for all of them, and `public_only=True` from
Python) is for a server that audits addresses other people type. It refuses
local names (`localhost`, a single label, `.local`, `.internal`, …) and every
address that is not public (loopback, private, shared, link-local, multicast,
reserved, and the IPv6 forms that wrap another address), after resolving the
name as an absolute name, on every redirect. The connection goes to the
address checked, the name kept for TLS, through a pool of that name's own; no
proxy of the environment is used. A refusal never says what the name resolved
to:

```text
$ agent ready audit http://localhost:8817 --public-only
http://localhost:8817: The address does not lead to a public website.
$ echo $?
2
```

It is off by default: the command line runs on your own machine, where
auditing your own development server (`http://localhost:3000`) or a staging
host on your network is what it is for. `--any-address` turns it off when the
variable is set.

## The loop: audit, fix, audit again

```bash
agent ready audit https://example.com            # where you stand
agent ready fix https://example.com | pbcopy     # paste into your coding agent
agent ready generate-files https://example.com   # drafts of the missing files
# publish, then
agent ready audit https://example.com
agent ready journey https://example.com          # the route an agent takes
agent ready run "Find the pricing" --domain example.com   # a real agent, graded
```

`agent ready learn` prints these steps.

In CI, fail the build on a regression:

```bash
agent ready audit https://example.com --min-score 70 --no-save
```

## See the report in your browser

```bash
pip install datalayer_agent_ready

agent-ready report https://example.com
```

One command does three things: it audits the site, starts a small server on
your machine, and opens the report in your default browser. The terminal says
where the page is:

```text
Web report: http://localhost:51234/  (Ctrl-C to stop)
```

The command keeps running while you read: the page is served from your
machine, on `localhost` only, and nothing is uploaded. Press Ctrl-C in the
terminal to stop the server; the page then stops answering.

| Option | What it does |
| --- | --- |
| `--port 8080` | Serves on that port. Without it a free port is picked, a new one at each run. |
| `--no-open` | Starts the server without opening a browser: open the printed address yourself (on a remote machine, forward the port first, for example `ssh -L 8080:localhost:8080 <host>`). |
| `--local` | Runs our audit only: no external auditor is told the site's address. |
| `--with <auditor>` | The external auditors shown beside ours (`ax` by default; `agent-ready auditors` lists them). |
| `--out <folder>` | Where `report.md` and `report.json` are also written (`agent-ready-reports` by default). |

In the page:

- The score, the four layers and the fixes to do first, with the points each
  adds. Open a check to see what to do, the spec, the pages that were read,
  and to copy a prompt for that fix.
- Beside the score, the score with an agent server on the site, when it
  would be higher; each fix and check an agent server closes is marked.
- The files agents look for, each drafted, already published or not drafted,
  with why (what `generate-files` would write). `report.md` and
  `report.json` list them too (`files`).
- **Copy the prompt for your coding agent** takes the top fixes together.
- **Audit again** re-runs the audit after you publish a fix, without
  restarting the command. It is offered when the sites were audited by this
  run, not for a saved report.
- **Markdown** and **JSON** download the report as a file named after the
  site: `agent-ready-example.com.md` and `agent-ready-example.com.json`
  (`agent-ready-comparison.…` for several sites).

Other ways to open it:

```bash
agent-ready report agent-ready-reports/example.com   # a saved report, no new audit
agent-ready report https://a.example https://b.example   # several sites, on their comparison
agent-ready audit https://example.com --open         # the terminal audit, then the page
agent-ready report http://localhost:3000             # a site on your machine
```

If no browser can be opened, the command says so and prints the address to
open. "The web report is not built here" appears only in a source checkout: run
`npm install && npm run build` there once.

The page shows two readings side by side, ours and ax's: see
[Two readings](#two-readings-datalayer-and-ax).

## Compare several sites

```bash
agent ready audit https://example.com https://example.org https://example.net
agent ready report https://example.com https://example.org https://example.net
```

`audit` prints one table, the readiest site first, and writes
`agent-ready-reports/comparison.md` (the ranking, every auditor's score, the
four layers, what each site should fix first and the checks on which the sites
differ) beside each site's own `report.md`. `report` opens the same comparison
in your browser; pick a site to see its full report.
`agent ready report agent-ready-reports` opens a saved comparison.

## Draft the files agents look for

```bash
agent ready generate-files https://example.com             # writes under agent-ready-files/example.com/
agent ready generate-files https://example.com --out public
agent ready generate-files https://example.com --json      # the drafts as JSON, nothing written
```

The drafts are written from what the site already publishes: its title and
description, the pages its homepage links to, the API, the sign-in and the MCP
servers found on it. Nothing is invented.

| File | Written to | What it is |
| --- | --- | --- |
| `llms.txt` | web root | The site's guide for agents: its docs, pages, API and MCP server. |
| `robots.txt` | web root | An edit of the site's robots.txt: every line left as it is, one group added for the AI search crawlers and the agents acting for a person that the `User-agent: *` rules turn away (the site's other rules copied into it), and a `Sitemap:` line only for a sitemap that answers. Training crawlers and crawlers the site names are left as they are. |
| `ai-catalog.json`, `ard.json` | `.well-known/` | An AI Catalog and an Agentic Resource Discovery catalog of the site. |
| `poppy.json` | `.well-known/` | A Personal Agent Protocol 1.0 file. |
| `api-catalog` | `.well-known/` | An RFC 9727 API catalog, when the site has an OpenAPI description. |
| `server-card.json` | `.well-known/mcp/` | A draft MCP server card for each live MCP server that has none. A card for a server on another host is listed with its address, not written: `--json` carries its body. |

A file the site already publishes, or one with nothing honest to put in it, is
not drafted, and the reason is printed (`published` or `not drafted`). Files are written under
`<out>/<domain>/` (`--out` defaults to `agent-ready-files`), at the path each is
served from. Nothing is replaced: when a file is already there, nothing is
written and the command exits with 2, unless you pass `--force`. `--json`
prints one bundle, `{domain, productName, scannedAt, files, skipped, notes}`.
Each of `files` has its `path`, `state` (`drafted`), `url`, `spec`,
`mediaType`, `content`, `body` and `notes`. Each of `skipped` has its `path`,
its `state`, `published` (the site serves it already) or `not_drafted`
(nothing honest was found to put in it), and its `reason`. A program reads the
`state`; `notes` repeats the reasons as sentences, for people:

```json
"skipped": [
  {"path": "/robots.txt", "state": "published",
   "reason": "Your robots.txt already lets AI search crawlers and agents acting for a person in."},
  {"path": "/.well-known/api-catalog", "state": "not_drafted",
   "reason": "No OpenAPI description was found on the site to point to."}
]
```

Exit codes: 0 written, 2 files already there, 3 the site did not answer.

## Follow an agent on your site

```bash
agent ready journey https://example.com                     # the first intent the homepage links to
agent ready journey https://example.com --intent pricing --agent Claude-User --json
```

This replays the route an agent takes with a question: robots.txt, the
homepage, llms.txt, the catalog, then the page with the answer. Each step says
whether the agent was let in, how much it could read and how long it waited.
No model is involved: it shows what the agent is served. Intents: `pricing`,
`docs`, `contact`, `about`, `signup`. Without `--intent`, the first of them
whose page the homepage links to is followed, and the output says which.

The verdict uses ax's words: `satisfied` (a page with the answer was read),
`partial` (the page was found and could not be read), `unsatisfied` (robots.txt
or the homepage turns the agent away, or nothing leads to the answer) and
`not_gradable` (the site did not answer). `blocked` is added when the site
answered 401, 403 or 429 on the way. `--json` carries `verdict`, `blocked`,
`intent`, `intentPicked` and the steps. The exit code is 0 whatever the verdict,
and 2 for a wrong command.

## Audit a page's WebMCP tools

```bash
pip install 'datalayer_agent_ready[webmcp]'
agent ready webmcp-audit http://localhost:3000
agent ready webmcp-audit http://localhost:3000 --min-score 70     # in CI
```

WebMCP tools exist only in a running page, so this opens the page in a
headless Chrome you already have (`CHROME_PATH`, else the standard places), on
a temporary profile that is removed after: nothing is downloaded, and no tool
is ever called. As ax does, it opens the page twice: once as it is, to see
whether the browser itself provides `toolManager` or `modelContext`, then with
a recorder in place of `window.toolManager`, `navigator.modelContext` and
`document.modelContext`, which records every `registerTool` and
`provideContext`, in the current draft's shape (the description, input schema
and annotations under the tool's `naturalLanguageProperties`) and in the
earlier one (the same fields on the tool itself). It waits 5 seconds for a first tool,
then until 2 seconds pass with nothing new (12 at most), and reads the
declarative tools too (`<form toolname tooldescription>`, their fields and
`toolparamdescription`).

Each tool is scored, and the page's score is their mean, out of 100: a
verb-first snake_case name (20), a description of 20 characters (20), an
input schema (20), named and typed inputs (15), a description on each input
(15), a name no other tool has (10). A page with no tool scores 0. The names
and descriptions follow the same rules as the audit's **WebMCP tool quality**
check. This score is not the readiness score of `audit`.

| Option | What it does |
| --- | --- |
| `--min-score <n>` | Exits with 1 when the score is under `n`. |
| `--json` | Prints the tools, their points and problems, and the score as JSON. |
| `--chrome-endpoint <e>` | Uses a Chrome you started with `--remote-debugging-port` (a `ws://` address, an http origin or `host:port`) instead of starting one. Do not start it with the WebMCP testing flag: such a Chrome provides WebMCP on every page, and the output warns when it sees one. |
| `--timeout <s>` | Seconds the page may take in all (30). |

It needs the `websockets` package (the `webmcp` extra): without it the command
says what to install and exits with 2. In a container where Chrome's sandbox
cannot start, set `AGENT_READY_WEBMCP_NO_SANDBOX=1`, and only there: the page is
untrusted, and the sandbox is what contains it. Exit codes: 0 done, 1 under
`--min-score`, 2 a wrong command, no Chrome or a page that does not load, 3 a
capture that failed.

## Run a real agent on a goal

```bash
agent ready run agents                                           # the agents, and which are installed
agent ready run "Find how much the team plan costs" --domain example.com
agent ready run "Find how much the team plan costs" --domain example.com --agent codex --json
```

There is no hosted agent: the agents are the coding-agent command lines
installed on your machine, each with your own account.

| Agent | Command run |
| --- | --- |
| `claude-code` | `claude -p <prompt> --output-format json --allowedTools WebFetch,WebSearch` |
| `codex` | `codex exec --skip-git-repo-check --output-last-message <file> <prompt>` |
| `gemini` | `gemini -p <prompt>` |

Each run starts the agent without a shell, the prompt as one argument, in a
new temporary folder, with your environment as it is and a timeout
(`--timeout`, 300 seconds). Runs go one after the other. The prompt is the
goal, the site (or the level's sentence, in a set), and one line asking for the
address of every page used. `--print-body` prints the request, the prompt and
the command, and runs nothing. A goal cannot start with a dash.

A run is graded on this machine, and says how:

- `not_gradable`: the agent did not answer (it failed, timed out or printed nothing).
- `visited`: the answer cites an address on the site.
- each check (`--check name=instructions`, or `checks:` in a request file) is
  judged by a judge agent, the first installed agent other than the one graded
  (the same one when it is the only one), asked for `{"pass": true|false,
  "why": "…"}`. With no judge, or no verdict, the check is not graded.
- `satisfied` when the answer cites the site and no check fails,
  `unsatisfied` when checks were graded and none passed, `partial` otherwise.

Each run is saved under `agent-ready-runs/<id>/`: `request.yaml`,
`result.json`, and `runs/<n>/` with `prompt.txt`, `answer.txt` and `run.json`
(exit code, seconds, signals, checks, verdict). `agent ready run view <id>`
shows it again, `--json` as JSON, `--spec` as the request file that runs it
again. Exit codes: 0 graded, 1 the agent did not answer, 2 a wrong command or
request.

### A set of runs

```bash
agent ready run set create "Find how much the team plan costs" "Find how to create an API key" \
  --domain example.com --agents claude-code,codex --levels need,brand,docs,exact \
  --docs https://example.com/docs --exact https://example.com/pricing --repeat 2 \
  --check "1:price=Gives the team plan's price per month"
agent ready run set list
agent ready run set view <id>
```

A set runs every goal at every level of help with every agent, `--repeat`
times: 1 to 5 goals, up to 4 levels, 1 to 4 agents, 1 to 10 repeats, at most
200 runs. Each level adds one fixed sentence after the goal:

| Level | What the agent is told |
| --- | --- |
| `need` | The goal as written. Skipped for a goal that already names the brand or the domain. |
| `brand` | The goal, then `Use <brand>.` (`--brand`, else the domain's name: `linear.app` gives Linear). |
| `docs` | The goal, then `Use <brand>. Its documentation is at <url>.` Needs `--docs`. |
| `exact` | The goal, then `Start at <url>.` Needs `--exact`. |

Without `--levels`, a set runs `need` only, or all four when `--brand`,
`--docs` or `--exact` is given. A level whose address was not given is
skipped, and the preview and the report say so. `--check "N:name=text"` adds a
check to goal `N`, up to 5 a goal.

The set prints a preview (the goals and their checks, the levels with the
sentence each adds, the agents, the repeats, the run count) and asks before
launching. `--yes` launches without asking, and is needed when no one is at a
terminal (else exit 2). The report is one table per goal, levels down and
agents across: a cell is `N of M`, runs satisfied out of runs graded, with the
rate from 5 graded runs (`60% (3 of 5)`). Under each table are the runs to look
at again: those whose answer never cited the site, and those not gradable.
A small number of runs is an early signal, not a measurement: use `--repeat`.
`--json` prints the saved set. Exit codes: 0 reported or declined, 2 a wrong
command or request.

### Request files

```bash
agent ready run init                  # run.yaml, a commented starter (set.yaml with --set)
agent ready run validate -f run.yaml  # checks it, starts nothing
agent ready run -f run.yaml
agent ready run set create -f set.yaml
agent ready run schema [--set]        # the JSON Schema of the file
agent ready run view <id> --spec > again.yaml
```

A request file, YAML or JSON, holds what the flags say: a run's `goal`, `site`,
`agent`, `checks` and `timeout`; a set's `goals`, `site`, `agents`, `levels`,
`brand`, `docs`, `exact`, `repeat`, `checks` (each with its `goal` number) and
`timeout`. Flags and a goal typed override its fields. A file with `goals` is a
set, and `run -f` refuses it naming `run set create -f`, and the reverse.
`run init` never overwrites a file (exit 2). `run validate` prints one sentence
per problem and exits with 2, or says the file is valid with its run count;
an agent that is not installed here is a note, not a problem.

### Results and bundles

```bash
agent ready run schema --result                # the schema of a saved result.json
agent ready run schema --bundle                # the schema of a bundle
agent ready run bundle <id> <id>               # writes agent-ready-results.json
agent ready run bundle --site example.com -f - # every saved run and set of the site, printed
agent ready run bundle <id> --answers          # with the prompts and the agents' answers
```

`agent-ready-runs/<id>/result.json` follows the `RunResult` schema, version 1,
checked before it is written: the `id`, `kind` (`run` or `set`), `createdAt`,
`site`, `brand`, `goals`, `agents`, `levels` (`run` for a single run),
`repeat`, `notes`, and the `runs`, each with its `n`, `goal`, `level`,
`repeat`, `agent`, `exitCode`, `seconds`, `error`, `visited`, `citedUrls`,
`checks` (each `name`, `instructions`, `pass`, `why`, `judge`) and `verdict`.
Every field is bounded, so a result read from elsewhere can be checked with the
same model.

`run bundle` puts up to 20 saved runs and sets of one site in one file meant to
be shared or uploaded, `ResultsBundle`: `{format: "agent-ready-results",
version: 1, createdAt, generator, site, results}`. Without `--answers`, the
prompts and the agents' answers stay on your machine: the bundle carries the
goals, the verdicts and the signals. It never writes over a file (exit 2), and
refuses runs of more than one site, and a result saved by an older version.

```text
$ agent ready run bundle 20261215-061006-f64e
Wrote agent-ready-results.json: 1 result(s) of localhost, 2 runs, 1 KB. Prompts and answers stayed
here (--answers to add them).
```

From Python, `agent_ready.run.RunResult` and `agent_ready.run.ResultsBundle`
validate them (`model_validate`) and give their JSON Schema
(`model_json_schema(by_alias=True)`, or `agent_ready.run.schema("bundle")`).

## Learn the loop

```bash
agent ready learn          # audit, fix, generate-files, publish, audit again, journey, run
agent ready learn --json   # the steps as a list
```

## Two readings: Datalayer and ax

The web report shows two readings of each site side by side: ours (Datalayer)
and that of [ax](https://github.com/ora/ax), Ora's auditor. ax is our
reference: each of our checks that has a counterpart in ax sits in the same
layer, with the same points, and the layers weigh the same. The two scores
still differ, for three reasons: ax asks a search engine whether the brand is
found, which we replace by a Wikidata lookup; each auditor has a few checks
the other lacks (ours are bonuses); and a site can answer ax's servers and
your machine differently, a firewall challenging one and not the other. The
report shows both, for the overall score and for each layer.

### Where the two scores diverge

Measured on 14 December 2026 against ax 1.42.0's readings of 13 December, on
sites both auditors can read:

| Site | Datalayer | ax | Apart |
| --- | --- | --- | --- |
| deepnote.com | 63 | 63 | 0 |
| kaggle.com | 55 | 53 | 2 |
| themerode.com | 29 | 25 | 4 |
| b19.be | 41 | 37 | 4 |
| datalayer.ai | 16 | 8 | 8 |
| databricks.com | 58 | 49 | 9 |

The mean distance is 4.5 points. What is left has five causes:

- **Search.** ax asks a search engine whether the brand is found, and whether
  an assistant's search names it: 7 of its discovery points. We have no search
  engine to ask without a key, so the **Known entity** check (3 points) asks
  Wikidata whether an entity gives the site as its official website. A brand
  that search finds and Wikidata does not know scores lower with us, and the
  reverse. Discovery is the layer where the two differ most.
- **Checks only one auditor has.** ax counts a sandbox, a listing on
  skills.sh, a ChatGPT app, and how the page reads as an accessibility tree.
  We count HTTPS, the sitemap's dates, rate-limit headers and CORS. Ours are
  bonuses or stand in for a check of ax's with the same points, so they move a
  score by a point or two.
- **Who has a product for developers.** Both auditors leave the API, OAuth and
  MCP checks out for a site with none, and decide it differently. We also read
  npm and PyPI: datalayer.ai has packages there that ax does not find, so the
  SDK check passes with us and fails with ax.
- **Judgment inside a check.** The same check can read a site differently:
  on databricks.com we find JSON errors on the API and ax does not, and ax
  gives partial credit where it reads a feature in the documentation without
  reaching it.
- **Where the audit runs from.** ax scans from Ora's servers, ours from your
  machine, and a firewall can let one in and challenge the other. The two then
  audit different sites, and no rule brings the scores together:

  | Site | Datalayer | ax | What happens |
  | --- | --- | --- | --- |
  | hex.tech | 19 | 54 | The site challenges our requests and lets ax's in. |
  | brussels-business-club.org | 35 | 23 | ax's servers get no homepage back. |
  | cercledewallonie.com | 31 | 7 | The site's firewall stops ax's servers. |

  When the two scores of a site are far apart, look at **Not blocked by bot
  detection** in both readings first.

`tests/test_ax_parity.py` keeps the two close. The contract runs with every
test run. The real sites run on request and every week in CI:

```bash
AGENT_READY_LIVE=1 python -m pytest tests/test_ax_parity.py   # audits the reference sites
python -m tests.parity.refresh                                # asks ax again, rewrites the reference
```

```bash
agent ready report https://example.com            # Datalayer and ax
agent ready report https://example.com --local    # Datalayer only
agent ready audit https://example.com --with ax   # both, in the terminal and the markdown
```

ax scans from Ora's servers: this sends the site's address to ora.ai. It runs
with `npx` (Node.js), or set `AGENT_READY_AX` to the command that runs it.
When ax cannot run, our audit is shown and the reason is said.

## agent-ready and ax, command by command

[ax](https://github.com/ora/ax) is Ora's command line, and its commands are
our reference. ax sends each command to Ora's hosted service, with an account
or a key for most of them; agent-ready runs everything on your machine: no
account, no key, no hosted service.

| ax | agent-ready | How it differs |
| --- | --- | --- |
| `audit <url>` | `audit <url>` | Our checks run from your machine; ax's from Ora's servers (see above). A local site is audited directly. `--tunnel` and `--force` are not there: nothing needs a tunnel to reach `localhost`, and there is no scan cache to bypass. |
| `webmcp-audit <url>` | `webmcp-audit <url>` | Both capture the page in your own Chrome. ax uploads the capture, a screenshot included, and Ora scores it on four pillars; we score the tools on this machine, by name, description and schema, and nothing leaves it. No screenshot, no tool-selection simulation. |
| `journey --domain <site>` | `journey <url>` | ax runs a real agent on Ora's servers; ours replays the fetches an agent makes, with no model, and gives a verdict in ax's words (`satisfied`, `partial`, `unsatisfied`, `not_gradable`, `blocked`). For a real agent, use `run`. |
| `run "<goal>"` | `run "<goal>" --domain <site>` | ax runs Ora's agents in Ora's sandboxes, and a panel of judge models grades the run; we run the coding-agent command lines installed here, and grade from what the answer cites and a judge agent's verdict on each check. No live graph of the journey: the answer and the signals are saved. |
| `run set create` | `run set create` | Same levels of help, limits, preview and question, and the same report shape. Runs are sequential here, and nothing is watched live. Checks are written in the command or the file: there is no saved check to name. |
| `run init`, `run validate`, `run schema` | the same | Validated by pydantic on this machine, not by Ora. A request file has no `setup` (repository, packages, MCP servers, secrets) and no `variants`: the agent runs with your own machine's setup. |
| `run view`, `run set view`, `run set list` | the same | Read from `agent-ready-runs/`, not from an account. `run set cancel` is not there: a set runs in the command, Ctrl-C stops it. |
| `skill [name]` | `skill [--install]` | Ours is one skill shipped in the package; ax fetches skills from Ora's registry. |
| `generate-files <domain>` | `generate-files <url>` | ax drafts from Ora's last scan; we read the site now. Same files, same rules: published files skipped, robots.txt edited not replaced, MCP server cards, nothing overwritten. |
| `learn` | `learn` | ax prints a section of Ora's skill; ours prints the loop from the commands this package has. |
| `login`, `whoami`, `logout` | not implemented | There is no account to sign in to. |
| `secrets` | not implemented | Secrets name values in Ora's sandboxes; an agent here runs with your own environment. |
| `front …` | not implemented | Ora's Agent Front is a hosted service; there is none here. |

## From Python

```python
import asyncio
from agent_ready import run_audit

audit = asyncio.run(run_audit("https://example.com"))
report = audit.primary
print(report.score, report.grade, [fix.name for fix in report.top_fixes])
print(report.score_with_agent_server, [f.id for f in report.top_fixes if f.closed_by_agent_server])

# On a server auditing addresses others type: public addresses only.
audit = asyncio.run(run_audit("https://example.com", public_only=True))
```

A run by a model of yours, with the engine's own tools and every page read
recorded as a step (`agent_ready.hosted.run_goal`), is in the
[runs documentation](docs/docs/runs.mdx).

## TypeScript client

`src/client` is a typed, framework-free client of Agent Ready on Datalayer
(your sites, their audits over time, the fixes, the drafted files, the
journeys, the comparison and the uploaded evaluations), for a browser, Node,
an Electron main process or a VS Code extension host. It is the `client` entry
of the `@datalayer/agent-ready` package on npm, which has no dependency:

```bash
npm install @datalayer/agent-ready
```

```ts
import { listSites, startAudit, readAudit } from '@datalayer/agent-ready/client';

const client = { baseUrl: 'https://<your Datalayer address>', getToken: () => token };
const sites = await listSites(client);
await startAudit(client, sites[0].uid);
```

Each function takes `{ baseUrl, token | getToken, fetch? }` first; a refusal
throws `ReadyRefused` with the service's sentence. See
[TypeScript client](https://agent-ready.datalayer.tech/client).

## Development

```bash
pip install -e ".[test]"
python -m pytest tests -q

npm install && npm run build     # the web report, into agent_ready/static
npm run build:lib                # the TypeScript client, src/client into lib/client
npm test                         # the client's tests
```

The web report is a React page (`src/report.tsx`) built into one script that
the Python package ships and serves from a local server, the audit injected in
the page as JSON. See [RELEASE.md](RELEASE.md) for releases.
