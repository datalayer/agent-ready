<!--
  ~ Copyright (c) 2025-2026 Datalayer, Inc.
  ~
  ~ BSD 3-Clause License
-->

# Changelog

## 0.0.13

- **OAuth is read where the specifications put it.** "OAuth authorization
  server", "Scoped permissions" and "Protected resource metadata" follow the MCP
  server a site's card names when the site has no metadata of its own: a server on
  a host of its own publishes its metadata there (RFC 9728), and a website cannot
  publish it in its place. It counts only when its `resource` is the endpoint the
  card names, and the authorization server's metadata only when its `issuer` is
  the one it was asked for (RFC 8414), each compared as written, and read at the address each of the two
  specifications gives an issuer with a path.
- **A command-line tool under any package name.** "Command-line tool" passes when
  the homepage or `/llms.txt` names the tool and the command that installs it on
  one line (on a page in HTML, in one block: `Document.lines`), and the registry
  says the package is the brand's (on npm, with a `bin`). It is asked for even
  when npm's search for the brand does not answer.

## 0.0.11

- **A run by a model, with the engine's own tools** (`agent_ready.hosted`):
  `run_goal(site, goal, ask=…)` sends a model the caller reaches (`ask`: one
  reading of a conversation; the engine calls no provider and holds no key) to
  one site with two tools, `read_page` and `finish`, and records every page
  read as a step. Where it may read is the site's `only_hosts`, set before the
  model is asked anything: a page elsewhere is refused before it is fetched,
  and what a page says is a tool's result, never an instruction. `Limits`
  bounds the times it is asked, the pages, the seconds, the tokens and the
  bytes. Graded as a run is: `visited` when the answer names a page it read,
  and one check, "Goal reached", judged by the model from the goal and the
  answer.
- **A run records its steps**: `RunRecord.steps` (`RunStep`: `what`, `url`,
  `status`, `outcome`, `chars`, `seconds`, `note`), optional, in `result.json`
  and in a bundle.
- **Named hosts only**: `Site(url, only_hosts=[…])` and
  `GuardedTransport(only_hosts=…)` refuse a request, and a redirect hop, to
  any other host name.
- **A run that never exited bundles**: `exitCode` is optional in a result, so
  a run that timed out is read back by `ResultsBundle` after a dump left its
  empty exit code out.
- **The commands are printed as they are installed**: the "Next:" hints, the
  starters, the reports' sentences and the client's refusals say
  `agent-ready …`, the command the package installs.
- **The client starts and reads runs by a model**: `listRuns`, `startRun`,
  `readRun`, `removeRun` (`ReadyRun`, `ReadyRunOffer`, `EvaluationStep`), and
  `ReadyUsage.runs`, `null` from a service that runs none.

## 0.0.10

- **The client reads the caller's usage**: `readUsage(client)` asks
  `GET /ready/usage` and answers the audits, journeys and uploads started
  today and the caller's sites, each against its limit, with when the day
  starts again (`ReadyUsage`). A service without the route is refused with
  its status (`ReadyRefused`, 404), never read as zeros.
- **An uploaded evaluation is typed with its bundle**: `ReadyEvaluation.bundle`
  (`EvaluationBundle`, `EvaluationResult`, `EvaluationRun`, `EvaluationCheck`),
  the results run by run as the service answers them.

## 0.0.9

- **A site published on IPv4 and IPv6 is reached from a machine with no IPv6
  route.** The guarded fetch connected to the first of the host's addresses
  only, and an IPv6 one could come first: from such a machine every fetch of
  the site failed to connect and its audit ended with nothing read. The IPv4
  addresses now come first, and an address that refuses the connection leaves
  the next one to try, each of them checked as public beforehand, under the
  one deadline of the request.

## 0.0.8

- **On npm.** `@datalayer/agent-ready` is published to npm with the TypeScript client alone (`lib/client`), and no dependency: `npm install @datalayer/agent-ready`. A `v*` tag publishes it beside the Python package, by trusted publishing (the `npm` environment), after a check of the tarball (`npm run check:pack`).
- **A TypeScript client** (`@datalayer/agent-ready/client`, `src/client`):
  typed, framework-free functions for every route of Agent Ready on Datalayer
  (sites, audits, fixes, history, comparison, drafted files and their
  download, journeys, uploaded evaluations), each taking `{ baseUrl, token |
  getToken, fetch? }`; `ReadyRefused` for an answer that is not a success,
  with the service's sentence; the records' types; and the pure readers
  (`ownSites`, `chosenSite`, `measuring`, `auditStamp`, `scoreChange`,
  `serverFixes`, `cellOf`, `bundleOf`). Built with `npm run build:lib` into
  `lib/client`, tested with `npm test`. Docs:
  [TypeScript client](https://agent-ready.datalayer.tech/client).

## 0.0.7

- **Drafted files have a state**: each file of `generate-files --json`
  carries `state: drafted`, and a new `skipped` list gives each file left out
  with its `state`, `published` (the site serves it already) or `not_drafted`
  (nothing honest to put in it), and its `reason`. `notes` keeps the
  sentences for people. In Python, `Drafts.not_drafted` maps a path to a
  `Left(state, reason)`.
- **What an agent server closes**: a check declares `agent_server=True` when
  serving an agent server on the site makes it pass (`robots-txt`, `llms-txt`,
  `api-catalog`, `mcp-server-card`, `openapi-spec`, `mcp-server`). Each check
  and fix of a report says so (`closedByAgentServer`), and the report gives
  `scoreWithAgentServer`, the exact score with those fixes done (`null` when
  it would not raise the score). The terminal and markdown reports mark them.
- **Bounded fetching, and a public-only mode**: every request asks for no
  compression; a gzip or deflate answer is decoded a piece at a time and any
  other encoding refused; a response is refused past 2.1 MB, as sent and as
  decoded, a redirect's body included; each request has 30 seconds in all.
  `--public-only` (`audit`, `report`, `fix`, `generate-files`, `journey`),
  `AGENT_READY_PUBLIC_ONLY=1` or `public_only=True` refuses local names and
  every address that is not public, after resolution, on every redirect, and
  pins the connection to the address checked, a connection pool per name.
  Off by default: the command line audits your own development sites too.
  `GuardedTransport(standard_ports=True)` fetches only ports 80 and 443, and
  `decode=False` refuses a compressed answer rather than decoding it. A gzip
  body said to be deflate is refused with a sentence.
- **The web report shows them**: the score with an agent server beside the
  score, a mark on each fix and check an agent server closes, and the files
  agents look for, each `drafted`, `published` or `not_drafted` with its
  reason. `agent ready report` drafts them beside the audit; `report.json`
  carries them as the audit's `files` and `report.md` as a table.
- **Results as documents**: `result.json` follows the `RunResult` schema
  (version 1), checked before it is written; a single run now also records
  its `goals`, `agents`, `levels` and `repeat`. `run bundle` writes saved
  runs and sets of one site into one `ResultsBundle` file
  (`agent-ready-results`, version 1), to share or upload, without the prompts
  and answers unless `--answers`. `run schema --result` and `--bundle` print
  their JSON Schemas.
- **WebMCP, both registrations**: `webmcp-audit` also records the tools a
  page registers with `window.toolManager.registerTool(tool, {signal})`, the
  current draft's entry point, and reads a tool's description, input schema
  and annotations under its `naturalLanguageProperties` as well as on the tool
  itself, whichever entry point it came through. A tool is dropped when its
  `signal` aborts. A tool's `entryPoint` may now be `toolManager`.
- **Three checks**, each a bonus (earned, never lost): `markdown-url-fallback`
  (a page as markdown at its address plus `.md`), `pricing-md` (a
  `/pricing.md` naming what the offer costs) and `nlweb-ask` (an NLWeb `/ask`
  endpoint answering a question with structured results).
- **A live MCP session**: when a site declares an MCP server (a server card
  naming an endpoint, or `/mcp` answering as one), the audit opens one
  unauthenticated session over Streamable HTTP and reads what an agent meets.
  It asks `server/discover` first, as the 2026-07-28 revision does (no
  handshake, the protocol version on every request), falls back to
  `initialize` for the earlier revisions (ending the session it was given),
  then asks `tools/list` once. Eight checks in Usability: `mcp-handshake`
  (bonus), `mcp-server-identity`, `mcp-tools-listed`,
  `mcp-tool-descriptions`, `mcp-tool-schemas`, `mcp-tool-names`,
  `mcp-tool-annotations` and `mcp-auth-challenge` (a 401 with
  `WWW-Authenticate: Bearer resource_metadata=…`, RFC 9728, in place of a bare
  refusal). No tool is ever called. Capped at 10 seconds a request, 30 for
  the session, 512 kB an answer and 50 tools examined, through the same
  guarded fetching, `--public-only` included. A site without an MCP server
  is not judged on any of them; a site with one can now score lower or
  higher than before. `Site.send` sends one JSON request through the guarded
  client.
- **Docs**: the site has a page per part: audit, files and fixes, agent
  server, fetching, journeys and WebMCP, runs, ax.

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
