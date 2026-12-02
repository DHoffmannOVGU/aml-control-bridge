"""amlbridge command line: the domain-neutral core plus the commands of installed packs.

Core:
    amlbridge text FILE.aml [-o FILE.amlt]          CAEX XML -> AMLT text notation
    amlbridge xml FILE.amlt [-o FILE.aml]           AMLT text notation -> CAEX XML
    amlbridge roundtrip FILE.aml                     check that XML -> text -> XML loses nothing
    amlbridge check FILE.amlt [--lib DIR_OR_FILE]    strict type check ("typed AML")
    amlbridge libs [NAME]                            installed libraries / classes of one library
    amlbridge ids check|sync FILE.amlt               keep element IDs stable through renames and moves
    amlbridge ids rename FILE.amlt PATH NEW_NAME     rename an element; its ID and the IDs below stay
    amlbridge packs                                  installed domain packs

Packs add their own commands; the control pack (amlbridge-control) adds
``validate``, ``plan`` and ``generate``. See ``amlbridge.packs``.

Every command that reads an .aml file also reads .amlt.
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
    t.add_argument("-o", "--output", type=Path, help="output file (default: stdout)")
    x = sub.add_parser("xml", help="convert AMLT text notation (.amlt) to CAEX XML")
    x.add_argument("input", type=Path)
    x.add_argument("-o", "--output", type=Path, help="output file (default: stdout)")
    x.add_argument("--check", action="store_true", help="only check the syntax and references")
    x.add_argument("--no-pin", action="store_true",
                   help="do not write the IDs of new elements into the ids table of the input (see 'ids sync')")
    r = sub.add_parser("roundtrip", help="check that .aml -> .amlt -> .aml is lossless")
    r.add_argument("input", type=Path)

    c = sub.add_parser("check", help="strict type check of an .aml or .amlt file")
    c.add_argument("input", type=Path)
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
    for cmd in (t, x, r, c, lb, ids):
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


def _text_cmd(a) -> int:
    from .amlt import AmltError, XmlError, check, differences, installed, parse_text, parse_xml, to_text, to_xml

    try:
        try:
            libs = installed(getattr(a, "input", None), getattr(a, "lib", []))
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
        if a.cmd == "check":
            if a.input.suffix.lower() == ".amlt":
                doc = parse_text(a.input.read_text(encoding="utf-8-sig"), libs)
            else:
                doc = parse_xml(a.input.read_bytes())
            findings = check(doc, libs)
            for f in findings:
                print(f"{a.input}:{f.line}: {f.severity}: {f.code}: {f.message}")
            n_err = sum(1 for f in findings if f.severity == "error")
            print(f"{a.input}: {n_err} error(s), {len(findings) - n_err} warning(s), "
                  f"{len(libs.libs)} libraries installed")
            return 1 if n_err else 0
        if a.cmd == "text":
            out = to_text(a.input.read_bytes(), libs)
            if a.output:
                a.output.write_text(out, encoding="utf-8", newline="\n")
            else:
                sys.stdout.write(out)
            return 0
        if a.cmd == "ids":
            return _ids_cmd(a, libs)
        if a.cmd == "xml":
            src = a.input.read_text(encoding="utf-8-sig")
            data = to_xml(src, libs)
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

                res = sync(src, libs)
                if res.text != src and not res.problems:
                    a.input.write_text(res.text, encoding="utf-8", newline="\n")
                    for n in res.notes:
                        print(f"{a.input}: {n}", file=sys.stderr)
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
        print(f"{a.input}:{e.line}:{e.col}: error: {e.msg}", file=sys.stderr)
        return 1
    except XmlError as e:
        print(f"{a.input}: error: {e}", file=sys.stderr)
        return 1


def _ids_cmd(a, libs) -> int:
    import json

    from .amlt import ids

    src = sys.stdin.read() if a.stdin else a.input.read_text(encoding="utf-8-sig")
    at = ids.utf16_to_index(src, a.at) if a.at is not None else None
    try:
        if a.action == "at":
            p = ids._load(src, libs)
            e = ids.entry_at(p, at) if at is not None else None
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
            cur, prev = ids._load(src, libs), ids._load(a.previous.read_text(encoding="utf-8-sig"), libs)
            found = [{"path": ids.fmt_key(e.segs, e.ifaces), "old": old, "new": e.node.get("Name"),
                      "start": _pos(src, e.node.name_span[0]), "end": _pos(src, e.node.name_span[1])}
                     for e, old in ids.typed_names(prev, cur)]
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
            res = ids.rename(src, target, new, libs)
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
            if a.action == "sync":
                res = ids.sync(src, libs, drop_deleted=a.drop_deleted, previous=prev, fix_swaps=a.fix_swaps)
            else:
                res = ids.check(src, libs, previous=prev)
    except ValueError as e:  # includes AmltError
        if a.json:
            print(json.dumps({"changed": False, "edits": [], "notes": [], "error": str(e)}))
        else:
            print(f"{a.input}: error: {e}", file=sys.stderr)
        return 1
    if a.json:
        print(json.dumps({"changed": res.text != src, "edits": ids.line_edits(src, res.text), "notes": res.notes,
                          "problems": [{"line": ln, "message": m} for ln, m in res.problems],
                          "warnings": [{"line": ln, "message": m} for ln, m in res.warnings], "swaps": res.swaps}))
    else:
        if res.text != src and a.action != "check":
            if a.stdin:
                sys.stdout.write(res.text)
            else:
                a.input.write_text(res.text, encoding="utf-8", newline="\n")
        for n in res.notes:
            print(f"{a.input}: {n}", file=sys.stderr)
        for ln, m in res.problems:
            print(f"{a.input}:{ln}:1: error: {m}", file=sys.stderr)
        for ln, m in res.warnings:
            print(f"{a.input}:{ln}:1: warning: {m}", file=sys.stderr)
        if a.action == "check" and not res.notes and not res.problems:
            print(f"{a.input}: ids ok", file=sys.stderr)
    return 1 if res.problems or (a.action == "check" and res.notes) else 0


def _pos(src: str, i: int) -> dict:
    """0-based line and UTF-16 column, as editors count."""
    ls = src.rfind("\n", 0, i) + 1
    return {"line": src.count("\n", 0, i), "character": len(src[ls:i].encode("utf-16-le")) // 2}


if __name__ == "__main__":
    sys.exit(main())
