"""Letting AI assistants and agents work with AML models.

Two ways in, with the same operations behind them:

* ``amlbridge mcp``: a Model Context Protocol server on stdin/stdout. VS Code, the AML
  Workbench app, Claude Code, Claude Desktop, Cursor and other MCP clients start it and
  call its tools (read a model, check it, look up library classes, edit it).
* ``amlbridge tool NAME [JSON]``: calls one of the same tools from the command line and
  prints its result as JSON, for agents that work through a shell.

``amlbridge guide`` prints the short guide for agents (``guide.md``); the MCP server
hands the same text to its clients as instructions.

The modeling rule of AML Workbench holds here too: an assistant models system unit
classes and instances of them. Role classes, interface classes and attribute types come
from libraries (the AutomationML standard libraries, pack libraries, a ``libs`` folder)
and are only looked up and used, never created or changed through these tools.
"""

from importlib import resources


def guide() -> str:
    return resources.files(__name__).joinpath("guide.md").read_text(encoding="utf-8")
