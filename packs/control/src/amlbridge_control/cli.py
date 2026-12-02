"""Command line commands of the control pack, added to ``amlbridge`` when the pack is installed.

    amlbridge validate STATION.aml
    amlbridge plan STATION.aml [-o plan.json]
    amlbridge generate --target 4diac [--profile forte-sim | --profile-file my.json] INPUT -o OUT [--forte-cpp]
    amlbridge generate --target plcopen INPUT -o OUT.xml
    amlbridge generate --target trust [--profile trust-sim] INPUT -o OUT
    amlbridge simulate CONVEYOR.amlt [--scenario S.json] [--record trace.json] [--stream]

INPUT for ``generate`` is an .aml/.amlt file or a build plan .json.
Exit codes: 0 ok, 1 errors in the input, 2 usage error.
"""

from __future__ import annotations

import json
import sys
from importlib import resources
from pathlib import Path

from amlbridge.diagnostics import Diagnostic

from . import plan as planmod


def _print_diags(diags, min_sev: str = "info", stream=None) -> None:
    stream = stream or sys.stderr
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
    targets = resources.files(__package__).joinpath("targets")
    res = targets.joinpath(f"{name}.json")
    if not res.is_file():
        avail = sorted(p.name[:-5] for p in targets.iterdir() if p.name.endswith(".json"))
        raise SystemExit(f"unknown profile '{name}'; available: {', '.join(avail)}")
    return json.loads(res.read_text(encoding="utf-8"))


def add_commands(sub) -> None:
    v = sub.add_parser("validate", help="read and validate an AR APC baseline (control pack)")
    v.add_argument("aml", type=Path)
    v.add_argument("-q", "--quiet", action="store_true", help="show errors and warnings only")
    v.set_defaults(func=cmd_validate)

    p = sub.add_parser("plan", help="write the target-neutral build plan as JSON (control pack)")
    p.add_argument("aml", type=Path)
    p.add_argument("-o", "--output", type=Path, help="output file (default: stdout)")
    p.set_defaults(func=cmd_plan)

    g = sub.add_parser("generate", help="generate a control project (control pack)")
    g.add_argument("input", type=Path, help=".aml file or build plan .json")
    g.add_argument("--target", required=True, choices=["4diac", "plcopen", "trust", "codesys4"])
    g.add_argument("--profile", help="bundled target profile (4diac: forte-sim, raspberrypi-gpiochip; trust: trust-sim)")
    g.add_argument("--profile-file", help="target profile JSON file")
    g.add_argument("-o", "--output", type=Path, required=True)
    g.add_argument("--forte-cpp", action="store_true",
                   help="also write FORTE C++ for the generated FB types (test harness, see docs)")
    g.set_defaults(func=cmd_generate)

    m = sub.add_parser("simulate", help="EXPERIMENTAL: run the generated control code on truST against a virtual conveyor read from the same file (control pack)")
    m.add_argument("aml", type=Path, help=".aml or .amlt file with the plant and the control application")
    m.add_argument("--scenario", type=Path, help="JSON with 'duration' and timed 'events' (press/release a button, place the box)")
    m.add_argument("--duration", type=float, help="seconds to run (default: from the scenario, else 20)")
    m.add_argument("--record", type=Path, help="write the run as a trace JSON (for replay and tests)")
    m.add_argument("--stream", action="store_true",
                   help="print one JSON frame per line and read commands from stdin until 'stop' (used by the editor)")
    m.add_argument("--work", type=Path, help="folder for the generated truST project (default: a temporary folder)")
    m.add_argument("--trust", help="trust-runtime executable (default: AMLBRIDGE_TRUST_RUNTIME or PATH)")
    m.add_argument("--plant", action="store_true", help="only print the plant read from the file, as JSON")
    m.set_defaults(func=cmd_simulate)


def cmd_validate(a) -> int:
    from .reader import read

    plan, diags = read(a.aml)
    _print_diags(plan["diagnostics"], "warning" if a.quiet else "info", sys.stdout)
    n_err = sum(1 for d in plan["diagnostics"] if d["severity"] == "error")
    n_warn = sum(1 for d in plan["diagnostics"] if d["severity"] == "warning")
    print(f"{a.aml}: {n_err} error(s), {n_warn} warning(s); {len(plan['signals'])} signals, "
          f"{len(plan['componentTypes'])} component types, "
          f"{sum(len(x['components']) for x in plan['applications'])} components")
    return 1 if n_err else 0


def cmd_plan(a) -> int:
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


def cmd_generate(a) -> int:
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


def cmd_simulate(a) -> int:
    from .sim.cli import simulate

    return simulate(a)
