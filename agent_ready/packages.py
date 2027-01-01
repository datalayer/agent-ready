# Copyright (c) 2025-2026 Datalayer, Inc.
#
# BSD 3-Clause License

"""What a site's owner publishes for developers on the public registries.

Agents meet a product through its packages as much as through its website: an
SDK, a command-line tool or an MCP server on npm or PyPI is how an agent that
writes code reaches it. Two questions are asked, each once per site: npm's
search for the brand, and PyPI's page for a project named after it. Only the
brand's name is sent. A package counts when it is the brand's own: under its
npm scope, with an address on the site's domain, or in the brand's GitHub
organization.

A third question goes to Wikidata, the public knowledge graph assistants ground
names on: whether an entity named like the brand gives the site as its official
website.
"""

from __future__ import annotations

import asyncio
import json
import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote, urlsplit

from agent_ready.probe import Page, Site

NPM_SEARCH = "https://registry.npmjs.org/-/v1/search?text={}&size=20"
NPM_PACKAGE = "https://registry.npmjs.org/{}/latest"
PYPI_PROJECT = "https://pypi.org/pypi/{}/json"
WIKIDATA_API = "https://www.wikidata.org/w/api.php"
WIKIDATA_SEARCH = (
    WIKIDATA_API + "?action=wbsearchentities&language=en&format=json&limit=5&search={}"
)
WIKIDATA_ENTITIES = WIKIDATA_API + "?action=wbgetentities&props=claims&format=json&ids={}"
#: Wikidata's property for an entity's official website.
OFFICIAL_WEBSITE = "P856"

#: Second-level labels that are part of the suffix, not the brand (`brand.co.uk`).
_SUFFIX_LABELS = frozenset({"co", "com", "org", "net", "ac", "gov", "edu"})
#: What a page calls a command-line tool.
CLI_WORD = re.compile(r"\bCLI\b|command[- ]line", re.IGNORECASE)
#: A package in a command, as a shell takes it: quoted or not.
_NAME = r"['\"]?(@?[A-Za-z0-9](?:[A-Za-z0-9._/-]*[A-Za-z0-9])?)"
_PYPI_INSTALL = re.compile(
    rf"\b(?:pip3? install|pipx install|pipx run|uv tool install|uv pip install|uvx) {_NAME}"
)
_NPM_INSTALL = re.compile(
    rf"\b(?:npm (?:install|i) (?:-g|--global)|npx(?: -y| --yes)?|pnpm dlx|pnpm add -g|bunx) {_NAME}"
)
#: The most install commands followed on one page.
_MAX_INSTALLS = 3
_CLI = re.compile(r"(^|[-/_ ])(cli|command[- ]line)($|[-/_ ])", re.IGNORECASE)
_MCP = re.compile(r"(^|[-/_ @])mcp($|[-/_ ])", re.IGNORECASE)
_PACKAGES = "_agent_ready_packages"
_ENTITY = "_agent_ready_entity"


@dataclass(frozen=True)
class Package:
    """A package of the brand on a public registry."""

    registry: str
    name: str
    description: str = ""

    @property
    def is_cli(self) -> bool:
        return bool(_CLI.search(self.name) or _CLI.search(self.description))

    @property
    def is_mcp(self) -> bool:
        return bool(_MCP.search(self.name))

    @property
    def label(self) -> str:
        return f"{self.name} ({self.registry})"


@dataclass(frozen=True)
class Packages:
    """The brand's packages, and whether the registries could be asked."""

    asked: bool
    found: tuple[Package, ...] = ()

    @property
    def cli(self) -> Package | None:
        return next((package for package in self.found if package.is_cli), None)

    @property
    def mcp(self) -> Package | None:
        return next((package for package in self.found if package.is_mcp), None)


def brand_of(domain: str) -> str:
    """The brand a domain names: `deepnote` of `deepnote.com`, `brand` of `brand.co.uk`."""
    labels = [label for label in domain.lower().split(".") if label]
    if len(labels) >= 3 and labels[-2] in _SUFFIX_LABELS:
        return labels[-3]
    return labels[-2] if len(labels) >= 2 else (labels[0] if labels else "")


def _on_domain(address: Any, domain: str) -> bool:
    if not isinstance(address, str) or not address:
        return False
    host = (urlsplit(address if "://" in address else "https://" + address).hostname or "").lower()
    host = host.removeprefix("www.")
    return host == domain or host.endswith("." + domain)


def _owned(addresses: list[Any], brand: str, domain: str) -> bool:
    """Whether a package is the brand's: an address on its domain, or in its GitHub organization."""
    for address in addresses:
        if _on_domain(address, domain):
            return True
        if isinstance(address, str) and re.search(
            rf"github\.com[/:]{re.escape(brand)}/", address, re.IGNORECASE
        ):
            return True
    return False


def _json(page: Page) -> Any:
    if not page.ok:
        return None
    try:
        return json.loads(page.text)
    except ValueError:
        return None


def _npm_packages(data: Any, brand: str, domain: str) -> list[Package]:
    found = []
    objects = data.get("objects") if isinstance(data, dict) else None
    for entry in objects if isinstance(objects, list) else []:
        package = entry.get("package") if isinstance(entry, dict) else None
        if not isinstance(package, dict) or not isinstance(package.get("name"), str):
            continue
        name = package["name"]
        links = package.get("links") if isinstance(package.get("links"), dict) else {}
        addresses = [links.get("homepage"), links.get("repository")]
        own = name.startswith(f"@{brand}/") or _owned(addresses, brand, domain)
        if own:
            found.append(Package("npm", name, str(package.get("description") or "")))
    return found


def _pypi_package(data: Any, brand: str, domain: str) -> Package | None:
    info = data.get("info") if isinstance(data, dict) else None
    if not isinstance(info, dict) or not isinstance(info.get("name"), str):
        return None
    urls = info.get("project_urls") if isinstance(info.get("project_urls"), dict) else {}
    addresses = [info.get("home_page"), *urls.values()]
    mail = str(info.get("author_email") or "").lower()
    if not _owned(addresses, brand, domain) and f"@{domain}" not in mail:
        return None
    return Package("PyPI", info["name"], str(info.get("summary") or ""))


def _npm_package(data: Any, brand: str, domain: str) -> Package | None:
    """An npm package's latest version, when it is the brand's and installs a command (`bin`)."""
    if not isinstance(data, dict) or not isinstance(data.get("name"), str) or not data.get("bin"):
        return None
    repository = data.get("repository")
    address = repository.get("url") if isinstance(repository, dict) else repository
    name = data["name"]
    if not name.startswith(f"@{brand}/") and not _owned(
        [data.get("homepage"), address], brand, domain
    ):
        return None
    return Package("npm", name, str(data.get("description") or ""))


async def installed_package(site: Site, lines: list[str]) -> Package | None:
    """The brand's package a page installs its command-line tool with.

    A tool is often published under a name that does not say what it is (`acme`, not `acme-cli`):
    the site says it, where it names the command-line tool and the command that installs it on
    one line (on a page in HTML, in one block). The registry is then asked whether the package exists and is the brand's.
    """
    brand = brand_of(site.domain)
    if not brand or not site.asks_outside:
        return None
    asked: list[tuple[str, str]] = []
    for line in lines:
        if CLI_WORD.search(line):
            asked += [("PyPI", name) for name in _PYPI_INSTALL.findall(line)]
            asked += [("npm", name) for name in _NPM_INSTALL.findall(line)]
    for registry, name in list(dict.fromkeys(asked))[:_MAX_INSTALLS]:
        address = PYPI_PROJECT if registry == "PyPI" else NPM_PACKAGE
        data = _json(await site.outside(address.format(quote(name))))
        read = _pypi_package if registry == "PyPI" else _npm_package
        package = read(data, brand, site.domain)
        if package:
            return package
    return None


async def _find(site: Site) -> Packages:
    brand = brand_of(site.domain)
    if not brand or not site.asks_outside:
        return Packages(asked=False)
    npm, *projects = await asyncio.gather(
        site.outside(NPM_SEARCH.format(quote(brand))),
        site.outside(PYPI_PROJECT.format(quote(brand))),
        site.outside(PYPI_PROJECT.format(quote(f"{brand}-cli"))),
    )
    data = _json(npm)
    found = _npm_packages(data, brand, site.domain)
    for page in projects:
        package = _pypi_package(_json(page), brand, site.domain)
        if package:
            found.append(package)
    # npm's search is the question that counts: without its answer, nothing is known.
    return Packages(asked=data is not None, found=tuple(found))


async def brand_packages(site: Site) -> Packages:
    """The brand's own packages on npm and PyPI, asked once per site."""
    task = getattr(site, _PACKAGES, None)
    if task is None:
        task = asyncio.ensure_future(_find(site))
        setattr(site, _PACKAGES, task)
    return await task


@dataclass(frozen=True)
class Entity:
    """What Wikidata knows of the brand: `id` is empty when no entity names the site."""

    asked: bool
    id: str = ""

    @property
    def address(self) -> str:
        return f"https://www.wikidata.org/wiki/{self.id}" if self.id else ""


async def _entity(site: Site) -> Entity:
    brand = brand_of(site.domain)
    if not brand or not site.asks_outside:
        return Entity(asked=False)
    found = _json(await site.outside(WIKIDATA_SEARCH.format(quote(brand))))
    if not isinstance(found, dict) or not isinstance(found.get("search"), list):
        return Entity(asked=False)
    ids = [item["id"] for item in found["search"] if isinstance(item.get("id"), str)]
    if not ids:
        return Entity(asked=True)
    data = _json(await site.outside(WIKIDATA_ENTITIES.format(quote("|".join(ids)))))
    entities = data.get("entities") if isinstance(data, dict) else None
    if not isinstance(entities, dict):
        return Entity(asked=False)
    for id_ in ids:
        claims = (entities.get(id_) or {}).get("claims") or {}
        for claim in claims.get(OFFICIAL_WEBSITE) or []:
            value = ((claim.get("mainsnak") or {}).get("datavalue") or {}).get("value")
            if _on_domain(value, site.domain):
                return Entity(asked=True, id=id_)
    return Entity(asked=True)


async def brand_entity(site: Site) -> Entity:
    """The Wikidata entity whose official website is the site, asked once per site."""
    task = getattr(site, _ENTITY, None)
    if task is None:
        task = asyncio.ensure_future(_entity(site))
        setattr(site, _ENTITY, task)
    return await task
