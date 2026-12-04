"""diagram: the model behind the editor's AML Diagram view, and the edits it makes."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from .common import add_lib_option, model_command


def add_parsers(sub) -> None:
    d = sub.add_parser("diagram", help="the diagram model of a file as JSON, or apply one diagram edit (for editors)",
                       description="Without --edit: prints the elements, interfaces, links, system unit classes "
                                   "and the library classes that can be picked, as JSON. With --edit OP_JSON: "
                                   "applies one operation of the diagram view to the AMLT text and prints "
                                   '{"text": ..., "notes": [...]}. Role classes, interface classes and attribute '
                                   "types are picked from libraries, never created.")
    d.add_argument("input", type=Path)
    d.add_argument("--stdin", action="store_true", help="read the text of INPUT from stdin")
    d.add_argument("--edit", metavar="OP_JSON", help='one operation, for example {"op": "addElement", '
                   '"parent": "Plant/Cell", "cls": "DeviceLib/Motor"}')
    add_lib_option(d)
    d.set_defaults(func=diagram_cmd)


@model_command
def diagram_cmd(a, libs, read, entry) -> int:
    from ..amlt import diagram
    from ..amlt.notation import _norm

    if read is None:  # CAEX XML: shown, not edited
        if a.edit:
            print("error: the diagram edits AMLT text; open the file as text (AMLT) first", file=sys.stderr)
            return 1
        from ..container import read_model

        src = sys.stdin.read() if a.stdin else read_model(a.input).decode("utf-8-sig")
        print(json.dumps(diagram.model(src, libs, a.input, xml=True), ensure_ascii=False))
        return 0
    is_entry = _norm(entry) == _norm(a.input)
    src = read(entry)
    if a.edit:
        if not is_entry:
            print(f"error: this file is a part of {entry.name}; open that file in the diagram to edit",
                  file=sys.stderr)
            return 1
        try:
            res = diagram.edit(src, json.loads(a.edit), libs, path=entry, read=read)
        except (ValueError, KeyError) as e:
            print(f"error: {e}", file=sys.stderr)
            return 1
        print(json.dumps(res, ensure_ascii=False))
        return 0
    m = diagram.model(src, libs, path=entry, read=read, editable=is_entry)
    print(json.dumps(m, ensure_ascii=False))
    return 0
