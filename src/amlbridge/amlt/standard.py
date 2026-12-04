"""The rules of the AutomationML standard itself (profile ``standard``).

What a file from any AutomationML tool must satisfy, independent of amlbridge's typed AML:

* ``schema``: the CAEX schema (2.15 or 3.0), the same XSD the AutomationML engine uses.
* ``aml``: IDs (present on InternalElements, unique), ID references (InternalLink ends,
  mirror objects), path references (base classes, roles, interface classes, attribute
  types), aliases and ExternalReferences, mapping objects, unique class paths, unique
  interface names, cyclic inheritance, document metadata, and the Port rules of
  AutomationML Part 1 (Direction, Category, Cardinality) for linked interfaces.
* ``data``: attribute values that do not fit their own AttributeDataType.

These mirror the checks of the AutomationML engine's ValidatorService (what the
AutomationML Editor reports); docs/standard-coverage.md lists them one by one, and
tests/test_standard.py compares the verdicts with the engine's on recorded files.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from pathlib import Path

from .check import VALUE_PATTERNS, Finding, Libraries, _Class, _F, alias_of, plain_path
from .xmlmodel import Document, Node, XmlError, parse as parse_xml

CLASS_TAGS = {"RoleClass", "SystemUnitClass", "InterfaceClass", "AttributeType"}
LIB_TAGS = {"RoleClassLib", "SystemUnitClassLib", "InterfaceClassLib", "AttributeTypeLib"}
KIND_OF_REF = {  # (element tag, reference attribute) -> class kind it must name
    ("InternalElement", "RefBaseSystemUnitPath"): "unit",
    ("SystemUnitClass", "RefBaseClassPath"): "unit",
    ("RoleClass", "RefBaseClassPath"): "role",
    ("InterfaceClass", "RefBaseClassPath"): "interface",
    ("ExternalInterface", "RefBaseClassPath"): "interface",
    ("RoleRequirements", "RefBaseRoleClassPath"): "role",
    ("SupportedRoleClass", "RefRoleClassPath"): "role",
    ("MappingObject", "RefRoleClassPath"): "role",
}
KIND_NAMES = {"unit": "system unit class", "role": "role class", "interface": "interface class"}
EXTRA_VALUE_PATTERNS = {
    "xs:unsignedLong": r"\+?\d+", "xs:unsignedShort": r"\+?\d+", "xs:unsignedByte": r"\+?\d+",
    "xs:byte": r"[+-]?\d+", "xs:nonNegativeInteger": r"\+?\d+", "xs:positiveInteger": r"\+?0*[1-9]\d*",
    "xs:dateTime": r"-?\d{4,}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?(Z|[+-]\d\d:\d\d)?",
    "xs:date": r"-?\d{4,}-\d\d-\d\d(Z|[+-]\d\d:\d\d)?",
}


def _walk(n: Node, parent: Node | None = None):
    for c in n.elements:
        yield c, n
        yield from _walk(c, n)


def findings(doc: Document, libs: Libraries, path=None, amlt: bool = False) -> list[Finding]:
    """Standard findings for ``doc``. ``libs`` already holds the file's own libraries."""
    out: list[Finding] = []
    version = (doc.root.get("SchemaVersion") or "").strip()
    out += _schema(doc, amlt)
    external = _external_references(doc, libs, path, out, amlt)
    nodes = list(_walk(doc.root))
    parent_of = {id(c): p for c, p in nodes}

    # ------------------------------------------------------------------ IDs
    ids: dict[str, list[Node]] = defaultdict(list)
    for n, _ in nodes:
        if n.get("ID") is not None:
            ids[n.get("ID")].append(n)
        elif n.tag == "InternalElement" and not amlt:
            out.append(_F(n, "missing-id", f"element '{n.get('Name')}' has no ID; AutomationML identifies every "
                          f"InternalElement by its ID", rule="aml"))
        elif n.tag == "ExternalInterface" and not amlt:
            out.append(_F(n, "missing-id", f"interface '{n.get('Name')}' has no ID; AutomationML gives interfaces "
                          f"an ID too (the AutomationML Editor reports it)", "warning", rule="aml"))
    for id_, ns in ids.items():
        if not id_.strip():
            for n in ns:
                out.append(_F(n, "missing-id", f"{n.tag} '{n.get('Name')}' has an empty ID", rule="aml"))
        elif len(ns) > 1:
            names = ", ".join(f"{n.tag} '{n.get('Name')}' (line {n.line})" for n in ns)
            for n in ns:
                out.append(_F(n, "duplicate-id", f"ID '{id_}' is used {len(ns)} times: {names}", rule="aml"))

    # ------------------------------------------------- names and class paths
    for n, _ in [(doc.root, None)] + nodes:
        kids = n.elements
        groups = Counter((c.tag, c.get("Name")) for c in kids
                         if c.get("Name") and (c.tag in CLASS_TAGS | LIB_TAGS | {"ExternalInterface", "InstanceHierarchy"}))
        for (tag, name), k in groups.items():
            if k < 2:
                continue
            for c in kids:
                if c.tag == tag and c.get("Name") == name:
                    if tag == "ExternalInterface":
                        # CAEX 2.15 links name interfaces by name, so there it breaks links; CAEX 3.0 uses IDs
                        msg = (f"{k} interfaces of '{n.get('Name')}' are called '{name}'; interface names "
                               f"must be unique among siblings")
                        sev = "error" if version == "2.15" else "warning"
                        out.append(_F(c, "duplicate-name", msg, sev, rule="aml"))
                    else:
                        what = {"InstanceHierarchy": "instance hierarchies"}.get(tag, tag + ("es" if tag.endswith("s") else "s"))
                        msg = (f"{k} {what} here are called '{name}', so the CAEX path to them is not unique "
                               f"and references to it are ambiguous")
                        out.append(_F(c, "ambiguous-path", msg, rule="aml"))

    # ----------------------------------------------------- path references
    unit_ids = {i for i, ns in ids.items() if any(x.tag == "InternalElement" for x in ns)}
    iface_ids = {i for i, ns in ids.items() if any(x.tag == "ExternalInterface" for x in ns)}
    not_in_file: dict[str, Node] = {}
    not_loaded: set[str] = set()

    def report_path(n: Node, attr: str, kind: str | None):
        ref = n.get(attr)
        if ref is None:
            return None
        if not ref.strip():
            out.append(_F(n, "empty-reference", f"{attr} of {n.tag} '{n.get('Name') or ''}' is empty", rule="aml"))
            return None
        alias = alias_of(ref)
        if alias is not None and alias not in external:
            out.append(_F(n, "unknown-alias", f"'{ref}' uses the alias '{alias}', but no ExternalReference defines "
                          f"it (known aliases: {', '.join(sorted(external)) or 'none'})", rule="aml"))
            return None
        if attr == "RefAttributeType":
            p = plain_path(ref)
            if p in libs.attribute_types:
                lib = p.split("/", 1)[0]
                if libs.attribute_libs.get(lib) != "this file" and alias is None:
                    not_in_file.setdefault(lib, n)
                return None
            lib = p.split("/", 1)[0]
            if lib in libs.attribute_libs and (libs.attribute_libs[lib] == "this file" or alias is not None):
                out.append(_F(n, "unknown-class", f"attribute type '{ref}' does not exist in {lib}", rule="aml"))
            elif alias is not None and external.get(alias) is None:
                pass  # the referenced file is missing; reported once at the ExternalReference
            elif lib not in not_loaded:
                not_loaded.add(lib)
                out.append(_F(n, "library-not-loaded", f"attribute type library '{lib}' is not in this file and not "
                              f"installed, so '{ref}' cannot be checked", "warning", rule="aml"))
            return None
        cls = libs.resolve(ref, _context(n, parent_of, libs))
        if cls is None:
            p = plain_path(ref)
            lib = p.split("/", 1)[0]
            if alias is not None and external.get(alias) is None:
                return None  # the referenced file is missing; reported once at the ExternalReference
            if lib in libs.libs or "/" not in p:
                import difflib

                names = {c.path.rsplit("/", 1)[-1]: c.path for c in libs.classes.values() if kind in (None, c.kind)}
                near = difflib.get_close_matches(p.rsplit("/", 1)[-1], list(names), n=1, cutoff=0.7)
                hint = f" Did you mean {names[near[0]]}?" if near else ""
                where = f"in {lib}" if "/" in p else "here"
                origin = libs.libs.get(lib, "this file")
                if origin == "this file" or alias is not None:
                    out.append(_F(n, "unknown-class", f"{KIND_NAMES.get(kind, 'class')} '{ref}' does not exist "
                                  f"{where}.{hint}", rule="aml"))
                else:
                    # the file does not carry the library; ours may be another version of it
                    out.append(_F(n, "unknown-class", f"{KIND_NAMES.get(kind, 'class')} '{ref}' is not in the "
                                  f"installed {lib} ({origin}), and this file does not contain the library, so it "
                                  f"may come from another version of it.{hint}", "warning", rule="aml"))
            elif lib not in not_loaded:
                not_loaded.add(lib)
                out.append(_F(n, "library-not-loaded", f"library '{lib}' is not in this file and not installed, so "
                              f"'{ref}' and other references into it cannot be checked", "warning", rule="aml"))
            return None
        if kind and cls.kind != kind:
            out.append(_F(n, "wrong-kind", f"'{ref}' is a {KIND_NAMES[cls.kind]}, but {attr} of {n.tag} needs a "
                          f"{KIND_NAMES[kind]}", rule="aml"))
            return None
        lib = cls.path.split("/", 1)[0]
        if libs.origin(cls) != "this file" and (alias is None or alias not in external):
            not_in_file.setdefault(lib, n)
        return cls

    for n, parent in nodes:
        for (tag, attr), kind in KIND_OF_REF.items():
            if n.tag != tag or n.get(attr) is None:
                continue
            ref = n.get(attr)
            if tag == "InternalElement" and "/" not in plain_path(ref) and alias_of(ref) is None:
                if ref not in unit_ids:   # a mirror object names its master by ID
                    out.append(_F(n, "mirror-target", f"element '{n.get('Name')}' is a mirror of '{ref}', but no "
                                  f"InternalElement has that ID", rule="aml"))
                continue
            if tag == "ExternalInterface" and ref and "/" not in plain_path(ref) and ref in iface_ids:
                continue  # a mirror interface (CAEX 3.0) names its master by ID
            if tag == "ExternalInterface" and parent is not None and parent.tag in ("RoleRequirements",) and not ref:
                continue
            report_path(n, attr, kind)
        if n.tag in ("Attribute", "AttributeType") and n.get("RefAttributeType") is not None:
            report_path(n, "RefAttributeType", None)

    if not amlt:
        for lib, n in sorted(not_in_file.items()):
            out.append(_F(n, "library-not-in-file",
                          f"this file uses {lib} but neither contains it nor references it with an ExternalReference; "
                          f"amlbridge checks against its installed copy, while other tools (the AutomationML "
                          f"Editor among them) report every such reference as unresolved", "warning", rule="aml"))

    if path is not None:
        out += _ref_uris(nodes, Path(path))
    out += _cycles(doc, libs)
    out += _links(doc, nodes, ids, libs, version, amlt)
    out += _mappings(nodes, parent_of, libs, ids)
    if not amlt:
        out += _metadata(doc, version)
    out += _values(nodes)
    return out


# ---------------------------------------------------------------- helpers


def _context(n: Node, parent_of: dict, libs: Libraries) -> _Class | None:
    """The class a relative reference inside a library is relative to."""
    p, chain = parent_of.get(id(n)), []
    while p is not None:
        chain.append(p)
        p = parent_of.get(id(p))
    names = []
    for a in list(reversed(chain)) + [n]:
        if a.tag in LIB_TAGS or a.tag in CLASS_TAGS:
            names.append(a.get("Name") or "")
    while names:
        cls = libs.classes.get("/".join(names))
        if cls is not None:
            return cls
        names.pop()
    return None


def _schema(doc: Document, amlt: bool = False) -> list[Finding]:
    from . import schema

    out = []
    if amlt and (doc.root.get("SchemaVersion") or "").strip() == "3.0" and not any(
            n.tag == "SourceDocumentInformation" for n in doc.root.elements):
        # The text has no place for it yet; the written CAEX gets it from the writer.
        # Check the rest of the file as if it were there.
        import copy

        doc = copy.copy(doc)
        doc.root = copy.copy(doc.root)
        doc.root.children = [Node("SourceDocumentInformation", [("OriginName", "amlbridge"), ("OriginID", "amlbridge"),
                                  ("OriginVersion", "0"), ("LastWritingDateTime", "2000-01-01T00:00:00")])] + \
            list(doc.root.children)
        schema.normalize(doc)
    try:
        errors = schema.validate(doc)
    except schema.SchemaUnavailable as e:
        return [_F(doc.root, "schema-skipped", str(e), "info", rule="schema")]
    except ValueError as e:
        return [_F(doc.root, "schema", str(e), rule="schema")]
    parent = {id(c): p for c, p in _walk(doc.root)}
    for n, msg in errors:
        p = parent.get(id(n))
        if n.tag == "InternalLink" and p is not None and p.tag == "InstanceHierarchy":
            msg = (f"link '{n.get('Name')}' is directly in the instance hierarchy '{p.get('Name')}'; CAEX keeps "
                   f"a link inside an element (usually the one that holds both ends), so move it into one")
        else:
            msg = f"<{n.tag}>: {msg}"
        out.append(_F(n, "schema", msg, rule="schema"))
    return out


def _external_references(doc: Document, libs: Libraries, path, out: list[Finding], amlt: bool) -> dict:
    """alias -> loaded Document (None when the file cannot be read). Loads the libraries of the
    referenced files, so references through an alias are checked like local ones."""
    found: dict[str, Document | None] = {}
    for n in doc.root.elements:
        if n.tag != "ExternalReference":
            continue
        alias, ref = n.get("Alias"), n.get("Path") or ""
        if not alias:
            continue
        target = None
        if path is not None and ref and "://" not in ref:
            f = Path(path).parent / ref.replace("\\", "/")
            if f.is_file():
                try:
                    data = f.read_bytes()
                    if f.suffix.lower() == ".amlt":
                        from .notation import parse_text

                        target = parse_text(data.decode("utf-8-sig"), libs, path=f)
                    else:
                        target = parse_xml(data)
                    libs.add(target, origin=str(f))
                except (OSError, XmlError, ValueError) as e:
                    out.append(_F(n, "external-file", f"ExternalReference '{alias}': {ref} cannot be read: {e}",
                                  "warning", rule="aml"))
            else:
                out.append(_F(n, "external-file", f"ExternalReference '{alias}': file '{ref}' not found next to "
                              f"this file, so references through '{alias}@' are not checked", "warning", rule="aml"))
        elif ref and "://" in ref:
            out.append(_F(n, "external-file", f"ExternalReference '{alias}' points to {ref}; references through it are "
                          f"not checked", "info", rule="aml"))
        found[alias] = target
    return found


def _ref_uris(nodes, path: Path) -> list[Finding]:
    """External data connectors (COLLADA, PLCopen XML, any ExternalDataReference) name their
    document in the attribute refURI; a local file that is not there is reported."""
    from urllib.parse import unquote, urlparse

    out = []
    for a, parent in nodes:
        if a.tag != "Attribute" or a.get("Name") != "refURI" or parent.tag != "ExternalInterface":
            continue
        v = next(((x.text or "").strip() for x in a.elements if x.tag == "Value"), "")
        if not v:
            continue
        u = urlparse(v)
        if u.scheme and u.scheme != "file" and len(u.scheme) > 1:
            continue  # http(s), urn: not checked; a one-letter scheme is a Windows drive
        target = unquote(u.path if u.scheme == "file" else v.split("#", 1)[0]).replace("\\", "/")
        if not target:
            continue  # a reference into this file (#fragment)
        f = Path(target) if Path(target).is_absolute() else path.parent / target
        if not f.exists():
            out.append(_F(a, "external-file", f"interface '{parent.get('Name')}' refers to '{v}', but that file is "
                          f"not there (looked for {f})", "warning", rule="aml"))
    return out


def _cycles(doc: Document, libs: Libraries) -> list[Finding]:
    out, reported = [], set()
    for cls in libs.classes.values():
        if libs.origin(cls) != "this file" or cls.path in reported:
            continue
        seen, c = [], cls
        while c is not None and c.path not in seen:
            seen.append(c.path)
            base = c.node.get("RefBaseClassPath")
            c = libs.resolve(base, c) if base else None
        if c is not None and c.path == cls.path:
            reported.update(seen)
            out.append(_F(cls.node, "cyclic-inheritance", f"{' -> '.join(seen + [cls.path])}: a class cannot "
                          f"derive from itself", rule="aml"))
    return out


def _interface_value(i: Node, name: str, libs: Libraries) -> str | None:
    for a in i.elements:
        if a.tag == "Attribute" and a.get("Name") == name:
            v = next((x.text for x in a.elements if x.tag == "Value"), None)
            if v is None:
                v = next((x.text for x in a.elements if x.tag == "DefaultValue"), None)
            return (v or "").strip() or None
    ref = i.get("RefBaseClassPath")
    cls = libs.resolve(ref) if ref and "/" in plain_path(ref) else None
    if cls is not None:
        d = libs.declared([cls]).get(name)
        if d is not None:
            v = next((x.text for x in d.elements if x.tag in ("Value", "DefaultValue")), None)
            return (v or "").strip() or None
    return None


def _links(doc: Document, nodes, ids, libs: Libraries, version: str, amlt: bool) -> list[Finding]:
    out: list[Finding] = []
    by_id = {i: ns[0] for i, ns in ids.items()}
    links_per_iface: dict[int, list[Node]] = defaultdict(list)

    def interfaces_of(owner: Node) -> dict[str, Node]:
        found: dict[str, Node] = {}

        def rec(n):
            for i in n.elements:
                if i.tag == "ExternalInterface":
                    found.setdefault(i.get("Name"), i)
                    rec(i)
        rec(owner)
        return found

    def inherited(owner: Node) -> dict[str, Node]:
        refs = [owner.get("RefBaseSystemUnitPath") or owner.get("RefBaseClassPath")]
        refs += [r.get("RefBaseRoleClassPath") for r in owner.elements if r.tag == "RoleRequirements"]
        refs += [r.get("RefRoleClassPath") for r in owner.elements if r.tag == "SupportedRoleClass"]
        classes = [c for c in (libs.resolve(r) for r in refs if r) if c is not None]
        return libs.interfaces(classes)

    for link, _ in nodes:
        if link.tag != "InternalLink":
            continue
        ends = []
        for side in ("RefPartnerSideA", "RefPartnerSideB"):
            ref = link.get(side) or ""
            target = by_id.get(ref)
            if target is not None and target.tag == "ExternalInterface":
                ends.append(target)
                continue
            id_, sep, name = ref.partition(":")
            owner = by_id.get(id_) if sep else None
            if owner is not None and version == "3.0" and not amlt:
                if name in interfaces_of(owner):
                    out.append(_F(link, "link-end", f"link '{link.get('Name')}': '{ref}' is the CAEX 2.15 form; "
                                  f"in CAEX 3.0 a link names the interface by its own ID "
                                  f"('{interfaces_of(owner)[name].get('ID') or 'the interface has no ID'}')",
                                  rule="aml"))
                    continue
            if owner is None:
                what = f"no interface with ID '{ref}'" if version == "3.0" else f"no element with ID '{id_}'"
                out.append(_F(link, "link-end", f"link '{link.get('Name')}': {what}", rule="aml"))
                continue
            have = interfaces_of(owner)
            if name in have:
                ends.append(have[name])
                continue
            if amlt and name in inherited(owner):
                ends.append(inherited(owner)[name])
                continue
            from_class = name in inherited(owner)
            names = ", ".join(sorted(set(have) | (set(inherited(owner)) if amlt else set()))) or "none"
            msg = f"link '{link.get('Name')}': '{owner.get('Name')}' has no interface '{name}' (it has: {names})"
            if from_class:
                msg += "; its class has one, but in CAEX an element carries its own copy of each interface it uses"
            out.append(_F(link, "link-end", msg, rule="aml"))
        if len(ends) != 2:
            continue
        for e in ends:
            links_per_iface[id(e)].append(link)
        a, b = ends
        da, db = _interface_value(a, "Direction", libs), _interface_value(b, "Direction", libs)
        if da and db and da == db and da in ("In", "Out"):
            out.append(_F(link, "link-direction", f"link '{link.get('Name')}' connects two '{da}' ports "
                          f"({a.get('Name')}, {b.get('Name')}); a Port with Direction In is linked to Out or InOut",
                          "warning", rule="aml"))
        ca, cb = _interface_value(a, "Category", libs), _interface_value(b, "Category", libs)
        if ca and cb and ca != cb:
            out.append(_F(link, "link-category", f"link '{link.get('Name')}' connects ports of category '{ca}' "
                          f"and '{cb}'; linked ports have the same Category", "warning", rule="aml"))
    iface_nodes = {id(n): n for n, _ in nodes if n.tag == "ExternalInterface"}
    for key, ls in links_per_iface.items():
        i = iface_nodes.get(key)
        if i is None:
            continue
        card = next((a for a in i.elements if a.tag == "Attribute" and a.get("Name") == "Cardinality"), None)
        mx = None
        if card is not None:
            m = next((a for a in card.elements if a.tag == "Attribute" and a.get("Name") == "MaxOccur"), None)
            v = next((x.text for x in m.elements if x.tag == "Value"), None) if m is not None else None
            mx = int(v) if v and v.strip().isdigit() else None
        if mx is not None and len(ls) > mx:
            out.append(_F(i, "link-cardinality", f"interface '{i.get('Name')}' has {len(ls)} links, but its "
                          f"Cardinality allows at most {mx}", "warning", rule="aml"))
    return out


def _attribute_names(owner: Node, libs: Libraries) -> set[str]:
    names = {a.get("Name") for a in owner.elements if a.tag == "Attribute"}
    ref = owner.get("RefBaseSystemUnitPath") or (owner.get("RefBaseClassPath") if owner.tag == "SystemUnitClass" else None)
    cls = libs.resolve(ref) if ref and "/" in plain_path(ref) else None
    if cls is not None:
        names |= set(libs.declared([cls]))
    return names


def _mappings(nodes, parent_of, libs: Libraries, ids) -> list[Finding]:
    out: list[Finding] = []
    for m, parent in nodes:
        if m.tag != "MappingObject":
            continue
        if parent.tag in ("SupportedRoleClass", "RoleRequirements"):   # CAEX 3.0 also puts it into RoleRequirements
            owner = parent_of.get(id(parent))
            role_ref = parent.get("RefRoleClassPath") or parent.get("RefBaseRoleClassPath")
        else:
            owner = parent
            role_ref = m.get("RefRoleClassPath")
            if not role_ref:
                rr = [r.get("RefBaseRoleClassPath") for r in parent.elements if r.tag == "RoleRequirements"]
                rr += [r.get("RefRoleClassPath") for r in parent.elements if r.tag == "SupportedRoleClass"]
                role_ref = rr[0] if len(rr) == 1 else None
        role = libs.resolve(role_ref) if role_ref else None
        role_attrs = set(libs.declared([role])) if role is not None else None
        if role_attrs is not None and parent.tag != "SupportedRoleClass":
            for r in ([parent] if parent.tag == "RoleRequirements" else parent.elements):
                if r.tag == "RoleRequirements":
                    role_attrs |= {a.get("Name") for a in r.elements if a.tag == "Attribute"}
        own_attrs = _attribute_names(owner, libs) if owner is not None else None
        role_ifaces = set(libs.interfaces([role])) if role is not None else None
        own_ifaces = {i.get("Name") for i in owner.elements if i.tag == "ExternalInterface"} if owner is not None else set()
        for a in m.elements:
            if a.tag == "AttributeNameMapping":
                su, ro = a.get("SystemUnitAttributeName"), a.get("RoleAttributeName")
                if own_attrs is not None and su and su not in own_attrs:
                    out.append(_F(a, "mapping-attribute", f"mapping names attribute '{su}', but "
                                  f"'{owner.get('Name')}' has no such attribute", rule="aml"))
                if role_attrs is not None and ro and ro not in role_attrs:
                    out.append(_F(a, "mapping-attribute", f"mapping names role attribute '{ro}', but role class "
                                  f"{role.path} has no such attribute", rule="aml"))
            elif a.tag == "InterfaceNameMapping":   # CAEX 2.15
                su, ro = a.get("SystemUnitInterfaceName"), a.get("RoleInterfaceName")
                if owner is not None and su and su not in own_ifaces:
                    out.append(_F(a, "mapping-interface", f"mapping names interface '{su}', but "
                                  f"'{owner.get('Name')}' has no such interface", rule="aml"))
                if role_ifaces is not None and ro and ro not in role_ifaces:
                    out.append(_F(a, "mapping-interface", f"mapping names role interface '{ro}', but role class "
                                  f"{role.path} has no such interface", rule="aml"))
            elif a.tag == "InterfaceIDMapping":   # CAEX 3.0
                for key in ("SystemUnitInterfaceID", "RoleInterfaceID"):
                    v = a.get(key)
                    if v and not any(x.tag == "ExternalInterface" for x in ids.get(v, [])) and not (
                            key == "RoleInterfaceID" and role is not None and libs.origin(role) != "this file"):
                        out.append(_F(a, "mapping-interface", f"mapping: {key} '{v}' is not the ID of an interface",
                                      rule="aml"))
    return out


def _metadata(doc: Document, version: str) -> list[Finding]:
    r = doc.root
    missing = []
    if version == "3.0":
        if not any(n.tag == "SuperiorStandardVersion" and (n.text or "").strip().startswith("AutomationML")
                   for n in r.elements):
            missing.append("SuperiorStandardVersion (AutomationML 2.10)")
        if not any(n.tag == "SourceDocumentInformation" for n in r.elements):
            missing.append("SourceDocumentInformation")
    elif version == "2.15":
        infos = [n for n in r.elements if n.tag == "AdditionalInformation"]
        if not any(n.get("AutomationMLVersion") for n in infos):
            missing.append('AdditionalInformation AutomationMLVersion="2.0"')
        if not any(c.tag == "WriterHeader" for n in infos for c in n.elements):
            missing.append("AdditionalInformation/WriterHeader")
    if not missing:
        return []
    return [_F(r, "metadata", f"the file does not say {' or '.join(missing)}; AutomationML tools use this to "
               f"know which version and which tool wrote it", "warning", rule="aml")]


def _values(nodes) -> list[Finding]:
    out = []
    for a, _ in nodes:
        if a.tag != "Attribute":
            continue
        dt = (a.get("AttributeDataType") or "").strip()
        if not dt:
            continue
        val = next((v.text for v in a.elements if v.tag == "Value"), None)
        pat = EXTRA_VALUE_PATTERNS.get(dt) or VALUE_PATTERNS.get(dt)
        if val is not None and val.strip() and pat and not re.fullmatch(pat, val.strip()):
            out.append(_F(a, "attribute-value", f"value '{val}' of attribute '{a.get('Name')}' is not a valid "
                          f"{dt.split(':', 1)[-1]}", "warning", rule="data"))
    return out
