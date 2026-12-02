"""APC-Bridge-Ext 0.1 reader: component types, sequences, data types,
control applications and their links."""

from __future__ import annotations

from typing import Any

from .. import st
from amlbridge.diagnostics import Diagnostics
from . import apc14
from .caex import Index, Node, attr_value, find_attr, roles_of, sub_attrs, suc_roles

PROFILE = "APC-Bridge-Ext 0.1.0"
DOCUMENT_IDENTIFIER = "APC-Bridge-Ext"

R = "APCBridgeExtRoleClassLib/"
I = "APCBridgeExtInterfaceClassLib/"
ROLE_APP = R + "ControlApplication"
ROLE_COMPONENT_TYPE = R + "ComponentType"
ROLE_SEQUENCE_TYPE = R + "SequenceType"
ROLE_STEP = R + "Step"
ROLE_TRANSITION = R + "Transition"
ROLE_INSTANCE = R + "ComponentInstance"
ROLE_STRUCT = R + "StructuredType"
ROLE_ENUM = R + "EnumeratedType"
ICL_INPUT = I + "ComponentInput"
ICL_OUTPUT = I + "ComponentOutput"

LIBRARIES = ("APCBridgeExtRoleClassLib", "APCBridgeExtInterfaceClassLib")

# attributes of an instance that come from the type and are not parameters
_TYPE_ATTRS = {"body", "comment", "internalvars"}


def _var(name: str, dtype: str, initial: str | None, comment: str | None, sid: str | None) -> dict:
    d = {"name": name, "dataType": dtype}
    if initial not in (None, ""):
        d["initialValue"] = initial
    if comment:
        d["comment"] = comment
    if sid:
        d["sourceId"] = sid
    return d


def _resolve_type(raw: str | None, user_types: set[str]) -> str | None:
    if raw is None:
        return None
    t = apc14.normalize_data_type(raw)
    if t:
        return t
    for u in user_types:
        if u.lower() == raw.strip().lower():
            return u
    return None


def read_data_types(index: Index, diags: Diagnostics) -> list[dict]:
    out = []
    for n in index.nodes:
        roles = roles_of(n.ie)
        if ROLE_STRUCT in roles:
            members = []
            for a in sub_attrs(n.ie):
                members.append(_var(a.name, attr_value(a, "DataType") or "", attr_value(a, "InitialValue"),
                                    attr_value(a, "Comment"), f"{n.id}#{a.name}"))
            out.append({"sourceId": n.id, "name": n.name, "kind": "struct", "members": members})
        elif ROLE_ENUM in roles:
            values = []
            for k, a in enumerate(sub_attrs(n.ie)):
                v = a.value
                values.append({"name": a.name, "value": int(v) if v not in (None, "") else k})
            out.append({"sourceId": n.id, "name": n.name, "kind": "enum", "values": values})
    names = {t["name"] for t in out}
    for t in out:
        for m in t.get("members", []):
            r = _resolve_type(m["dataType"], names)
            if r is None:
                diags.error("member-data-type", f"Member '{m['name']}' of '{t['name']}' has unknown data type '{m['dataType']}'.", t["sourceId"])
            else:
                m["dataType"] = r
    return out


def read_component_types(index: Index, user_types: set[str], diags: Diagnostics) -> list[dict]:
    out = []
    for path, suc in index.sucs.items():
        roles = suc_roles(suc)
        is_seq = ROLE_SEQUENCE_TYPE in roles
        if not (is_seq or ROLE_COMPONENT_TYPE in roles):
            continue
        ctype: dict[str, Any] = {
            "sourceId": suc.id or path,
            "name": suc.name,
            "libraryPath": path,
            "kind": "sequence" if is_seq else "function",
            "comment": attr_value(suc, "Comment") or "",
            "inputs": [],
            "outputs": [],
            "internals": [],
        }
        for x in suc.external_interfaces or []:
            if x.ref_base_class_path not in (ICL_INPUT, ICL_OUTPUT):
                continue
            raw = attr_value(x, "DataType")
            dtype = _resolve_type(raw, user_types)
            if dtype is None:
                diags.error("port-data-type", f"Port '{suc.name}.{x.name}' has unknown data type '{raw}'.", x.id)
                dtype = raw or ""
            v = _var(x.name, dtype, attr_value(x, "InitialValue"), attr_value(x, "Comment"), x.id)
            ctype["inputs" if x.ref_base_class_path == ICL_INPUT else "outputs"].append(v)
        iv = find_attr(suc, "InternalVars")
        for a in sub_attrs(iv) if iv is not None else []:
            raw = attr_value(a, "DataType")
            dtype = _resolve_type(raw, user_types)
            if dtype is None:
                diags.error("internal-data-type", f"Internal variable '{suc.name}.{a.name}' has unknown data type '{raw}'.", ctype["sourceId"])
                dtype = raw or ""
            # CAEX attributes have no ID; the source ID is the owner ID plus the attribute path.
            ctype["internals"].append(_var(a.name, dtype, attr_value(a, "InitialValue"), attr_value(a, "Comment"),
                                           f"{ctype['sourceId']}#InternalVars/{a.name}"))

        declared = {v["name"] for k in ("inputs", "outputs", "internals") for v in ctype[k]}
        _check_unique(ctype, diags)
        body_attr = find_attr(suc, "Body")
        body = body_attr.value if body_attr is not None else None
        if body not in (None, "") and str(body).strip():
            lang = attr_value(body_attr, "Language") or "ST"
            ctype["body"] = {"language": lang, "text": _norm_text(str(body))}
            if lang.upper() == "ST":
                _check_st(ctype, ctype["body"]["text"], declared, diags, statements=True, what="body")
        if is_seq:
            ctype["sequence"] = _read_sequence(suc, ctype, declared, diags)
            if "body" in ctype:
                diags.warning("sequence-body-ignored", f"Sequence type '{suc.name}' has a Body; the steps define its behaviour and the Body is ignored.", ctype["sourceId"])
                del ctype["body"]
        elif "body" not in ctype:
            diags.info("empty-body", f"Component type '{suc.name}' has no body; generators emit an empty skeleton.", ctype["sourceId"])
        out.append(ctype)
    return out


def _norm_text(s: str) -> str:
    s = s.replace("\r\n", "\n").replace("\r", "\n")
    return s.strip("\n") + "\n"


def _check_unique(ctype: dict, diags: Diagnostics) -> None:
    seen: set[str] = set()
    for k in ("inputs", "outputs", "internals"):
        for v in ctype[k]:
            if v["name"].lower() in seen:
                diags.error("duplicate-variable", f"'{ctype['name']}' declares '{v['name']}' twice.", ctype["sourceId"])
            seen.add(v["name"].lower())


def _check_st(ctype: dict, text: str, declared: set[str], diags: Diagnostics, *, statements: bool,
              what: str, strict: bool = False, sid: str | None = None) -> None:
    sid = sid or ctype["sourceId"]
    try:
        if statements:
            use = st.stmt_vars(st.parse_statements(text))
            names = use.read | use.written
            bad_writes = [w for w in use.written if w.lower() in {v["name"].lower() for v in ctype["inputs"]}]
            for w in sorted(bad_writes):
                diags.warning("st-writes-input", f"{what} of '{ctype['name']}' assigns input '{w}'.", sid)
        else:
            names = set(st.expr_vars(st.parse_expression(text)))
    except st.STSyntaxError as e:
        sev = diags.error if strict else diags.info
        sev("st-unparsed", f"{what} of '{ctype['name']}' is outside the ST subset the reader checks ({e}); carried as opaque text.", sid)
        return
    for n in st.undeclared(names, declared):
        (diags.error if strict else diags.warning)(
            "st-undeclared", f"{what} of '{ctype['name']}' uses undeclared identifier '{n}'.", sid)


def _read_sequence(suc: Any, ctype: dict, declared: set[str], diags: Diagnostics) -> dict:
    steps, transitions = [], []
    for c in suc.internal_elements or []:
        roles = roles_of(c)
        if ROLE_STEP in roles:
            action = attr_value(c, "Action") or ""
            step = {"sourceId": c.id, "name": c.name,
                    "initial": (attr_value(c, "Initial") or "").lower() == "true",
                    "action": _norm_text(action) if action.strip() else ""}
            if step["action"]:
                _check_st(ctype, step["action"], declared, diags, statements=True,
                          what=f"action of step '{c.name}'", strict=True, sid=c.id)
            steps.append(step)
        elif ROLE_TRANSITION in roles:
            cond = (attr_value(c, "Condition") or "").strip()
            tr = {"sourceId": c.id, "name": c.name, "from": attr_value(c, "From") or "",
                  "to": attr_value(c, "To") or "", "condition": cond or "TRUE"}
            _check_st(ctype, tr["condition"], declared, diags, statements=False,
                      what=f"condition of transition '{c.name}'", strict=True, sid=c.id)
            transitions.append(tr)
    names = {s["name"] for s in steps}
    initial = [s for s in steps if s["initial"]]
    if len(initial) != 1:
        diags.error("sequence-initial-step", f"Sequence '{ctype['name']}' must have exactly one initial step (has {len(initial)}).", ctype["sourceId"])
    for t in transitions:
        for end in ("from", "to"):
            if t[end] not in names:
                diags.error("transition-unknown-step", f"Transition '{t['name']}' refers to unknown step '{t[end]}'.", t["sourceId"])
    reachable = {s["name"] for s in initial}
    changed = True
    while changed:
        changed = False
        for t in transitions:
            if t["from"] in reachable and t["to"] not in reachable:
                reachable.add(t["to"])
                changed = True
    for s in steps:
        if s["name"] not in reachable and initial:
            diags.warning("step-unreachable", f"Step '{s['name']}' of '{ctype['name']}' cannot be reached from the initial step.", s["sourceId"])
    return {"steps": steps, "transitions": transitions}


def read_applications(index: Index, types: list[dict], signals_by_iid: dict[str, dict],
                      controllers: set[str], diags: Diagnostics) -> tuple[list[dict], list[dict]]:
    type_by_path = {t["libraryPath"]: t for t in types}
    apps, connections = [], []
    port_index: dict[str, tuple[dict, dict, str]] = {}  # interface id -> (component, port var, "input"/"output")
    for n in index.nodes:
        if ROLE_APP not in roles_of(n.ie):
            continue
        ctrl = attr_value(n.ie, "AssignedController")
        if ctrl not in controllers:
            if len(controllers) == 1:
                diags.warning("app-controller", f"Control application '{n.name}' names controller '{ctrl}', which is not a CPU in the file; using the only CPU.", n.id)
                ctrl = next(iter(controllers))
            else:
                diags.error("app-controller", f"Control application '{n.name}' has no valid AssignedController.", n.id)
        app = {"sourceId": n.id, "name": n.name, "controller": ctrl, "components": []}
        for c in n.children:
            if ROLE_INSTANCE not in roles_of(c.ie):
                continue
            path = c.ie.ref_base_system_unit_path
            t = type_by_path.get(path or "")
            if t is None:
                diags.error("instance-type", f"Component '{c.name}' refers to unknown component type '{path}'.", c.id)
                continue
            comp = {"sourceId": c.id, "name": c.name, "type": t["name"], "parameters": []}
            ports = {p["name"].lower(): ("input", p) for p in t["inputs"]}
            ports.update({p["name"].lower(): ("output", p) for p in t["outputs"]})
            for x in c.ie.external_interfaces or []:
                hit = ports.get(x.name.lower())
                if hit is None:
                    diags.error("instance-port", f"Component '{c.name}' has interface '{x.name}', which type '{t['name']}' does not declare.", x.id)
                    continue
                kind, var = hit
                expected = ICL_INPUT if kind == "input" else ICL_OUTPUT
                if x.ref_base_class_path != expected:
                    diags.error("instance-port-class", f"Interface '{c.name}.{x.name}' should use class {expected}.", x.id)
                port_index[x.id] = (comp, var, kind)
            for a in sub_attrs(c.ie):
                if a.name.lower() in _TYPE_ATTRS:
                    continue
                hit = ports.get(a.name.lower())
                if hit is None or hit[0] != "input":
                    diags.warning("instance-attribute", f"Attribute '{a.name}' of component '{c.name}' is not an input of '{t['name']}'; ignored.", c.id)
                    continue
                if a.value not in (None, ""):
                    comp["parameters"].append({"port": hit[1]["name"], "value": str(a.value)})
            app["components"].append(comp)
        apps.append(app)

    seen_targets: dict[tuple, str] = {}
    for owner, link in index.links:
        a, b = link.ref_partner_side_a, link.ref_partner_side_b
        if a not in port_index and b not in port_index:
            continue
        ends = []
        for iid in (a, b):
            if iid in port_index:
                comp, var, kind = port_index[iid]
                ends.append(("port", {"component": comp["name"], "port": var["name"]}, kind, var["dataType"], iid))
            elif iid in signals_by_iid:
                sig = signals_by_iid[iid]
                # an input signal is a source, an output signal is a sink
                kind = "output" if sig["direction"] == "input" else "input"
                ends.append(("signal", {"signal": sig["name"]}, kind, sig["dataType"], iid))
            else:
                ends = []
                diags.error("link-partner", f"InternalLink '{link.name}' connects a component port to an unsupported or missing interface '{iid}'.", link.id if getattr(link, "id", None) else None)
                break
        if len(ends) != 2:
            continue
        src = [e for e in ends if e[2] == "output"]
        dst = [e for e in ends if e[2] == "input"]
        lid = getattr(link, "id", None) or f"{a}->{b}"
        if len(src) != 1 or len(dst) != 1:
            diags.error("link-direction", f"InternalLink '{link.name}' must connect a source (output port or input signal) to a sink (input port or output signal).", lid)
            continue
        s, d = src[0], dst[0]
        if s[0] == "signal" and d[0] == "signal":
            diags.error("link-signal-signal", f"InternalLink '{link.name}' connects two signals directly.", lid)
            continue
        if s[3].lower() != d[3].lower():
            diags.error("link-data-type", f"InternalLink '{link.name}' connects {s[3]} to {d[3]}.", lid)
        key = tuple(sorted(d[1].items()))
        if key in seen_targets:
            diags.error("multiple-drivers", f"'{_end_name(d[1])}' is driven by more than one source.", lid)
        seen_targets[key] = lid
        connections.append({"sourceId": lid, "name": link.name, "from": s[1], "to": d[1]})
    return apps, connections


def _end_name(e: dict) -> str:
    return e.get("signal") or f"{e['component']}.{e['port']}"
