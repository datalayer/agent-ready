---
name: agent-ready
description: Make a website ready for AI agents. Use when asked to audit, score or improve how well AI agents (ChatGPT, Claude, Perplexity, coding agents) can find, read, use or pay a site, or to add llms.txt, an AI catalog, an MCP server card, or to raise an agent-readiness score.
---

# Agent readiness: audit, fix, audit again

Agents now read the web for people. A site is agent-ready when an agent can
find it, read it, use it and pay it: four layers, scored together out of 100.

## The loop

1. Audit: `agent ready audit <url> --json` (or `agent-ready audit …`). Read
   `reports[0]`: `score`, `layers`, and `topFixes`, ordered by points gained.
2. Fix the top fixes in this codebase, in order. Each check says what was
   found (`details`) and what to do (`recommendation`). `agent ready fix <url>`
   prints the same as one prompt.
3. Draft the discovery files when they are missing:
   `agent ready generate-files <url> --out <folder>` writes llms.txt, a
   robots.txt edit, ai-catalog.json, ard.json, poppy.json, the API catalog and
   MCP server cards under `<folder>/<domain>/`, and skips what the site
   already publishes. Read each, complete it from the site's real content, and
   put it at its path in the site's public folder.
4. Deploy, then audit again. One pass rarely fixes everything. Stop when the
   score reaches the target the person gave (80 is a good one).
5. Follow an agent: `agent ready journey <url> --json` replays its route to an
   answer; `verdict` is `satisfied`, `partial`, `unsatisfied` or
   `not_gradable`, and `blocked` says the site refused it.
6. When the site registers WebMCP tools, `agent ready webmcp-audit <page>
   --json` scores them; fix the `problems` each tool lists.
7. To see a real agent at work, `agent ready run "<goal>" --domain <site>
   --json` runs a coding agent installed here and grades its answer;
   `agent ready run set create … --yes` compares agents and levels of help.
   These spend the person's agent usage: ask before running a set.

`agent ready learn` prints these steps.

## Order that pays

1. Let agents in: no bot wall, robots.txt allows user-initiated agents
   (ChatGPT-User, Claude-User, Perplexity-User). While the door is closed the
   score is capped.
2. Put the answers in the first HTML: an H1, the text, prices. Many agents
   never run JavaScript.
3. Publish llms.txt and link it from the homepage.
4. Publish the catalog at /.well-known/ai-catalog.json and link it in `<head>`.
5. Return real status codes: a missing page is a 404, never a 200.
6. Describe the API (OpenAPI) and expose an MCP server when the product has one.

## Gotchas

- Serve every new file from the site's own origin, at the exact path.
- JSON files are served as `application/json`; llms.txt as text, never as the
  site's HTML shell (a single-page app's catch-all route often does this).
- Never invent facts about the product: read them from the site's pages.
- Blocking training bots is a business choice; blocking user-initiated agents
  loses the customer who sent them.
- A check marked `na` does not apply to this site and costs nothing: leave it.
- `--with ax` adds Ora's reading of the same site; it sends the address to ora.ai.
- Several addresses (`agent ready audit <url> <url>`) compare the sites and write `comparison.md`.

## In CI

`agent ready audit <url> --min-score 70 --no-save` exits with 1 under the
minimum, so a regression fails the build.
