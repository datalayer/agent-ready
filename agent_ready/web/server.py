# Copyright (c) 2025-2026 Datalayer, Inc.
#
# BSD 3-Clause License

"""A small local server for the web report, as `datalayer sign in` has one.

The page is an HTML string with the audit injected as JSON; the bundle that
draws it is a static file of this package. The page can ask for the audit
again (`POST /audit`), which is the scan, fix, scan again loop without leaving
the browser. The server listens on this machine only.
"""

from __future__ import annotations

import json
import re
import socket
import threading
import time
from collections.abc import Callable
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote, urlsplit

from agent_ready.__version__ import __version__
from agent_ready.model import Audit
from agent_ready.render.markdown import comparison_report, fix_prompt, markdown_report
from agent_ready.web.pages import BUNDLE, report_page

STATIC = Path(__file__).resolve().parent.parent / "static"

#: Runs the audits again and returns them.
Rescan = Callable[[], list[Audit]]


class WebReportNotBuilt(RuntimeError):
    """The page's bundle is not in this install."""

    def __init__(self, static: Path = STATIC) -> None:
        super().__init__(
            f"The web report is not built here ({static / BUNDLE} is missing). "
            "From a checkout, run `npm run build` in the agent-ready folder. "
            "The markdown report does not need it."
        )


def download_name(audits: list[Audit], extension: str) -> str:
    """The file a report downloads as: `agent-ready-<site's domain>.<extension>`,
    `agent-ready-comparison.<extension>` for several sites."""
    site = audits[0].domain if len(audits) == 1 else "comparison"
    safe = re.sub(r"[^A-Za-z0-9.-]+", "-", site).strip("-.") or "report"
    return f"agent-ready-{safe}.{extension}"


def find_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def page_data(audits: list[Audit]) -> dict[str, Any]:
    """What the page is given: each site's audit, and a fix prompt per report."""
    sites = []
    for audit in audits:
        data = audit.to_dict()
        for report, entry in zip(audit.reports, data["reports"], strict=False):
            entry["fixPrompt"] = fix_prompt(report) if report.top_fixes else ""
        sites.append(data)
    return {"audits": sites, "version": __version__}


def page_title(audits: list[Audit]) -> str:
    if len(audits) == 1:
        return f"☰ Agent readiness of {audits[0].domain}"
    return f"☰ Agent readiness of {len(audits)} sites"


def audits_data(audits: list[Audit]) -> dict[str, Any]:
    """The JSON report: one site's audit, or several under `audits`."""
    if len(audits) == 1:
        return audits[0].to_dict()
    return {"audits": [audit.to_dict() for audit in audits]}


class _Handler(SimpleHTTPRequestHandler):
    server: ReportServer  # type: ignore[assignment]
    server_version = "AgentReady/" + __version__

    def _send(
        self, body: bytes, kind: str, status: HTTPStatus = HTTPStatus.OK, *, filename: str = ""
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", kind)
        if filename:
            # A download, under a name that says whose report it is.
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _local(self) -> bool:
        """Only this machine's own page may ask: the Host names the server."""
        port = self.server.server_port
        allowed = {f"localhost:{port}", f"127.0.0.1:{port}"}
        origin = self.headers.get("Origin")
        return self.headers.get("Host", "") in allowed and (
            origin is None or origin.split("://")[-1] in allowed
        )

    def _chosen(self) -> list[Audit] | None:
        """The audits a download is about: all of them, or `?site=<domain>`'s."""
        audits = self.server.audits
        site = parse_qs(urlsplit(self.path).query).get("site")
        if not site:
            return audits
        chosen = [audit for audit in audits if audit.domain == site[0]]
        if not chosen:
            self.send_error(HTTPStatus.NOT_FOUND)
            return None
        return chosen

    def do_GET(self) -> None:
        path = self.path.split("?")[0]
        if not self._local():
            self.send_error(HTTPStatus.FORBIDDEN)
        elif path in ("/", "/report"):
            audits = self.server.audits
            page = report_page(page_data(audits), page_title(audits))
            self._send(page.encode("utf-8", "replace"), "text/html; charset=utf-8")
        elif path in ("/report.json", "/report.md"):
            audits = self._chosen()
            if audits is None:
                return
            if path == "/report.json":
                body = json.dumps(audits_data(audits), indent=2, ensure_ascii=False)
                self._send(
                    body.encode(), "application/json", filename=download_name(audits, "json")
                )
            else:
                text = (
                    markdown_report(audits[0])
                    if len(audits) == 1
                    else comparison_report(audits, lambda site: f"/report.md?site={quote(site)}")
                )
                self._send(
                    text.encode(),
                    "text/markdown; charset=utf-8",
                    filename=download_name(audits, "md"),
                )
        else:
            super().do_GET()

    def do_POST(self) -> None:
        if not self._local():
            self.send_error(HTTPStatus.FORBIDDEN)
            return
        if self.path != "/audit":
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        if self.server.rescan is None:
            sentence = "This report was opened from a file: run the audit again from the terminal."
            self._send(
                json.dumps({"error": sentence}).encode(), "application/json", HTTPStatus.CONFLICT
            )
            return
        with self.server.scanning:
            try:
                self.server.audits = self.server.rescan()
            except Exception as error:
                self._send(
                    json.dumps({"error": str(error)}).encode(),
                    "application/json",
                    HTTPStatus.BAD_GATEWAY,
                )
                return
        if self.server.on_rescan:
            self.server.on_rescan(self.server.audits)
        self._send(json.dumps(page_data(self.server.audits)).encode(), "application/json")

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        pass


class ReportServer(ThreadingHTTPServer):
    """Serves the report of one site, or of several compared, on this machine."""

    daemon_threads = True

    def __init__(
        self,
        audits: list[Audit],
        *,
        port: int | None = None,
        rescan: Rescan | None = None,
        on_rescan: Callable[[list[Audit]], None] | None = None,
        static: Path = STATIC,
    ) -> None:
        if not (static / BUNDLE).is_file():
            raise WebReportNotBuilt(static)
        if not audits:
            raise ValueError("There is no audit to show.")
        self.audits = audits
        self.rescan = rescan
        self.on_rescan = on_rescan
        self.scanning = threading.Lock()
        self._static = static
        super().__init__(("127.0.0.1", port or find_port()), _Handler)

    def finish_request(self, request: Any, client_address: Any) -> None:
        self.RequestHandlerClass(request, client_address, self, directory=str(self._static))  # type: ignore[call-arg]

    @property
    def url(self) -> str:
        return f"http://localhost:{self.server_port}/"


def _open_browser(url: str, say: Callable[[str], None]) -> None:
    def target() -> None:
        try:
            import webbrowser

            time.sleep(0.5)  # the server starts first
            if not webbrowser.open(url):
                say(f"No web browser found. Open {url}")
        except Exception as error:
            say(f"Could not open a browser ({error}). Open {url}")

    threading.Thread(target=target, daemon=True).start()


def serve_report(
    audits: list[Audit],
    *,
    port: int | None = None,
    open_browser: bool = True,
    rescan: Rescan | None = None,
    on_rescan: Callable[[list[Audit]], None] | None = None,
    say: Callable[[str], None] = print,
) -> None:
    """Serve the report until Ctrl-C."""
    server = ReportServer(audits, port=port, rescan=rescan, on_rescan=on_rescan)
    say(f"Web report: {server.url}  (Ctrl-C to stop)")
    if open_browser:
        _open_browser(server.url, say)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
