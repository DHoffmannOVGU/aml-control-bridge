"""Checking AutomationML models: the standard's rules and strict typing ("typed AML").

Two profiles (see docs/standard-coverage.md for what each rule covers):

* ``standard``: what the AutomationML standard itself requires: the CAEX schema, IDs,
  ID and path references, aliases, mapping objects, metadata and attribute values
  (module ``standard``). A valid file from any AutomationML tool passes. Default for .aml.
* ``strict``: the standard rules plus the typed AML rules below. Default for .amlt.

The typed rules are small on purpose. A model passes when

* every InternalElement has a type (a role class or a system unit class),
* every class reference resolves in a loaded library,
* an element or interface only carries attributes its classes declare,
  with the declared data type and a value of that type,
* an InternalLink connects two existing interfaces whose classes are compatible
  (one is the other or derives from it, or both derive from a common class below the
  library root, such as an output and an input port of the same kind).

Libraries come from the file itself and from library files given by the caller.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .calc import formula_of
from .xmlmodel import Document, Node

CLASS_TAGS = {"RoleClass": "role", "SystemUnitClass": "unit", "InterfaceClass": "interface"}
LIB_TAGS = {"RoleClassLib", "SystemUnitClassLib", "InterfaceClassLib"}
VALUE_PATTERNS = {
    "xs:int": r"[+-]?\d+", "xs:integer": r"[+-]?\d+", "xs:long": r"[+-]?\d+", "xs:short": r"[+-]?\d+",
    "xs:unsignedInt": r"\d+", "xs:double": r"[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?|INF|-INF|NaN",
    "xs:float": r"[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?|INF|-INF|NaN",
    "xs:decimal": r"[+-]?(\d+(\.\d*)?|\.\d+)", "xs:boolean": r"true|false|1|0",
}


@dataclass(frozen=True)
class Finding:
    line: int
    code: str
    message: str
    severity: str = "error"
    file: str | None = None   # the part file of a multi-file project (None: the file that was read)
    rule: str = "typed"       # schema | aml | data | typed | calc: which rule set the finding comes from


RULES = {
    "schema": "CAEX schema (IEC 62424)",
    "aml": "AutomationML rules (IEC 62714)",
    "data": "attribute values",
    "typed": "typed AML (amlbridge's strict profile)",
    "calc": "calculations",
}
PROFILES = ("standard", "strict")


def _F(node: Node, code: str, message: str, severity: str = "error", rule: str = "typed") -> Finding:
    f = getattr(node, "file", None)
    return Finding(node.line, code, message, severity, str(f) if f is not None else None, rule)


def plain_path(ref: str) -> str:
    """A CAEX path without its alias (``Alias@Lib/Class``) and without the brackets CAEX 3.0
    puts around names that contain a slash (``Lib/[A/B]``)."""
    if "@" in ref.split("/", 1)[0]:
        ref = ref.split("@", 1)[1]
    return re.sub(r"\[([^\]]*)\]", r"\1", ref) if "[" in ref else ref


def alias_of(ref: str) -> str | None:
    head = ref.split("/", 1)[0]
    return head.split("@", 1)[0] if "@" in head else None


@dataclass
class _Class:
    path: str
    kind: str
    node: Node
    parent: "_Class | None"


class Libraries:
    def __init__(self):
        self.classes: dict[str, _Class] = {}
        self.libs: dict[str, str] = {}   # library name -> where it comes from
        self.attribute_types: dict[str, Node] = {}   # CAEX 3.0 AttributeTypeLib/AttributeType paths
        self.attribute_libs: dict[str, str] = {}

    def copy(self) -> "Libraries":
        c = Libraries()
        c.classes, c.libs = dict(self.classes), dict(self.libs)
        c.attribute_types, c.attribute_libs = dict(self.attribute_types), dict(self.attribute_libs)
        return c

    def add(self, doc: Document, origin: str = "this file") -> None:
        for lib in doc.root.elements:
            if lib.tag in LIB_TAGS and lib.get("Name"):
                self.libs[lib.get("Name")] = origin
                self._walk(lib, lib.get("Name"), None)
            elif lib.tag == "AttributeTypeLib" and lib.get("Name"):
                self.attribute_libs[lib.get("Name")] = origin
                self._walk_types(lib, lib.get("Name"))

    def _walk_types(self, n: Node, path: str):
        for c in n.elements:
            if c.tag == "AttributeType" and c.get("Name"):
                self.attribute_types[f"{path}/{c.get('Name')}"] = c
                self._walk_types(c, f"{path}/{c.get('Name')}")

    def origin(self, cls: "_Class") -> str:
        """Where the library of a class comes from ("this file", "standard library", a path)."""
        return self.libs.get(cls.path.split("/", 1)[0], "")

    def library(self, name: str) -> str | None:
        """The installed library called ``name``; a unique ending is enough
        (``ExtendedRoleClassLib`` finds ``AutomationMLExtendedRoleClassLib``)."""
        if name in self.libs:
            return name
        hits = [x for x in self.libs if x.endswith(name)]
        return hits[0] if len(hits) == 1 else None

    def find(self, lib: str, name: str) -> list[_Class]:
        """Classes called ``name`` anywhere in library ``lib``."""
        return [c for p, c in self.classes.items()
                if p.startswith(lib + "/") and p.rsplit("/", 1)[-1] == name]

    def _walk(self, n: Node, path: str, parent):
        for c in n.elements:
            if c.tag in CLASS_TAGS and c.get("Name"):
                cls = _Class(f"{path}/{c.get('Name')}", CLASS_TAGS[c.tag], c, parent)
                self.classes[cls.path] = cls
                self._walk(c, cls.path, cls)

    def resolve(self, ref: str, context: "_Class | None" = None) -> "_Class | None":
        ref = plain_path(ref)
        if ref in self.classes:
            return self.classes[ref]
        # Relative reference inside a library: a sibling, a child or an ancestor by name.
        c = context
        while c is not None:
            for cand in (f"{c.path}/{ref}", f"{c.path.rsplit('/', 1)[0]}/{ref}"):
                if cand in self.classes:
                    return self.classes[cand]
            if c.path.rsplit("/", 1)[-1] == ref:
                return c
            c = c.parent
        return None

    def chain(self, cls: _Class) -> list[_Class]:
        out, seen = [], set()
        while cls is not None and cls.path not in seen:
            out.append(cls)
            seen.add(cls.path)
            base = cls.node.get("RefBaseClassPath")
            cls = self.resolve(base, cls) if base else None
        return out

    def declared(self, classes: list[_Class]) -> dict[str, Node]:
        """Attributes declared by the classes, their base classes and the roles they support."""
        out: dict[str, Node] = {}
        todo, seen = list(classes), set()
        while todo:
            for c in self.chain(todo.pop(0)):
                if c.path in seen:
                    continue
                seen.add(c.path)
                for a in c.node.elements:
                    if a.tag == "Attribute" and a.get("Name"):
                        out.setdefault(a.get("Name"), a)
                    elif a.tag == "SupportedRoleClass" and a.get("RefRoleClassPath"):
                        r = self.resolve(a.get("RefRoleClassPath"))
                        if r:
                            todo.append(r)
        return out

    def interfaces(self, classes: list[_Class]) -> dict[str, Node]:
        out: dict[str, Node] = {}
        for cls in classes:
            for c in self.chain(cls):
                for a in c.node.elements:
                    if a.tag == "ExternalInterface" and a.get("Name"):
                        out.setdefault(a.get("Name"), a)
        return out

    def derives(self, a: _Class, b: _Class) -> bool:
        return b.path in {c.path for c in self.chain(a)}

    def compatible(self, a: _Class, b: _Class) -> bool:
        """Interface classes that may be linked: one derives from the other, or both share a
        base class that is not a root (``ComponentOutput`` and ``ComponentInput`` both derive
        from ``VariablePort``; ``SignalInterface`` and ``PPRConnector`` only share the root
        ``AutomationMLBaseInterface``, so they stay incompatible)."""
        if self.derives(a, b) or self.derives(b, a):
            return True
        shared = {c.path for c in self.chain(a)} & {c.path for c in self.chain(b)}
        return any(c.path in shared and c.node.get("RefBaseClassPath") for c in self.chain(a))


def check(doc: Document, libraries: "Libraries | None" = None, profile: str = "strict",
          path=None, amlt: bool = False, calc: bool = True) -> list[Finding]:
    """All findings for a model.

    ``profile`` is ``standard`` (the AutomationML standard's rules) or ``strict`` (those plus
    typed AML). ``path`` is the model file (to find files named by ExternalReference),
    ``amlt`` says that ``doc`` was read from AMLT text, whose links may name interfaces an
    element gets from its class.
    """
    from .standard import findings as standard_findings

    if profile not in PROFILES:
        raise ValueError(f"unknown profile '{profile}' (use {' or '.join(PROFILES)})")
    if libraries is None:
        from .libs import stdlib

        libraries = stdlib()
    amlt = amlt or getattr(doc, "amlt", False)
    libs = libraries.copy()
    libs.add(doc)
    out = standard_findings(doc, libs, path=path, amlt=amlt)
    if profile == "strict":
        # in typed AML a value that does not fit its data type is an error, not a warning
        out = [Finding(f.line, f.code, f.message, "error", f.file, f.rule) if f.rule == "data" and
               f.severity == "warning" else f for f in out]
        out += typed_findings(doc, libs)
    if calc:
        out += calc_findings(doc)
    return sorted(set(out), key=lambda f: (f.file or "", f.line, f.code, f.message))


def typed_findings(doc: Document, libs: Libraries) -> list[Finding]:
    """The typed AML rules. Broken references are not reported here: the standard rules
    report them; a typed rule that depends on one is skipped."""
    out: list[Finding] = []

    def short(path: str) -> str:
        return path.rsplit("/", 1)[-1]

    def lookup(ref: str | None, kind: str):
        cls = libs.resolve(ref) if ref else None
        return cls if cls is not None and cls.kind == kind else None

    def check_attrs(owner: Node, declared: dict[str, Node], type_names: str, what: str):
        for a in owner.elements:
            if a.tag != "Attribute" or not a.get("Name"):
                continue
            decl = declared.get(a.get("Name"))
            if decl is None:
                known = ", ".join(sorted(declared)) or "none"
                out.append(_F(a if a.line else owner, "undeclared-attribute",
                              f"{what} '{owner.get('Name')}' has attribute '{a.get('Name')}', which {type_names} "
                              f"does not declare (declared: {known})"))
                continue
            dt, want = a.get("AttributeDataType"), decl.get("AttributeDataType")
            if want and dt != want:
                out.append(_F(a if a.line else owner, "attribute-type",
                              f"attribute '{a.get('Name')}' is {dt or 'untyped'}, but {type_names} declares it as {want}"))
            unit, want_unit = a.get("Unit"), decl.get("Unit")
            if want_unit and unit and unit != want_unit:
                out.append(_F(a if a.line else owner, "attribute-unit",
                              f"attribute '{a.get('Name')}' has unit '{unit}', but {type_names} declares '{want_unit}'"))
            val = next((v.text or "" for v in a.elements if v.tag == "Value"), None)
            pat = VALUE_PATTERNS.get(want or "")
            if want and dt != want and val is not None and pat and not re.fullmatch(pat, val.strip()):
                # a value that does not fit its own data type is a standard (data) finding already
                out.append(_F(a if a.line else owner, "attribute-value",
                              f"value '{val}' of attribute '{a.get('Name')}' is not a valid {want[3:]}"))

    iface_class: dict[tuple[str, str], tuple[Node, _Class | None]] = {}
    iface_by_id: dict[str, tuple[Node, Node, _Class | None]] = {}   # interface ID -> (element, interface, class)
    elements: dict[str, Node] = {}

    def visit(n: Node, in_instances: bool):
        for c in n.elements:
            if c.tag == "InternalElement":
                base = c.get("RefBaseSystemUnitPath")
                mirror = bool(base) and "/" not in base   # a mirror object names its master by ID
                classes, resolved_all, names = [], True, []
                refs = [] if mirror else [(base, "unit")]
                refs += [(r.get("RefBaseRoleClassPath"), "role") for r in c.elements if r.tag == "RoleRequirements"]
                refs += [(r.get("RefRoleClassPath"), "role") for r in c.elements if r.tag == "SupportedRoleClass"]
                refs = [r for r in refs if r[0]]
                if not refs and not mirror and in_instances and getattr(c, "origin", None) is None:
                    out.append(_F(c, "untyped-element",
                                  f"element '{c.get('Name')}' has no type; give it a role class or a system unit class"))
                for ref, kind in refs:
                    cls = lookup(ref, kind)
                    names.append(short(plain_path(ref)))
                    if cls is None:
                        resolved_all = False
                    else:
                        classes.append(cls)
                if c.get("ID"):
                    elements[c.get("ID")] = c
                if refs and resolved_all and not mirror:
                    check_attrs(c, libs.declared(classes), " / ".join(names), "element")
                cls_node = getattr(c, "expanded_from", None)
                if cls_node is not None and in_instances:
                    for at in c.elements:
                        if at.tag == "Attribute" and getattr(at, "inherited", False) and not any(
                                v.tag in ("Value", "DefaultValue") for v in at.elements) and formula_of(at) is None:
                            out.append(_F(c, "missing-value",
                                          f"'{c.get('Name')}' gives no value for '{at.get('Name')}'; its class "
                                          f"{cls_node.get('Name')} declares it without one, so each instance sets it "
                                          f"(write: {at.get('Name')} = ...)"))
                inherited = libs.interfaces(classes) if resolved_all else {}

                def interfaces(owner: Node):
                    for i in owner.elements:
                        if i.tag != "ExternalInterface":
                            continue
                        ref = i.get("RefBaseClassPath")
                        imirror = bool(ref) and "/" not in ref
                        icls = None if imirror else lookup(ref, "interface")
                        if not ref and getattr(i, "origin", None) is None:
                            out.append(_F(i if i.line else c, "untyped-interface",
                                          f"interface '{i.get('Name')}' has no interface class"))
                        if icls is not None:
                            check_attrs(i, libs.declared([icls]), short(icls.path), "interface")
                        if owner is c:
                            iface_class[(c.get("ID"), i.get("Name"))] = (i, icls)
                        if i.get("ID"):
                            iface_by_id[i.get("ID")] = (c, i, icls)
                        interfaces(i)

                interfaces(c)
                for name, i in inherited.items():
                    if (c.get("ID"), name) not in iface_class:
                        ref = i.get("RefBaseClassPath")
                        iface_class[(c.get("ID"), name)] = (i, libs.resolve(ref) if ref else None)
            visit(c, in_instances or c.tag == "InstanceHierarchy")

    def end(ref: str):
        """(element, interface name, interface class) of a link side, or None."""
        if ref in iface_by_id:
            el, i, icls = iface_by_id[ref]
            return el, i.get("Name"), icls
        id_, _, name = ref.partition(":")
        if id_ in elements and (id_, name) in iface_class:
            return elements[id_], name, iface_class[(id_, name)][1]
        return None

    def links(n: Node):
        for c in n.elements:
            if c.tag == "InternalLink":
                ends = [end(c.get(side) or "") for side in ("RefPartnerSideA", "RefPartnerSideB")]
                if ends[0] and ends[1] and ends[0][2] and ends[1][2]:
                    a, b = ends[0][2], ends[1][2]
                    if not libs.compatible(a, b):
                        out.append(_F(c, "link-incompatible",
                                      f"link '{c.get('Name')}' connects {ends[0][0].get('Name')}.{ends[0][1]} "
                                      f"({short(a.path)}) to {ends[1][0].get('Name')}.{ends[1][1]} ({short(b.path)}); "
                                      f"these interface classes are not compatible"))
            links(c)

    visit(doc.root, False)
    links(doc.root)
    return out


def calc_code(item) -> str:
    """The finding code of a calculation item."""
    if item.kind in ("require", "constraint"):
        return "requirement" if item.kind == "require" else "constraint"
    if item.kind == "stale":
        return "stale-value"
    e = item.error or ""
    for key, code in (("unit mismatch", "unit-mismatch"), ("unknown name", "unknown-name"), ("has no attribute", "unknown-name"),
                      ("circular", "circular"), ("is calculated by its class", "calculated-value")):
        if key in e:
            return code
    return "formula"


def calc_findings(doc: Document, result=None) -> list[Finding]:
    """Formulas that cannot be worked out, requirements that are not met, stale values."""
    from .calc import evaluate
    from .notation import calc_location

    res = result if result is not None else evaluate(doc.root, write=False)
    out = []
    for it in res.items:
        if not it.error:
            continue
        file, line, _ = calc_location(it)
        where = it.node.get("Name")
        owner = it.owner.get("Name") if it.owner is not None and it.owner.get("Name") else None
        msg = it.error if it.kind != "formula" else f"{owner + '.' if owner else ''}{where}: {it.error}"
        code = calc_code(it)
        out.append(Finding(line, code, msg, it.severity, str(file) if file is not None else None,
                           "data" if code == "constraint" else "calc"))
    return out
