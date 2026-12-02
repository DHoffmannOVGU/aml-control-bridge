"""amlbridge command line: the domain-neutral core plus the commands of installed packs.

Core:
    amlbridge text FILE.aml [-o FILE.amlt]          CAEX XML -> AMLT text notation
    amlbridge xml FILE.amlt [-o FILE.aml]           AMLT text notation -> CAEX XML
    amlbridge roundtrip FILE.aml                     check that XML -> text -> XML loses nothing
    amlbridge check FILE.amlt [--lib DIR_OR_FILE]    strict type check ("typed AML"), formulas, requirements
    amlbridge calc FILE.amlt                         every formula with its result, every requirement
    amlbridge libs [NAME]                            installed libraries / classes of one library
    amlbridge ids check|sync FILE.amlt               keep element IDs stable through renames and moves
    amlbridge ids rename FILE.amlt PATH NEW_NAME     rename an element; its ID and the IDs below stay
    amlbridge split FILE.amlt PATH [--to FILE]       move the body of an element into a file of its own
    amlbridge join FILE.amlt PATH                    write a part file back into the file that includes it
    amlbridge files FILE.amlt                        the files of a multi-file project
    amlbridge packs                                  installed domain packs

Packs add their own commands; the control pack (amlbridge-control) adds
``validate``, ``plan`` and ``generate``. See ``amlbridge.packs``.

Every command that reads an .aml file also reads .amlt. A model can be split into
several .amlt files (``element X from "x.amlt"``); every command accepts any file of
such a project and works on the whole project.
Exit codes: 0 ok, 1 errors in the input, 2 usage error.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__
from . import packs as packsmod


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="amlbridge", description="AutomationML as code: text notation, typed checking and domain packs.")
    ap.add_argument("--version", action="version", version=f"amlbridge {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)

    t = sub.add_parser("text", help="convert CAEX XML (.aml) to the AMLT text notation")
    t.add_argument("input", type=Path)
    t.add_argument("-o", "--output", type=Path, help="output file (default: stdout). If it is the entry of a "
                   "multi-file project, the project is written back into the same files")
    t.add_argument("--flat", action="store_true", help="write one file even if the output is a multi-file project")
    x = sub.add_parser("xml", help="convert AMLT text notation (.amlt) to CAEX XML")
    x.add_argument("input", type=Path)
    x.add_argument("-o", "--output", type=Path, help="output file (default: stdout)")
    x.add_argument("--check", action="store_true", help="only check the syntax, references and formulas")
    x.add_argument("--no-calc", action="store_true", help="with --check: leave formulas out of the check "
                   "(editors show them with 'calc')")
    x.add_argument("--no-pin", action="store_true",
                   help="do not write the IDs of new elements into the ids table of the input (see 'ids sync')")
    r = sub.add_parser("roundtrip", help="check that .aml -> .amlt -> .aml is lossless (for an .amlt project: "
                       "that text -> XML -> text gives the same files)")
    r.add_argument("input", type=Path)

    c = sub.add_parser("check", help="strict type check of an .aml or .amlt file")
    c.add_argument("input", type=Path)
    ca = sub.add_parser("calc", help="work out the formulas of a model and check its requirements",
                        description="Shows every formula with its result (per instance for formulas of a class) "
                                    "and every requirement with whether it holds.")
    ca.add_argument("input", type=Path)
    ca.add_argument("--stdin", action="store_true", help="read the text of INPUT from stdin")
    ca.add_argument("--json", action="store_true", help="print the results as JSON (for editors)")
    lb = sub.add_parser("libs", help="list the installed libraries, or the classes of one library")
    lb.add_argument("name", nargs="?")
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
    for cmd in (t, x, r, c, ca, lb, ids, sp, jn, fl, loc):
        cmd.add_argument("--lib", action="append", default=[], type=Path,
                         help="extra library file or folder (.aml/.amlt). The standard libraries and the libraries "
                              "of installed packs are built in; a 'libs' folder next to the input is used automatically")
        cmd.set_defaults(func=_text_cmd)
    pk = sub.add_parser("packs", help="list the installed domain packs")
    pk.set_defaults(func=_packs_cmd)

    # Packs add their commands next to the core ones; argparse refuses a duplicate name.
    for pack in packsmod.installed():
        if pack.add_commands is not None:
            pack.add_commands(sub)

    a = ap.parse_args(argv)
    return a.func(a)


def _packs_cmd(a) -> int:
    packs = packsmod.installed()
    if not packs:
        print("no packs installed (the core alone: text, xml, roundtrip, check, libs)")
    for p in packs:
        print(f"{p.name} {p.version}  {p.title}")
    return 0


def _project_input(a):
    """For an .amlt input: (reader, entry file of its project); else (None, input)."""
    from .amlt import project

    inp = getattr(a, "input", None)
    if inp is None or inp.suffix.lower() != ".amlt" or (a.cmd == "text"):
        return None, inp
    if getattr(a, "stdin", False) and not hasattr(a, "stdin_text"):
        a.stdin_text = sys.stdin.read()
    over = {inp: a.stdin_text} if getattr(a, "stdin", False) else {}
    read = project.Reader(over)
    return read, project.entry_of(inp, read)


def _text_cmd(a) -> int:
    from .amlt import AmltError, XmlError, check, differences, installed, parse_text, parse_xml, to_text, to_xml
    from .amlt import project

    entry = getattr(a, "input", None)
    try:
        read, entry = _project_input(a)
        try:
            libs = installed(entry, getattr(a, "lib", []))
        except ValueError as e:
            print(f"error: {e}", file=sys.stderr)
            return 1
        if a.cmd == "libs":
            if not a.name:
                for name in sorted(libs.libs):
                    n = sum(1 for p in libs.classes if p.startswith(name + "/"))
                    print(f"{name}  ({n} classes, {libs.libs[name]})")
                return 0
            lib = libs.library(a.name)
            if lib is None:
                print(f"error: library '{a.name}' is not installed", file=sys.stderr)
                return 1
            print(f"{lib}  ({libs.libs[lib]})")
            for path, c in libs.classes.items():
                if path.startswith(lib + "/"):
                    depth = path.count("/")
                    print(f"{'  ' * depth}{path.rsplit('/', 1)[-1]}  ({c.kind})")
            return 0
        if a.cmd in ("split", "join", "files", "locate"):
            return _project_cmd(a, libs, read, entry)
        if a.cmd == "calc":
            return _calc_cmd(a, libs, read, entry)
        if a.cmd == "check":
            if read is not None:
                doc = parse_text(read(entry), libs, path=entry, read=read)
            else:
                doc = parse_xml(a.input.read_bytes())
            findings = check(doc, libs)
            for f in findings:
                print(f"{_shown(f.file, entry, a.input)}:{f.line}: {f.severity}: {f.code}: {f.message}")
            n_err = sum(1 for f in findings if f.severity == "error")
            print(f"{a.input}: {n_err} error(s), {len(findings) - n_err} warning(s), "
                  f"{len(libs.libs)} libraries installed")
            return 1 if n_err else 0
        if a.cmd == "text":
            xml = a.input.read_bytes()
            if a.output and a.output.suffix.lower() == ".amlt" and a.output.exists() and not a.flat:
                out_entry = project.entry_of(a.output)
                try:
                    old = project.load(out_entry, installed(out_entry, a.lib), lenient_ids=True)
                except (AmltError, OSError, ValueError):
                    old = None
                lay = project.layout(old) if old is not None else {}
                if lay:
                    # write the project back into its files: same split, fresh content
                    texts = project.to_project(xml, libs, lay, out_entry.name)
                    for f in project.write_files(out_entry.parent, texts):
                        print(f"wrote {f}", file=sys.stderr)
                    stale = set(map(str, project.files(old))) - {str(out_entry.parent / r) for r in texts}
                    for f in sorted(stale):
                        print(f"{f}: no longer part of the project (its element is gone); not deleted", file=sys.stderr)
                    return 0
            out = to_text(xml, libs)
            if a.output:
                a.output.write_text(out, encoding="utf-8", newline="\n")
            else:
                sys.stdout.write(out)
            return 0
        if a.cmd == "ids":
            return _ids_cmd(a, libs)
        if a.cmd == "xml":
            read = read or project.Reader()
            src = read(entry)
            data = to_xml(src, libs, path=entry, read=read, calc=not (a.check and a.no_calc))
            if a.check:
                print(f"{a.input}: ok")
                return 0
            if a.output:
                a.output.write_bytes(data)
            else:
                sys.stdout.buffer.write(data)
            if not a.no_pin and a.input.suffix.lower() == ".amlt":
                # IDs derived from a path must not change when the element is renamed later:
                # once they have left the file as XML, they are pinned in its ids table.
                from .amlt.ids import sync

                res = sync(src, libs, path=entry, read=read)
                if (res.text != src or res.files) and not res.problems:
                    entry.write_text(res.text, encoding="utf-8", newline="\n")
                    for f, t in res.files.items():
                        f.write_text(t, encoding="utf-8", newline="\n")
                    for n in res.notes:
                        print(f"{entry}: {n}", file=sys.stderr)
            return 0
        if read is not None:  # roundtrip of an .amlt project: text -> XML -> text
            p = project.load(entry, libs, read)
            data = to_xml(read(entry), libs, path=entry, read=read)
            texts = project.to_project(data, libs, project.layout(p), entry.name)
            again = to_xml(texts[entry.name], libs, path=entry, read=project.Reader(
                {str(entry.parent / rel): t for rel, t in texts.items()}))
            diffs = differences(parse_xml(data), parse_xml(again))
            for d in diffs:
                print(f"difference: {d}")
            if diffs:
                return 1
            layout = [rel for rel, t in texts.items() if not (entry.parent / rel).exists()
                      or read(entry.parent / rel) != t]
            n = len(texts)
            if layout:
                print(f"{_shown(None, entry, a.input)}: lossless round trip over {n} file(s); 'amlbridge text' would lay out "
                      f"{len(layout)} of them differently: {', '.join(layout)}")
            else:
                print(f"{_shown(None, entry, a.input)}: lossless round trip, {n} file(s) byte-identical")
            return 0
        xml = a.input.read_bytes()
        back = to_xml(to_text(xml, libs), libs)
        diffs = differences(parse_xml(xml), parse_xml(back))
        for d in diffs:
            print(f"difference: {d}")
        if not diffs:
            kind = "byte-identical" if back == xml else "same content (layout differs)"
            print(f"{a.input}: lossless round trip, {kind}")
        return 1 if diffs else 0
    except AmltError as e:
        # file:line:col: message, the format editors and CI understand
        print(f"{_shown(e.file, entry, a.input)}:{e.line}:{e.col}: error: {e.msg}", file=sys.stderr)
        return 1
    except XmlError as e:
        print(f"{a.input}: error: {e}", file=sys.stderr)
        return 1


def _shown(file, entry, given) -> str:
    """The file to name in a message: a part file as given relative to where the user is."""
    import os

    if file is None:
        if given is not None and not Path(given).is_absolute():
            return str(given)  # as the user typed it
        return str(entry if entry is not None else given)
    try:
        return os.path.relpath(str(file))
    except ValueError:
        return str(file)


def _project_cmd(a, libs, read, entry) -> int:
    import json

    from .amlt import ids, project

    if read is None:
        print(f"{a.input}: error: '{a.cmd}' works on .amlt files", file=sys.stderr)
        return 2
    try:
        if a.cmd == "files":
            p = project.load(entry, libs, read, lenient_ids=True)
            fs = project.files(p)
            print(json.dumps({"entry": str(entry), "files": [str(f) for f in fs]}) if a.json
                  else "\n".join(_shown(f, entry, a.input) for f in fs))
            return 0
        if a.cmd == "locate":
            p = project.load(entry, libs, read, lenient_ids=True)
            e = ids.find_entry(p, a.path)
            f = getattr(e.node, "file", None) or entry
            s0 = getattr(e.node, "name_span", (0, 0))[0]
            info = {"file": str(f), "path": ids.fmt_key(e.segs, e.ifaces), **_pos(read(f), s0)}
            print(json.dumps(info) if a.json else f"{_shown(f, entry, a.input)}:{info['line'] + 1}")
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


def _ids_cmd(a, libs) -> int:
    import json

    from .amlt import ids, project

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
                    "start": _pos(src, s0), "end": _pos(src, s1)}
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
                      "start": _pos(src, e.node.name_span[0]), "end": _pos(src, e.node.name_span[1])}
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
        from .amlt import AmltError

        msg = str(e)
        if isinstance(e, AmltError):
            msg = f"{_shown(e.file, entry, a.input)}:{e.line}:{e.col}: {e.msg}"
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
            print(f"{_shown(res.problem_files.get(i), entry, a.input)}:{ln}:1: error: {m}", file=sys.stderr)
        for ln, m in res.warnings:
            print(f"{entry}:{ln}:1: warning: {m}", file=sys.stderr)
        if a.action == "check" and not res.notes and not res.problems:
            print(f"{a.input}: ids ok", file=sys.stderr)
    return 1 if res.problems or (a.action == "check" and res.notes) else 0


def _calc_cmd(a, libs, read, entry) -> int:
    """amlbridge calc: every formula with its result, every requirement with its outcome."""
    import json

    from .amlt import calc as calcmod, parse_xml
    from .amlt.check import calc_code
    from .amlt.notation import _Parser, _norm, calc_location

    if read is not None:
        p = _Parser(read(entry), libs, path=_norm(entry), read=read)
        doc = p.document()
        res = p.calc
        srcs = {}

        def src_of(f):
            key = str(f) if f is not None else None
            if key not in srcs:
                srcs[key] = read(entry if f is None else f)
            return srcs[key]
    else:
        doc = parse_xml(a.input.read_bytes())
        res = calcmod.evaluate(doc.root, write=False)
        src_of = None
    parent = {}

    def walk(n):
        for c in n.children:
            if hasattr(c, "tag"):
                parent[id(c)] = n
                walk(c)

    walk(doc.root)

    def path(n):
        segs = []
        while n is not None and n.tag != "CAEXFile":
            if n.get("Name") is not None:
                segs.append(n.get("Name"))
            n = parent.get(id(n))
        return "/".join(reversed(segs))

    def anchor(n):
        """The nearest element above n that is written in the text (for copies of a class)."""
        while n is not None and (getattr(n, "name_span", None) is None or getattr(n, "copied", False)):
            n = parent.get(id(n))
        return n

    out = []
    for it in res.items:
        if it.kind == "constraint" and not it.error:
            pass
        file, line, col = calc_location(it)
        owner = it.owner
        rec = {"kind": it.kind, "path": path(owner) if owner is not None else "", "attribute": it.node.get("Name"),
               "text": it.text, "value": it.shown if it.kind == "formula" else (
                   None if isinstance(it.value, calcmod.Missing) else bool(it.value)),
               "error": it.error, "severity": it.severity if it.error else "info",
               "code": calc_code(it) if it.error else None, "file": str(file) if file is not None else str(entry),
               "line": line, "instance": bool(getattr(it.node, "copied", False)),
               "why": it.value.why if isinstance(it.value, calcmod.Missing) and not it.error else None}
        if src_of is not None:
            src = None
            n = it.node
            span = getattr(n, "formula_span", None)
            if it.kind == "formula" and span and not getattr(n, "copied", False):
                src = src_of(getattr(n, "formula_file", None))
                rec["start"], rec["end"] = _pos(src, span[0]), _pos(src, span[1])
            elif it.kind == "formula" and getattr(n, "copied", False):
                el = anchor(owner)
                if el is not None:
                    f = getattr(el, "file", None)
                    src = src_of(f)
                    rec["file"] = str(f) if f is not None else str(entry)
                    s0, s1 = el.name_span
                    eol = src.find("\n", s1)
                    eol = len(src) if eol < 0 else eol
                    rec["start"], rec["end"], rec["eol"] = _pos(src, s0), _pos(src, s1), _pos(src, eol)
                    rec["line"] = rec["start"]["line"] + 1
            elif it.kind in ("require", "constraint") and it.constraint is not None and it.constraint.line:
                f = getattr(it.constraint, "file", None)
                src = src_of(f)
                ls = 0
                for _ in range(it.constraint.line - 1):
                    ls = src.find("\n", ls) + 1
                le = src.find("\n", ls)
                le = len(src) if le < 0 else le
                lead = len(src[ls:le]) - len(src[ls:le].lstrip())
                rec["start"], rec["end"] = _pos(src, ls + lead), _pos(src, le)
        out.append(rec)
    n_err = sum(1 for r in out if r["error"] and r["severity"] == "error")
    if a.json:
        print(json.dumps({"items": out, "errors": n_err}))
        return 1 if n_err else 0
    for r in out:
        where = f"{_shown(r['file'] if r['file'] != str(entry) else None, entry, a.input)}:{r['line']}"
        name = f"{r['path']}.{r['attribute']}" if r["path"] else r["attribute"]
        if r["kind"] == "formula":
            tail = f"error: {r['error']}" if r["error"] else r["value"]
            if r.get("why"):
                tail += f" ({r['why']})"
            print(f"{where}: {name} = {r['text']}  ->  {tail}" + ("   (from its class)" if r["instance"] else ""))
        elif r["kind"] == "stale":
            print(f"{where}: warning: {r['error']}")
        else:
            state = "error: " + r["error"] if r["error"] else ("holds" if r["value"] else "not checked (no value)")
            print(f"{where}: require {r['text']}  ->  {state}")
    nf = sum(1 for r in out if r["kind"] == "formula")
    nr = sum(1 for r in out if r["kind"] in ("require", "constraint"))
    print(f"{a.input}: {nf} formula(s), {nr} requirement(s), {n_err} error(s)")
    return 1 if n_err else 0


def _pos(src: str, i: int) -> dict:
    """0-based line and UTF-16 column, as editors count."""
    ls = src.rfind("\n", 0, i) + 1
    return {"line": src.count("\n", 0, i), "character": len(src[ls:i].encode("utf-16-le")) // 2}


if __name__ == "__main__":
    sys.exit(main())
