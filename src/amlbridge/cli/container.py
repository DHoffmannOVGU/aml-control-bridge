"""amlx: what is inside an AutomationML container (.amlx), and unpacking it.

Every other command reads an .amlx like an .aml file (its root document), and
``amlbridge xml FILE.amlt -o FILE.amlx`` writes the root document back into the
container, keeping all its other parts.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path


def add_parsers(sub) -> None:
    c = sub.add_parser("amlx", help="list the parts of an AutomationML container (.amlx), or unpack it",
                       description="Lists the root CAEX document and the other parts (libraries, COLLADA, "
                                   "PLCopen XML, documents) of an .amlx container. Other commands read an .amlx "
                                   "like an .aml file: they work on its root document, and the other CAEX "
                                   "documents in it are available as libraries.")
    c.add_argument("input", type=Path)
    c.add_argument("--json", action="store_true", help="print the parts as JSON")
    c.add_argument("--extract", type=Path, metavar="DIR", help="unpack every part into DIR")
    c.set_defaults(func=amlx_cmd)


def amlx_cmd(a) -> int:
    from ..container import ContainerError, extract, open_container

    try:
        c = open_container(a.input)
        if a.extract:
            files = extract(a.input, a.extract)
            print(f"{a.input}: {len(files)} part(s) unpacked into {a.extract}", file=sys.stderr)
            return 0
    except FileNotFoundError:
        print(f"{a.input}: error: file not found", file=sys.stderr)
        return 1
    except ContainerError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    if a.json:
        print(json.dumps({"root": c.root, "parts": [
            {"name": p.name, "size": p.size, "compressed": p.compressed, "kind": p.kind,
             "root": p.name == c.root} for p in c.parts]}, ensure_ascii=False))
        return 0
    print(f"{a.input}: root document {c.root}")
    for p in c.parts:
        if p.name.endswith(".rels") or p.name == "[Content_Types].xml":
            continue
        kind = "root document" if p.name == c.root else (p.kind or "part")
        print(f"  {p.name}  {p.size} bytes  ({kind})")
    return 0
