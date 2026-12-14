# Copyright (c) 2025-2026 Datalayer, Inc.
#
# BSD 3-Clause License

"""The web report: the audit in a browser, served from this machine."""

from agent_ready.web.server import ReportServer, WebReportNotBuilt, serve_report

__all__ = ["ReportServer", "WebReportNotBuilt", "serve_report"]
