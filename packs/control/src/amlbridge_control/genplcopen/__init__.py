"""Build plan -> PLCopen XML (TC6 XML V2.01), the neutral IEC 61131-3 output.

One file holds the logic part of the baseline (spec 7, items 2 to 5):

    types/dataTypes      structures and enumerations, plus one step enumeration per sequence
    types/pous           one FUNCTION_BLOCK per component type (interface + ST body),
                         sequences as an ST state machine, and one PROGRAM per application
                         that declares the component instances and wires them
    instances            configuration (controller) / resource / cyclic task / program instance,
                         and the signals as resource globals with their direct address

PLCopen XML carries no hardware or fieldbus configuration; that stays with the
target-specific writers (for example ``amlbridge.gentrust``).

Traceability: every element that the schema allows it on carries an ``addData``
entry ``urn:amlbridge:aml-source-id`` with the AML ID of its source element.
Output is deterministic: the file header date is the AML file's
LastWritingDateTime date, never the time of generation.

The schema itself is not shipped with amlbridge (PLCopen/IEC copyright). Tests
validate against it when ``AMLBRIDGE_TC6_XSD`` names a local copy.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

from .. import __version__
from amlbridge.diagnostics import Diagnostics
from ..gen4diac import NameScope, _topo_order, ident

NS = "http://www.plcopen.org/xml/tc6_0201"
XHTML = "http://www.w3.org/1999/xhtml"
SOURCE_URI = "urn:amlbridge:aml-source-id"
SRC_NS = "urn:amlbridge:aml-source-id"
PLAINTEXT_URI = "http://www.3s-software.com/plcopenxml/interfaceasplaintext"

ET.register_namespace("", NS)
ET.register_namespace("xhtml", XHTML)
ET.register_namespace("aml", SRC_NS)

ELEMENTARY = {
    "BOOL", "SINT", "INT", "DINT", "LINT", "USINT", "UINT", "UDINT", "ULINT", "REAL", "LREAL",
    "TIME", "DATE", "DT", "TOD", "BYTE", "WORD", "DWORD", "LWORD", "STRING", "WSTRING",
}
# PLCopen element names that differ from the IEC type keyword
PLCOPEN_TYPE_TAG = {"STRING": "string", "WSTRING": "wstring"}
# size prefix of a direct address per elementary type (IEC 61131-3 6.5.5)
ADDRESS_SIZE = {
    "BOOL": "X", "BYTE": "B", "SINT": "B", "USINT": "B",
    "WORD": "W", "INT": "W", "UINT": "W",
    "DWORD": "D", "DINT": "D", "UDINT": "D", "REAL": "D",
    "LWORD": "L", "LINT": "L", "ULINT": "L", "LREAL": "L",
}


# IEC 61131-3 keywords (3rd edition) that cannot be used as identifiers
IEC_KEYWORDS = {k.lower() for k in """
ABSTRACT ACTION AND ARRAY AT BY CASE CLASS CONFIGURATION CONSTANT CONTINUE DO ELSE ELSIF END_ACTION
END_CASE END_CLASS END_CONFIGURATION END_FOR END_FUNCTION END_FUNCTION_BLOCK END_IF END_INTERFACE
END_METHOD END_NAMESPACE END_PROGRAM END_REPEAT END_RESOURCE END_STEP END_STRUCT END_TRANSITION
END_TYPE END_VAR END_WHILE EXIT EXTENDS F_EDGE FALSE FINAL FOR FROM FUNCTION FUNCTION_BLOCK IF
IMPLEMENTS INITIAL_STEP INTERFACE INTERNAL INTERVAL METHOD MOD NAMESPACE NON_RETAIN NOT OF ON OR
OVERLAP OVERRIDE PRIORITY PRIVATE PROGRAM PROTECTED PUBLIC READ_ONLY READ_WRITE REF REF_TO REPEAT
RESOURCE RETAIN RETURN R_EDGE SINGLE STEP STRUCT SUPER TASK THEN THIS TO TRANSITION TRUE TYPE UNTIL
USING VAR VAR_ACCESS VAR_CONFIG VAR_EXTERNAL VAR_GLOBAL VAR_INPUT VAR_IN_OUT VAR_OUTPUT VAR_TEMP
WHILE WITH XOR NULL
""".split()} | {t.lower() for t in ELEMENTARY}


def q(tag: str) -> str:
    return f"{{{NS}}}{tag}"


def _el(parent: ET.Element | None, tag: str, **attrs) -> ET.Element:
    attrs = {k.rstrip("_"): str(v) for k, v in attrs.items() if v is not None}
    return ET.Element(q(tag), attrs) if parent is None else ET.SubElement(parent, q(tag), attrs)


def _add_source(parent: ET.Element, sid: str | None) -> None:
    if not sid:
        return
    add = _el(parent, "addData")
    data = _el(add, "data", name=SOURCE_URI, handleUnknown="preserve")
    ET.SubElement(data, f"{{{SRC_NS}}}source", {"id": sid})


def _documentation(parent: ET.Element, text: str | None) -> None:
    if not text:
        return
    doc = _el(parent, "documentation")
    p = ET.SubElement(doc, f"{{{XHTML}}}p")
    p.text = text


def _type(parent: ET.Element, data_type: str, user_types: set[str]) -> None:
    t = _el(parent, "type")
    up = data_type.upper()
    if up in ELEMENTARY:
        _el(t, PLCOPEN_TYPE_TAG.get(up, up))
    else:
        _el(t, "derived", name=data_type if data_type in user_types else data_type)


def _variable(parent: ET.Element, v: dict, user_types: set[str], address: str | None = None,
              comment: str | None = None) -> ET.Element:
    var = _el(parent, "variable", name=v["name"], address=address)
    _type(var, v["dataType"], user_types)
    if v.get("initialValue"):
        iv = _el(var, "initialValue")
        _el(iv, "simpleValue", value=v["initialValue"])
    _add_source(var, v.get("sourceId"))
    _documentation(var, comment if comment is not None else v.get("comment"))
    return var


def _st_body(parent: ET.Element, text: str) -> None:
    body = _el(parent, "body")
    st = _el(body, "ST")
    # <xhtml:xhtml> as CODESYS writes it: read by truST, IronPLC and CODESYS. (IronPLC 0.256
    # takes the text of an <xhtml:xhtml> child only, not of <xhtml:p>.)
    p = ET.SubElement(st, f"{{{XHTML}}}xhtml")
    p.text = text


def direct_address(sig: dict, diags: Diagnostics) -> str | None:
    """IEC direct address for a signal: '0.1' on an input BOOL -> '%IX0.1'.

    Accepts the bare AR APC LogicalAddress ('0.1', '4') or an address that already
    names area and size ('%IX0.1', 'I0.1', 'IW4'). Returns None for internal signals.
    """
    if sig["direction"] == "internal":
        return None
    area = "I" if sig["direction"] == "input" else "Q"
    size = ADDRESS_SIZE.get(sig["dataType"].upper())
    raw = sig["address"].strip()
    m = re.fullmatch(r"%?([IQM])([XBWDL])?(\d+(?:\.\d+)*)", raw, re.IGNORECASE)
    if m:
        area_given, size_given, nums = m.group(1).upper(), (m.group(2) or "").upper(), m.group(3)
        if area_given != area:
            diags.warning("address-area", f"Signal '{sig['name']}' is an {sig['direction']} but its address "
                          f"'{raw}' names area {area_given}; using it unchanged.", sig["sourceId"])
            area = area_given
        size = size_given or size
    elif re.fullmatch(r"\d+(?:\.\d+)*", raw):
        nums = raw
    else:
        diags.warning("address-unparsed", f"Signal '{sig['name']}' has address '{raw}', which is not an IEC "
                      "direct address; it is generated without an address.", sig["sourceId"])
        return None
    if size is None:
        diags.warning("address-type", f"Signal '{sig['name']}' has data type {sig['dataType']}, which has no "
                      "direct-address size; it is generated without an address.", sig["sourceId"])
        return None
    if size == "X" and "." not in nums:
        nums = f"{nums}.0"
    return f"%{area}{size}{nums}"


@dataclass
class Result:
    path: Path
    diagnostics: Diagnostics
    configuration: str
    resource: str
    task: str
    programs: dict  # application name -> (program type, instance name)
    signals: list  # signals written as resource globals, in order


def sequence_body(t: dict) -> tuple[str, list[str], str]:
    """ST state machine with the 4diac ECC semantics of gen4diac.

    Per call: if no step is active yet, the initial step becomes active; otherwise the
    first transition (in listed order) from the active step whose condition is TRUE
    fires. Then the action of the (new) active step runs. At most one transition per
    call; no transition fired means the step stays and its action runs again.
    Returns (body text, step enumeration literals, enum type name).
    """
    seq = t["sequence"]
    # Literals carry the sequence name and are used without the type prefix (Type#Value is
    # IEC but not read by every tool, e.g. IronPLC 0.256), so they must be unique on their own.
    none = ident(f"{t['name']}_NONE")
    scope = NameScope({none} | IEC_KEYWORDS)
    lit = {s["name"]: scope.take(f"{t['name']}_{s['name']}") for s in seq["steps"]}
    enum_name = f"{t['name']}_Step"
    initial = next((s for s in seq["steps"] if s["initial"]), seq["steps"][0])
    ind = "    "
    # No comment before the first or after the last statement of a body: IronPLC 0.256
    # rejects that in PLCopen XML (it accepts the same text as an .st file).
    lines = [
        f"IF ActiveStep = {none} THEN",
        f"{ind}ActiveStep := {lit[initial['name']]};",
        "ELSE",
        f"{ind}CASE ActiveStep OF",
    ]
    for s in seq["steps"]:
        outs = [tr for tr in seq["transitions"] if tr["from"] == s["name"] and tr["to"] in lit]
        if not outs:
            continue
        lines.append(f"{ind*2}{lit[s['name']]}:")
        for k, tr in enumerate(outs):
            kw = "IF" if k == 0 else "ELSIF"
            lines.append(f"{ind*3}{kw} {tr['condition'].strip()} THEN (* {tr['name']} *)")
            lines.append(f"{ind*4}ActiveStep := {lit[tr['to']]};")
        lines.append(f"{ind*3}END_IF;")
    lines += [f"{ind}END_CASE;", "END_IF;", "", "CASE ActiveStep OF"]
    for s in seq["steps"]:
        lines.append(f"{ind}{lit[s['name']]}: (* step {s['name']} *)")
        body = [ln for ln in s["action"].rstrip().splitlines()] or [";"]
        lines += [f"{ind*2}{ln}" if ln.strip() else "" for ln in body]
    lines.append("END_CASE;")
    return "\n".join(lines) + "\n", [none] + [lit[s["name"]] for s in seq["steps"]], enum_name


def generate(plan: dict, target: dict, out_file: str | Path) -> Result:
    """Write the PLCopen XML file for ``plan``. ``target`` supplies the derived options
    (``cycleTime``, ``resource.name``, ``task``), never anything from AML."""
    out_file = Path(out_file)
    diags = Diagnostics()
    if any(d["severity"] == "error" for d in plan["diagnostics"]):
        diags.error("plan-has-errors", "The build plan contains errors; fix the AML file first.")
        return Result(out_file, diags, "", "", "", {}, [])

    date = plan["source"].get("lastWritingDate") or "1970-01-01"
    project = _el(None, "project")
    _el(project, "fileHeader", companyName="AML Control Bridge", productName="amlbridge",
        productVersion=__version__, creationDateTime=f"{date}T00:00:00")
    ch = _el(project, "contentHeader", name=ident(plan["project"]["name"]))
    ci = _el(ch, "coordinateInfo")
    for lang in ("fbd", "ld", "sfc"):
        _el(_el(ci, lang), "scaling", x="1", y="1")

    types = _el(project, "types")
    dts = _el(types, "dataTypes")
    pous = _el(types, "pous")

    user_types = {dt["name"] for dt in plan["dataTypes"]}
    seq_enums: dict[str, tuple[str, list[str]]] = {}
    for t in plan["componentTypes"]:
        if t["kind"] == "sequence":
            body, literals, enum_name = sequence_body(t)
            seq_enums[t["name"]] = (enum_name, literals, body)
            user_types.add(enum_name)

    # ---- data types
    for dt in plan["dataTypes"]:
        d = _el(dts, "dataType", name=dt["name"])
        base = _el(d, "baseType")
        if dt["kind"] == "struct":
            st = _el(base, "struct")
            for m in dt.get("members", []):
                _variable(st, m, user_types)
        else:
            en = _el(_el(base, "enum"), "values")
            for v in dt.get("values", []):
                _el(en, "value", name=v["name"], value=str(v["value"]))
        _add_source(d, dt["sourceId"])
    for tname, (enum_name, literals, _) in seq_enums.items():
        d = _el(dts, "dataType", name=enum_name)
        en = _el(_el(_el(d, "baseType"), "enum"), "values")
        for lit in literals:
            _el(en, "value", name=lit)
        _documentation(d, f"Steps of sequence {tname}; {literals[0]} = not started yet")

    # ---- component types as function blocks
    for t in plan["componentTypes"]:
        pou = _el(pous, "pou", name=t["name"], pouType="functionBlock")
        iface = _el(pou, "interface")
        for section, vars_ in (("inputVars", t["inputs"]), ("outputVars", t["outputs"])):
            if vars_:
                sec = _el(iface, section)
                for v in vars_:
                    _variable(sec, v, user_types)
        locals_ = list(t["internals"])
        if t["kind"] == "sequence":
            enum_name = seq_enums[t["name"]][0]
            locals_.append({"name": "ActiveStep", "dataType": enum_name, "initialValue": seq_enums[t["name"]][1][0],
                            "comment": "active step of the sequence"})
        if locals_:
            sec = _el(iface, "localVars")
            for v in locals_:
                _variable(sec, v, user_types)
        if t["kind"] == "sequence":
            text = seq_enums[t["name"]][2]
        elif t.get("body") and t["body"]["text"].strip():
            if t["body"].get("language", "ST").upper() != "ST":
                diags.warning("body-language", f"Body of '{t['name']}' is {t['body']['language']}, not ST; "
                              "an empty body is generated.", t["sourceId"])
                text = ";\n"
            else:
                text = t["body"]["text"]
        else:
            text = ";\n"
        _st_body(pou, text)
        _add_source(pou, t["sourceId"])
        _documentation(pou, t.get("comment"))

    # ---- applications as programs
    signal_by_name = {s["name"]: s for s in plan["signals"]}
    controllers = {c["sourceId"]: c for c in plan["hardware"]["controllers"]}
    programs: dict = {}
    used_signals: list[dict] = []
    seen: set[str] = set()
    for c in plan["connections"]:
        for end in (c["from"], c["to"]):
            if "signal" in end and end["signal"] not in seen:
                seen.add(end["signal"])
                used_signals.append(signal_by_name[end["signal"]])
    order = {s["name"]: k for k, s in enumerate(plan["signals"])}
    used_signals.sort(key=lambda s: (s["direction"] != "input", order[s["name"]]))

    type_by_name = {t["name"]: t for t in plan["componentTypes"]}
    for app in plan["applications"]:
        prog_name = ident(app["name"])
        pou = _el(pous, "pou", name=prog_name, pouType="program")
        iface = _el(pou, "interface")
        if used_signals:
            ext = _el(iface, "externalVars")
            for s in used_signals:
                _variable(ext, {"name": s["name"], "dataType": s["dataType"]}, user_types, comment="")
        loc = _el(iface, "localVars")
        for comp in app["components"]:
            _variable(loc, {"name": comp["name"], "dataType": comp["type"], "sourceId": comp["sourceId"]},
                      user_types, comment="")

        comp_names = {c["name"] for c in app["components"]}
        conns = [c for c in plan["connections"]
                 if c["from"].get("component") in comp_names or c["to"].get("component") in comp_names]
        lines = []
        for comp in _topo_order(app["components"], conns):
            t = type_by_name[comp["type"]]
            args = []
            for port in t["inputs"]:
                src = None
                for c in conns:
                    if c["to"].get("component") == comp["name"] and c["to"]["port"] == port["name"]:
                        f = c["from"]
                        src = f["signal"] if "signal" in f else f"{f['component']}.{f['port']}"
                if src is None:
                    src = next((p["value"] for p in comp.get("parameters", []) if p["name"] == port["name"]), None)
                if src is not None:
                    args.append(f"{port['name']} := {src}")
            lines.append(f"{comp['name']}({', '.join(args)});")
        for c in conns:
            if "signal" in c["to"] and "component" in c["from"]:
                lines.append(f"{c['to']['signal']} := {c['from']['component']}.{c['from']['port']};")
        _st_body(pou, "\n".join(lines) + "\n")
        _add_source(pou, app["sourceId"])
        _documentation(pou, "Generated by amlbridge: read inputs, components in data-flow order, write outputs.")
        programs[app["name"]] = (prog_name, f"{prog_name}_Instance")

    # ---- instances: one configuration per controller of the first application
    app0 = plan["applications"][0] if plan["applications"] else None
    ctrl = controllers.get(app0["controller"]) if app0 else None
    cfg_name = ident(ctrl["name"]) if ctrl else "Configuration"
    res_name = target.get("resource", {}).get("name", "Resource")
    task_name = target.get("task", {}).get("name", "MainTask")
    cycle = target.get("cycleTime", "T#50ms")
    insts = _el(project, "instances")
    cfgs = _el(insts, "configurations")
    cfg = _el(cfgs, "configuration", name=cfg_name)
    res = _el(cfg, "resource", name=res_name)
    task = _el(res, "task", name=task_name, interval=cycle, priority="1")
    for app in plan["applications"]:
        ptype, pinst = programs[app["name"]]
        _el(task, "pouInstance", name=pinst, typeName=ptype)
    if used_signals:
        gv = _el(res, "globalVars", name=target.get("plcopen", {}).get("signalListName", "IO"))
        decls = []
        for s in used_signals:
            addr = direct_address(s, diags)
            _variable(gv, {"name": s["name"], "dataType": s["dataType"], "sourceId": s["sourceId"]},
                      user_types, address=addr, comment=s.get("comment"))
            decls.append(f"    {s['name']}{' AT ' + addr if addr else ''} : {s['dataType']};")
        if target.get("plcopen", {}).get("interfaceAsPlainText"):
            # Same declarations as text, in the addData form CODESYS exports and several importers
            # read in preference to <variable> (truST 0.44 drops the address attribute otherwise).
            add = _el(gv, "addData")
            data = _el(add, "data", name=PLAINTEXT_URI, handleUnknown="discard")
            txt = ET.SubElement(_el(data, "InterfaceAsPlainText"), f"{{{XHTML}}}xhtml")
            txt.text = "VAR_GLOBAL\n" + "\n".join(decls) + "\nEND_VAR\n"
    if ctrl:
        _add_source(cfg, ctrl["sourceId"])

    ET.indent(project, space="\t")
    out_file.parent.mkdir(parents=True, exist_ok=True)
    data = ET.tostring(project, encoding="unicode", xml_declaration=False)
    out_file.write_text('<?xml version="1.0" encoding="utf-8"?>\n' + data + "\n", encoding="utf-8", newline="\n")
    return Result(out_file, diags, cfg_name, res_name, task_name, programs, used_signals)
