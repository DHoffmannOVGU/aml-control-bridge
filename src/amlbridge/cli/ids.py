"""ids: keep element IDs stable when AMLT text is renamed, moved or merged."""

from __future__ import annotations

import sys
from pathlib import Path

from .common import add_lib_option, model_command, pos, shown


def add_parsers(sub) -> None:
    ids = sub.add_parser("ids", help="keep element IDs stable when AMLT text is renamed, moved or merged",
                         description="check: report ids entries that lost their element and new elements whose "
                                     "ID is not pinned yet. sync: re-attach entries of renamed or moved elements, "
                                     "resolve merge conflicts in the ids table, pin new IDs; what is unclear is "
                                     "reported, never guessed. rename: rename an element as a refactoring. "
                                     "at: the element whose name is at an offset (for editors).")
    ids.add_argument("action", choices=["check", "sync", "rename", "at", "names"])
    ids.add_argument("input", type=Path)
    ids.add_argument("args", nargs="*", help="rename: [PATH] NEW_NAME (PATH may be omitted with --at)")
    ids.add_argument("--at", type=int, help="offset (UTF-16 code units, as editors count) inside an element name")
    ids.add_argument("--drop-deleted", action="store_true",
                     help="sync: also remove entries whose element is gone and has no candidate")
    ids.add_argument("--previous", type=Path, help="sync/check: an earlier version of the file (for example the last "
                     "saved one), to catch names typed over by hand: two elements that swapped names would swap IDs")
    ids.add_argument("--since", metavar="REV", help="sync/check: like --previous, with the file as it is in this git "
                     "revision (for example HEAD)")
    ids.add_argument("--fix-swaps", action="store_true", help="sync: give swapped IDs back to their elements")
    ids.add_argument("--stdin", action="store_true", help="read the text from stdin (INPUT still names the file)")
    ids.add_argument("--json", action="store_true", help="print the result as JSON line edits instead of writing")
    add_lib_option(ids)
    ids.set_defaults(func=ids_cmd)


@model_command
def ids_cmd(a, libs, _read, _entry) -> int:
    import json

    from ..amlt import ids, project

    over = {a.input: a.stdin_text} if a.stdin else {}
    read = project.Reader(over)
    entry = project.entry_of(a.input, read)
    src = read(a.input)              # the text of the file the offsets refer to
    esrc = read(entry)               # the entry of the project (holds the ids table)
    at = ids.utf16_to_index(src, a.at) if a.at is not None else None
    try:
        if a.action == "at":
            p = ids._load(esrc, libs, entry, read)
            e = ids.entry_at(p, at, a.input) if at is not None else None
            if e is None or e.node.tag not in ids.RENAMABLE:
                print(json.dumps({"path": None}) if a.json else "no renamable element name here")
                return 1
            s0, s1 = e.node.name_span
            info = {"path": ids.fmt_key(e.segs, e.ifaces), "name": e.node.get("Name"),
                    "start": pos(src, s0), "end": pos(src, s1)}
            print(json.dumps(info) if a.json else info["path"])
            return 0
        if a.action == "names":
            # names typed over since --previous: editors flag them while typing
            if a.previous is None:
                print("usage: amlbridge ids names FILE --previous OLD [--stdin --json]", file=sys.stderr)
                return 2
            cur = ids._load(esrc, libs, entry, read)
            pread = project.Reader({**over, a.input: a.previous.read_text(encoding="utf-8-sig")})
            prev = ids._load(pread(entry), libs, entry, pread)
            here = None if project._norm(a.input) == project._norm(entry) else project._norm(a.input)
            found = [{"path": ids.fmt_key(e.segs, e.ifaces), "old": old, "new": e.node.get("Name"),
                      "start": pos(src, e.node.name_span[0]), "end": pos(src, e.node.name_span[1])}
                     for e, old in ids.typed_names(prev, cur)
                     if (getattr(e.node, "file", None) and project._norm(e.node.file)) == here]
            if a.json:
                print(json.dumps({"renames": found}))
            else:
                for f in found:
                    print(f"{a.input}:{f['start']['line'] + 1}: {f['old']} -> {f['new']} (typed over)")
            return 0
        if a.action == "rename":
            if at is not None and len(a.args) == 1:
                target, new = at, a.args[0]
            elif len(a.args) == 2:
                target, new = a.args
            else:
                print("usage: amlbridge ids rename FILE PATH NEW_NAME   (or --at OFFSET NEW_NAME)", file=sys.stderr)
                return 2
            res = ids.rename(esrc, target, new, libs, entry, read, file=a.input)
        else:
            prev = None
            if a.previous is not None:
                prev = a.previous.read_text(encoding="utf-8-sig")
            elif a.since:
                import subprocess

                f = a.input.resolve()
                r = subprocess.run(["git", "show", f"{a.since}:./{f.name}"], cwd=f.parent, capture_output=True,
                                   text=True, encoding="utf-8")
                if r.returncode != 0:
                    print(f"{a.input}: error: git show {a.since}: {r.stderr.strip()}", file=sys.stderr)
                    return 1
                prev = r.stdout
            if prev is not None:
                prev = {a.input: prev}  # the earlier version of the file that was given
            if a.action == "sync":
                res = ids.sync(esrc, libs, drop_deleted=a.drop_deleted, previous=prev, fix_swaps=a.fix_swaps,
                               path=entry, read=read)
            else:
                res = ids.check(esrc, libs, previous=prev, path=entry, read=read)
    except ValueError as e:  # includes AmltError
        from ..amlt import AmltError

        msg = str(e)
        if isinstance(e, AmltError):
            msg = f"{shown(e.file, entry, a.input)}:{e.line}:{e.col}: {e.msg}"
        if a.json:
            print(json.dumps({"changed": False, "edits": [], "notes": [], "error": msg}))
        else:
            print(f"{a.input}: error: {msg}" if not isinstance(e, AmltError) else f"{msg}", file=sys.stderr)
        return 1
    # new texts by file; the input file is answered as edits to the text it was given
    new = {project._norm(f): t for f, t in res.files.items()}
    if res.text != esrc:
        new[project._norm(entry)] = res.text
    me = project._norm(a.input)
    mine = new.pop(me, src)
    if a.json:
        print(json.dumps({"changed": mine != src or bool(new), "edits": ids.line_edits(src, mine), "notes": res.notes,
                          "others": [{"file": str(f), "edits": ids.line_edits(read(f), t)} for f, t in new.items()],
                          "problems": [{"line": ln, "message": m, "file": str(res.problem_files.get(i) or entry)}
                                       for i, (ln, m) in enumerate(res.problems)],
                          "warnings": [{"line": ln, "message": m} for ln, m in res.warnings], "swaps": res.swaps}))
    else:
        if a.action != "check":
            if mine != src:
                if a.stdin:
                    sys.stdout.write(mine)
                else:
                    a.input.write_text(mine, encoding="utf-8", newline="\n")
            for f, t in new.items():
                f.write_text(t, encoding="utf-8", newline="\n")
        for n in res.notes:
            print(f"{entry}: {n}", file=sys.stderr)
        for i, (ln, m) in enumerate(res.problems):
            print(f"{shown(res.problem_files.get(i), entry, a.input)}:{ln}:1: error: {m}", file=sys.stderr)
        for ln, m in res.warnings:
            print(f"{entry}:{ln}:1: warning: {m}", file=sys.stderr)
        if a.action == "check" and not res.notes and not res.problems:
            print(f"{a.input}: ids ok", file=sys.stderr)
    return 1 if res.problems or (a.action == "check" and res.notes) else 0
