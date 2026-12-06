"""calc: every formula of a model with its result, every requirement with its outcome."""

from __future__ import annotations

from pathlib import Path

from .common import add_lib_option, model_command, pos, shown


def add_parsers(sub) -> None:
    ca = sub.add_parser("calc", help="work out the formulas of a model and check its requirements",
                        description="Shows every formula with its result (per instance for formulas of a class) "
                                    "and every requirement with whether it holds.")
    ca.add_argument("input", type=Path)
    ca.add_argument("--stdin", action="store_true", help="read the text of INPUT from stdin")
    ca.add_argument("--json", action="store_true", help="print the results as JSON (for editors)")
    add_lib_option(ca)
    ca.set_defaults(func=calc_cmd)


@model_command
def calc_cmd(a, libs, read, entry) -> int:
    """amlbridge calc: every formula with its result, every requirement with its outcome."""
    import json

    from ..amlt import calc as calcmod, parse_xml
    from ..amlt.check import calc_code
    from ..amlt.notation import _Parser, _norm, calc_location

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
        from ..container import read_model

        doc = parse_xml(read_model(a.input))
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
                rec["start"], rec["end"] = pos(src, span[0]), pos(src, span[1])
            elif it.kind == "formula" and getattr(n, "copied", False):
                el = anchor(owner)
                if el is not None:
                    f = getattr(el, "file", None)
                    src = src_of(f)
                    rec["file"] = str(f) if f is not None else str(entry)
                    s0, s1 = el.name_span
                    eol = src.find("\n", s1)
                    eol = len(src) if eol < 0 else eol
                    rec["start"], rec["end"], rec["eol"] = pos(src, s0), pos(src, s1), pos(src, eol)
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
                rec["start"], rec["end"] = pos(src, ls + lead), pos(src, le)
        out.append(rec)
    n_err = sum(1 for r in out if r["error"] and r["severity"] == "error")
    if a.json:
        print(json.dumps({"items": out, "errors": n_err}))
        return 1 if n_err else 0
    for r in out:
        where = f"{shown(r['file'] if r['file'] != str(entry) else None, entry, a.input)}:{r['line']}"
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
