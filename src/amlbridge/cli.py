"""amlbridge command line: the domain-neutral core plus the commands of installed packs.

Core:
    amlbridge text FILE.aml [-o FILE.amlt]          CAEX XML -> AMLT text notation
    amlbridge xml FILE.amlt [-o FILE.aml]           AMLT text notation -> CAEX XML
    amlbridge roundtrip FILE.aml                     check that XML -> text -> XML loses nothing
    amlbridge check FILE.amlt [--lib DIR_OR_FILE]    strict type check ("typed AML")
    amlbridge libs [NAME]                            installed libraries / classes of one library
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
    r = sub.add_parser("roundtrip", help="check that .aml -> .amlt -> .aml is lossless")
    r.add_argument("input", type=Path)

    c = sub.add_parser("check", help="strict type check of an .aml or .amlt file")
    c.add_argument("input", type=Path)
    lb = sub.add_parser("libs", help="list the installed libraries, or the classes of one library")
    lb.add_argument("name", nargs="?")
    for cmd in (t, x, r, c, lb):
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
        if a.cmd == "xml":
            data = to_xml(a.input.read_text(encoding="utf-8-sig"), libs)
            if a.check:
                print(f"{a.input}: ok")
            elif a.output:
                a.output.write_bytes(data)
            else:
                sys.stdout.buffer.write(data)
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


if __name__ == "__main__":
    sys.exit(main())
