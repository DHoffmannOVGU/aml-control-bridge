"""text, xml, roundtrip, check and libs: converting between CAEX XML and AMLT, and checking."""

from __future__ import annotations

import sys
from pathlib import Path

from .common import add_lib_option, model_command, shown


def add_parsers(sub) -> None:
    t = sub.add_parser("text", help="convert CAEX XML (.aml) to the AMLT text notation")
    t.add_argument("input", type=Path)
    t.add_argument("-o", "--output", type=Path, help="output file (default: stdout). If it is the entry of a "
                   "multi-file project, the project is written back into the same files")
    t.add_argument("--flat", action="store_true", help="write one file even if the output is a multi-file project")
    t.add_argument("--verify", action="store_true", help="also check that writing the text back gives the same "
                   "content; if not, the differences go to stderr and the exit code is 3 (the text is still written). "
                   "Editors use this before they let an .aml file be edited as text")
    t.set_defaults(func=text_cmd)

    x = sub.add_parser("xml", help="convert AMLT text notation (.amlt) to CAEX XML")
    x.add_argument("input", type=Path)
    x.add_argument("-o", "--output", type=Path, help="output file (default: stdout)")
    x.add_argument("--check", action="store_true", help="only check the syntax, references and formulas")
    x.add_argument("--no-calc", action="store_true", help="with --check: leave formulas out of the check "
                   "(editors show them with 'calc')")
    x.add_argument("--no-pin", action="store_true",
                   help="do not write the IDs of new elements into the ids table of the input (see 'ids sync')")
    x.add_argument("--onto", type=Path, metavar="BASE.aml",
                   help="keep the layout of this CAEX file wherever the content did not change: unchanged elements "
                        "are copied byte for byte, only changed ones are written anew (usually the same file as -o)")
    x.add_argument("--stdin", action="store_true", help="read the text of INPUT from stdin (INPUT still names the "
                   "file, for relative paths); nothing is written back into INPUT")
    x.set_defaults(func=xml_cmd)

    r = sub.add_parser("roundtrip", help="check that .aml -> .amlt -> .aml is lossless (for an .amlt project: "
                       "that text -> XML -> text gives the same files)")
    r.add_argument("input", type=Path)
    r.set_defaults(func=roundtrip_cmd)

    c = sub.add_parser("check", help="strict type check of an .aml or .amlt file")
    c.add_argument("input", type=Path)
    c.set_defaults(func=check_cmd)

    for cmd in (t, x, r, c):
        add_lib_option(cmd)


def add_libs_parser(sub) -> None:
    lb = sub.add_parser("libs", help="list the installed libraries, or the classes of one library")
    lb.add_argument("name", nargs="?")
    lb.set_defaults(func=libs_cmd)
    add_lib_option(lb)


@model_command
def text_cmd(a, libs, read, entry) -> int:
    from ..amlt import AmltError, installed, project, to_text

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
    if a.verify:
        from ..amlt import differences, parse_xml, to_xml

        diffs = differences(parse_xml(xml), parse_xml(to_xml(out, libs)))
        for d in diffs:
            print(f"{a.input}: not kept in the text: {d}", file=sys.stderr)
    if a.output:
        a.output.write_text(out, encoding="utf-8", newline="\n")
    else:
        sys.stdout.write(out)
    return 3 if a.verify and diffs else 0


@model_command
def xml_cmd(a, libs, read, entry) -> int:
    from ..amlt import project, to_xml

    read = read or project.Reader()
    src = read(entry)
    data = to_xml(src, libs, path=entry, read=read, calc=not (a.check and a.no_calc))
    if a.check:
        print(f"{a.input}: ok")
        return 0
    if a.onto is not None and a.onto.exists():
        from ..amlt import parse_xml
        from ..amlt.layout import write_onto

        base = a.onto.read_bytes()
        data, kept = write_onto(base, parse_xml(data))
        if not kept:
            print(f"{a.onto}: could not keep its layout; written in the amlbridge layout", file=sys.stderr)
    if a.output:
        if not (a.output.exists() and a.output.read_bytes() == data):
            a.output.write_bytes(data)
    else:
        sys.stdout.buffer.write(data)
    if not a.no_pin and not a.stdin and a.input.suffix.lower() == ".amlt":
        # IDs derived from a path must not change when the element is renamed later:
        # once they have left the file as XML, they are pinned in its ids table.
        from ..amlt.ids import sync

        res = sync(src, libs, path=entry, read=read)
        if (res.text != src or res.files) and not res.problems:
            entry.write_text(res.text, encoding="utf-8", newline="\n")
            for f, t in res.files.items():
                f.write_text(t, encoding="utf-8", newline="\n")
            for n in res.notes:
                print(f"{entry}: {n}", file=sys.stderr)
    return 0


@model_command
def roundtrip_cmd(a, libs, read, entry) -> int:
    from ..amlt import differences, parse_xml, project, to_text, to_xml

    if read is not None:  # an .amlt project: text -> XML -> text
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
            print(f"{shown(None, entry, a.input)}: lossless round trip over {n} file(s); 'amlbridge text' would lay out "
                  f"{len(layout)} of them differently: {', '.join(layout)}")
        else:
            print(f"{shown(None, entry, a.input)}: lossless round trip, {n} file(s) byte-identical")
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


@model_command
def check_cmd(a, libs, read, entry) -> int:
    from ..amlt import check, parse_text, parse_xml

    if read is not None:
        doc = parse_text(read(entry), libs, path=entry, read=read)
    else:
        doc = parse_xml(a.input.read_bytes())
    findings = check(doc, libs)
    for f in findings:
        print(f"{shown(f.file, entry, a.input)}:{f.line}: {f.severity}: {f.code}: {f.message}")
    n_err = sum(1 for f in findings if f.severity == "error")
    print(f"{a.input}: {n_err} error(s), {len(findings) - n_err} warning(s), "
          f"{len(libs.libs)} libraries installed")
    return 1 if n_err else 0


@model_command
def libs_cmd(a, libs, read, entry) -> int:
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
