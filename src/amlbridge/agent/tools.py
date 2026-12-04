"""The operations an AI assistant can call, shared by the MCP server and ``amlbridge tool``.

Every tool takes a JSON object and returns a JSON object. A tool works inside one
workspace folder (the folder the server was started in, or ``--root``) and refuses paths
outside it. Tools that change files have ``dry_run``; every change is parsed before it is
written, so a file is never left half-edited, and each result carries the change as a
unified diff and the outcome of the type check.
"""

from __future__ import annotations

import contextlib
import difflib
import io
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

MODEL_SUFFIXES = (".amlt", ".aml")
SKIP_DIRS = {"node_modules", "__pycache__", ".git", ".venv", "venv", "dist", "build", "lib", "out"}
LIB_DEF_TAGS = ("RoleClassLib", "InterfaceClassLib", "AttributeTypeLib")
SCOPE_RULE = ("Role classes, interface classes and attribute types come from libraries and are outside the "
              "editing scope: model system unit classes and instances of them, and import or reference the "
              "library classes you need (see aml_find_classes / aml_describe_class).")


class ToolError(Exception):
    """A problem the assistant can fix (a wrong path, a syntax error in its text)."""


@dataclass(frozen=True)
class Tool:
    name: str
    title: str
    description: str
    schema: dict
    run: Callable[["Workspace", dict], dict]
    read_only: bool = True


class Workspace:
    def __init__(self, root: Path | str | None = None, libs: list[Path] | None = None):
        self.root = Path(root or os.getcwd()).resolve()
        self.extra_libs = list(libs or [])

    # ------------------------------------------------------------- paths
    def path(self, given: str | None, must_exist: bool = True) -> Path:
        if not given:
            raise ToolError("a file path is needed")
        p = Path(given).expanduser()
        p = (p if p.is_absolute() else self.root / p).resolve()
        if p != self.root and self.root not in p.parents:
            raise ToolError(f"{given}: outside the workspace folder {self.root}")
        if must_exist and not p.exists():
            raise ToolError(f"{given}: file not found")
        return p

    def rel(self, p: Path | str) -> str:
        p = Path(p)
        try:
            return p.resolve().relative_to(self.root).as_posix()
        except ValueError:
            return str(p)

    def libraries(self, model: Path | None = None):
        from ..amlt import installed

        # Without a model, the 'libs' folder of the workspace folder is the project library folder.
        try:
            return installed(model if model is not None else self.root / "model.amlt", self.extra_libs)
        except ValueError as e:
            raise ToolError(str(e)) from None


# ------------------------------------------------------------------ helpers


def _model_path(ws: Workspace, args: dict, must_exist: bool = True) -> Path:
    p = ws.path(args.get("file"), must_exist)
    if p.suffix.lower() == ".amlx":
        raise ToolError(f"{args.get('file')}: .amlx containers are not supported by these tools yet; "
                        "unpack the .aml file inside it")
    if p.suffix.lower() not in MODEL_SUFFIXES:
        raise ToolError(f"{args.get('file')}: not an AML model (.amlt or .aml)")
    return p


def _amlt_only(ws: Workspace, p: Path, args: dict) -> None:
    if p.suffix.lower() != ".amlt":
        raise ToolError(f"{args.get('file')}: CAEX XML is read only here. Convert it with aml_convert "
                        f"(to: \"amlt\"), edit the .amlt file, and convert it back when you need the XML")


def _amlt_error(ws: Workspace, e, entry: Path) -> dict:
    f = ws.rel(e.file) if getattr(e, "file", None) else ws.rel(entry)
    return {"file": f, "line": e.line, "column": e.col, "severity": "error", "code": "syntax", "message": e.msg}


def _check(ws: Workspace, p: Path, override: str | None = None) -> dict:
    """Type check of a model (with ``override`` as the text of ``p``)."""
    from ..amlt import AmltError, XmlError, check, parse_text, parse_xml, project

    libs = ws.libraries(p)
    try:
        if p.suffix.lower() == ".amlt":
            read = project.Reader({p: override} if override is not None else {})
            entry = project.entry_of(p, read)
            doc = parse_text(read(entry), libs, path=entry, read=read)
        else:
            entry = p
            doc = parse_xml(override.encode("utf-8") if override is not None else p.read_bytes())
    except AmltError as e:
        return {"ok": False, "errors": 1, "warnings": 0, "findings": [_amlt_error(ws, e, p)]}
    except XmlError as e:
        return {"ok": False, "errors": 1, "warnings": 0,
                "findings": [{"file": ws.rel(p), "line": 0, "severity": "error", "code": "xml", "message": str(e)}]}
    findings = [{"file": ws.rel(f.file) if f.file else ws.rel(entry), "line": f.line, "severity": f.severity,
                 "code": f.code, "message": f.message} for f in check(doc, libs)]
    n_err = sum(1 for f in findings if f["severity"] == "error")
    return {"ok": n_err == 0, "errors": n_err, "warnings": len(findings) - n_err, "findings": findings}


def _diff(ws: Workspace, p: Path, old: str, new: str, limit: int = 400) -> str:
    lines = list(difflib.unified_diff(old.splitlines(keepends=True), new.splitlines(keepends=True),
                                      f"a/{ws.rel(p)}", f"b/{ws.rel(p)}"))
    if len(lines) > limit:
        lines = lines[:limit] + [f"... ({len(lines) - limit} more diff lines)\n"]
    return "".join(lines)


def _lib_defs(text: str, libs, p: Path) -> dict[str, str]:
    """The role class, interface class and attribute type libraries a text defines, as XML."""
    from ..amlt import parse_text, project
    from ..amlt.xmlmodel import Document, serialize

    read = project.Reader({p: text})
    entry = project.entry_of(p, read)
    doc = parse_text(read(entry), libs, path=entry, read=read)
    out = {}
    for n in doc.root.elements:
        if n.tag in LIB_DEF_TAGS:
            out[f"{n.tag} {n.get('Name')}"] = serialize(Document(n)).decode("utf-8")
    return out


def _write(ws: Workspace, p: Path, old: str, new: str, dry_run: bool) -> dict:
    """Checks the scope rule, parses, writes and type checks a new text of an .amlt file."""
    from ..amlt import AmltError

    libs = ws.libraries(p)
    try:
        before = _lib_defs(old, libs, p) if old else {}
        after = _lib_defs(new, libs, p)
    except AmltError as e:
        raise ToolError("the new text does not parse, nothing was written: "
                        + json.dumps(_amlt_error(ws, e, p))) from None
    changed = sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))
    if changed:
        raise ToolError(f"nothing was written: the change would create or change {', '.join(changed)}. "
                        + SCOPE_RULE)
    result = _check(ws, p, override=new)
    diff = _diff(ws, p, old, new)
    if not dry_run and new != old:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(new, encoding="utf-8", newline="\n")
    return {"file": ws.rel(p), "written": not dry_run and new != old, "unchanged": new == old,
            "diff": diff, "check": result}


def _drop_empty(d: dict) -> dict:
    return {k: v for k, v in d.items() if v not in (None, "", [], {})}


def _class_entry(libs, path: str, c) -> dict:
    from ..amlt.diagram import _value

    base = c.node.get("RefBaseClassPath")
    return {"path": path, "kind": c.kind, "name": path.rsplit("/", 1)[-1],
            "base": base or None, "doc": _value(c.node, "Description") or None}


def _usage(path: str, kind: str) -> str:
    lib, *rest = path.split("/")
    name = rest[-1] if rest else path
    if kind == "role":
        return (f"from {lib} import {name}   // then write '{name} MyElement {{ ... }}' for an element with "
                f"this role, or 'supports {name}' in a unitclass")
    if kind == "unit":
        return f"from {lib} import {name}   // then write '{name} MyInstance {{ ... }}' for an instance"
    return (f"from {lib} import {name}   // then write '{name} PortName' inside an element or unitclass "
            f"for an interface of this class")


# ------------------------------------------------------------------ tools


def t_guide(ws: Workspace, a: dict) -> dict:
    from . import guide

    return {"guide": guide()}


def t_list_models(ws: Workspace, a: dict) -> dict:
    base = ws.path(a.get("folder") or ".")
    found = []
    for dirpath, dirnames, filenames in os.walk(base):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith(".") and d not in SKIP_DIRS)
        for f in sorted(filenames):
            if f.lower().endswith(MODEL_SUFFIXES + (".amlx",)):
                p = Path(dirpath) / f
                found.append({"file": ws.rel(p), "format": p.suffix.lower()[1:], "bytes": p.stat().st_size,
                              "library": Path(dirpath).name == "libs"})
                if len(found) >= 500:
                    return {"root": str(ws.root), "models": found, "truncated": True}
    return {"root": str(ws.root), "models": found}


def t_list_libraries(ws: Workspace, a: dict) -> dict:
    model = ws.path(a["model"]) if a.get("model") else None
    libs = ws.libraries(model)
    out = []
    for name in sorted(libs.libs):
        kinds: dict[str, int] = {}
        for p, c in libs.classes.items():
            if p.startswith(name + "/"):
                kinds[c.kind] = kinds.get(c.kind, 0) + 1
        out.append({"name": name, "origin": libs.libs[name], "classes": kinds})
    return {"libraries": out}


def t_library_classes(ws: Workspace, a: dict) -> dict:
    model = ws.path(a["model"]) if a.get("model") else None
    libs = ws.libraries(model)
    lib = libs.library(a.get("library") or "")
    if lib is None:
        raise ToolError(f"library {a.get('library')!r} is not installed; see aml_list_libraries")
    kind = a.get("kind")
    items = [_class_entry(libs, p, c) for p, c in libs.classes.items()
             if p.startswith(lib + "/") and (not kind or c.kind == kind)]
    return {"library": lib, "origin": libs.libs[lib], "classes": items}


def t_find_classes(ws: Workspace, a: dict) -> dict:
    model = ws.path(a["model"]) if a.get("model") else None
    libs = ws.libraries(model)
    q = (a.get("query") or "").strip().lower()
    if not q:
        raise ToolError("query is empty")
    kind, limit = a.get("kind"), int(a.get("limit") or 30)
    words = q.split()
    hits = []
    for p, c in libs.classes.items():
        if kind and c.kind != kind:
            continue
        e = _class_entry(libs, p, c)
        name, hay = e["name"].lower(), (p + " " + (e["doc"] or "")).lower()
        if all(w in hay for w in words):
            score = 0 if name == q else 1 if name.startswith(q) else 2 if q in name else 3
            hits.append((score, len(p), e))
    hits.sort(key=lambda x: (x[0], x[1]))
    return {"query": a.get("query"), "classes": [h[2] for h in hits[:limit]], "more": max(0, len(hits) - limit)}


def t_describe_class(ws: Workspace, a: dict) -> dict:
    from ..amlt.diagram import _attr

    model = ws.path(a["model"]) if a.get("model") else None
    libs = ws.libraries(model)
    path = a.get("path") or ""
    c = libs.resolve(path)
    if c is None:
        lib, _, name = path.rpartition("/")
        cands = libs.find(libs.library(lib) or lib, name) if lib else [x for p, x in libs.classes.items()
                                                                          if p.rsplit("/", 1)[-1] == path]
        if len(cands) == 1:
            c = cands[0]
        else:
            hint = f"; candidates: {', '.join(x.path for x in cands[:10])}" if cands else \
                "; use aml_find_classes to search"
            raise ToolError(f"class {path!r} not found{hint}")
    chain = libs.chain(c)
    attrs = []
    own = {x.path for x in chain}
    for name, n in libs.declared([c]).items():
        src = _origin(libs, chain, n)
        attrs.append(_attr(n, False) | {"declaredIn": src} | ({} if src in own else {"viaRole": True}))
    for d in attrs:
        d.pop("inherited", None)
        for k in [k for k, v in d.items() if v in (None, "")]:
            d.pop(k)
    ifaces = [{"name": n, "class": i.get("RefBaseClassPath")} for n, i in libs.interfaces([c]).items()]
    supports = [x.get("RefRoleClassPath") for k in chain for x in k.node.elements if x.tag == "SupportedRoleClass"]
    roles = [x.get("RefRoleClassPath") for k in chain for x in k.node.elements if x.tag == "RoleRequirements"]
    children = [{"name": x.get("Name"), "class": x.get("RefBaseSystemUnitPath")}
                for x in c.node.elements if x.tag == "InternalElement"]
    out = _class_entry(libs, c.path, c) | {
        "library": c.path.split("/")[0], "origin": libs.libs.get(c.path.split("/")[0], ""),
        "baseChain": [x.path for x in chain[1:]], "attributes": attrs, "interfaces": ifaces,
        "usage": _usage(c.path, c.kind)}
    if c.kind == "unit":
        out |= _drop_empty({"supportedRoles": supports, "roleRequirements": roles, "children": children})
    sub = [p for p, x in libs.classes.items() if x.node.get("RefBaseClassPath") in (c.path, c.path.split("/", 1)[-1])
           and p != c.path]
    if sub:
        out["derivedClasses"] = sub[:50]
    return out


def _origin(libs, chain, attr_node) -> str:
    for k in chain:
        if attr_node in k.node.elements:
            return k.path
    for p, k in libs.classes.items():
        if attr_node in k.node.elements:
            return p
    return ""


def t_read_model(ws: Workspace, a: dict) -> dict:
    from ..amlt import AmltError, XmlError, project, to_text

    p = _model_path(ws, a)
    out = {"file": ws.rel(p)}
    if p.suffix.lower() == ".aml":
        try:
            text = to_text(p.read_bytes(), ws.libraries(p))
        except (XmlError, AmltError, ValueError) as e:
            raise ToolError(f"{a['file']}: cannot read as CAEX XML: {e}") from None
        out |= {"format": "amlt", "convertedFrom": "aml", "readOnly": True,
                "note": "CAEX XML shown as AMLT text. To change it, convert it with aml_convert and edit the .amlt "
                        "file."}
    else:
        text = p.read_text(encoding="utf-8-sig")
        out |= {"format": "amlt", "readOnly": False}
        try:
            entry = project.entry_of(p)
            if entry != p:
                out["partOf"] = ws.rel(entry)
            parser = project.load(entry, ws.libraries(p), lenient_ids=True)
            files = [ws.rel(f) for f in project.files(parser)]
            if len(files) > 1:
                out["projectFiles"] = files
        except (AmltError, OSError, ValueError):
            pass
    if a.get("line_numbers"):
        text = "".join(f"{i:5}| {ln}" for i, ln in enumerate(text.splitlines(keepends=True), 1))
    out["text"] = text
    return out


def t_outline(ws: Workspace, a: dict) -> dict:
    from ..amlt import AmltError, XmlError, diagram, project

    p = _model_path(ws, a)
    libs = ws.libraries(p)
    try:
        if p.suffix.lower() == ".aml":
            m = diagram.model(p.read_bytes(), libs, p, xml=True)
        else:
            read = project.Reader()
            entry = project.entry_of(p, read)
            m = diagram.model(read(entry), libs, path=entry, read=read)
    except AmltError as e:
        raise ToolError("the model does not parse: " + json.dumps(_amlt_error(ws, e, p))) from None
    except XmlError as e:
        raise ToolError(f"{a['file']}: {e}") from None
    els = m["elements"]

    def short(attrs):
        return {x["name"]: (x["value"] if x.get("value") is not None else x.get("default"))
                for x in attrs if x.get("value") is not None or not x.get("inherited")}

    def node(i):
        e = els[i]
        d = {"name": e.get("name"), "path": e.get("path")}
        if e.get("type"):
            d["class" if e["type"]["kind"] == "unit" else "role"] = e["type"]["path"]
        roles = [r["path"] for r in e.get("roles") or [] if r]
        if roles and roles != [d.get("role")]:
            d["roles"] = roles
        ports = [x["name"] for x in e.get("ports", [])]
        if ports:
            d["interfaces"] = ports
        at = short(e.get("attributes", []))
        if at:
            d["attributes"] = at
        kids = [node(k) for k in e.get("children", [])]
        if kids:
            d["children"] = kids
        if e.get("file"):
            d["file"] = ws.rel(e["file"])
        if e.get("line"):
            d["line"] = e["line"]
        return d

    def end(x):
        el = els.get(x.get("element") or "")
        if el is None:
            return x.get("ref")
        return f"{el.get('path') or el.get('name')}.{x['port']}" if x.get("port") else el.get("path")

    return {
        "file": ws.rel(p),
        "hierarchies": [{"name": h["name"], "elements": [node(k) for k in h["children"]]} for h in m["hierarchies"]],
        "links": [{"from": end(l["a"]), "to": end(l["b"]), "name": l.get("name")} for l in m["links"]],
        "systemUnitClasses": [_drop_empty({
            "path": c["path"], "base": (c.get("base") or {}).get("path"),
            "supports": [r["path"] for r in c.get("supports") or [] if r],
            "interfaces": [x["name"] for x in c.get("ports", [])],
            "attributes": short(c.get("attributes", [])), "parts": c.get("parts"),
            "line": c.get("line")}) for c in m["classes"]],
        "imports": m.get("imports", []),
    }


def t_check(ws: Workspace, a: dict) -> dict:
    p = _model_path(ws, a, must_exist=a.get("text") is None)
    return {"file": ws.rel(p)} | _check(ws, p, override=a.get("text"))


def t_calc(ws: Workspace, a: dict) -> dict:
    from ..cli import main

    p = _model_path(ws, a)
    out, err = io.StringIO(), io.StringIO()
    args = ["calc", str(p), "--json"] + [x for lib in ws.extra_libs for x in ("--lib", str(lib))]
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(args)
    if not out.getvalue().strip():
        raise ToolError(err.getvalue().strip() or f"calc failed (exit {code})")
    res = json.loads(out.getvalue())
    for it in res["items"]:
        it["file"] = ws.rel(it["file"])
        for k in ("start", "end", "eol"):
            it.pop(k, None)
        for k in [k for k, v in it.items() if v is None]:
            it.pop(k)
    return {"file": ws.rel(p)} | res


def t_edit(ws: Workspace, a: dict) -> dict:
    from ..amlt import AmltError, diagram, project

    p = _model_path(ws, a)
    _amlt_only(ws, p, a)
    ops = a.get("operations")
    if isinstance(ops, dict):
        ops = [ops]
    if not ops:
        raise ToolError("operations is empty")
    read = project.Reader()
    entry = project.entry_of(p, read)
    if entry.resolve() != p.resolve():
        raise ToolError(f"{a['file']} is a part of {ws.rel(entry)}; edit operations go to that file (or use "
                        "aml_write_model on the part file)")
    libs = ws.libraries(p)
    old = text = read(entry)
    notes = []
    for k, op in enumerate(ops):
        try:
            res = diagram.edit(text, op, libs, path=entry, read=project.Reader({entry: text}))
        except AmltError as e:
            raise ToolError(f"operation {k + 1} ({op.get('op')}): the file does not parse: "
                            + json.dumps(_amlt_error(ws, e, entry)) + "; nothing was written") from None
        except (ValueError, KeyError) as e:
            raise ToolError(f"operation {k + 1} ({op.get('op')}): {e}; nothing was written") from None
        text = res["text"]
        notes += res.get("notes", [])
    out = _write(ws, entry, old, text, bool(a.get("dry_run")))
    if notes:
        out["notes"] = notes
    return out


def t_write_model(ws: Workspace, a: dict) -> dict:
    p = _model_path(ws, a, must_exist=False)
    _amlt_only(ws, p, a)
    text = a.get("text")
    if not isinstance(text, str) or not text.strip():
        raise ToolError("text is empty")
    if not text.endswith("\n"):
        text += "\n"
    old = p.read_text(encoding="utf-8-sig") if p.exists() else ""
    return _write(ws, p, old, text, bool(a.get("dry_run"))) | ({"created": True} if not old and not a.get(
        "dry_run") else {})


def t_convert(ws: Workspace, a: dict) -> dict:
    from ..amlt import AmltError, XmlError, project, to_text, to_xml

    p = _model_path(ws, a)
    to = (a.get("to") or ("aml" if p.suffix.lower() == ".amlt" else "amlt")).lower().lstrip(".")
    if to not in ("aml", "amlt"):
        raise ToolError("to must be \"aml\" or \"amlt\"")
    if to == p.suffix.lower()[1:]:
        raise ToolError(f"{a['file']} is already .{to}")
    out = ws.path(a.get("output") or str(p.with_suffix("." + to)), must_exist=False)
    if out.exists() and not a.get("overwrite"):
        raise ToolError(f"{ws.rel(out)} exists; pass overwrite: true to replace it")
    libs = ws.libraries(p)
    try:
        if to == "amlt":
            out.write_text(to_text(p.read_bytes(), libs), encoding="utf-8", newline="\n")
        else:
            read = project.Reader()
            entry = project.entry_of(p, read)
            out.write_bytes(to_xml(read(entry), libs, path=entry, read=read))
    except AmltError as e:
        raise ToolError("the model does not parse: " + json.dumps(_amlt_error(ws, e, p))) from None
    except XmlError as e:
        raise ToolError(f"{a['file']}: {e}") from None
    return {"file": ws.rel(p), "output": ws.rel(out), "bytes": out.stat().st_size}


# ------------------------------------------------------------------ catalogue

_FILE = {"type": "string", "description": "path of the model, relative to the workspace folder"}
_MODEL = {"type": "string", "description": "optional model file; its 'libs' folder is searched too"}
_KIND = {"type": "string", "enum": ["role", "interface", "unit"],
         "description": "role class, interface class or system unit class"}

EDIT_OPS = """One operation, or a list applied in order (all or nothing). Paths are element paths like \
"Plant/Cell/M1" (instance hierarchy first) and class paths like "DeviceLib/Motor".
  {"op": "addElement", "parent": "Plant/Cell", "cls": "DeviceLib/Motor", "name": "M2"}   instance of a system unit \
class; with "kind": "role" and a role class path in cls, an element that has that role
  {"op": "addHierarchy", "name": "Plant"}
  {"op": "addClass", "name": "Pump", "role": "AutomationMLCSRoleClassLib/.../Actuator", "base": "DeviceLib/Motor", \
"lib": "DeviceLib"}   a new system unit class (role and base are optional)
  {"op": "addPort", "owner": "Plant/Cell/M1", "cls": "AutomationMLInterfaceClassLib/.../SignalInterface", \
"name": "Run"}   an interface of a library interface class
  {"op": "addAttribute", "owner": "Plant/Cell/M1", "name": "Speed", "type": "double", "value": 0.5, "unit": "m/s"}
  {"op": "setAttribute", "owner": "Plant/Cell/M1", "name": "RatedPower", "value": 0.75}
  {"op": "addLink", "a": "Plant/Cell/B1.Detected", "b": "Plant/Cell/A1.DI7", "name": "B1 to DI7"}
  {"op": "delete", "path": "Plant/Cell/M2"}
  {"op": "rename", "path": "Plant/Cell/M1", "name": "Drive1"}   keeps the element's ID"""

TOOLS = [
    Tool("aml_guide", "AML guide for assistants",
         "The AMLT text notation and the modeling rules in one page. Read it once before writing or editing "
         "models.", {"type": "object", "properties": {}}, t_guide),
    Tool("aml_list_models", "List AML models",
         "The AML models in the workspace (.amlt text, .aml CAEX XML, .amlx containers).",
         {"type": "object", "properties": {"folder": {"type": "string", "description": "sub-folder to list"}}},
         t_list_models),
    Tool("aml_list_libraries", "List installed libraries",
         "The libraries a model can import from: AutomationML standard libraries, libraries of installed packs, "
         "and the 'libs' folder next to a model.", {"type": "object", "properties": {"model": _MODEL}},
         t_list_libraries),
    Tool("aml_library_classes", "Classes of one library",
         "Every class of one installed library, with its base class and description.",
         {"type": "object", "properties": {"library": {"type": "string", "description": "library name; a unique "
                                                       "ending is enough, e.g. CSRoleClassLib"},
                                           "kind": _KIND, "model": _MODEL}, "required": ["library"]},
         t_library_classes),
    Tool("aml_find_classes", "Find library classes",
         "Search role classes, interface classes and system unit classes of all installed libraries by name or "
         "description, e.g. 'motor', 'conveyor', 'signal'. Use the found class instead of inventing a new one.",
         {"type": "object", "properties": {"query": {"type": "string"}, "kind": _KIND, "model": _MODEL,
                                           "limit": {"type": "integer", "default": 30}}, "required": ["query"]},
         t_find_classes),
    Tool("aml_describe_class", "Describe a library class",
         "Attributes (with types, units, defaults), interfaces, supported roles, base classes and how to use one "
         "class in AMLT.", {"type": "object", "properties": {
             "path": {"type": "string", "description": "class path like DeviceLib/Motor, or a unique class name"},
             "model": _MODEL}, "required": ["path"]}, t_describe_class),
    Tool("aml_read_model", "Read a model",
         "The text of a model in AMLT notation. CAEX XML files (.aml) are converted to AMLT for reading.",
         {"type": "object", "properties": {"file": _FILE, "line_numbers": {"type": "boolean", "default": False}},
          "required": ["file"]}, t_read_model),
    Tool("aml_outline", "Model outline",
         "The structure of a model as JSON: instance hierarchies with their elements (class, roles, interfaces, "
         "attribute values), links and the system unit classes it defines.",
         {"type": "object", "properties": {"file": _FILE}, "required": ["file"]}, t_outline),
    Tool("aml_check", "Check a model",
         "Strict type check: syntax, unknown classes, attributes an instance's class does not declare, wrong "
         "value types, links between incompatible interfaces, formulas. Pass 'text' to check a draft without "
         "writing it.",
         {"type": "object", "properties": {"file": _FILE, "text": {"type": "string",
                                                                   "description": "draft AMLT text to check in "
                                                                                  "place of the file"}},
          "required": ["file"]}, t_check),
    Tool("aml_calc", "Formulas and requirements",
         "Every formula of a model with its result, and every requirement with whether it holds.",
         {"type": "object", "properties": {"file": _FILE}, "required": ["file"]}, t_calc),
    Tool("aml_edit", "Edit a model",
         "Apply structured edits to an .amlt model: add instances, hierarchies, system unit classes, interfaces "
         "and attributes, set values, link, delete, rename (IDs are kept). The text changes minimally; comments "
         "and layout stay. Returns the diff and the check result.\n" + EDIT_OPS,
         {"type": "object", "properties": {
             "file": _FILE,
             "operations": {"type": "array", "items": {"type": "object"}, "description": "see the tool description"},
             "dry_run": {"type": "boolean", "default": False, "description": "only show the diff and check"}},
          "required": ["file", "operations"]}, t_edit, read_only=False),
    Tool("aml_write_model", "Write a model",
         "Create an .amlt model or replace its whole text. The text must parse; it may not create or change role "
         "class, interface class or attribute type libraries. Returns the diff and the check result.",
         {"type": "object", "properties": {"file": _FILE, "text": {"type": "string"},
                                           "dry_run": {"type": "boolean", "default": False}},
          "required": ["file", "text"]}, t_write_model, read_only=False),
    Tool("aml_convert", "Convert between AMLT and CAEX XML",
         "Write the CAEX XML (.aml) of an .amlt model, or the AMLT text of an .aml file. Lossless both ways.",
         {"type": "object", "properties": {"file": _FILE, "to": {"type": "string", "enum": ["aml", "amlt"]},
                                           "output": {"type": "string"}, "overwrite": {"type": "boolean"}},
          "required": ["file"]}, t_convert, read_only=False),
]
BY_NAME = {t.name: t for t in TOOLS}


def call(ws: Workspace, name: str, args: dict | None) -> dict:
    """Runs one tool. Raises ToolError for problems the caller can fix."""
    tool = BY_NAME.get(name)
    if tool is None:
        raise ToolError(f"unknown tool {name!r}; tools: {', '.join(BY_NAME)}")
    if args is not None and not isinstance(args, dict):
        raise ToolError("arguments must be a JSON object")
    try:
        return tool.run(ws, dict(args or {}))
    except KeyError as e:
        raise ToolError(f"missing argument {e}") from None
