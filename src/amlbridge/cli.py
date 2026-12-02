"""amlbridge command line.

    amlbridge validate STATION.aml
    amlbridge plan STATION.aml [-o plan.json]
    amlbridge generate --target 4diac [--profile forte-sim | --profile-file my.json] INPUT -o OUT [--forte-cpp]
    amlbridge generate --target plcopen INPUT -o OUT.xml
    amlbridge generate --target trust [--profile trust-sim] INPUT -o OUT
    amlbridge text STATION.aml [-o STATION.amlt]     CAEX XML -> AMLT text notation
    amlbridge xml STATION.amlt [-o STATION.aml]      AMLT text notation -> CAEX XML
    amlbridge roundtrip FILE.aml                      check that XML -> text -> XML loses nothing
    amlbridge check FILE.amlt [--lib DIR_OR_FILE]     strict type check ("typed AML")
    amlbridge libs [NAME]                             installed libraries / classes of one library

Every command that reads an .aml file also reads .amlt.

INPUT for ``generate`` is an .aml file or a build plan .json.
Exit codes: 0 ok, 1 errors in the input, 2 usage error.
"""

from __future__ import annotations

import argparse
import json
import sys
from importlib import resources
from pathlib import Path

from . import __version__
from . import plan as planmod
from .diagnostics import Diagnostic


def _print_diags(diags, min_sev: str = "info", stream=sys.stderr) -> None:
    order = {"error": 0, "warning": 1, "info": 2}
    for d in diags:
        if isinstance(d, dict):
            d = Diagnostic(d["severity"], d["code"], d["message"], d.get("sourceId"))
        if order[d.severity] <= order[min_sev]:
            print(str(d), file=stream)


def _load_plan(path: Path) -> dict:
    if path.suffix.lower() == ".json":
        p = planmod.load(path)
        problems = planmod.validate(p)
        if problems:
            raise SystemExit("build plan does not match the schema:\n  " + "\n  ".join(problems))
        return p
    from .reader import read

    p, _ = read(path)
    return p


def profile(name: str | None, file: str | None) -> dict:
    if file:
        return json.loads(Path(file).read_text(encoding="utf-8"))
    name = name or "forte-sim"
    res = resources.files("amlbridge").joinpath("targets", f"{name}.json")
    if not res.is_file():
        avail = sorted(p.name[:-5] for p in resources.files("amlbridge").joinpath("targets").iterdir() if p.name.endswith(".json"))
        raise SystemExit(f"unknown profile '{name}'; available: {', '.join(avail)}")
    return json.loads(res.read_text(encoding="utf-8"))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="amlbridge", description="AutomationML baseline to PLC engineering projects.")
    ap.add_argument("--version", action="version", version=f"amlbridge {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)

    v = sub.add_parser("validate", help="read and validate an AML file")
    v.add_argument("aml", type=Path)
    v.add_argument("-q", "--quiet", action="store_true", help="show errors and warnings only")

    p = sub.add_parser("plan", help="write the target-neutral build plan (JSON)")
    p.add_argument("aml", type=Path)
    p.add_argument("-o", "--output", type=Path, help="output file (default: stdout)")

    g = sub.add_parser("generate", help="generate a target project")
    g.add_argument("input", type=Path, help=".aml file or build plan .json")
    g.add_argument("--target", required=True, choices=["4diac", "plcopen", "trust", "codesys4"])
    g.add_argument("--profile", help="bundled target profile (4diac: forte-sim, raspberrypi-gpiochip; trust: trust-sim)")
    g.add_argument("--profile-file", help="target profile JSON file")
    g.add_argument("-o", "--output", type=Path, required=True)
    g.add_argument("--forte-cpp", action="store_true",
                   help="also write FORTE C++ for the generated FB types (test harness, see docs)")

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
                         help="extra library file or folder (.aml/.amlt). The standard libraries are built in; "
                              "a 'libs' folder next to the input is used automatically")

    a = ap.parse_args(argv)

    if a.cmd in ("text", "xml", "roundtrip", "check", "libs"):
        return _text_cmd(a)

    if a.cmd == "validate":
        from .reader import read

        plan, diags = read(a.aml)
        _print_diags(plan["diagnostics"], "warning" if a.quiet else "info", sys.stdout)
        n_err = sum(1 for d in plan["diagnostics"] if d["severity"] == "error")
        n_warn = sum(1 for d in plan["diagnostics"] if d["severity"] == "warning")
        print(f"{a.aml}: {n_err} error(s), {n_warn} warning(s); {len(plan['signals'])} signals, "
              f"{len(plan['componentTypes'])} component types, "
              f"{sum(len(x['components']) for x in plan['applications'])} components")
        return 1 if n_err else 0

    if a.cmd == "plan":
        from .reader import read

        plan, _ = read(a.aml)
        problems = planmod.validate(plan)
        if problems:
            print("internal error: plan does not match its schema:\n  " + "\n  ".join(problems), file=sys.stderr)
            return 1
        text = planmod.dumps(plan)
        if a.output:
            a.output.write_text(text, encoding="utf-8", newline="\n")
        else:
            sys.stdout.write(text)
        _print_diags(plan["diagnostics"], "warning")
        return 1 if any(d["severity"] == "error" for d in plan["diagnostics"]) else 0

    if a.cmd == "generate":
        if a.target == "codesys4":
            print("The CODESYS 4 generator is Phase 2 (milestone M5) and not implemented yet.", file=sys.stderr)
            return 2
        plan = _load_plan(a.input)
        if a.target in ("plcopen", "trust"):
            _print_diags(plan["diagnostics"], "warning")
            prof = profile(a.profile or "trust-sim", a.profile_file)
            if a.target == "plcopen":
                from .genplcopen import generate as gen_xml

                res = gen_xml(plan, prof, a.output)
                _print_diags(res.diagnostics)
                if res.diagnostics.has_errors:
                    return 1
                print(f"PLCopen XML written to {res.path}")
                return 0
            from .gentrust import generate as gen_trust

            res = gen_trust(plan, prof, a.output)
            _print_diags(res.diagnostics)
            if res.diagnostics.has_errors:
                return 1
            print(f"truST project written to {res.out_dir}; next: trust-runtime plcopen import "
                  f"--input {res.plcopen} --project {res.out_dir}")
            return 0
        from .gen4diac import generate

        _print_diags(plan["diagnostics"], "warning")
        result = generate(plan, profile(a.profile, a.profile_file), a.output)
        _print_diags(result.diagnostics)
        if result.diagnostics.has_errors:
            return 1
        if a.forte_cpp:
            from .genforte import UnsupportedST, export

            try:
                export(result.types, result.out_dir / "forte-cpp")
            except UnsupportedST as e:
                print(f"error: cannot export FORTE C++: {e}. Export these types with the 4diac IDE instead.", file=sys.stderr)
                return 1
        print(f"4diac project written to {result.out_dir}")
        return 0
    return 2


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
