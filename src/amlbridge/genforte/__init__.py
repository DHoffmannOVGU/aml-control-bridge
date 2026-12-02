"""Optional FORTE C++ exporter for the generated basic function blocks.

Why this exists: 4diac FORTE 3.x runs only function block types that are
compiled into it. Normally the 4diac IDE exports a basic FB to C++. To run the
generated project headless in CI (spec 8, criteria 2, 3 and 6) without the
IDE, this module writes equivalent C++ for the FB types amlbridge generates,
following the class layout of the IDE-generated types shipped in the FORTE
3.3 sources (EPL-2.0, published).

Scope: BasicFB types produced by ``amlbridge.gen4diac`` whose algorithms and
guards are in the ST subset of ``amlbridge.st``. It is a test harness, not a
replacement for the IDE export. Bodies outside the subset raise
``UnsupportedST``; such types must be exported with the 4diac IDE.
"""

from __future__ import annotations

from pathlib import Path

from .. import st
from ..gen4diac import GeneratedType

ELEMENTARY = {"BOOL", "BYTE", "WORD", "DWORD", "LWORD", "SINT", "INT", "DINT", "LINT", "USINT", "UINT",
              "UDINT", "ULINT", "REAL", "LREAL", "TIME", "STRING", "WSTRING", "CHAR", "WCHAR"}


class UnsupportedST(ValueError):
    pass


def _cpp_ns(package: str) -> str:
    return "forte::" + package


def _class(gt: GeneratedType) -> str:
    return f"FORTE_{gt.name}"


class _Expr:
    def __init__(self, types: dict[str, str]):
        self.types = {k.lower(): (k, v) for k, v in types.items()}

    def var(self, name: str) -> tuple[str, str]:
        hit = self.types.get(name.lower())
        if hit is None:
            raise UnsupportedST(f"unknown variable {name}")
        return f"var_{hit[0]}", hit[1]

    def type_of(self, e: st.Expr) -> str | None:
        if isinstance(e, st.Var):
            return self.var(e.name)[1]
        if isinstance(e, st.Literal):
            if e.is_bool:
                return "BOOL"
            if e.text.startswith("'"):
                return "STRING"
            if "#" in e.text:
                return e.text.split("#", 1)[0].upper()
            return None
        if isinstance(e, st.Unary):
            return "BOOL" if e.op == "NOT" else self.type_of(e.operand)
        if e.op in ("=", "<>", "<", "<=", ">", ">="):
            return "BOOL"
        return self.type_of(e.left) or self.type_of(e.right)

    def literal(self, lit: st.Literal, typ: str | None) -> str:
        t = lit.text
        if lit.is_bool:
            return "true_BOOL" if t == "TRUE" else "false_BOOL"
        if t.startswith("'"):
            body = t[1:-1].replace("$'", "'").replace("$$", "$")
            return '"' + body.replace("\\", "\\\\").replace('"', '\\"') + '"_STRING'
        if "#" in t:
            typ, t = t.split("#", 1)
            typ = typ.upper()
        typ = typ or ("LREAL" if "." in t else "DINT")
        if typ not in ELEMENTARY:
            raise UnsupportedST(f"literal type {typ}")
        return f"CIEC_{typ}({t})"

    def emit(self, e: st.Expr, want: str | None = None) -> str:
        if isinstance(e, st.Var):
            return self.var(e.name)[0]
        if isinstance(e, st.Literal):
            return self.literal(e, want)
        if isinstance(e, st.Unary):
            if e.op == "NOT":
                t = self.type_of(e.operand) or "BOOL"
                return f"func_NOT<CIEC_{t}>({self.emit(e.operand, t)})"
            t = self.type_of(e.operand) or want or "DINT"
            return f"func_SUB<CIEC_{t}>(CIEC_{t}(0), {self.emit(e.operand, t)})"
        op = e.op
        if op in ("AND", "OR", "XOR"):
            t = self.type_of(e.left) or self.type_of(e.right) or "BOOL"
            return f"func_{op}<CIEC_{t}>({self.emit(e.left, t)}, {self.emit(e.right, t)})"
        if op in ("=", "<>", "<", "<=", ">", ">="):
            t = self.type_of(e.left) or self.type_of(e.right)
            fn = {"=": "EQ", "<>": "NE", "<": "LT", "<=": "LE", ">": "GT", ">=": "GE"}[op]
            return f"func_{fn}({self.emit(e.left, t)}, {self.emit(e.right, t)})"
        t = self.type_of(e) or want or "DINT"
        fn = {"+": "ADD", "-": "SUB", "*": "MUL", "/": "DIV", "MOD": "MOD"}[op]
        return f"func_{fn}<CIEC_{t}>({self.emit(e.left, t)}, {self.emit(e.right, t)})"

    def stmts(self, stmts, indent: str) -> list[str]:
        out = []
        for s in stmts:
            if isinstance(s, st.Assign):
                target, t = self.var(s.target)
                out.append(f"{indent}{target} = {self.emit(s.value, t)};")
            else:
                for k, (cond, body) in enumerate(s.branches):
                    kw = "if" if k == 0 else "} else if"
                    out.append(f"{indent}{kw} ({self.emit(cond, 'BOOL')}) {{")
                    out += self.stmts(body, indent + "  ")
                if s.orelse:
                    out.append(f"{indent}}} else {{")
                    out += self.stmts(s.orelse, indent + "  ")
                out.append(f"{indent}}}")
        return out


def _guard(cond: str, events: list[str], ex: _Expr) -> str:
    """ECC condition 'EV', 'EV[expr]', '1' or 'expr' -> C++."""
    cond = cond.strip()
    if cond == "1":
        return "true"
    ev, guard = cond, None
    if "[" in cond and cond.endswith("]"):
        ev, guard = cond[: cond.index("[")].strip(), cond[cond.index("[") + 1 : -1]
    parts = []
    if ev in events:
        parts.append(f"(scmEvent{ev}ID == paEIID)")
    else:
        guard = cond
    if guard:
        try:
            parts.append(f"({ex.emit(st.parse_expression(guard), 'BOOL')})")
        except st.STSyntaxError as e:
            raise UnsupportedST(str(e)) from e
    return " && ".join(parts) or "true"


def export_type(gt: GeneratedType) -> tuple[str, str]:
    m = gt.meta
    if m.get("kind") != "basic":
        raise UnsupportedST(f"{gt.name}: only basic FBs are exported")
    ins, outs, ints = m["inputs"], m["outputs"], m["internals"]
    for v in ins + outs + ints:
        if v["dataType"] not in ELEMENTARY:
            raise UnsupportedST(f"{gt.name}.{v['name']}: data type {v['dataType']}")
    ex = _Expr({v["name"]: v["dataType"] for v in ins + outs + ints})
    ev_in, ev_out = m["events_in"], m["events_out"]
    ev_in_t = m.get("event_types_in", ["Event"] * len(ev_in))
    ev_out_t = m.get("event_types_out", ["Event"] * len(ev_out))
    states = m["states"]
    cls, ns = _class(gt), _cpp_ns(gt.package)
    hdr_path = "forte/" + gt.package.replace("::", "/") + f"/{gt.name}_fbt.h"
    algs = []
    for name, text, _ in m["algorithms"]:
        try:
            body = ex.stmts(st.parse_statements(text), "    ")
        except st.STSyntaxError as e:
            if text.strip().startswith("(*") and text.strip().endswith("*)"):
                body = []  # empty skeleton (comment only)
            else:
                raise UnsupportedST(f"{gt.name}.{name}: {e}") from e
        algs.append((name, body))

    types_used = sorted({v["dataType"] for v in ins + outs + ints})
    H: list[str] = []
    w = H.append
    w("// Generated by amlbridge (FORTE C++ test exporter). Do not edit.")
    w("#pragma once")
    w("")
    w('#include "forte/basicfb.h"')
    for t in types_used:
        w(f'#include "forte/datatypes/forte_{t.lower()}.h"')
    w('#include "forte/forte_st_util.h"')
    w("")
    w(f"namespace {ns} {{")
    w(f"  class {cls} final : public CBasicFB {{")
    w(f"      DECLARE_FIRMWARE_FB({cls})")
    w("")
    w("    private:")
    for k, e in enumerate(ev_in):
        w(f"      static const TEventID scmEvent{e}ID = {k};")
    for k, e in enumerate(ev_out):
        w(f"      static const TEventID scmEvent{e}ID = {k};")
    w("")
    w("      CIEC_ANY *getVarInternal(size_t) override;")
    w("")
    for name, _ in algs:
        w(f"      void alg_{name}(void);")
    w("")
    for k, s in enumerate(states):
        w(f"      static const TForteInt16 scmState{s['name']} = {k};")
    w("")
    for s in states:
        w(f"      void enterState{s['name']}(CEventChainExecutionThread *const paECET);")
    w("")
    w("      void executeEvent(TEventID paEIID, CEventChainExecutionThread *const paECET) override;")
    w("      void readInputData(TEventID paEIID) override;")
    w("      void writeOutputData(TEventID paEIID) override;")
    w("      void setInitialValues() override;")
    w("")
    w("    public:")
    w(f"      {cls}(StringId paInstanceNameId, CFBContainer &paContainer);")
    w("")
    for v in ins + outs + ints:
        w(f"      CIEC_{v['dataType']} var_{v['name']};")
    w("")
    for e in ev_out:
        w(f"      CEventConnection conn_{e};")
    for v in ins:
        w(f"      CDataConnection *conn_{v['name']};")
    for v in outs:
        w(f"      COutDataConnection<CIEC_{v['dataType']}> conn_{v['name']};")
    w("")
    w("      CIEC_ANY *getDI(size_t) override;")
    w("      CIEC_ANY *getDO(size_t) override;")
    w("      CEventConnection *getEOConUnchecked(TPortId) override;")
    w("      CDataConnection **getDIConUnchecked(TPortId) override;")
    w("      CDataConnection *getDOConUnchecked(TPortId) override;")
    w("  };")
    w(f"}} // namespace {ns}")
    w("")

    C: list[str] = []
    w = C.append
    w("// Generated by amlbridge (FORTE C++ test exporter). Do not edit.")
    w(f'#include "{hdr_path}"')
    w("")
    w("using namespace forte::literals;")
    w("")
    w('#include "forte/iec61131_functions.h"')
    w("")
    w(f"namespace {ns} {{")
    w("  namespace {")

    def arr(name, items):
        if items:
            w(f"    const auto {name} = std::array{{{', '.join(chr(34) + i + chr(34) + '_STRID' for i in items)}}};")

    arr("cDataInputNames", [v["name"] for v in ins])
    arr("cDataOutputNames", [v["name"] for v in outs])
    arr("cInternalsNames", [v["name"] for v in ints])
    arr("cEventInputNames", ev_in)
    arr("cEventInputTypeIds", ev_in_t)
    arr("cEventOutputNames", ev_out)
    arr("cEventOutputTypeIds", ev_out_t)
    w("    const SFBInterfaceSpec cFBInterfaceSpec = {")
    w("        .mEINames = cEventInputNames,")
    w("        .mEITypeNames = cEventInputTypeIds,")
    w("        .mEONames = cEventOutputNames,")
    w("        .mEOTypeNames = cEventOutputTypeIds,")
    w(f"        .mDINames = {'cDataInputNames' if ins else '{}'},")
    w(f"        .mDONames = {'cDataOutputNames' if outs else '{}'},")
    w("        .mDIONames = {},")
    w("        .mSocketNames = {},")
    w("        .mPlugNames = {},")
    w("    };")
    w("  } // namespace")
    w("")
    w(f'  DEFINE_FIRMWARE_FB({cls}, "{gt.qualified}"_STRID)')
    w("")
    inits = [f"CBasicFB(paContainer, cFBInterfaceSpec, paInstanceNameId, {'cInternalsNames' if ints else '{}'})"]
    inits += [f"conn_{e}(*this, {k})" for k, e in enumerate(ev_out)]
    inits += [f"conn_{v['name']}(nullptr)" for v in ins]
    inits += [f"conn_{v['name']}(*this, {k}, var_{v['name']})" for k, v in enumerate(outs)]
    w(f"  {cls}::{cls}(const StringId paInstanceNameId, CFBContainer &paContainer) :")
    w("      " + ",\n      ".join(inits) + " {")
    w("  }")
    w("")
    w(f"  void {cls}::setInitialValues() {{")
    w("    CBasicFB::setInitialValues();")
    for v in ins + outs + ints:
        init = v.get("initialValue")
        if init:
            try:
                val = ex.emit(st.parse_expression(init), v["dataType"])
            except (st.STSyntaxError, UnsupportedST) as e:
                raise UnsupportedST(f"{gt.name}.{v['name']} initial value: {e}") from e
        else:
            val = f"CIEC_{v['dataType']}()"
        w(f"    var_{v['name']} = {val};")
    w("  }")
    w("")
    # ECC
    trans_by_src: dict[str, list[dict]] = {}
    for tr in m["transitions"]:
        trans_by_src.setdefault(tr["from"], []).append(tr)
    w(f"  void {cls}::executeEvent(TEventID paEIID, CEventChainExecutionThread *const paECET) {{")
    w("    do {")
    w("      switch (mECCState) {")
    for s in states:
        w(f"        case scmState{s['name']}:")
        trs = trans_by_src.get(s["name"], [])
        for k, tr in enumerate(trs):
            kw = "if" if k == 0 else "else if"
            w(f"          {kw} ({_guard(tr['cond'], ev_in, ex)})")
            w(f"            enterState{tr['to']}(paECET);")
        if trs:
            w("          else")
            w("            return; // no transition cleared")
        else:
            w("          return;")
        w("          break;")
    w("        default:")
    w(f'          DEVLOG_ERROR("The state is not in the valid range! The state value is: %d. The max value can be: {len(states)}.",')
    w("                       mECCState.operator TForteUInt16());")
    w("          mECCState = 0; // 0 is always the initial state")
    w("          return;")
    w("      }")
    w("      paEIID = cgInvalidEventID; // we have to clear the event after the first check in order to ensure correct behavior")
    w("    } while (true);")
    w("  }")
    w("")
    for s in states:
        uses = bool(s["actions"])
        w(f"  void {cls}::enterState{s['name']}(CEventChainExecutionThread *const{' paECET' if uses else ''}) {{")
        w(f"    mECCState = scmState{s['name']};")
        for alg, out in s["actions"]:
            if alg:
                w(f"    alg_{alg}();")
            if out:
                w(f"    sendOutputEvent(scmEvent{out}ID, paECET);")
        w("  }")
        w("")
    di_index = {v["name"]: k for k, v in enumerate(ins)}
    do_index = {v["name"]: k for k, v in enumerate(outs)}
    w(f"  void {cls}::readInputData(const TEventID paEIID) {{")
    w("    switch (paEIID) {")
    for e in ev_in:
        w(f"      case scmEvent{e}ID: {{")
        for vn in m["with_in"].get(e, []):
            w(f"        readData({di_index[vn]}, var_{vn}, conn_{vn});")
        w("        break;")
        w("      }")
    w("      default: break;")
    w("    }")
    w("  }")
    w("")
    w(f"  void {cls}::writeOutputData(const TEventID paEIID) {{")
    w("    switch (paEIID) {")
    for e in ev_out:
        w(f"      case scmEvent{e}ID: {{")
        for vn in m["with_out"].get(e, []):
            w(f"        writeData(cFBInterfaceSpec.getNumDIs() + {do_index[vn]}, var_{vn}, conn_{vn});")
        w("        break;")
        w("      }")
    w("      default: break;")
    w("    }")
    w("  }")
    w("")

    def switch(fn: str, ret: str, items: list[str], param: str, fmt: str) -> None:
        w(f"  {ret} {cls}::{fn}({param}{' paIndex' if items else ''}) {{")
        if items:
            w("    switch (paIndex) {")
            for k, i in enumerate(items):
                w(f"      case {k}: return {fmt.format(i)};")
            w("    }")
        w("    return nullptr;")
        w("  }")
        w("")

    switch("getDI", "CIEC_ANY *", [v["name"] for v in ins], "const size_t", "&var_{}")
    switch("getDO", "CIEC_ANY *", [v["name"] for v in outs], "const size_t", "&var_{}")
    switch("getEOConUnchecked", "CEventConnection *", ev_out, "const TPortId", "&conn_{}")
    switch("getDIConUnchecked", "CDataConnection **", [v["name"] for v in ins], "const TPortId", "&conn_{}")
    switch("getDOConUnchecked", "CDataConnection *", [v["name"] for v in outs], "const TPortId", "&conn_{}")
    switch("getVarInternal", "CIEC_ANY *", [v["name"] for v in ints], "const size_t", "&var_{}")
    for name, body in algs:
        w(f"  void {cls}::alg_{name}(void) {{")
        C.extend(body)
        w("  }")
        w("")
    w(f"}} // namespace {ns}")
    w("")
    return "\n".join(H), "\n".join(C)


def export(types: list[GeneratedType], out_dir: str | Path) -> list[Path]:
    """Writes include/ and src/ trees plus a CMake fragment listing the sources."""
    out_dir = Path(out_dir)
    files = []
    sources = []
    for gt in types:
        if gt.kind != "fbt":
            continue
        h, c = export_type(gt)
        rel = Path(*gt.package.split("::"))
        hp = out_dir / "include" / "forte" / rel / f"{gt.name}_fbt.h"
        cp = out_dir / "src" / rel / f"{gt.name}_fbt.cpp"
        for p, text in ((hp, h), (cp, c)):
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8", newline="\n")
            files.append(p)
        sources.append(cp.relative_to(out_dir).as_posix())
    cm = out_dir / "sources.cmake"
    cm.write_text("set(AMLBRIDGE_FORTE_SOURCES\n" + "".join(f"    ${{CMAKE_CURRENT_LIST_DIR}}/{s}\n" for s in sources)
                  + ")\nset(AMLBRIDGE_FORTE_INCLUDE ${CMAKE_CURRENT_LIST_DIR}/include)\n", encoding="utf-8", newline="\n")
    files.append(cm)
    return files
