"""Command line commands of the PPR pack, added to ``amlbridge`` when the pack is installed.

    amlbridge flow check MODEL           PPR findings (diagnostic lines, as the editor reads them)
    amlbridge flow net MODEL [-o F]      the flow net (JSON) the simulator and the Behaviour view read
    amlbridge flow run MODEL [--until S] [--trace F]   simulate and print a summary

MODEL is an .aml or .amlt file. Exit codes: 0 ok, 1 errors in the input, 2 usage error.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from amlbridge.diagnostics import Diagnostic


def add_commands(sub) -> None:
    f = sub.add_parser("flow", help="PPR flow: check, flow net (JSON) and simulation of product / process / resource models")
    fs = f.add_subparsers(dest="flow_cmd", required=True)
    c = fs.add_parser("check", help="PPR findings for a model")
    n = fs.add_parser("net", help="write the flow net (JSON)")
    n.add_argument("-o", "--output", type=Path, help="output file (default: stdout)")
    r = fs.add_parser("run", help="simulate the flow and print a summary")
    r.add_argument("--until", type=float, default=3600.0, help="stop after this many seconds (default 3600)")
    r.add_argument("--trace", type=Path, help="write the net and the event trace as JSON")
    r.add_argument("--json", action="store_true", help="print the result as JSON instead of a summary")
    for p in (c, n, r):
        p.add_argument("input", type=Path)
        p.add_argument("--lib", action="append", default=[], type=Path, help="extra library file or folder")
        p.set_defaults(func=_flow)


def _flow(a) -> int:
    from amlbridge.amlt import AmltError, XmlError, installed

    from . import net as netmod
    from . import sim

    try:
        net = netmod.build(a.input, installed(a.input, a.lib))
    except AmltError as e:
        print(f"{a.input}:{e.line}:{e.col}: error: {e.msg}", file=sys.stderr)
        return 1
    except (XmlError, ValueError, OSError) as e:
        print(f"{a.input}: error: {e}", file=sys.stderr)
        return 1

    if a.flow_cmd == "check":
        for d in net["diagnostics"]:
            print(str(Diagnostic(d["severity"], d["code"], d["message"], d.get("sourceId"))))
        n = net
        print(f"{a.input}: {len(n['processes'])} processes, {len(n['places'])} products, "
              f"{len(n['resources'])} resources")
        return 1 if any(d["severity"] == "error" for d in net["diagnostics"]) else 0
    if a.flow_cmd == "net":
        text = json.dumps(net, indent=2, ensure_ascii=False) + "\n"
        if a.output:
            a.output.write_text(text, encoding="utf-8")
        else:
            sys.stdout.write(text)
        return 0
    if not net["processes"]:
        print(f"{a.input}: no processes (elements with a role derived from the AutomationML base role Process)",
              file=sys.stderr)
        return 1
    result = sim.simulate(net, until=a.until)
    if a.trace:
        a.trace.write_text(json.dumps({"net": net, "result": result}, indent=1, ensure_ascii=False) + "\n",
                           encoding="utf-8")
    if a.json:
        print(json.dumps(result, indent=1))
    else:
        print(sim.summary(net, result))
    return 0
