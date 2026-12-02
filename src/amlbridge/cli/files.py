"""split, join, files and locate: working with a model written in several .amlt files."""

from __future__ import annotations

import sys
from pathlib import Path

from .common import add_lib_option, model_command, pos, shown


def add_parsers(sub) -> None:
    sp = sub.add_parser("split", help="move the body of an element, hierarchy, class or library into a file of its own")
    sp.add_argument("input", type=Path)
    sp.add_argument("path", nargs="?", help="the element, by path or a unique end of it ('SortingStation/Conveyor')")
    sp.add_argument("--to", help="the new file, relative to the file that holds the element "
                                 "(default: the element name in kebab case)")
    jn = sub.add_parser("join", help="write the body of a part file back into the file that includes it")
    jn.add_argument("input", type=Path)
    jn.add_argument("path", nargs="?")
    fl = sub.add_parser("files", help="list the files of the project an .amlt file belongs to")
    fl.add_argument("input", type=Path)
    loc = sub.add_parser("locate", help="where an element is written (file, line, column), for editors")
    loc.add_argument("input", type=Path)
    loc.add_argument("path")
    for cmd in (sp, jn):
        cmd.add_argument("--at", type=int, help="instead of PATH: the element whose head is on the line of this "
                                                "offset in INPUT (UTF-16 code units, as editors count)")
    for cmd in (sp, jn, fl, loc):
        cmd.add_argument("--stdin", action="store_true", help="read the text of INPUT from stdin")
        cmd.add_argument("--json", action="store_true", help="print the result as JSON instead of writing")
        add_lib_option(cmd)
        cmd.set_defaults(func=project_cmd)


@model_command
def project_cmd(a, libs, read, entry) -> int:
    import json

    from ..amlt import ids, project

    if read is None:
        print(f"{a.input}: error: '{a.cmd}' works on .amlt files", file=sys.stderr)
        return 2
    try:
        if a.cmd == "files":
            p = project.load(entry, libs, read, lenient_ids=True)
            fs = project.files(p)
            print(json.dumps({"entry": str(entry), "files": [str(f) for f in fs]}) if a.json
                  else "\n".join(shown(f, entry, a.input) for f in fs))
            return 0
        if a.cmd == "locate":
            p = project.load(entry, libs, read, lenient_ids=True)
            e = ids.find_entry(p, a.path)
            f = getattr(e.node, "file", None) or entry
            s0 = getattr(e.node, "name_span", (0, 0))[0]
            info = {"file": str(f), "path": ids.fmt_key(e.segs, e.ifaces), **pos(read(f), s0)}
            print(json.dumps(info) if a.json else f"{shown(f, entry, a.input)}:{info['line'] + 1}")
            return 0
        target = a.path
        if getattr(a, "at", None) is not None:
            src = read(a.input)
            at = ids.utf16_to_index(src, a.at)
            p = project.load(entry, libs, read, lenient_ids=True)
            e = project.head_at(p, a.input, src, at)
            if e is None:
                raise ValueError("put the cursor on the line of an element, hierarchy, class or library")
            target = ids.fmt_key(e.segs, e.ifaces)
        if not target:
            print(f"usage: amlbridge {a.cmd} FILE PATH   (or --at OFFSET)", file=sys.stderr)
            return 2
        if a.cmd == "split":
            ch = project.split(entry, target, a.to, libs, read)
        else:
            ch = project.join(entry, target, libs, read)
    except ValueError as e:
        if a.json:
            print(json.dumps({"error": str(e)}))
        else:
            print(f"{a.input}: error: {e}", file=sys.stderr)
        return 1
    if a.json:
        print(json.dumps({"files": [{"file": str(f), "text": t, "new": f in ch.created} for f, t in ch.texts.items()],
                          "deleted": [str(f) for f in ch.deleted], "notes": ch.notes}))
        return 0
    ch.apply()
    for n in ch.notes:
        print(f"{entry}: {n}", file=sys.stderr)
    return 0
