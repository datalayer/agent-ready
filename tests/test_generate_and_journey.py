# Copyright (c) 2025-2026 Datalayer, Inc.
#
# BSD 3-Clause License

"""The drafted discovery files, and the replay of an agent's route."""

from __future__ import annotations

import json

import pytest

from agent_ready.generate import Left, draft_files, write_drafts
from agent_ready.journey import run_journey


async def test_drafts_come_from_what_the_site_publishes(make_site, good_site):
    routes = {**good_site, "/openapi.json": {"openapi": "3.1.0", "paths": {}}}
    del routes["/llms.txt"]
    site = make_site(routes)
    drafts = await draft_files(site)
    await site.close()
    by_path = {draft.path: draft for draft in drafts.files}
    assert list(by_path) == [
        "/llms.txt",
        "/.well-known/ai-catalog.json",
        "/.well-known/ard.json",
        "/.well-known/poppy.json",
        "/.well-known/api-catalog",
    ]
    assert drafts.product_name == "Acme"
    llms = by_path["/llms.txt"].body
    assert llms.startswith("# Acme\n\n> Acme makes widgets for teams.")
    assert "- [Docs](https://example.com/docs)" in llms
    assert "- [OpenAPI description](https://example.com/openapi.json)" in llms
    catalog = json.loads(by_path["/.well-known/ai-catalog.json"].body)
    assert catalog["host"]["displayName"] == "Acme"
    assert "urn:air:example.com:api:openapi" in [e["identifier"] for e in catalog["entries"]]
    ard = json.loads(by_path["/.well-known/ard.json"].body)
    assert ard["entries"][0]["trustManifest"] == {
        "identity": "https://example.com",
        "identityType": "https",
    }
    assert json.loads(by_path["/.well-known/poppy.json"].body)["organization"] == {
        "name": "Acme",
        "domain": "example.com",
    }
    assert "described at https://example.com/openapi.json" in " ".join(
        by_path["/.well-known/poppy.json"].notes
    )
    linkset = json.loads(by_path["/.well-known/api-catalog"].body)["linkset"][0]
    assert linkset["service-desc"][0]["href"] == "https://example.com/openapi.json"
    # The site's robots.txt lets everyone in and names its sitemap: nothing to add.
    assert drafts.not_drafted["/robots.txt"].reason.startswith("Your robots.txt already lets")
    assert drafts.not_drafted["/robots.txt"].state == "published"
    card = drafts.not_drafted["/.well-known/mcp/server-card.json"]
    assert card.state == "not_drafted" and card.reason.startswith("No MCP server")


async def test_a_file_the_site_publishes_is_not_drafted(make_site, good_site):
    site = make_site(
        {
            **good_site,
            "/openapi.json": {"openapi": "3.1.0", "paths": {}},
            "/.well-known/api-catalog": {"linkset": [{"anchor": "https://example.com/"}]},
        }
    )
    drafts = await draft_files(site)
    await site.close()
    paths = [draft.path for draft in drafts.files]
    assert "/llms.txt" not in paths and "/.well-known/api-catalog" not in paths
    assert drafts.not_drafted["/llms.txt"] == Left("published", "You already publish one.")
    assert drafts.not_drafted["/.well-known/api-catalog"].state == "published"


async def test_robots_is_edited_not_replaced(make_site, good_site):
    robots = (
        "# ours\nUser-agent: *\nDisallow: /\nDisallow: /admin\nAllow: /public\n\n"
        "User-agent: PerplexityBot\nDisallow: /\n\nUser-agent: GPTBot\nDisallow: /\n"
    )
    site = make_site({**good_site, "/robots.txt": robots})
    drafts = await draft_files(site)
    await site.close()
    draft = next(draft for draft in drafts.files if draft.path == "/robots.txt")
    # Every line of the site's file is kept, first.
    assert draft.body.startswith(robots.rstrip())
    added = draft.body[len(robots.rstrip()) :]
    # The agents its rules for every crawler turn away get one group, with its other rules.
    for bot in (
        "ChatGPT-User",
        "Claude-User",
        "Perplexity-User",
        "OAI-SearchBot",
        "Claude-SearchBot",
    ):
        assert f"User-agent: {bot}\n" in added
    assert "Allow: /\nDisallow: /admin\nAllow: /public\n" in added
    assert "Disallow: /\n" not in added.replace("Disallow: /admin\n", "")
    # A crawler the file names is never touched, and training crawlers are left alone.
    assert "PerplexityBot" not in added and "GPTBot" not in added and "ClaudeBot" not in added
    # The sitemap the site serves is named, since the file names none.
    assert added.rstrip().endswith("Sitemap: https://example.com/sitemap.xml")
    assert draft.spec.version == "RFC 9309"


async def test_a_robots_address_that_answers_a_page_gets_a_real_file(make_site, good_site):
    routes = {**good_site, "/robots.txt": "<html><body>Not found</body></html>"}
    del routes["/sitemap.xml"]
    site = make_site(routes)
    drafts = await draft_files(site)
    await site.close()
    draft = next(draft for draft in drafts.files if draft.path == "/robots.txt")
    assert draft.body == "User-agent: *\nAllow: /\n"
    assert "answers a web page" in draft.notes[0]


async def test_a_server_card_is_drafted_for_each_mcp_server_without_one(make_site, good_site):
    live = (200, {"content-type": "application/json"}, "{}")
    home = good_site["/"].replace(
        "</body>", '<a href="https://mcp.example.com/sse">MCP server</a></body>'
    )
    site = make_site({**good_site, "/": home, "/mcp": live, "/sse": live})
    drafts = await draft_files(site)
    await site.close()
    cards = [draft for draft in drafts.files if draft.path.endswith("server-card.json")]
    assert [card.url for card in cards] == [
        "https://example.com/.well-known/mcp/server-card.json",
        "https://mcp.example.com/.well-known/mcp/server-card.json",
    ]
    card = json.loads(cards[0].body)
    assert card["serverUrl"] == "https://example.com/mcp"
    assert card["version"] == "" and card["tools"] == []
    # The card of a server on another host is named, never written here.
    assert [draft.url for draft in drafts.elsewhere()] == [cards[1].url]
    assert cards[1] not in drafts.here()
    bundle = drafts.bundle("2026-12-14T10:00:00+00:00")
    assert bundle["productName"] == "Acme" and bundle["scannedAt"].startswith("2026-12-14")
    served = {item["url"]: item for item in bundle["files"]}
    assert served[cards[1].url]["content"]["serverUrl"] == "https://mcp.example.com/sse"
    assert served[cards[0].url]["spec"]["name"] == "MCP Server Card"
    text = (
        next(item for item in bundle["files"] if item["path"] == "/robots.txt")
        if any(item["path"] == "/robots.txt" for item in bundle["files"])
        else None
    )
    assert text is None or text["content"] == {}
    assert all(":" in note for note in bundle["notes"])
    # Each file carries its state as data: a program never reads the sentences.
    assert {item["state"] for item in bundle["files"]} == {"drafted"}
    skipped = {item["path"]: item for item in bundle["skipped"]}
    assert set(skipped) == set(drafts.not_drafted)
    for path, item in skipped.items():
        assert item["state"] in ("published", "not_drafted") and item["reason"]
        assert f"{path}: {item['reason']}" in bundle["notes"]


async def test_a_site_with_a_server_card_gets_none(make_site, good_site):
    site = make_site(
        {
            **good_site,
            "/mcp": (200, {"content-type": "application/json"}, "{}"),
            "/.well-known/mcp/server-card.json": {"name": "Acme", "serverUrl": "/mcp"},
        }
    )
    drafts = await draft_files(site)
    await site.close()
    assert not [draft for draft in drafts.files if draft.path.endswith("server-card.json")]
    assert drafts.not_drafted["/.well-known/mcp/server-card.json"].state == "published"


async def test_no_api_catalog_without_an_api(make_site, good_site):
    site = make_site(good_site)
    drafts = await draft_files(site)
    await site.close()
    assert drafts.not_drafted["/.well-known/api-catalog"].state == "not_drafted"
    assert "/.well-known/api-catalog" not in [draft.path for draft in drafts.files]


async def test_nothing_is_drafted_from_a_site_that_does_not_answer(make_site):
    site = make_site({})
    with pytest.raises(ValueError, match="nothing to draft from"):
        await draft_files(site)
    await site.close()


async def test_drafts_are_written_at_their_paths_and_never_replaced_unasked(
    make_site, good_site, tmp_path
):
    site = make_site(good_site)
    drafts = await draft_files(site)
    await site.close()
    written = write_drafts(drafts, tmp_path)
    assert (tmp_path / ".well-known" / "ai-catalog.json") in written
    assert (tmp_path / ".well-known" / "poppy.json").read_text().startswith("{")
    with pytest.raises(FileExistsError, match="Pass --force"):
        write_drafts(drafts, tmp_path)
    assert write_drafts(drafts, tmp_path, force=True) == written


async def test_a_journey_that_reaches_the_answer(make_site, good_site):
    site = make_site(good_site)
    journey = await run_journey(site, agent="ChatGPT-User", intent="pricing")
    await site.close()
    assert journey.verdict == "satisfied" and not journey.blocked and not journey.picked
    assert [step.outcome for step in journey.steps] == ["read", "read", "read", "missing", "read"]
    assert journey.steps[-1].url == "https://example.com/pricing"
    assert all("ChatGPT-User" in agent for _, _, agent in site.seen if _ == "GET")


async def test_a_journey_with_no_intent_follows_the_first_one_linked(make_site, good_site):
    home = '<html><body><p>Hello.</p><a href="/developers">Developers</a></body></html>'
    site = make_site({**good_site, "/": home, "/developers": good_site["/docs"]})
    journey = await run_journey(site)
    await site.close()
    assert journey.intent == "docs" and journey.picked
    assert journey.verdict == "satisfied"
    data = journey.to_dict()
    assert data["intent"] == "docs" and data["intentPicked"] is True
    assert data["question"] == "How do I integrate it?"


async def test_a_journey_with_no_intent_and_no_link_is_unsatisfied(make_site, good_site):
    site = make_site({**good_site, "/": "<html><body><p>Hello.</p></body></html>"})
    journey = await run_journey(site)
    await site.close()
    assert journey.verdict == "unsatisfied" and journey.intent == ""
    assert journey.to_dict()["intent"] is None


async def test_a_journey_stopped_by_robots(make_site, good_site):
    site = make_site({**good_site, "/robots.txt": "User-agent: Claude-User\nDisallow: /\n"})
    journey = await run_journey(site, agent="Claude-User")
    await site.close()
    assert journey.verdict == "unsatisfied" and len(journey.steps) == 1
    assert not journey.blocked
    assert "robots.txt" in journey.sentence


async def test_a_journey_turned_away_at_the_homepage_is_blocked(make_site, good_site):
    site = make_site({**good_site, "/": (403, "<html>Access Denied</html>")})
    journey = await run_journey(site)
    await site.close()
    assert journey.verdict == "unsatisfied" and journey.blocked
    assert journey.steps[-1].outcome == "blocked"
    assert journey.to_dict()["blocked"] is True


async def test_a_journey_to_a_site_that_does_not_answer_is_not_gradable(make_site, good_site):
    site = make_site({**good_site, "/": (503, "<html>Down</html>")})
    journey = await run_journey(site, intent="pricing")
    await site.close()
    assert journey.verdict == "not_gradable" and not journey.blocked


async def test_a_journey_refused_on_the_answer_page_is_partial_and_blocked(make_site, good_site):
    site = make_site({**good_site, "/pricing": (429, "Slow down")})
    journey = await run_journey(site, intent="pricing")
    await site.close()
    assert journey.verdict == "partial" and journey.blocked


async def test_a_journey_lost_on_a_page_with_no_links(make_site):
    site = make_site({"/": "<html><body><div id='root'></div></body></html>"})
    journey = await run_journey(site, intent="docs")
    await site.close()
    assert journey.verdict == "unsatisfied"
    assert journey.steps[1].outcome == "empty"


async def test_an_unknown_agent_or_intent_is_refused(make_site, good_site):
    site = make_site(good_site)
    with pytest.raises(ValueError, match="No agent is named"):
        await run_journey(site, agent="Nobody")
    with pytest.raises(ValueError, match="No intent is named"):
        await run_journey(site, intent="nothing")
    await site.close()


async def test_each_left_out_file_says_whether_the_site_publishes_it(make_site, good_site):
    site = make_site(
        {
            **good_site,
            "/openapi.json": {"openapi": "3.1.0", "paths": {}},
            "/.well-known/api-catalog": {"linkset": [{"anchor": "https://example.com/"}]},
        }
    )
    drafts = await draft_files(site)
    await site.close()
    states = {item["path"]: item["state"] for item in drafts.bundle()["skipped"]}
    assert states == {
        "/llms.txt": "published",
        "/robots.txt": "published",
        "/.well-known/api-catalog": "published",
        "/.well-known/mcp/server-card.json": "not_drafted",
    }
