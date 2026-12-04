"""The model behind the AML Diagram view, and the text edits it makes.

The diagram view of the editor shows one AMLT file (or a CAEX XML file, read only) as
boxes and lines: instance hierarchies with their elements, the interfaces of each element
as ports, the links between them, and the system unit classes of the file. Everything a
user models in the view is a system unit class or an instance of one. Role classes,
interface classes and attribute types are never created here: they come from libraries
(the AutomationML standard libraries, pack libraries such as OpenPPR, a ``libs`` folder)
and are only picked.

``model()`` turns a parsed file into plain JSON for the view. ``edit()`` applies one
operation of the view as a small text change to the AMLT source, so that the file stays
what people read, diff and review; comments and layout elsewhere are untouched. Every
edit is checked by parsing the result before it is handed back.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from .check import Libraries
from .notation import (
    IDENT,
    KEYWORDS,
    NUMBER,
    AmltError,
    _norm,
    _Parser,
    find_containers,
    fmt_key,
    fmt_seg,
    index,
    scoped,
)
from .xmlmodel import Document, Node

FORMAT = "amlbridge-diagram"
FORMAT_VERSION = "0.1"
STANDARD = "standard library"


# ------------------------------------------------------------------- reading


def load(src: str, libraries, path=None, read=None) -> _Parser:
    """Parses AMLT text; the parser keeps the text positions the edits need."""
    p = _Parser(src, libraries, lenient_ids=True, path=_norm(path) if path is not None else None, read=read)
    p.document()
    return p


def _last(path: str | None) -> str:
    return (path or "").split("@", 1)[-1].rsplit("/", 1)[-1]


def _value(n: Node, tag: str = "Value") -> str | None:
    for c in n.elements:
        if c.tag == tag:
            return c.text if c.text is not None else ""
    return None


def _short_type(dt: str | None) -> str:
    if not dt:
        return ""
    return dt.removeprefix("xs:")


def _attr(a: Node, inherited: bool) -> dict:
    out = {"name": a.get("Name"), "type": _short_type(a.get("AttributeDataType")), "unit": a.get("Unit") or "",
           "value": _value(a), "default": _value(a, "DefaultValue"), "inherited": inherited}
    from .calc import formula_of

    f = formula_of(a)
    if f is not None:
        out["formula"] = f.children[0].text
    return out


def _editable(n: Node) -> bool:
    """Written in this file (a copy of class content has no text position unless the instance writes it)."""
    return getattr(n, "file", None) is None and hasattr(n, "stmt_span")


def _inherited(n: Node) -> bool:
    return bool(getattr(n, "copied", False)) and not hasattr(n, "stmt_span")


class _Reader:
    def __init__(self, root: Node, libs: Libraries, parser: _Parser | None):
        self.root, self.p = root, parser
        self.libs = libs.copy()
        self.libs.add(Document(root), origin="this file")
        self.entries = parser.entries if parser is not None else index(root)
        self.path_of = {id(e.node): fmt_key(e.segs, e.ifaces) for e in self.entries}
        self.keyword = {}  # class path -> keyword it is imported as
        if parser is not None:
            for kw, (_kind, path) in parser.types.items():
                self.keyword.setdefault(path, kw)
        self.elements: dict[str, dict] = {}
        self.links: list[dict] = []
        self.ref_of: dict[str, str] = {}  # CAEX ID -> diagram id

    def node_id(self, n: Node) -> str:
        return n.get("ID") or self.path_of.get(id(n)) or str(id(n))

    def cls_info(self, path: str | None, kind: str) -> dict | None:
        if not path:
            return None
        c = self.libs.resolve(path)
        lib = path.split("@", 1)[-1].split("/")[0]
        return {"path": c.path if c else path, "name": _last(path), "lib": lib, "kind": kind,
                "keyword": self.keyword.get(c.path if c else path), "known": c is not None,
                "origin": self.libs.libs.get(lib, "")}

    def ports_and_attrs(self, n: Node, class_paths: list[str]):
        ports, attrs, have_p, have_a = [], [], set(), set()
        for c in n.elements:
            if c.tag == "ExternalInterface" and c.get("Name"):
                inh = _inherited(c)
                ports.append({"name": c.get("Name"), "cls": _last(c.get("RefBaseClassPath")),
                              "clsPath": c.get("RefBaseClassPath") or "", "inherited": inh,
                              "editable": _editable(c), "path": self.path_of.get(id(c), "")})
                have_p.add(c.get("Name"))
            elif c.tag == "Attribute" and c.get("Name"):
                attrs.append(_attr(c, _inherited(c)) | {"editable": _editable(c)})
                have_a.add(c.get("Name"))
        classes = [x for x in (self.libs.resolve(p) for p in class_paths) if x is not None]
        for name, i in self.libs.interfaces(classes).items():
            if name not in have_p:
                ports.append({"name": name, "cls": _last(i.get("RefBaseClassPath")),
                              "clsPath": i.get("RefBaseClassPath") or "", "inherited": True, "editable": False,
                              "path": ""})
        for name, a in self.libs.declared([c for c in classes if c.kind == "unit"]).items():
            if name not in have_a:
                attrs.append(_attr(a, True) | {"editable": False})
        return ports, attrs

    def element(self, n: Node, parent: str | None, hierarchy: str) -> str:
        eid = self.node_id(n)
        roles = [c.get("RefBaseRoleClassPath") for c in n.elements if c.tag == "RoleRequirements"]
        unit = n.get("RefBaseSystemUnitPath")
        unit_cls = self.libs.resolve(unit) if unit else None
        supported = []
        if unit_cls is not None:
            for c in self.libs.chain(unit_cls):
                supported += [x.get("RefRoleClassPath") for x in c.node.elements if x.tag == "SupportedRoleClass"]
        ports, attrs = self.ports_and_attrs(n, [p for p in [unit] + roles if p])
        typ = self.cls_info(unit, "unit") if unit else (self.cls_info(roles[0], "role") if roles else None)
        el = {"id": eid, "name": n.get("Name"), "path": self.path_of.get(id(n), ""), "parent": parent,
              "hierarchy": hierarchy, "type": typ,
              "roles": [self.cls_info(r, "role") for r in roles],
              "supports": [self.cls_info(r, "role") for r in supported if r],
              "doc": _value(n, "Description") or "",
              "ports": ports, "attributes": attrs, "children": [],
              "editable": _editable(n), "inherited": _inherited(n),
              "file": str(getattr(n, "file", "") or ""), "line": n.line}
        self.elements[eid] = el
        if n.get("ID"):
            self.ref_of[n.get("ID")] = eid
        for c in n.elements:
            if c.tag == "InternalElement":
                el["children"].append(self.element(c, eid, hierarchy))
        return eid

    def collect_links(self, n: Node, owner: str):
        for c in n.elements:
            if c.tag == "InternalLink":
                self.links.append({"name": c.get("Name") or "", "a": c.get("RefPartnerSideA") or "",
                                   "b": c.get("RefPartnerSideB") or "", "owner": owner,
                                   "at": c.stmt_span[0] if _editable(c) else None,
                                   "editable": _editable(c), "inherited": _inherited(c)})
            elif c.tag == "InternalElement":
                self.collect_links(c, self.node_id(c))

    def end(self, ref: str) -> dict:
        i = ref.rfind(":")
        owner, port = (ref[:i], ref[i + 1:]) if i >= 0 else (ref, "")
        el = self.ref_of.get(owner)
        return {"element": el, "port": port, "ref": ref}

    def unit_class(self, n: Node, lib: str, path: str) -> dict:
        roles = [c.get("RefRoleClassPath") for c in n.elements if c.tag == "SupportedRoleClass"]
        base = n.get("RefBaseClassPath")
        ports, attrs = self.ports_and_attrs(n, [base] if base else [])
        return {"path": path, "name": n.get("Name"), "lib": lib, "base": self.cls_info(base, "unit"),
                "supports": [self.cls_info(r, "role") for r in roles],
                "doc": _value(n, "Description") or "", "ports": ports, "attributes": attrs,
                "parts": [{"name": c.get("Name"), "type": _last(c.get("RefBaseSystemUnitPath"))
                           or _last(next((r.get("RefBaseRoleClassPath") for r in c.elements
                                          if r.tag == "RoleRequirements"), ""))}
                          for c in n.elements if c.tag == "InternalElement"],
                "keyword": self.keyword.get(path),
                "editable": _editable(n), "line": n.line, "file": str(getattr(n, "file", "") or "")}

    def palette(self) -> dict:
        out = {"units": [], "roles": [], "interfaces": []}
        key = {"unit": "units", "role": "roles", "interface": "interfaces"}
        for path, c in self.libs.classes.items():
            lib = path.split("/")[0]
            base = c.node.get("RefBaseClassPath")
            item = {"path": path, "name": _last(path), "lib": lib, "origin": self.libs.libs.get(lib, ""),
                    "keyword": self.keyword.get(path), "base": _last(base) if base else "",
                    "doc": _value(c.node, "Description") or ""}
            if c.kind == "unit":
                item["supports"] = [_last(x.get("RefRoleClassPath")) for x in c.node.elements
                                    if x.tag == "SupportedRoleClass"]
                item["ports"] = [x.get("Name") for x in c.node.elements if x.tag == "ExternalInterface"]
            out[key[c.kind]].append(item)
        for v in out.values():
            v.sort(key=lambda x: (x["origin"] != "this file", x["lib"], x["path"]))
        return out

    def run(self, file: str, editable: bool) -> dict:
        hierarchies, classes, libraries = [], [], []
        for n in self.root.elements:
            if n.tag == "InstanceHierarchy":
                hid = self.node_id(n)
                kids = [self.element(c, None, hid) for c in n.elements if c.tag == "InternalElement"]
                hierarchies.append({"id": hid, "name": n.get("Name"), "path": self.path_of.get(id(n), ""),
                                    "children": kids, "editable": _editable(n)})
            elif n.tag == "SystemUnitClassLib":
                libraries.append({"name": n.get("Name"), "editable": _editable(n)})

                def walk(x: Node, path: str, lib: str):
                    for c in x.elements:
                        if c.tag == "SystemUnitClass" and c.get("Name"):
                            p = f"{path}/{c.get('Name')}"
                            classes.append(self.unit_class(c, lib, p))
                            walk(c, p, lib)

                walk(n, n.get("Name"), n.get("Name"))
        for n in self.root.elements:
            if n.tag == "InstanceHierarchy":
                self.collect_links(n, self.node_id(n))
        links = []
        for k, l in enumerate(self.links):
            a, b = self.end(l["a"]), self.end(l["b"])
            links.append(l | {"id": f"link{k}", "a": a, "b": b})
        return {"format": FORMAT, "version": FORMAT_VERSION, "file": file, "editable": editable,
                "hierarchies": hierarchies, "elements": self.elements, "links": links,
                "classes": classes, "unitLibraries": libraries,
                "imports": [{"names": list(names), "lib": lib, "kind": kind}
                            for _alias, names, kind, lib, _span in (self.p.imports if self.p else [])],
                "palette": self.palette()}


def model(src: str, libraries, path=None, read=None, xml: bool = False, editable: bool = True) -> dict:
    """The diagram model of a file as plain JSON data."""
    file = Path(path).name if path is not None else ""
    if xml:
        from .xmlmodel import parse as parse_xml

        doc = parse_xml(src.encode("utf-8") if isinstance(src, str) else src)
        return _Reader(doc.root, libraries, None).run(file, False)
    p = load(src, libraries, path, read)
    return _Reader(p.doc_root, libraries, p).run(file, editable)


# ------------------------------------------------------------------- editing


class EditError(ValueError):
    pass


def _q(name: str) -> str:
    return fmt_seg(name)


def _fmt_value(v) -> str:
    s = str(v)
    if s in ("true", "false") or NUMBER.match(s):
        return s
    return json.dumps(s, ensure_ascii=False)


def _line_start(src: str, i: int) -> int:
    return src.rfind("\n", 0, i) + 1


def _indent_of(src: str, n: Node) -> str:
    a = n.stmt_span[0]
    ls = _line_start(src, a)
    pre = src[ls:a]
    return pre if pre.strip() == "" else ""


def _full_lines(src: str, a: int, b: int) -> tuple[int, int]:
    """Widen [a, b) to whole lines when nothing else is on them."""
    ls = _line_start(src, a)
    if src[ls:a].strip() == "":
        a = ls
    le = src.find("\n", b)
    le = len(src) if le < 0 else le
    if src[b:le].strip() == "":
        b = min(le + 1, len(src))
    return a, b


class _Editor:
    def __init__(self, src: str, libraries, path=None, read=None):
        self.src, self.libraries, self.path, self.read = src, libraries, path, read
        self.p = load(src, libraries, path, read)
        self.edits: list[tuple[int, int, str]] = []
        self.new_imports: dict[tuple, list[str]] = {}  # (lib, kind) -> names to import
        self.notes: list[str] = []
        self.libs = (self.p.libraries.copy() if self.p.libraries is not None else Libraries())
        self.libs.add(Document(self.p.doc_root), origin="this file")
        self.by_key = {fmt_key(e.segs, e.ifaces): e for e in self.p.entries}

    # -- lookups
    def entry(self, path: str):
        e = self.by_key.get(path)
        if e is None:
            raise EditError(f"no element at {path}")
        if not _editable(e.node):
            raise EditError(f"{path} is not written in this file (it comes from a class or from a part file)")
        return e

    def node_by_ref(self, ref: str):
        """An element by diagram reference: its path, or a hierarchy name."""
        return self.entry(ref).node

    def class_path(self, path: str, kind: str) -> str:
        c = self.libs.resolve(path)
        if c is None:
            raise EditError(f"unknown class {path}")
        if c.kind != kind:
            raise EditError(f"{path} is a {c.kind} class, not a {kind} class")
        return c.path

    def keyword(self, path: str) -> str | None:
        """The keyword the class can be written as, importing it when needed (None: spell the path)."""
        for kw, (_k, p) in self.p.types.items():
            if p == path:
                return kw
        name, lib = _last(path), path.split("/")[0]
        taken = set(self.p.types) | set(self.p.aliases) | KEYWORDS
        if not IDENT.match(name) or name in taken or any(name in v for v in self.new_imports.values()):
            return None
        hits = self.libs.find(lib, name)
        if len(hits) != 1:
            return None
        kind = None
        if self.libs.libs.get(lib) == "this file":
            # a library of this file is not installed: the import names the kind and the full path
            kind = {"unit": "units", "role": "roles", "interface": "interfaces"}[hits[0].kind]
            lib = path.rsplit("/", 1)[0]
        self.new_imports.setdefault((lib, kind), []).append(name)
        return name

    # -- text helpers
    def insert_into(self, n: Node, lines: list[str], before_links: bool = True):
        """Adds statements at the end of the body of n (creating the body when there is none)."""
        ind = _indent_of(self.src, n)
        child = ind + "  "
        body = "".join(child + ln + "\n" for ln in lines)
        bs = getattr(n, "block_span", None)
        first_link = next((c for c in n.elements if c.tag == "InternalLink" and _editable(c)), None)
        if before_links and first_link is not None:
            # elements, interfaces and attributes go above the links of the body
            a = _line_start(self.src, first_link.stmt_span[0])
            if self.src[a:first_link.stmt_span[0]].strip() == "":
                pre = self.src[:a]
                blank = pre.endswith("\n\n")
                self.edits.append((a - 1 if blank else a, a - 1 if blank else a,
                                   body if not blank else "\n" + body.rstrip("\n")))
                return
        if bs and bs[1] > 0:
            close = bs[1] - 1
            assert self.src[close] == "}"
            ls = _line_start(self.src, close)
            inner = self.src[bs[0] + 1:close]
            if self.src[ls:close].strip() == "":
                self.edits.append((ls, ls, body))
            elif "\n" not in inner:
                old = inner.strip()
                self.edits.append((bs[0], bs[1], "{\n" + (child + old + "\n" if old else "") + body + ind + "}"))
            else:
                self.edits.append((close, close, "\n" + body + ind))
        else:
            end = n.stmt_span[1]
            self.edits.append((end, end, " {\n" + body + ind + "}"))

    def top_insert(self, text: str):
        """Adds a top-level statement before the ids table (or at the end)."""
        if self.p.ids_open is not None:
            a = _line_start(self.src, self.p.ids_open.pos)
            # put it before the comment lines that introduce the table
            while a > 0:
                prev = _line_start(self.src, a - 1)
                if self.src[prev:a].lstrip().startswith("//"):
                    a = prev
                else:
                    break
            self.edits.append((a, a, text + "\n"))
        else:
            sep = "" if self.src.endswith("\n\n") else ("\n" if self.src.endswith("\n") else "\n\n")
            self.edits.append((len(self.src), len(self.src), sep + text + "\n"))

    def import_edits(self):
        for (lib, kind), names in self.new_imports.items():
            line = next((im for im in self.p.imports if im[0] is None and im[2] == kind and im[3] == lib), None)
            if line is not None:
                a, b = line[4]
                end = b - 1 if self.src[b - 1:b] == "\n" else b
                self.edits.append((end, end, ", " + ", ".join(names)))
            else:
                text = f"from {lib} import {kind + ' ' if kind else ''}{', '.join(names)}\n"
                if self.p.imports:
                    b = max(im[4][1] for im in self.p.imports)
                    self.edits.append((b, b, text))
                else:
                    first = next((c for c in self.p.doc_root.elements if hasattr(c, "stmt_span")), None)
                    if first is not None:
                        a = _line_start(self.src, first.stmt_span[0])
                        self.edits.append((a, a, text + "\n"))
                    else:
                        a = self._header_end()
                        self.edits.append((a, a, "\n" + text))
            self.notes.append(f"imported {', '.join(names)} from {lib}")

    def _header_end(self) -> int:
        """After the line of the 'caex ... file "..." (...)' header."""
        toks = self.p.t
        i = next(k for k, t in enumerate(toks) if t.kind == "ident" and t.val == "caex")
        depth, last = 0, toks[i]
        for t in toks[i:]:
            if t.kind == "eof" or (depth == 0 and t.line != last.line and t is not toks[i]):
                break
            if t.kind == "punct" and t.val in "()":
                depth += 1 if t.val == "(" else -1
            last = t
        le = self.src.find("\n", last.end)
        return len(self.src) if le < 0 else le + 1

    def unique_name(self, parent_segs: tuple, base: str) -> str:
        have = {e.segs[-1] for e in self.p.entries if e.is_container and e.segs[:-1] == parent_segs}
        k = 1
        while f"{base}{k}" in have:
            k += 1
        return f"{base}{k}"

    def apply(self) -> str:
        self.import_edits()
        out, last = [], len(self.src)
        for a, b, t in sorted(self.edits, key=lambda x: (x[0], x[1]), reverse=True):
            if b > last:
                raise EditError("internal error: overlapping edits")
            out.append(self.src[b:last])
            out.append(t)
            last = a
        out.append(self.src[:last])
        new = "".join(reversed(out))
        try:
            load(new, self.libraries, self.path, _override(self.read, self.path, new))
        except AmltError as e:
            raise EditError(f"the change would not parse ({e.line}:{e.col}: {e.msg})") from None
        return new

    # -- operations
    def add_element(self, parent: str, cls: str, name: str | None = None, kind: str = "unit"):
        pe = self.entry(parent)
        if pe.node.tag not in ("InstanceHierarchy", "InternalElement", "SystemUnitClass"):
            raise EditError(f"{parent} cannot hold elements")
        path = self.class_path(cls, kind)
        name = name or self.unique_name(pe.segs, _last(path))
        kw = self.keyword(path)
        if kw:
            line = f"{kw} {_q(name)}"
        elif kind == "unit":
            line = f"element {_q(name)} : {path}"
        else:
            line = f"element {_q(name)} {{ role {path} }}"
        self.insert_into(pe.node, [line])
        self.notes.append(f"added {name} ({_last(path)}) to {pe.segs[-1]}")
        return fmt_key(pe.segs + (name,))

    def add_hierarchy(self, name: str):
        if any(e.segs == (name,) for e in self.p.entries):
            raise EditError(f"{name} exists already")
        self.top_insert(f"instances {_q(name)} {{\n}}")
        self.notes.append(f"added the instance hierarchy {name}")

    def add_class(self, name: str, role: str | None = None, base: str | None = None, lib: str | None = None):
        libs = [n for n in self.p.doc_root.elements if n.tag == "SystemUnitClassLib" and _editable(n)]
        if lib:
            libs = [n for n in libs if n.get("Name") == lib]
        lines = []
        if base:
            bpath = self.class_path(base, "unit")
            head = f"unitclass {_q(name)} : {bpath}"
        else:
            head = f"unitclass {_q(name)}"
        if role:
            rpath = self.class_path(role, "role")
            kw = self.keyword(rpath)
            lines.append(f"supports {kw or rpath}")
        stmt = head + (" {\n" + "".join("  " + ln + "\n" for ln in lines) + "}" if lines else "")
        if libs:
            target = libs[0]
            if any(e.segs == (target.get("Name"), name) for e in self.p.entries):
                raise EditError(f"{target.get('Name')}/{name} exists already")
            ind = _indent_of(self.src, target) + "  "
            self.insert_into(target, [stmt.replace("\n", "\n" + ind)])
            libname = target.get("Name")
        else:
            stem = "".join(w[:1].upper() + w[1:] for w in re.split(r"[^A-Za-z0-9]+", Path(self.path).stem)) \
                if self.path else ""
            libname = lib or (stem + "Classes" if stem and not stem[0].isdigit() else "Classes")
            if not IDENT.match(libname):
                libname = "Classes"
            body = "\n".join("  " + ln for ln in stmt.split("\n"))
            self.top_insert(f"unitclasslib {_q(libname)} {{\n{body}\n}}")
        self.notes.append(f"added the system unit class {name} to {libname}")
        return f"{libname}/{name}"

    def add_port(self, owner: str, cls: str, name: str | None = None):
        e = self.entry(owner)
        path = self.class_path(cls, "interface")
        have = {x.ifaces[-1] for x in self.p.entries if x.segs == e.segs and len(x.ifaces) == 1}
        name = name or _unique(have, _last(path))
        if name in have:
            raise EditError(f"{owner} has an interface {name} already")
        kw = self.keyword(path)
        self.insert_into(e.node, [f"{kw} {_q(name)}" if kw else f"interface {_q(name)} : {path}"])
        self.notes.append(f"added the interface {name} ({_last(path)}) to {e.segs[-1]}")

    def add_attribute(self, owner: str, name: str, type: str = "string", value=None, unit: str = ""):
        e = self.entry(owner)
        if not IDENT.match(type or "string"):
            raise EditError(f"bad type {type}")
        line = f"{_q(name)}: {type or 'string'}"
        if value not in (None, ""):
            line += f" = {_fmt_value(value)}"
        if unit:
            line += f" unit {json.dumps(unit, ensure_ascii=False)}"
        self.insert_into(e.node, [line])
        self.notes.append(f"added the attribute {name} to {e.segs[-1]}")

    def set_attribute(self, owner: str, name: str, value):
        e = self.entry(owner)
        own = next((c for c in e.node.elements if c.tag == "Attribute" and c.get("Name") == name
                    and _editable(c)), None)
        val = _fmt_value(value)
        if own is not None and _editable(own):
            from .notation import lex

            a, b = own.stmt_span
            toks = [t for t in lex(self.src[a:b]) if t.kind != "eof"]
            eq = next((i for i, t in enumerate(toks) if t.kind == "punct" and t.val == "="), None)
            if eq is not None and eq + 1 < len(toks):
                v = toks[eq + 1]
                nxt = toks[eq + 2] if eq + 2 < len(toks) else None
                if v.kind not in ("str", "num", "ident") or (nxt is not None and nxt.kind == "punct"
                                                              and nxt.val not in ("{", "(")):
                    raise EditError(f"{name} is worked out by a formula; change it in the text")
                self.edits.append((a + v.pos, a + v.end, val))
            else:
                # 'Name: type unit "u"': the value goes after the type
                k = 1
                if len(toks) > 2 and toks[1].val == ":":
                    k = 3
                at = a + toks[k - 1].end
                self.edits.append((at, at, f" = {val}"))
        else:
            decl = self.declared(e.node).get(name)
            if decl is not None:
                # spelled out with the declared type, so the strict check sees the same type
                line = f"{_q(name)}: {_short_type(decl.get('AttributeDataType')) or 'string'} = {val}"
                if decl.get("Unit"):
                    line += f" unit {json.dumps(decl.get('Unit'), ensure_ascii=False)}"
            else:
                line = f"{_q(name)} = {val}"
            self.insert_into(e.node, [line])
        self.notes.append(f"set {e.segs[-1]}.{name} to {value}")

    def declared(self, n: Node) -> dict:
        paths = [n.get("RefBaseSystemUnitPath") or n.get("RefBaseClassPath")]
        classes = [c for c in (self.libs.resolve(x) for x in paths if x) if c is not None]
        return self.libs.declared(classes)

    def link_end(self, ref: str, scope: tuple) -> str:
        path, _, port = ref.rpartition(".")
        e = self.by_key.get(path)
        if e is None or not e.is_container:
            raise EditError(f"no element at {path}")
        ents = self.p.entries
        for k in range(1, len(e.segs) + 1):
            tail = e.segs[-k:]
            hits = find_containers(ents, tail)
            hits = scoped(hits, scope) or hits
            if [h.node for h in hits] == [e.node]:
                return fmt_key(tail, (port,))
        return fmt_key(e.segs, (port,))

    def add_link(self, a: str, b: str, name: str | None = None):
        ea = self.by_key.get(a.rpartition(".")[0])
        eb = self.by_key.get(b.rpartition(".")[0])
        if ea is None or eb is None:
            raise EditError("a link connects two interfaces: Element.Interface -> Element.Interface")
        common = []
        for x, y in zip(ea.segs, eb.segs):
            if x != y:
                break
            common.append(x)
        scope = tuple(common)
        # a link lives in the element both ends are in (at least the hierarchy)
        while scope and not (scope in [e.segs for e in self.p.entries if e.is_container]
                             and _editable(self.by_key[fmt_key(scope)].node)):
            scope = scope[:-1]
        if not scope:
            raise EditError("both ends must be in the same instance hierarchy")
        owner = self.by_key[fmt_key(scope)].node
        if owner.tag == "InstanceHierarchy":
            # CAEX keeps links inside an element, never directly in a hierarchy: with no common
            # element, the link goes into the top-level element of its first end
            top = next((e for e in self.p.entries if e.is_container and e.segs == ea.segs[:len(scope) + 1]
                        and _editable(e.node)), None)
            if top is not None:
                scope, owner = top.segs, top.node
        if owner.tag not in ("InstanceHierarchy", "InternalElement", "SystemUnitClass"):
            raise EditError("a link must be written in an element")
        n_links = sum(1 for _ in _walk_links(self.p.doc_root))
        name = name or f"Link {n_links + 1:02d}"
        line = f"link {self.link_end(a, scope)} -> {self.link_end(b, scope)} {json.dumps(name, ensure_ascii=False)}"
        self.insert_into(owner, [line], before_links=False)
        self.notes.append(f"linked {a} to {b}")

    def delete(self, path: str | None = None, link_at: int | None = None):
        if link_at is not None:
            n = next((x for x in _walk_links(self.p.doc_root) if _editable(x) and x.stmt_span[0] == link_at), None)
            if n is None:
                raise EditError("this link is not written in this file")
            self.edits.append(_full_lines(self.src, *n.stmt_span) + ("",))
            self.notes.append(f"deleted the link {n.get('Name')}")
            return
        e = self.entry(path)
        a, b = _full_lines(self.src, *e.node.stmt_span)
        self.edits.append((a, b, ""))
        gone = {id(x) for x in _all(e.node)}
        gone_ids = {x.get("ID") for x in _all(e.node) if x.get("ID")}
        dropped = 0
        for ln in _walk_links(self.p.doc_root):
            if id(ln) in gone or not _editable(ln):
                continue
            ends = [ln.get("RefPartnerSideA") or "", ln.get("RefPartnerSideB") or ""]
            if any(r.rpartition(":")[0] in gone_ids or (e.ifaces and r == f"{_owner_id(e, self.p)}:{e.ifaces[-1]}")
                   for r in ends):
                la, lb = _full_lines(self.src, *ln.stmt_span)
                if not any(x <= la < y for x, y, _ in self.edits):
                    self.edits.append((la, lb, ""))
                    dropped += 1
        for ln in self.p.ids:
            if ln.segs[:len(e.segs)] == e.segs and (not e.ifaces or ln.ifaces[:len(e.ifaces)] == e.ifaces):
                self.edits.append((ln.line_span[0], ln.line_span[1], ""))
        self.notes.append(f"deleted {path}" + (f" and {dropped} link(s) to it" if dropped else ""))

    def rename(self, path: str, name: str) -> str:
        from . import ids

        res = ids.rename(self.src, path, name, self.libraries, self.path, self.read)
        if res.files:
            raise EditError("renaming here would change other files of the project; rename in the text (F2)")
        self.notes += res.notes
        return res.text


def _unique(have: set, base: str) -> str:
    if base not in have:
        return base
    k = 1
    while f"{base}{k}" in have:
        k += 1
    return f"{base}{k}"


def _all(n: Node):
    yield n
    for c in n.elements:
        yield from _all(c)


def _walk_links(n: Node):
    for c in _all(n):
        if c.tag == "InternalLink":
            yield c


def _owner_id(e, p) -> str:
    owner = next((x for x in p.entries if x.is_container and x.segs == e.segs), None)
    return owner.node.get("ID") if owner is not None else ""


def _override(read, path, text):
    if read is None or path is None:
        return read
    from .project import Reader

    over = dict(getattr(read, "overrides", {}))
    over[str(_norm(path))] = text
    return Reader(over)


OPS = {"addElement", "addHierarchy", "addClass", "addPort", "addAttribute", "setAttribute", "addLink", "delete",
       "rename"}


def edit(src: str, op: dict, libraries, path=None, read=None) -> dict:
    """Applies one diagram operation to AMLT text: {"text": new text, "notes": [...]}."""
    kind = op.get("op")
    if kind not in OPS:
        raise EditError(f"unknown operation {kind!r}")
    ed = _Editor(src, libraries, path, read)
    if ed.p.id_issues and kind == "rename":
        raise EditError("the ids table needs attention first: " + ed.p.id_issues[0].message)
    if kind == "rename":
        text = ed.rename(op["path"], op["name"])
        return {"text": text, "notes": ed.notes}
    if kind == "addElement":
        ed.add_element(op["parent"], op["cls"], op.get("name"), op.get("kind", "unit"))
    elif kind == "addHierarchy":
        ed.add_hierarchy(op["name"])
    elif kind == "addClass":
        ed.add_class(op["name"], op.get("role"), op.get("base"), op.get("lib"))
    elif kind == "addPort":
        ed.add_port(op["owner"], op["cls"], op.get("name"))
    elif kind == "addAttribute":
        ed.add_attribute(op["owner"], op["name"], op.get("type", "string"), op.get("value"), op.get("unit", ""))
    elif kind == "setAttribute":
        ed.set_attribute(op["owner"], op["name"], op["value"])
    elif kind == "addLink":
        ed.add_link(op["a"], op["b"], op.get("name"))
    elif kind == "delete":
        ed.delete(op.get("path"), op.get("linkAt"))
    return {"text": ed.apply(), "notes": ed.notes}
