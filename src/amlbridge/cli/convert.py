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
    t.set_defaults(func=text_cmd)

    x = sub.add_parser("xml", help="convert AMLT text notation (.amlt) to CAEX XML")
    x.add_argument("input", type=Path)
    x.add_argument("-o", "--output", type=Path, help="output file (default: stdout)")
    x.add_argument("--check", action="store_true", help="only check the syntax, references and formulas")
    x.add_argument("--no-calc", action="store_true", help="with --check: leave formulas out of the check "
                   "(editors show them with 'calc')")
    x.add_argument("--no-pin", action="store_true",
                   help="do not write the IDs of new elements into the ids table of the input (see 'ids sync')")
    x.set_defaults(func=xml_cmd)

    r = sub.add_parser("roundtrip", help="check that .aml -> .amlt -> .aml is lossless (for an .amlt project: "
                       "that text -> XML -> text gives the same files)")
    r.add_argument("input", type=Path)
    r.set_defaults(func=roundtrip_cmd)

    c = sub.add_parser("check", help="check an .aml or .amlt file against the AutomationML standard "
                       "(and, with --strict, the typed AML rules)")
    c.add_argument("input", type=Path)
    prof = c.add_mutually_exclusive_group()
    prof.add_argument("--standard", dest="profile", action="store_const", const="standard",
                      help="only the rules of the standard: CAEX schema, IDs, references, aliases, mapping objects, "
                           "metadata, values (default for .aml)")
    prof.add_argument("--strict", dest="profile", action="store_const", const="strict",
                      help="the standard rules plus typed AML: every element typed, only declared attributes, "
                           "compatible links (default for .amlt)")
    c.add_argument("--json", action="store_true", help="findings as JSON (for editors)")
    c.add_argument("--no-calc", action="store_true", help="leave formulas and requirements out (editors show them "
                   "with 'calc')")
    c.set_defaults(func=check_cmd, profile=None)

    for cmd in (t, x, r, c):
        add_lib_option(cmd)


def add_libs_parser(sub) -> None:
    lb = sub.add_parser("libs", help="list the installed libraries, or the classes of one library")
    lb.add_argument("name", nargs="?")
    lb.add_argument("--json", action="store_true", help="all libraries and their classes as JSON (for editors)")
    lb.add_argument("--for", dest="model", type=Path, help="a model file: also list the libraries of the "
                    "'libs' folder next to it")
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
    if a.output:
        a.output.write_text(out, encoding="utf-8", newline="\n")
    else:
        sys.stdout.write(out)
    return 0


@model_command
def xml_cmd(a, libs, read, entry) -> int:
    from ..amlt import project, to_xml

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
    profile = a.profile or ("strict" if read is not None else "standard")
    findings = check(doc, libs, profile=profile, path=entry, amlt=read is not None, calc=not a.no_calc)
    n_err = sum(1 for f in findings if f.severity == "error")
    n_warn = sum(1 for f in findings if f.severity == "warning")
    summary = f"{n_err} error(s), {n_warn} warning(s) ({profile} profile)"
    if a.json:
        import json

        print(json.dumps({"profile": profile, "summary": summary, "findings": [
            {"file": shown(f.file, entry, a.input) if f.file else None, "line": f.line, "severity": f.severity,
             "code": f.code, "rule": f.rule, "message": f.message} for f in findings]}))
        return 1 if n_err else 0
    for f in findings:
        print(f"{shown(f.file, entry, a.input)}:{f.line}: {f.severity}: {f.code}: {f.message}")
    print(f"{a.input}: {summary}")
    if not a.profile and not a.json:
        other = "--strict for the typed AML rules too" if profile == "standard" else "--standard for the standard's rules only"
        print(f"  (rules: docs/standard-coverage.md; {other})")
    return 1 if n_err else 0


@model_command
def libs_cmd(a, libs, read, entry) -> int:
    if a.model is not None:
        from ..amlt import installed

        libs = installed(a.model, a.lib)
    if a.json:
        import json

        kinds = {"role": "roles", "unit": "units", "interface": "interfaces", "attribute": "attributes"}
        out = [{"name": name, "origin": origin,
                "classes": [{"name": p.rsplit("/", 1)[-1], "path": p, "kind": kinds.get(c.kind, c.kind)}
                            for p, c in libs.classes.items() if p.startswith(name + "/")]}
               for name, origin in sorted(libs.libs.items())]
        print(json.dumps(out))
        return 0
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
