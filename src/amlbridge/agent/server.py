"""``amlbridge mcp``: a Model Context Protocol server on stdin/stdout.

No dependencies beyond the standard library: newline-delimited JSON-RPC 2.0 as the MCP
stdio transport specifies. It offers the tools of :mod:`amlbridge.agent.tools`, the guide
for assistants as server instructions and as a resource, and a prompt to start modeling.
Diagnostics go to stderr; stdout carries only protocol messages.
"""

from __future__ import annotations

import json
import sys
import traceback

from .. import __version__
from . import guide
from .tools import TOOLS, ToolError, Workspace, call

PROTOCOL_VERSIONS = ["2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05"]
GUIDE_URI = "amlbridge://guide"

PROMPTS = {
    "model_plant": {
        "description": "Model a plant, cell or machine in AMLT from a description, using library classes.",
        "arguments": [{"name": "description", "description": "what to model", "required": True},
                      {"name": "file", "description": "the .amlt file to write", "required": False}],
        "text": ("Model the following in AutomationML as AMLT text{file}. Follow the guide (aml_guide): find "
                 "existing classes with aml_find_classes and aml_describe_class, model only system unit classes "
                 "and instances, then write the model and fix what the check reports.\n\n{description}"),
    },
    "review_model": {
        "description": "Review an AML model: check findings, untyped elements, missing values, links.",
        "arguments": [{"name": "file", "description": "the model to review", "required": True}],
        "text": ("Review the AML model {file}. Read it with aml_outline and aml_read_model, run aml_check and "
                 "aml_calc, and report problems and improvements: untyped elements, classes that should come from "
                 "a library, missing values, unconnected interfaces. Do not change the file."),
    },
}


class Server:
    def __init__(self, ws: Workspace, out=None):
        self.ws = ws
        self.out = out or sys.stdout

    def send(self, msg: dict) -> None:
        self.out.write(json.dumps(msg, ensure_ascii=False) + "\n")
        self.out.flush()

    def handle(self, msg) -> dict | None:
        """One incoming message -> the response (None for notifications and responses)."""
        if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0":
            return _error(None, -32600, "invalid request")
        if "method" not in msg:
            return None  # a response to a request we never send
        mid, method, params = msg.get("id"), msg["method"], msg.get("params") or {}
        is_note = "id" not in msg
        fn = getattr(self, "m_" + method.replace("/", "_"), None)
        if fn is None:
            return None if is_note else _error(mid, -32601, f"method not found: {method}")
        try:
            result = fn(params)
        except _RpcError as e:
            return None if is_note else _error(mid, e.code, str(e))
        except Exception as e:  # noqa: BLE001 - a bug in a handler must not end the session
            traceback.print_exc(file=sys.stderr)
            return None if is_note else _error(mid, -32603, f"internal error: {e}")
        return None if is_note else {"jsonrpc": "2.0", "id": mid, "result": result}

    # ------------------------------------------------------------ lifecycle
    def m_initialize(self, p):
        asked = p.get("protocolVersion")
        version = asked if asked in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0]
        return {"protocolVersion": version,
                "capabilities": {"tools": {"listChanged": False}, "resources": {"listChanged": False},
                                 "prompts": {"listChanged": False}},
                "serverInfo": {"name": "amlbridge", "title": "AML Workbench (amlbridge)", "version": __version__},
                "instructions": guide()}

    def m_notifications_initialized(self, p):
        return None

    def m_notifications_cancelled(self, p):
        return None

    def m_ping(self, p):
        return {}

    # ------------------------------------------------------------ tools
    def m_tools_list(self, p):
        return {"tools": [{"name": t.name, "title": t.title, "description": t.description, "inputSchema": t.schema,
                           "annotations": {"title": t.title, "readOnlyHint": t.read_only,
                                           "destructiveHint": False, "openWorldHint": False}}
                          for t in TOOLS]}

    def m_tools_call(self, p):
        name = p.get("name")
        if not any(t.name == name for t in TOOLS):
            raise _RpcError(-32602, f"unknown tool: {name}")
        try:
            res = call(self.ws, name, p.get("arguments") or {})
        except ToolError as e:
            return {"content": [{"type": "text", "text": f"error: {e}"}], "isError": True}
        if name == "aml_guide":
            return {"content": [{"type": "text", "text": res["guide"]}]}
        if name == "aml_read_model":
            meta = {k: v for k, v in res.items() if k != "text"}
            return {"content": [{"type": "text", "text": json.dumps(meta, ensure_ascii=False)},
                                {"type": "text", "text": res["text"]}]}
        return {"content": [{"type": "text", "text": json.dumps(res, ensure_ascii=False, indent=1)}],
                "structuredContent": res}

    # ------------------------------------------------------------ resources
    def m_resources_list(self, p):
        return {"resources": [{"uri": GUIDE_URI, "name": "guide", "title": "AML guide for assistants",
                               "description": "AMLT notation and modeling rules", "mimeType": "text/markdown"}]}

    def m_resources_templates_list(self, p):
        return {"resourceTemplates": []}

    def m_resources_read(self, p):
        if p.get("uri") != GUIDE_URI:
            raise _RpcError(-32002, f"resource not found: {p.get('uri')}")
        return {"contents": [{"uri": GUIDE_URI, "mimeType": "text/markdown", "text": guide()}]}

    # ------------------------------------------------------------ prompts
    def m_prompts_list(self, p):
        return {"prompts": [{"name": n, "description": d["description"], "arguments": d["arguments"]}
                            for n, d in PROMPTS.items()]}

    def m_prompts_get(self, p):
        d = PROMPTS.get(p.get("name"))
        if d is None:
            raise _RpcError(-32602, f"unknown prompt: {p.get('name')}")
        args = p.get("arguments") or {}
        for a in d["arguments"]:
            if a["required"] and not args.get(a["name"]):
                raise _RpcError(-32602, f"missing argument: {a['name']}")
        text = d["text"].format(description=args.get("description", ""),
                                file=(f" into {args['file']}" if p.get("name") == "model_plant" and args.get("file")
                                      else args.get("file", "")))
        return {"description": d["description"],
                "messages": [{"role": "user", "content": {"type": "text", "text": text}}]}

    # ------------------------------------------------------------ loop
    def serve(self, inp=None) -> int:
        inp = inp or sys.stdin
        print(f"amlbridge MCP server {__version__}, workspace {self.ws.root}", file=sys.stderr)
        for line in inp:
            line = line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                self.send(_error(None, -32700, "parse error"))
                continue
            if isinstance(msg, list):  # a batch (protocol 2025-03-26)
                out = [r for r in (self.handle(m) for m in msg) if r is not None]
                if out:
                    self.out.write(json.dumps(out, ensure_ascii=False) + "\n")
                    self.out.flush()
                continue
            r = self.handle(msg)
            if r is not None:
                self.send(r)
        return 0


class _RpcError(Exception):
    def __init__(self, code: int, msg: str):
        super().__init__(msg)
        self.code = code


def _error(mid, code: int, msg: str) -> dict:
    return {"jsonrpc": "2.0", "id": mid, "error": {"code": code, "message": msg}}
