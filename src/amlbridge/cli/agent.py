"""mcp, tool and guide: letting AI assistants and agents work with models (see amlbridge.agent)."""

from __future__ import annotations

import json
import sys
from pathlib import Path


def add_parsers(sub) -> None:
    m = sub.add_parser("mcp", help="run the MCP server for AI assistants on stdin/stdout",
                       description="A Model Context Protocol server: AI assistants (VS Code, AML Workbench, Claude "
                                   "Code, Claude Desktop, Cursor, ...) start it and call its tools to read, check "
                                   "and edit the AML models of one folder. Example client configuration: "
                                   '{"command": "amlbridge", "args": ["mcp", "--root", "/path/to/models"]}')
    m.add_argument("--root", type=Path, help="the folder the tools may read and write (default: the current folder)")
    m.add_argument("--lib", action="append", default=[], type=Path, help="extra library file or folder")
    m.set_defaults(func=mcp_cmd)

    t = sub.add_parser("tool", help="call one of the assistant tools and print its JSON result",
                       description="The tools of 'amlbridge mcp' on the command line, for agents that work "
                                   "through a shell. ARGS is a JSON object ('-' reads it from stdin). Exit code 1 "
                                   'when the tool reports an error ({"error": ...} on stdout).')
    t.add_argument("name", nargs="?", help="tool name, e.g. aml_check")
    t.add_argument("args", nargs="?", default="{}", help='JSON arguments, e.g. \'{"file": "plant.amlt"}\'')
    t.add_argument("--list", action="store_true", help="list the tools with their descriptions and input schemas")
    t.add_argument("--root", type=Path, help="workspace folder (default: the current folder)")
    t.add_argument("--lib", action="append", default=[], type=Path, help="extra library file or folder")
    t.set_defaults(func=tool_cmd)

    g = sub.add_parser("guide", help="print the guide for AI assistants (AMLT notation and modeling rules)")
    g.set_defaults(func=guide_cmd)


def _utf8() -> None:
    for s in (sys.stdin, sys.stdout):
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8", newline=None if s is sys.stdin else "\n")


def mcp_cmd(a) -> int:
    from ..agent.server import Server
    from ..agent.tools import Workspace

    _utf8()
    if a.root is not None and not a.root.is_dir():
        print(f"{a.root}: error: not a folder", file=sys.stderr)
        return 2
    return Server(Workspace(a.root, a.lib)).serve()


def tool_cmd(a) -> int:
    from ..agent.tools import TOOLS, ToolError, Workspace, call

    _utf8()
    if a.list or not a.name:
        print(json.dumps([{"name": t.name, "description": t.description, "readOnly": t.read_only,
                           "inputSchema": t.schema} for t in TOOLS], indent=1, ensure_ascii=False))
        return 0
    try:
        args = json.loads(sys.stdin.read() if a.args == "-" else a.args)
    except json.JSONDecodeError as e:
        print(json.dumps({"error": f"ARGS is not valid JSON: {e}"}))
        return 2
    try:
        res = call(Workspace(a.root, a.lib), a.name, args)
    except ToolError as e:
        print(json.dumps({"error": str(e)}, ensure_ascii=False))
        return 1
    if a.name == "aml_guide":
        sys.stdout.write(res["guide"])
        return 0
    print(json.dumps(res, indent=1, ensure_ascii=False))
    return 0


def guide_cmd(a) -> int:
    from ..agent import guide

    _utf8()
    sys.stdout.write(guide())
    return 0
