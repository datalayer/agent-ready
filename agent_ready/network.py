# Copyright (c) 2025-2026 Datalayer, Inc.
#
# BSD 3-Clause License

"""How the audit fetches: every response bounded, and on request only public addresses.

Every request a `Site` makes goes through `GuardedTransport`.

**Always, whatever the mode.**

- A request asks for no compression (`accept-encoding: identity`). A site that
  compresses anyway with gzip or deflate is decompressed here, chunk by chunk,
  never past the cap; any other encoding is refused. What is counted is what
  is held: a small compressed body cannot become a large one in memory.
- A response's bytes are counted as they arrive, before and after decoding,
  and the response is refused past `MAX_RESPONSE_BYTES`. A redirect's body is
  a response like any other (httpx reads it whole before it follows the
  redirect), so it is bounded the same way.
- A request has `REQUEST_SECONDS` in all, its body included: a site that
  sends one byte at a time does not hold the audit.

**Public only (`public_only=True`, `--public-only`, `AGENT_READY_PUBLIC_ONLY=1`).**
For an audit of addresses someone else typed, run on a server:

- `http` or `https`, no user or password in the address;
- no local name (`localhost`, a single label, `.local`, `.internal`, …); a
  name is resolved as an absolute name (`name.`), so no search domain of the
  machine is tried;
- every address the name resolves to must be public (`public_address`):
  loopback, private, shared, link-local, multicast, reserved and unspecified
  addresses are refused, and so are the IPv6 forms that wrap another address
  (IPv4-mapped, 6to4, Teredo, NAT64);
- the connection goes to the address checked (pinned), the name kept for the
  `Host` header and for TLS, through a connection pool of that name's own: a
  name resolving to another address after the check (DNS rebinding) changes
  nothing, and a TLS session verified for one name is never reused for
  another on the same address;
- every redirect hop is a request of its own, checked the same way.

Two options narrow it further, for a service that fetches for others:
`standard_ports` fetches only ports 80 and 443, and `decode=False` refuses any
compressed answer instead of decoding it.

**Named hosts only (`only_hosts`).** For a run that must stay on one site: a
request to any other host name is refused, whatever the mode, and so is every
redirect hop that leaves them. The names are compared whole, lowercased, with
no trailing dot: a subdomain is another host.

A refusal says the address is not public, never what it resolved to.
"""

from __future__ import annotations

import asyncio
import ipaddress
import os
import socket
import urllib.request
import zlib
from collections.abc import AsyncIterator, Awaitable, Callable, Iterable
from urllib.parse import urlsplit

import httpx

#: The most bytes one response may carry, as sent and as decoded. Just above the
#: page cap of `probe.MAX_BODY` (2,000,000), which stops reading a page there first.
MAX_RESPONSE_BYTES = 2_100_000
#: The most seconds one request may take, its body included.
REQUEST_SECONDS = 30.0

#: Set to fetch only public addresses, as `--public-only` does.
PUBLIC_ONLY_VARIABLE = "AGENT_READY_PUBLIC_ONLY"

DEFAULT_PORTS = {"http": 80, "https": 443}

#: Names that are never a public website's.
LOCAL_SUFFIXES = (
    ".local",
    ".localhost",
    ".internal",
    ".lan",
    ".home.arpa",
    ".svc",
    ".cluster.local",
)

#: Ranges `ipaddress` calls global that are no website's, or that wrap another address.
NOT_WEBSITES = tuple(
    ipaddress.ip_network(network)
    for network in (
        "192.88.99.0/24",  # 6to4 relays
        "fec0::/10",  # site-local, deprecated
        "2002::/16",  # 6to4
        "2001::/32",  # Teredo
        "64:ff9b::/96",  # NAT64
        "64:ff9b:1::/48",  # NAT64, local use
    )
)

#: The one sentence for a name that is not public, or not found: nothing of what it resolved to.
NOT_PUBLIC = "The address does not lead to a public website."
#: The one sentence for a host that is not one of the hosts a transport is kept to.
OFF_HOSTS = "The address is on another host than the ones this run reads."

Resolve = Callable[[str, int], Awaitable[list[str]]]


def public_only_by_default() -> bool:
    """Whether `AGENT_READY_PUBLIC_ONLY` asks for public addresses only."""
    return os.environ.get(PUBLIC_ONLY_VARIABLE, "").strip().lower() not in ("", "0", "false", "no")


class AddressRefused(httpx.ConnectError):
    """A request to an address that is not a public website's."""


class ResponseRefused(httpx.TransportError):
    """A response refused: encoded in a way that is not read, larger than allowed, or too slow."""


async def system_resolve(host: str, port: int) -> list[str]:
    """Every address the system resolver gives the name."""
    infos = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return sorted({str(info[4][0]) for info in infos})


def public_address(address: str) -> bool:
    """Whether an IP address is a website's on the public Internet."""
    ip = ipaddress.ip_address(address.split("%", 1)[0])
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    if any(ip in network for network in NOT_WEBSITES if network.version == ip.version):
        return False
    return ip.is_global and not (
        ip.is_loopback
        or ip.is_private
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def _name(host: str) -> str:
    return (host or "").strip().lower().rstrip(".")


def host_problem(host: str) -> str:
    """Why a host name is not a public website's, in a sentence; `""` when it may be one."""
    name = _name(host)
    if not name:
        return NOT_PUBLIC
    try:
        ipaddress.ip_address(name.strip("[]").split("%", 1)[0])
        return ""
    except ValueError:
        pass
    if name == "localhost" or "." not in name or name.endswith(LOCAL_SUFFIXES):
        return NOT_PUBLIC
    return ""


def url_problem(url: str, *, standard_ports: bool = False) -> str:
    """Why an address is not one a public-only audit fetches, in a sentence; `""` when it is.

    With `standard_ports`, only port 80 for http and 443 for https.
    """
    parts = urlsplit(url)
    if parts.scheme not in DEFAULT_PORTS:
        return "Only http and https addresses are fetched."
    if parts.username or parts.password:
        return "An address with a user name or a password is not fetched."
    try:
        port = parts.port
    except ValueError:
        return "The address names a port that is not one."
    if standard_ports and port is not None and port != DEFAULT_PORTS[parts.scheme]:
        return "Only websites on the standard ports (80 and 443) are fetched."
    return host_problem(parts.hostname or "")


async def public_addresses(host: str, port: int, resolve: Resolve = system_resolve) -> list[str]:
    """The host's addresses, every one of them public and the IPv4 ones first, or
    `AddressRefused(NOT_PUBLIC)`."""
    if host_problem(host):
        raise AddressRefused(NOT_PUBLIC)
    literal = _name(host).strip("[]")
    try:
        ipaddress.ip_address(literal.split("%", 1)[0])
        addresses = [literal]
    except ValueError:
        try:
            # Absolute: no search domain of the machine is tried.
            addresses = await resolve(_name(host) + ".", port)
        except OSError:
            addresses = []
    if not addresses or not all(public_address(address) for address in addresses):
        raise AddressRefused(NOT_PUBLIC)
    # IPv4 first, the resolver's order kept otherwise: a machine with no IPv6 route (a pod in a
    # cluster) still reaches a site published on both.
    return sorted(addresses, key=lambda address: ":" in address)


class _Decoder:
    """gzip or deflate, decoded a bounded piece at a time."""

    def __init__(self, encoding: str) -> None:
        # gzip: 16 + 15; deflate is zlib-wrapped, or raw from some servers.
        self._wbits = 31 if encoding in ("gzip", "x-gzip") else 15
        self._inner = zlib.decompressobj(self._wbits)
        self._first = True

    def feed(self, chunk: bytes, room: int) -> tuple[bytes, bool]:
        """What `chunk` decodes to, at most `room + 1` bytes; and whether more was left."""
        try:
            out = self._inner.decompress(chunk, room + 1)
        except zlib.error:
            if not (self._first and self._wbits == 15):
                raise ResponseRefused("The site's compressed answer cannot be read.") from None
            self._inner = zlib.decompressobj(-15)
            try:
                out = self._inner.decompress(chunk, room + 1)
            except zlib.error:
                raise ResponseRefused("The site's compressed answer cannot be read.") from None
        self._first = False
        return out, bool(self._inner.unconsumed_tail)


class _Bounded(httpx.AsyncByteStream):
    """A response's bytes, refused past `limit` (as sent and as decoded) or past the deadline."""

    def __init__(
        self,
        inner: httpx.AsyncByteStream,
        *,
        limit: int,
        deadline: float,
        decoder: _Decoder | None,
    ) -> None:
        self._inner = inner
        self._limit = limit
        self._deadline = deadline
        self._decoder = decoder

    def _too_large(self) -> ResponseRefused:
        return ResponseRefused("The site's answer is larger than an audit reads.")

    async def __aiter__(self) -> AsyncIterator[bytes]:
        loop = asyncio.get_running_loop()
        chunks = self._inner.__aiter__()
        sent = held = 0
        while True:
            left = self._deadline - loop.time()
            if left <= 0:
                raise ResponseRefused("The site took too long to send its answer.")
            try:
                chunk = await asyncio.wait_for(chunks.__anext__(), left)
            except StopAsyncIteration:
                return
            except asyncio.TimeoutError:
                raise ResponseRefused("The site took too long to send its answer.") from None
            sent += len(chunk)
            if sent > self._limit:
                raise self._too_large()
            if self._decoder is not None:
                chunk, more = self._decoder.feed(chunk, self._limit - held)
                if more or held + len(chunk) > self._limit:
                    raise self._too_large()
            held += len(chunk)
            if held > self._limit:
                raise self._too_large()
            if chunk:
                yield chunk

    async def aclose(self) -> None:
        await self._inner.aclose()


Factory = Callable[[], httpx.AsyncBaseTransport]


def _proxy_for(scheme: str, host: str) -> str | None:
    """The proxy the environment names for this scheme and host (`HTTPS_PROXY`, `NO_PROXY`, …)."""
    proxies = urllib.request.getproxies()
    if not proxies or urllib.request.proxy_bypass(host):
        return None
    return proxies.get(scheme) or proxies.get("all") or None


class GuardedTransport(httpx.AsyncBaseTransport):
    """An httpx transport whose responses are bounded; with `public_only`, public addresses only.

    `inner` is the transport requests go through (a test's, or a caller's own); without it,
    one `httpx.AsyncHTTPTransport` per host name. With `public_only`, the request goes to the
    address checked, and no proxy of the environment is used (a proxy would choose the address
    itself); without it, the environment's proxies are used as httpx would.

    `standard_ports` (with `public_only`) fetches only ports 80 and 443. `decode=False` refuses a
    compressed answer rather than decoding it within the cap. `only_hosts` refuses a request,
    and so a redirect hop, to any host name that is not one of them.
    """

    def __init__(
        self,
        inner: httpx.AsyncBaseTransport | None = None,
        *,
        public_only: bool = False,
        standard_ports: bool = False,
        decode: bool = True,
        max_bytes: int = MAX_RESPONSE_BYTES,
        seconds: float = REQUEST_SECONDS,
        resolve: Resolve | None = None,
        factory: Factory | None = None,
        only_hosts: Iterable[str] | None = None,
    ) -> None:
        self._shared = inner
        self._factory = factory
        self._pools: dict[tuple[str, str], httpx.AsyncBaseTransport] = {}
        self.public_only = public_only
        self.standard_ports = standard_ports
        self.decode = decode
        #: The only host names fetched, or None for any.
        self.only_hosts = None if only_hosts is None else frozenset(map(_name, only_hosts))
        self._max_bytes = max_bytes
        self._seconds = seconds
        self._resolve = resolve or system_resolve
        #: The sentences of the requests refused, in order.
        self.refused: list[str] = []

    def _pool(self, scheme: str, host: str) -> httpx.AsyncBaseTransport:
        """The transport for a host name: its own pool, so its TLS sessions are its own."""
        if self._shared is not None:
            return self._shared
        key = (scheme, host)
        if key not in self._pools:
            if self._factory is not None:
                self._pools[key] = self._factory()
            else:
                proxy = None if self.public_only else _proxy_for(scheme, host)
                self._pools[key] = httpx.AsyncHTTPTransport(retries=0, proxy=proxy)
        return self._pools[key]

    def _refuse(self, sentence: str, request: httpx.Request) -> AddressRefused:
        self.refused.append(sentence)
        return AddressRefused(sentence, request=request)

    async def _pinned(
        self, request: httpx.Request, headers: httpx.Headers
    ) -> list[httpx.Request]:
        """The request to each public address its host resolves to, the first to try first, or
        `AddressRefused`."""
        url = request.url
        problem = url_problem(str(url), standard_ports=self.standard_ports)
        if problem:
            raise self._refuse(problem, request)
        try:
            addresses = await public_addresses(
                url.host, url.port or DEFAULT_PORTS[url.scheme], self._resolve
            )
        except AddressRefused as refused:
            raise self._refuse(str(refused), request) from None
        return [
            httpx.Request(
                request.method,
                url.copy_with(host=address),
                headers=headers,
                stream=request.stream,
                extensions={**request.extensions, "sni_hostname": url.host},
            )
            for address in addresses
        ]

    async def _send(self, request: httpx.Request, attempts: list[httpx.Request]) -> httpx.Response:
        """The answer of the first address that takes the connection: one that refuses it (no
        route, nothing listening) leaves the next one to try, each of them checked already."""
        pool = self._pool(request.url.scheme, _name(request.url.host))
        for attempt in attempts[:-1]:
            try:
                return await pool.handle_async_request(attempt)
            except httpx.ConnectError:
                continue
        return await pool.handle_async_request(attempts[-1])

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        if self.only_hosts is not None and _name(request.url.host) not in self.only_hosts:
            raise self._refuse(OFF_HOSTS, request)
        deadline = asyncio.get_running_loop().time() + self._seconds
        headers = httpx.Headers(request.headers)
        headers["accept-encoding"] = "identity"
        if self.public_only:
            attempts = await self._pinned(request, headers)
        else:
            attempts = [
                httpx.Request(
                    request.method,
                    request.url,
                    headers=headers,
                    stream=request.stream,
                    extensions=request.extensions,
                )
            ]
        try:
            # One deadline for the request, whichever address answers it.
            response = await asyncio.wait_for(self._send(request, attempts), self._seconds)
        except asyncio.TimeoutError:
            raise ResponseRefused("The site took too long to answer.", request=request) from None
        encoding = response.headers.get("content-encoding", "").strip().lower()
        decoder = None
        if encoding not in ("", "identity") and not self.decode:
            await response.aclose()
            raise ResponseRefused(
                "The site answered compressed, though asked not to.", request=request
            )
        if encoding in ("gzip", "x-gzip", "deflate"):
            decoder = _Decoder(encoding)
        elif encoding not in ("", "identity"):
            await response.aclose()
            raise ResponseRefused(
                f"The site answered in an encoding the audit does not read ({encoding[:40]}).",
                request=request,
            )
        response_headers = httpx.Headers(response.headers)
        if decoder is not None:
            # Decoded here: the body handed on is what the site meant, already bounded.
            del response_headers["content-encoding"]
            response_headers.pop("content-length", None)
        return httpx.Response(
            status_code=response.status_code,
            headers=response_headers,
            stream=_Bounded(
                response.stream, limit=self._max_bytes, deadline=deadline, decoder=decoder
            ),
            extensions=response.extensions,
        )

    async def aclose(self) -> None:
        if self._shared is not None:
            await self._shared.aclose()
        for pool in self._pools.values():
            await pool.aclose()
        self._pools.clear()
