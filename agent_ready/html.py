# Copyright (c) 2025-2026 Datalayer, Inc.
#
# BSD 3-Clause License

"""What an agent reads in a page's first HTML response.

Most agents never run a browser: they read the HTML the server sends and
nothing else. So a page is read here the same way, with the standard library's
parser and no script executed.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Any

_SKIPPED = {"script", "style", "noscript", "template", "svg"}
#: Elements whose text runs on with what is around them; any other starts a line of its own.
_INLINE = frozenset(
    "a abbr b bdi bdo cite code data del dfn em font i img input ins kbd label mark q s samp small "
    "span strong sub sup time tt u var wbr".split()
)


@dataclass
class Link:
    href: str
    rel: str = ""
    type: str = ""
    text: str = ""


@dataclass
class Form:
    """A form, with the WebMCP attributes that make it a declared tool."""

    action: str = ""
    method: str = ""
    toolname: str = ""
    tooldescription: str = ""
    fields: list[dict[str, str]] = field(default_factory=list)


@dataclass
class Document:
    """A parsed page: its text, its metadata and what it links to."""

    title: str = ""
    lang: str = ""
    text: str = ""
    #: The same text, a line for each block: a paragraph, a list item, a heading, a cell.
    lines: list[str] = field(default_factory=list)
    headings: list[tuple[int, str]] = field(default_factory=list)
    #: `name` or `property` (lowercased) to content.
    meta: dict[str, str] = field(default_factory=dict)
    #: `<link>` elements of the head.
    head_links: list[Link] = field(default_factory=list)
    #: `<a>` elements of the body.
    anchors: list[Link] = field(default_factory=list)
    #: Every JSON-LD node of the page, `@graph` flattened.
    json_ld: list[dict[str, Any]] = field(default_factory=list)
    scripts_src: list[str] = field(default_factory=list)
    inline_scripts: list[str] = field(default_factory=list)
    forms: list[Form] = field(default_factory=list)
    #: `http-equiv` (lowercased) to content.
    http_equiv: dict[str, str] = field(default_factory=dict)

    @property
    def h1(self) -> list[str]:
        return [text for level, text in self.headings if level == 1]

    def schema_types(self) -> set[str]:
        """Every schema.org type the page declares, nested ones included."""
        found: set[str] = set()

        def walk(node: Any) -> None:
            if isinstance(node, dict):
                declared = node.get("@type")
                for name in declared if isinstance(declared, list) else [declared]:
                    if isinstance(name, str):
                        found.add(name)
                for value in node.values():
                    walk(value)
            elif isinstance(node, list):
                for item in node:
                    walk(item)

        walk(self.json_ld)
        return found

    def links_with_rel(self, rel: str) -> list[Link]:
        return [link for link in self.head_links if rel in link.rel.lower().split()]


class _Reader(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.document = Document()
        self._skip = 0
        self._text: list[str] = []
        self._blocks: list[list[str]] = [[]]
        self._preformatted = 0
        self._capture: list[str] | None = None
        self._capture_tag = ""
        self._script_type = ""
        self._script: list[str] | None = None
        self._anchor: Link | None = None
        self._form: Form | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = {name: (value or "") for name, value in attrs}
        document = self.document
        if tag == "html":
            document.lang = attributes.get("lang", "")
        elif tag == "meta":
            key = (attributes.get("name") or attributes.get("property") or "").lower()
            if key:
                document.meta[key] = attributes.get("content", "")
            if attributes.get("http-equiv"):
                document.http_equiv[attributes["http-equiv"].lower()] = attributes.get(
                    "content", ""
                )
        elif tag == "link":
            document.head_links.append(
                Link(
                    href=attributes.get("href", ""),
                    rel=attributes.get("rel", ""),
                    type=attributes.get("type", ""),
                )
            )
        elif tag == "script":
            self._script_type = attributes.get("type", "").lower()
            if attributes.get("src"):
                document.scripts_src.append(attributes["src"])
            self._script = []
        elif tag == "a" and attributes.get("href"):
            self._anchor = Link(href=attributes["href"], rel=attributes.get("rel", ""))
            self._capture, self._capture_tag = [], "a"
        elif tag == "form":
            self._form = Form(
                action=attributes.get("action", ""),
                method=attributes.get("method", "").lower(),
                toolname=attributes.get("toolname", ""),
                tooldescription=attributes.get("tooldescription", ""),
            )
            document.forms.append(self._form)
        elif tag in ("input", "select", "textarea") and self._form is not None:
            self._form.fields.append(
                {
                    "name": attributes.get("name", ""),
                    "type": attributes.get("type", tag),
                    "description": attributes.get("toolparamdescription", ""),
                }
            )
        elif tag == "title" or (len(tag) == 2 and tag[0] == "h" and tag[1] in "123456"):
            self._capture, self._capture_tag = [], tag
        if tag in _SKIPPED:
            self._skip += 1
        if tag == "pre":
            self._preformatted += 1
        self._break(tag)

    def _break(self, tag: str) -> None:
        # An icon or a script in a sentence does not end it.
        if tag not in _INLINE and tag not in _SKIPPED and not self._skip:
            self._blocks.append([])

    def handle_endtag(self, tag: str) -> None:
        document = self.document
        if tag in _SKIPPED and self._skip:
            self._skip -= 1
        if tag == "script" and self._script is not None:
            body = "".join(self._script).strip()
            if self._script_type == "application/ld+json":
                self._read_json_ld(body)
            elif body:
                document.inline_scripts.append(body)
            self._script = None
        elif tag == "form":
            self._form = None
        elif self._capture is not None and tag == self._capture_tag:
            text = " ".join("".join(self._capture).split())
            if tag == "title":
                document.title = document.title or text
            elif tag == "a" and self._anchor is not None:
                self._anchor.text = text
                document.anchors.append(self._anchor)
                self._anchor = None
            elif text:
                document.headings.append((int(tag[1]), text))
            self._capture = None
        if tag == "pre" and self._preformatted:
            self._preformatted -= 1
        self._break(tag)

    def handle_data(self, data: str) -> None:
        if self._script is not None:
            self._script.append(data)
            return
        if self._capture is not None:
            self._capture.append(data)
        in_title = self._capture is not None and self._capture_tag == "title"
        if not self._skip and not in_title:
            self._text.append(data)
            first, *rest = data.split("\n") if self._preformatted else [data]
            self._blocks[-1].append(first)
            self._blocks.extend([line] for line in rest)

    def _read_json_ld(self, body: str) -> None:
        try:
            parsed = json.loads(body)
        except ValueError:
            return
        for node in parsed if isinstance(parsed, list) else [parsed]:
            if isinstance(node, dict) and isinstance(node.get("@graph"), list):
                self.document.json_ld.extend(n for n in node["@graph"] if isinstance(n, dict))
            elif isinstance(node, dict):
                self.document.json_ld.append(node)


def read_html(html: str) -> Document:
    """Read a page as an agent without a browser does."""
    reader = _Reader()
    try:
        reader.feed(html)
        reader.close()
    except Exception:  # noqa: S110 - a malformed page still has what was read so far
        pass
    reader.document.text = " ".join(" ".join(reader._text).split())
    lines = (" ".join("".join(block).split()) for block in reader._blocks)
    reader.document.lines = [line for line in lines if line]
    return reader.document
