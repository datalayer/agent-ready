# Copyright (c) 2025-2026 Datalayer, Inc.
#
# BSD 3-Clause License

"""The report's page: the audit as JSON in the HTML, and the bundle that draws it."""

from __future__ import annotations

import json
from typing import Any

BUNDLE = "report.agent-ready.js"
STYLES = "agent-ready.css"

REPORT_PAGE = """<!DOCTYPE html>
<html lang="en">
  <head>
    <meta charset="UTF-8"/>
    <meta name="viewport" content="width=device-width, initial-scale=1"/>
    <title>__TITLE__</title>
    <script id="agent-ready-data" type="application/json">
      __AGENT_READY_JSON__
    </script>
    <link rel="shortcut icon" href="data:image/x-icon;base64,iVBORw0KGgoAAAANSUhEUgAAACAAAAAgCAYAAABzenr0AAAABHNCSVQICAgIfAhkiAAAAAlwSFlzAAAN1wAADdcBQiibeAAAABl0RVh0U29mdHdhcmUAd3d3Lmlua3NjYXBlLm9yZ5vuPBoAAAC7SURBVFiF7ZU9CgIxEIXfTHbPopfYc+pJ9AALtmJnZSOIoJWFoCTzLHazxh/Ebpt5EPIxM8XXTCKTxYyMCYwJFhOYCo4JFiMuu317PZwaqEBUIar4YMmskL73DytGjgu4gAt4PDJdzkkzMBloBhqBgcu69XW+1I+rNSQESNDuaMEhdP/Fj/7oW+ACLuACHk/3F5BAfuMLBjm8/ZnxNvNtHmY4b7Ztut0bqStoVSHfWj9Z6mr8LXABF3CBB3nvkDfEVN6PAAAAAElFTkSuQmCC" type="image/x-icon" />
    <link rel="stylesheet" href="/__STYLES__" />
    <script>
      globalThis.process = globalThis.process || { env: { NODE_ENV: 'production' } };
    </script>
    <script defer src="/__BUNDLE__"></script>
  </head>
  <body>
    <div id="root"></div>
  </body>
</html>"""


def report_page(data: dict[str, Any], title: str) -> str:
    """The page, the audit injected where the bundle reads it."""
    # "</" never appears raw in the script element, whatever a site's text says.
    payload = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    escaped = title.replace("&", "&amp;").replace("<", "&lt;")
    return (
        REPORT_PAGE.replace("__TITLE__", escaped)
        .replace("__STYLES__", STYLES)
        .replace("__BUNDLE__", BUNDLE)
        .replace("__AGENT_READY_JSON__", payload)
    )
