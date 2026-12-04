"""Strict type checking for AutomationML models ("typed AML").

The rule set is small on purpose. A model passes when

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
ATTRIBUTE_LIB_TAG = "AttributeTypeLib"   # attribute types are kept apart from the classes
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


def _F(node: Node, code: str, message: str, severity: str = "error") -> Finding:
    f = getattr(node, "file", None)
    return Finding(node.line, code, message, severity, str(f) if f is not None else None)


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
        self.attribute_types: dict[str, Node] = {}   # "Lib/Type" -> AttributeType node
        self.nodes: dict[str, Node] = {}   # library name -> its library node (version, description)
        self.files: dict[str, str] = {}    # library name -> the file it was read from, where known

    def copy(self) -> "Libraries":
        c = Libraries()
        c.classes, c.libs = dict(self.classes), dict(self.libs)
        c.attribute_types, c.nodes, c.files = dict(self.attribute_types), dict(self.nodes), dict(self.files)
        return c

    def add(self, doc: Document, origin: str = "this file", replace: bool = False,
            file: str | None = None) -> None:
        """Adds the libraries of ``doc``. With ``replace``, a library that is already known under
        the same name is dropped first (a downloaded official copy replaces a bundled one)."""
        for lib in doc.root.elements:
            name = lib.get("Name")
            if not name or (lib.tag not in LIB_TAGS and lib.tag != ATTRIBUTE_LIB_TAG):
                continue
            if replace:
                self.remove(name)
            self.libs[name] = origin
            self.nodes[name] = lib
            if file:
                self.files[name] = file
            if lib.tag == ATTRIBUTE_LIB_TAG:
                for t in lib.elements:
                    if t.tag == "AttributeType" and t.get("Name"):
                        self.attribute_types[f"{name}/{t.get('Name')}"] = t
            else:
                self._walk(lib, name, None)

    def remove(self, name: str) -> None:
        """Forgets library ``name`` and its classes."""
        if self.libs.pop(name, None) is None:
            return
        self.nodes.pop(name, None)
        self.files.pop(name, None)
        prefix = name + "/"
        self.classes = {p: c for p, c in self.classes.items() if not p.startswith(prefix)}
        self.attribute_types = {p: t for p, t in self.attribute_types.items() if not p.startswith(prefix)}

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
        ref = ref.split("@", 1)[-1]  # Alias@Lib/Class (ExternalReference alias)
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


def check(doc: Document, libraries: "Libraries | None" = None) -> list[Finding]:
    if libraries is None:
        from .libs import stdlib

        libraries = stdlib()
    libs = libraries.copy()
    libs.add(doc)
    out: list[Finding] = []
    warned: set[str] = set()

    def short(path: str) -> str:
        return path.rsplit("/", 1)[-1]

    def lookup(ref: str | None, node: Node, what: str, kind: str):
        if not ref:
            return None
        cls = libs.resolve(ref)
        if cls is None:
            lib = ref.split("@", 1)[-1].split("/")[0]
            if lib in libs.libs:
                import difflib

                names = {short(p): p for p, c in libs.classes.items() if c.kind == kind}
                near = difflib.get_close_matches(short(ref), list(names), n=1, cutoff=0.7)
                hint = f" Did you mean {names[near[0]]}?" if near else ""
                out.append(_F(node, "unknown-class", f"{what} '{ref}' does not exist in {lib}.{hint}"))
            elif lib not in warned:
                warned.add(lib)
                out.append(_F(node, "library-not-loaded",
                                   f"library '{lib}' is not loaded, so {what} '{ref}' cannot be checked", "warning"))
            return None
        if cls.kind != kind:
            out.append(_F(node, "wrong-kind", f"'{ref}' is a {cls.kind} class, but a {kind} class is needed here"))
            return None
        return cls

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
            pat = VALUE_PATTERNS.get(want or dt or "")
            if val is not None and pat and not re.fullmatch(pat, val.strip()):
                out.append(_F(a if a.line else owner, "attribute-value",
                                   f"value '{val}' of attribute '{a.get('Name')}' is not a valid {(want or dt)[3:]}"))

    iface_class: dict[tuple[str, str], tuple[Node, _Class | None]] = {}
    elements: dict[str, Node] = {}

    def visit(n: Node, in_instances: bool):
        for c in n.elements:
            if c.tag == "InternalElement":
                classes, resolved_all, names = [], True, []
                refs = [(c.get("RefBaseSystemUnitPath"), "unit", "system unit class")]
                refs += [(r.get("RefBaseRoleClassPath"), "role", "role class") for r in c.elements if r.tag == "RoleRequirements"]
                refs += [(r.get("RefRoleClassPath"), "role", "role class") for r in c.elements if r.tag == "SupportedRoleClass"]
                refs = [r for r in refs if r[0]]
                if not refs and in_instances and getattr(c, "origin", None) is None:
                    out.append(_F(c, "untyped-element",
                                       f"element '{c.get('Name')}' has no type; give it a role class or a system unit class"))
                for ref, kind, what in refs:
                    cls = lookup(ref, c, what, kind)
                    names.append(short(ref))
                    if cls is None:
                        resolved_all = False
                    else:
                        classes.append(cls)
                if c.get("ID"):
                    elements[c.get("ID")] = c
                if refs and resolved_all:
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
                for i in c.elements:
                    if i.tag != "ExternalInterface":
                        continue
                    icls = lookup(i.get("RefBaseClassPath"), i, "interface class", "interface")
                    if not i.get("RefBaseClassPath") and getattr(i, "origin", None) is None:
                        out.append(_F(i if i.line else c, "untyped-interface", f"interface '{i.get('Name')}' has no interface class"))
                    if icls is not None:
                        check_attrs(i, libs.declared([icls]), short(icls.path), "interface")
                    iface_class[(c.get("ID"), i.get("Name"))] = (i, icls)
                for name, i in inherited.items():
                    if (c.get("ID"), name) not in iface_class:
                        ref = i.get("RefBaseClassPath")
                        iface_class[(c.get("ID"), name)] = (i, libs.resolve(ref) if ref else None)
            visit(c, in_instances or c.tag == "InstanceHierarchy")

    def links(n: Node):
        for c in n.elements:
            if c.tag == "InternalLink":
                ends = []
                for side in ("RefPartnerSideA", "RefPartnerSideB"):
                    ref = c.get(side) or ""
                    id_, _, name = ref.partition(":")
                    el = elements.get(id_)
                    if el is None:
                        out.append(_F(c, "link-end", f"link '{c.get('Name')}': no element with ID '{id_}'"))
                    elif (id_, name) not in iface_class:
                        have = ", ".join(sorted(k[1] for k in iface_class if k[0] == id_)) or "none"
                        out.append(_F(c, "link-end",
                                           f"link '{c.get('Name')}': '{el.get('Name')}' has no interface '{name}' (it has: {have})"))
                    else:
                        ends.append((el, name, iface_class[(id_, name)][1]))
                if len(ends) == 2 and ends[0][2] and ends[1][2]:
                    a, b = ends[0][2], ends[1][2]
                    if not libs.compatible(a, b):
                        out.append(_F(c, "link-incompatible",
                                           f"link '{c.get('Name')}' connects {ends[0][0].get('Name')}.{ends[0][1]} "
                                           f"({short(a.path)}) to {ends[1][0].get('Name')}.{ends[1][1]} ({short(b.path)}); "
                                           f"these interface classes are not compatible"))
            links(c)

    visit(doc.root, False)
    links(doc.root)
    out += calc_findings(doc)
    return sorted(set(out), key=lambda f: (f.file or "", f.line, f.code, f.message))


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
        out.append(Finding(line, calc_code(it), msg, it.severity, str(file) if file is not None else None))
    return out
