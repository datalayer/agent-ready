# Copyright (c) 2025-2026 Datalayer, Inc.
#
# BSD 3-Clause License

"""How the audit fetches: bounded answers always, and public addresses only when asked.

No network: the resolver and the site are the tests' own.
"""

from __future__ import annotations

import asyncio
import gzip
import socket
import time
import zlib

import httpx
import pytest

from agent_ready import network
from agent_ready.network import (
    NOT_PUBLIC,
    AddressRefused,
    GuardedTransport,
    ResponseRefused,
    public_address,
)
from agent_ready.probe import Site

#: What the tests' resolver answers, by name.
NAMES = {
    "example.com": ["93.184.215.14"],
    "www.example.com": ["93.184.215.14"],
    "inside.example.com": ["10.0.0.7"],
    "metadata.example.com": ["169.254.169.254"],
    "loop.example.com": ["127.0.0.1"],
    "mixed.example.com": ["93.184.215.14", "192.168.1.4"],
    "mapped.example.com": ["::ffff:10.0.0.1"],
    "shared.example.com": ["100.64.0.9"],
    "relay.example.com": ["192.88.99.1"],
    "sixtofour.example.com": ["2002:5db8:d70e::1"],
    "teredo.example.com": ["2001:0:4136:e378::1"],
    "nat64.example.com": ["64:ff9b::a00:1"],
    "sitelocal.example.com": ["fec0::1"],
    "both.example.com": ["2606:2800:21f:cb07::1", "93.184.215.14", "93.184.215.15"],
}

#: Every name the tests' resolver was asked, as it was asked.
ASKED: list[str] = []


async def resolve(host: str, port: int) -> list[str]:
    ASKED.append(host)
    if host.endswith(".") and host.rstrip(".") in NAMES:
        return NAMES[host.rstrip(".")]
    raise socket.gaierror(socket.EAI_NONAME, "not found")


def run_with(work, *, answer, **options):
    """Run `work(client, transport)` against `answer`, through a guard."""

    async def run():
        options.setdefault("resolve", resolve)
        transport = GuardedTransport(httpx.MockTransport(answer), **options)
        async with httpx.AsyncClient(transport=transport, follow_redirects=True) as client:
            return await work(client, transport)

    return asyncio.run(run())


@pytest.mark.parametrize(
    ("address", "public"),
    [
        ("93.184.215.14", True),
        ("2606:4700:4700::1111", True),
        ("10.0.0.1", False),
        ("172.16.0.1", False),
        ("192.168.0.1", False),
        ("127.0.0.1", False),
        ("169.254.169.254", False),
        ("100.64.0.1", False),
        ("0.0.0.0", False),  # noqa: S104 - an address refused, not one bound
        ("224.0.0.1", False),
        ("240.0.0.1", False),
        ("198.18.0.1", False),
        ("::1", False),
        ("fe80::1", False),
        ("fe80::1%eth0", False),
        ("fc00::1", False),
        ("::ffff:127.0.0.1", False),
        ("::ffff:10.0.0.1", False),
        ("192.88.99.1", False),
        ("fec0::1", False),
        ("2002:a00:1::1", False),
        ("2002:5db8:d70e::1", False),
        ("2001:0:4136:e378::1", False),
        ("64:ff9b::a00:1", False),
        ("64:ff9b::5db8:d70e", False),
        ("64:ff9b:1::1", False),
    ],
)
def test_which_addresses_are_public(address, public):
    assert public_address(address) is public


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost/",
        "http://127.0.0.1/",
        "http://[::1]/",
        "http://10.1.2.3/",
        "https://inside.example.com/",
        "https://metadata.example.com/",
        "https://loop.example.com/",
        "https://mixed.example.com/",
        "https://mapped.example.com/",
        "https://shared.example.com/",
        "https://relay.example.com/",
        "https://sixtofour.example.com/",
        "https://teredo.example.com/",
        "https://nat64.example.com/",
        "https://sitelocal.example.com/",
        "https://printer.local/",
        "https://intranet/",
        "https://api.service.internal/",
        "https://user:secret@example.com/",
        "https://nowhere.example.net/",
    ],
)
def test_public_only_refuses_what_is_not_a_public_website(url):
    sent: list[httpx.Request] = []

    def answer(request):
        sent.append(request)
        return httpx.Response(200)

    async def work(client, transport):
        with pytest.raises(AddressRefused) as refused:
            await client.get(url)
        return str(refused.value)

    said = run_with(work, answer=answer, public_only=True)
    assert not sent
    # The sentence never says what the name resolved to.
    assert "10." not in said and "127." not in said and "169.254" not in said


def test_every_hop_is_checked_and_sent_to_the_address_checked():
    sent: list[httpx.Request] = []

    def answer(request):
        sent.append(request)
        if request.url.path == "/go":
            return httpx.Response(302, headers={"location": "https://inside.example.com/admin"})
        if request.url.path == "/meta":
            return httpx.Response(302, headers={"location": "http://169.254.169.254/latest/"})
        return httpx.Response(200, text="hello")

    async def work(client, transport):
        ok = await client.get("https://example.com/")
        assert ok.text == "hello"
        # Sent to the address checked, the name kept for Host and for TLS.
        assert sent[-1].url.host == "93.184.215.14"
        assert sent[-1].headers["host"] == "example.com"
        assert sent[-1].extensions["sni_hostname"] == "example.com"
        for path in ("/go", "/meta"):
            with pytest.raises(AddressRefused):
                await client.get(f"https://example.com{path}")
        return transport

    transport = run_with(work, answer=answer, public_only=True)
    assert [request.url.host for request in sent] == ["93.184.215.14"] * 3
    assert transport.refused == [NOT_PUBLIC, NOT_PUBLIC]


def test_a_site_on_both_families_is_tried_on_ipv4_first():
    sent: list[httpx.Request] = []

    def answer(request):
        sent.append(request)
        return httpx.Response(200, text="hello")

    async def work(client, transport):
        return (await client.get("https://both.example.com/")).text

    assert run_with(work, answer=answer, public_only=True) == "hello"
    # The resolver gave the IPv6 address first: the IPv4 one is the one asked.
    assert [request.url.host for request in sent] == ["93.184.215.14"]


def test_an_address_that_refuses_the_connection_leaves_the_next_one_to_try():
    sent: list[str] = []

    def answer(request):
        sent.append(request.url.host)
        if request.url.host == "93.184.215.14":
            raise httpx.ConnectError("All connection attempts failed", request=request)
        return httpx.Response(200, text=f"hello from {request.headers['host']}")

    async def work(client, transport):
        return (await client.get("https://both.example.com/")).text

    # The name is kept for Host and TLS on the address that answered.
    assert run_with(work, answer=answer, public_only=True) == "hello from both.example.com"
    assert sent == ["93.184.215.14", "93.184.215.15"]


def test_a_site_no_address_of_which_answers_is_a_connection_error():
    sent: list[str] = []

    def answer(request):
        sent.append(request.url.host)
        raise httpx.ConnectError("All connection attempts failed", request=request)

    async def work(client, transport):
        with pytest.raises(httpx.ConnectError):
            await client.get("https://both.example.com/")
        return transport

    transport = run_with(work, answer=answer, public_only=True)
    assert sent == ["93.184.215.14", "93.184.215.15", "2606:2800:21f:cb07::1"]
    # Not a refusal of the guard: the site did not answer.
    assert transport.refused == []


def test_names_are_resolved_as_absolute_names():
    ASKED.clear()

    async def work(client, transport):
        await client.get("https://example.com/")
        with pytest.raises(AddressRefused):
            await client.get("https://kubernetes.default/")

    run_with(work, answer=lambda request: httpx.Response(200), public_only=True)
    assert ASKED == ["example.com.", "kubernetes.default."]


def test_without_public_only_local_addresses_are_fetched_as_asked():
    sent: list[str] = []

    def answer(request):
        sent.append(str(request.url))
        return httpx.Response(200, text="local")

    async def work(client, transport):
        return (await client.get("http://localhost:8000/")).text

    assert run_with(work, answer=answer) == "local"
    assert sent == ["http://localhost:8000/"]


def test_each_name_has_its_own_connection_pool():
    made: list[httpx.MockTransport] = []

    def pool() -> httpx.AsyncBaseTransport:
        made.append(httpx.MockTransport(lambda request: httpx.Response(200)))
        return made[-1]

    async def run():
        transport = GuardedTransport(public_only=True, resolve=resolve, factory=pool)
        async with httpx.AsyncClient(transport=transport) as client:
            for url in (
                "https://example.com/",
                "https://www.example.com/",
                "https://example.com/b",
                "https://www.example.com/c",
            ):
                await client.get(url)

    asyncio.run(run())
    # example.com and www.example.com share an address, never a pool (nor its TLS sessions).
    assert len(made) == 2


class Raw(httpx.AsyncByteStream):
    """Bytes as sent: nothing decoded on the mock's side."""

    def __init__(self, *chunks: bytes) -> None:
        self._chunks = chunks

    async def __aiter__(self):
        for chunk in self._chunks:
            yield chunk


@pytest.mark.parametrize("public_only", [False, True])
@pytest.mark.parametrize("encoding", ["gzip", "deflate"])
def test_a_compression_bomb_is_refused_at_the_cap_never_inflated(encoding, public_only):
    """10 KB that would inflate to 10 MB: decoded here a bounded piece at a time, refused at the
    cap, whatever the mode."""
    plain = b"a" * 10_000_000
    bomb = gzip.compress(plain) if encoding == "gzip" else zlib.compress(plain)
    asked: list[str] = []

    def answer(request):
        asked.append(request.headers.get("accept-encoding", ""))
        return httpx.Response(200, headers={"content-encoding": encoding}, stream=Raw(bomb))

    async def work(client, transport):
        with pytest.raises(ResponseRefused):
            await client.get("https://example.com/", headers={"accept-encoding": "gzip, br"})

    run_with(work, answer=answer, public_only=public_only, max_bytes=1_000_000)
    assert asked == ["identity"]


@pytest.mark.parametrize("encoding", ["gzip", "deflate", "raw-deflate"])
def test_a_small_compressed_answer_is_read(encoding):
    text = b"<html><body>Hello agents</body></html>"
    if encoding == "raw-deflate":
        packer = zlib.compressobj(wbits=-15)
        body = packer.compress(text) + packer.flush()
    else:
        body = gzip.compress(text) if encoding == "gzip" else zlib.compress(text)
    header = "deflate" if encoding == "raw-deflate" else encoding

    def answer(request):
        return httpx.Response(200, headers={"content-encoding": header}, stream=Raw(body))

    async def work(client, transport):
        response = await client.get("https://example.com/")
        return response.content, response.headers.get("content-encoding")

    content, said = run_with(work, answer=answer)
    assert content == text and said is None


@pytest.mark.parametrize("encoding", ["br", "zstd", "gzip, gzip", "compress"])
def test_an_encoding_not_read_is_refused(encoding):
    def answer(request):
        return httpx.Response(200, headers={"content-encoding": encoding}, stream=Raw(b"x" * 100))

    async def work(client, transport):
        with pytest.raises(ResponseRefused):
            await client.get("https://example.com/")

    run_with(work, answer=answer)


def test_a_gzip_body_said_to_be_deflate_is_refused_with_a_sentence():
    def answer(request):
        body = gzip.compress(b"hello")
        return httpx.Response(200, headers={"content-encoding": "deflate"}, stream=Raw(body))

    async def work(client, transport):
        with pytest.raises(ResponseRefused, match="cannot be read"):
            await client.get("https://example.com/")

    run_with(work, answer=answer)


@pytest.mark.parametrize("encoding", ["gzip", "deflate", "br", "gzip, gzip"])
def test_without_decoding_any_compressed_answer_is_refused(encoding):
    def answer(request):
        body = gzip.compress(b"hello") if encoding == "gzip" else b"x" * 100
        return httpx.Response(200, headers={"content-encoding": encoding}, stream=Raw(body))

    async def work(client, transport):
        with pytest.raises(ResponseRefused, match="compressed, though asked not to"):
            await client.get("https://example.com/")
        return (await client.get("https://example.com/plain")).status_code

    def plain(request):
        if request.url.path == "/plain":
            return httpx.Response(200, text="ok")
        return answer(request)

    assert run_with(work, answer=plain, decode=False) == 200


def test_standard_ports_fetches_80_and_443_only():
    assert network.url_problem("https://example.com:8443/") == ""
    assert "standard ports" in network.url_problem("https://example.com:8443/", standard_ports=True)
    assert network.url_problem("https://example.com:443/", standard_ports=True) == ""
    assert network.url_problem("http://example.com:80/", standard_ports=True) == ""
    assert "standard ports" in network.url_problem("http://example.com:443/", standard_ports=True)

    async def work(client, transport):
        assert (await client.get("https://example.com/")).status_code == 200
        with pytest.raises(AddressRefused, match="standard ports"):
            await client.get("https://example.com:8443/")
        return transport.refused

    refused = run_with(
        work,
        answer=lambda request: httpx.Response(200),
        public_only=True,
        standard_ports=True,
    )
    assert len(refused) == 1


def test_an_answer_past_the_cap_is_refused_as_it_arrives():
    sent = {"bytes": 0}

    class Endless(httpx.AsyncByteStream):
        async def __aiter__(self):
            while True:
                sent["bytes"] += 100_000
                yield b"x" * 100_000

    async def work(client, transport):
        with pytest.raises(ResponseRefused):
            await client.get("https://example.com/")

    run_with(
        work, answer=lambda request: httpx.Response(200, stream=Endless()), max_bytes=1_000_000
    )
    assert sent["bytes"] <= 1_100_000


def test_a_redirects_body_is_counted_too():
    """httpx reads a redirect's body whole before it follows it: 20 MB behind a 302 is refused."""
    sent = {"bytes": 0}

    class Body(httpx.AsyncByteStream):
        async def __aiter__(self):
            for _ in range(200):
                sent["bytes"] += 100_000
                yield b"x" * 100_000

    def answer(request):
        if request.url.path == "/":
            return httpx.Response(302, headers={"location": "/next"}, stream=Body())
        return httpx.Response(200, text="ok")

    async def work(client, transport):
        with pytest.raises(ResponseRefused):
            await client.get("https://example.com/")

    run_with(work, answer=answer)
    assert sent["bytes"] <= network.MAX_RESPONSE_BYTES + 100_000


def test_a_slow_endless_answer_meets_the_deadline():
    """A trickle under every per-read timeout still ends at the request's deadline."""

    class Trickle(httpx.AsyncByteStream):
        async def __aiter__(self):
            while True:
                await asyncio.sleep(0.02)
                yield b"x"

    async def work(client, transport):
        started = time.monotonic()
        with pytest.raises(ResponseRefused):
            await client.get("https://example.com/")
        return time.monotonic() - started

    took = run_with(work, answer=lambda request: httpx.Response(200, stream=Trickle()), seconds=0.3)
    assert took < 2


def test_a_site_that_never_answers_meets_the_deadline():
    class Silent(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request):
            await asyncio.sleep(30)

    async def run():
        transport = GuardedTransport(Silent(), seconds=0.2)
        async with httpx.AsyncClient(transport=transport) as client:
            with pytest.raises(ResponseRefused):
                await client.get("https://example.com/")

    asyncio.run(asyncio.wait_for(run(), 3))


async def test_a_site_reads_a_refused_page_as_an_error_and_a_large_page_cut_at_its_cap():
    from agent_ready import probe

    def answer(request):
        if request.url.path == "/big":
            return httpx.Response(200, stream=Raw(*([b"x" * 65_536] * 40)))
        return httpx.Response(302, headers={"location": "http://10.0.0.1/"})

    site = Site("https://example.com", transport=httpx.MockTransport(answer), public_only=True)
    site.guard._resolve = resolve
    try:
        page = await site.get("/")
        big = await site.get("/big")
    finally:
        await site.close()
    assert page.status == 0 and page.error == f"AddressRefused: {NOT_PUBLIC}"
    assert big.status == 200 and len(big.text) == probe.MAX_BODY


def test_public_only_follows_the_environment(monkeypatch):
    monkeypatch.delenv(network.PUBLIC_ONLY_VARIABLE, raising=False)
    assert Site("example.com").public_only is False
    monkeypatch.setenv(network.PUBLIC_ONLY_VARIABLE, "1")
    assert Site("example.com").public_only is True
    assert Site("example.com", public_only=False).public_only is False


async def test_a_public_only_audit_of_a_local_site_is_refused_with_a_sentence():
    from agent_ready.auditors import AgentReadyAuditor, run_audit

    sent: list[httpx.Request] = []

    def answer(request):
        sent.append(request)
        return httpx.Response(200, text="<html><body>local</body></html>")

    auditor = AgentReadyAuditor(transport=httpx.MockTransport(answer), public_only=True)
    with pytest.raises(ValueError, match="does not lead to a public website"):
        await run_audit("http://localhost:8000", auditors=[auditor])
    assert not sent


def test_named_hosts_only_refuses_any_other_host_and_any_hop_that_leaves_them():
    sent: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        sent.append(request.headers["host"])
        if request.url.path == "/away":
            return httpx.Response(302, headers={"location": "https://inside.example.com/secret"})
        if request.url.path == "/twin":
            return httpx.Response(302, headers={"location": "https://www.example.com/"})
        return httpx.Response(200, text="ok")

    async def work(client, transport):
        assert (await client.get("https://example.com/twin")).text == "ok"
        for url in ("https://sub.example.com/", "https://example.org/", "https://example.com/away"):
            with pytest.raises(AddressRefused) as refused:
                await client.get(url)
            assert str(refused.value) == network.OFF_HOSTS
        return transport.refused

    for public_only in (True, False):
        sent.clear()
        refused = run_with(
            work, answer=answer, public_only=public_only, only_hosts=["Example.com.", "www.example.com"]
        )
        assert refused == [network.OFF_HOSTS] * 3
        # The hop to another host was never sent, nor the hosts not named.
        assert sent == ["example.com", "www.example.com", "example.com"]
