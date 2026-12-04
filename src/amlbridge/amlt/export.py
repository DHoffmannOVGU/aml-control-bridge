"""Export for other tools: CAEX that stands on its own.

``amlbridge xml`` writes what the model says and nothing else, so a model that imports
classes from the standard libraries or a ``libs`` folder refers to classes the written file
does not contain. Inside amlbridge that is fine (the libraries are installed); the
AutomationML Editor and other tools see unresolvable paths. ``self_contained`` turns such a
file into one other tools accept:

* every library the file refers to (directly, or through an embedded library) is embedded
  as a copy, whole, in the CAEX order of the file's libraries;
* an instance of a class from such a library gets the interfaces and attributes of its class
  (and of the classes that class derives from) that it does not have itself, as the
  AutomationML Editor does when it instantiates a class. Links to those interfaces then
  point at something that exists;
* the file says which AutomationML version it follows and which tool wrote it
  (``WriterHeader`` in CAEX 2.15, ``SourceDocumentInformation`` in CAEX 3.0), and declares the
  CAEX schema.

This is a separate step on purpose: when the text is a view on an existing ``.aml`` file,
saving must not add anything the user did not write.
"""

from __future__ import annotations

import os
import uuid
from datetime import datetime, timezone

from .expand import copy_node
from .xmlmodel import Document, Node

WRITER = "amlbridge"
VENDOR = "AML Control Bridge project"
VENDOR_URL = "https://github.com/DHoffmannOVGU/aml-control-bridge"
REF_ATTRS = ("RefBaseSystemUnitPath", "RefBaseRoleClassPath", "RefBaseClassPath", "RefRoleClassPath", "RefAttributeType")
# CAEX order of the children of CAEXFile
FILE_ORDER = ["Description", "Version", "Revision", "Copyright", "AdditionalInformation", "SuperiorStandardVersion",
              "SourceDocumentInformation", "ExternalReference", "InstanceHierarchy", "InterfaceClassLib",
              "RoleClassLib", "SystemUnitClassLib", "AttributeTypeLib"]
XSI = "http://www.w3.org/2001/XMLSchema-instance"
NS30 = "http://www.dke.de/CAEX"
NAMESPACE = uuid.UUID("6f1c3d1e-3a52-4b8e-9a8e-0f8a1d6b2c41")  # IDs of interfaces copied onto instances


def self_contained(doc: Document, libs, version: str = "") -> list[str]:
    """Makes ``doc`` self-contained in place. Returns notes on what was added."""
    notes: list[str] = []
    root = doc.root
    caex = root.get("SchemaVersion") or "3.0"
    _, missing = _embed_libraries(root, libs, caex, notes)
    for name in missing:
        notes.append(f"warning: library {name} is not installed, so references to it stay unresolved "
                     f"(add it with --lib or a libs folder)")
    copied = _complete_instances(root, libs)
    if copied:
        notes.append(f"copied {copied} interface(s)/attribute(s) from classes onto their instances")
    _drop_aliases(root)
    n_ids = _interface_ids(root)
    if n_ids:
        notes.append(f"gave {n_ids} interface(s) an ID")
    if caex == "3.0":
        n_links = _links_by_interface_id(root)
        if n_links:
            notes.append(f"pointed {n_links} link end(s) at interface IDs (CAEX 3.0)")
    _header(root, caex, version, notes)
    return notes


def _links_by_interface_id(root: Node) -> int:
    """CAEX 3.0 links name the ID of the interface; amlbridge writes 'ElementID:Interface' as in 2.15."""
    owners = {n.get("ID"): n for n in _walk(root) if n.get("ID") and n.tag != "ExternalInterface"}
    count = 0
    for n in _walk(root):
        if n.tag != "InternalLink":
            continue
        for side in ("RefPartnerSideA", "RefPartnerSideB"):
            owner_id, sep, name = (n.get(side) or "").partition(":")
            owner = owners.get(owner_id) if sep else None
            iface = next((c for c in owner.elements if c.tag == "ExternalInterface" and c.get("Name") == name),
                         None) if owner is not None else None
            if iface is not None and iface.get("ID"):
                n.set(side, iface.get("ID"))
                count += 1
    return count


def _drop_aliases(root: Node) -> None:
    """``Alias@Lib/Class`` points into an external file; once Lib is in this file, it is ``Lib/Class``."""
    present = {c.get("Name") for c in root.elements if c.tag.endswith("Lib")}
    aliases = {c.get("Alias") for c in root.elements if c.tag == "ExternalReference"}
    for n in _walk(root):
        for k, v in list(n.attrs):
            if k in REF_ATTRS and "@" in v:
                alias, _, path = v.partition("@")
                if alias not in aliases and _lib_of(path) in present:
                    n.set(k, path)


def _interface_ids(root: Node) -> int:
    """Every ExternalInterface gets an ID (the reference engine requires one). Derived from the
    owner's ID or path, so exporting twice gives the same file."""
    count = 0

    def walk(n: Node, key: str):
        nonlocal count
        own = n.get("ID") or key
        for c in n.elements:
            ckey = f"{own}/{c.get('Name')}" if c.get("Name") is not None else own
            if c.tag == "ExternalInterface" and c.get("ID") is None:
                c.set("ID", str(uuid.uuid5(NAMESPACE, f"{own}:{c.get('Name')}")), ["Name", "RefBaseClassPath", "ID"])
                count += 1
            walk(c, ckey)

    walk(root, root.get("FileName") or "")
    return count


# ------------------------------------------------------------------ libraries

def _refs(n: Node):
    for k in REF_ATTRS:
        v = n.get(k)
        if v:
            yield v
    for c in n.elements:
        yield from _refs(c)


def _lib_of(ref: str) -> str:
    ref = ref.split("@", 1)[-1]
    return ref.split("/", 1)[0]


def _embed_libraries(root: Node, libs, caex: str, notes: list[str]) -> set[str]:
    present = {c.get("Name") for c in root.elements if c.tag.endswith("Lib")}
    wanted, todo = [], list(_refs(root))
    seen: set[str] = set()
    while todo:
        name = _lib_of(todo.pop())
        if name in present or name in seen:
            continue
        seen.add(name)
        if name not in libs.nodes:
            continue  # not installed: left as it is (the check reports it)
        lib, lib_caex = libs.nodes[name], libs.caex_versions.get(name)
        wanted.append((name, lib, lib_caex))
        todo += list(_refs(lib))
    missing = sorted({_lib_of(r) for r in _refs(root)} - present - {w[0] for w in wanted}
                     - {c.get("Alias") for c in root.elements if c.tag == "ExternalReference"})
    for name, lib, lib_caex in sorted(wanted, key=lambda w: (FILE_ORDER.index(w[1].tag), w[0])):
        copy = _plain_copy(lib)
        _full_paths(copy, lib, libs)
        if lib_caex and lib_caex != caex:
            _convert(copy, lib_caex, caex)
        _insert(root, copy)
        notes.append(f"embedded library {name} ({libs.libs.get(name, '?')})")
    return {w[0] for w in wanted}, missing


def _full_paths(copy: Node, lib: Node, libs) -> None:
    """A class reference inside a library may be relative ('AutomationMLBaseRole'); other tools
    need the full path ('AutomationMLBaseRoleClassLib/AutomationMLBaseRole')."""
    by_node = {id(c.node): c for c in libs.classes.values()}

    def walk(c: Node, o: Node, cls):
        cls = by_node.get(id(o), cls)
        for k in REF_ATTRS:
            v = c.get(k)
            if v and "@" not in v and _lib_of(v) not in libs.nodes:
                hit = libs.resolve(v, cls)
                if hit is not None:
                    c.set(k, hit.path)
        for cc, oo in zip(c.elements, o.elements):
            walk(cc, oo, cls)

    walk(copy, lib, None)


def _plain_copy(n: Node) -> Node:
    return Node(n.tag, list(n.attrs), [_plain_copy(c) if isinstance(c, Node) else c for c in n.children], n.text)


def _insert(root: Node, n: Node) -> None:
    rank = FILE_ORDER.index(n.tag)
    at = len(root.children)
    for i, c in enumerate(root.children):
        if isinstance(c, Node) and c.tag in FILE_ORDER and FILE_ORDER.index(c.tag) > rank:
            at = i
            break
    root.children.insert(at, n)


def _walk(n: Node):
    yield n
    for c in n.elements:
        yield from _walk(c)


def _convert(lib: Node, src: str, dst: str) -> None:
    """The few differences between CAEX 2.15 and 3.0 in a class library."""
    def walk(n: Node, path: str):
        p = f"{path}/{n.get('Name')}" if n.get("Name") is not None else path
        if dst == "3.0":
            if n.tag in ID_IN_30 and n.get("ID") is None:
                # 3.0 wants IDs here; derived from the path, so exports stay reproducible
                n.set("ID", str(uuid.uuid5(NAMESPACE, f"{n.tag}:{p}")), ["Name", "RefBaseClassPath", "ID"])
        else:  # 3.0 -> 2.15: no IDs on classes, no attribute type references
            drop = {"RefAttributeType", "AssociatedFacet"} | ({"ID"} if n.tag in ID_IN_30 - {"ExternalInterface"} else set())
            n.attrs = [(k, v) for k, v in n.attrs if k not in drop]
        for c in n.elements:
            walk(c, p)

    walk(lib, "")


ID_IN_30 = {"RoleClassLib", "InterfaceClassLib", "SystemUnitClassLib", "RoleClass", "InterfaceClass",
            "SystemUnitClass", "ExternalInterface"}


# ------------------------------------------------------------------ instances

def _complete_instances(root: Node, libs) -> int:
    """Instances get what their class chain has and they lack. For classes of the model itself
    the text already copied the class's own content; what is left is what it inherits."""
    libs = libs.copy()
    libs.add(Document(root), origin="this file")
    count = 0
    for ih in root.elements:
        if ih.tag != "InstanceHierarchy":
            continue
        for n in _walk(ih):
            ref = n.get("RefBaseSystemUnitPath") if n.tag == "InternalElement" else None
            if not ref:
                continue
            cls = libs.classes.get(ref.split("@", 1)[-1])
            if cls is None:
                continue
            have = {(c.tag, c.get("Name")) for c in n.elements}
            add = []
            for c in libs.chain(cls):  # nearest class first: it overrides what it inherits
                for x in c.node.elements:
                    key = (x.tag, x.get("Name"))
                    if x.tag in ("Attribute", "ExternalInterface") and key not in have:
                        have.add(key)
                        add.append(copy_node(x))  # without IDs: _interface_ids gives them the instance's
            if add:
                _merge_children(n, add)
                count += len(add)
    return count


def _merge_children(n: Node, add: list[Node]) -> None:
    from .expand import RANK

    for cp in add:
        r = RANK[cp.tag]
        at = 0
        for i, c in enumerate(n.children):
            if isinstance(c, Node) and RANK.get(c.tag, len(RANK)) <= r:
                at = i + 1
        n.children.insert(at, cp)


# ------------------------------------------------------------------ header

def _header(root: Node, caex: str, version: str, notes: list[str]) -> None:
    now = os.environ.get("SOURCE_DATE_EPOCH")
    when = datetime.fromtimestamp(int(now), timezone.utc) if now else datetime.now(timezone.utc)
    stamp = when.replace(microsecond=0).isoformat().replace("+00:00", "Z")
    order = ["FileName", "SchemaVersion", "xsi:noNamespaceSchemaLocation", "xsi:schemaLocation", "xmlns:xsi", "xmlns"]
    if root.get("xmlns:xsi") is None:
        root.set("xmlns:xsi", XSI, order)
    if caex == "3.0":
        if root.get("xmlns") is None:
            root.set("xmlns", NS30, order)
        if root.get("xsi:schemaLocation") is None:
            root.set("xsi:schemaLocation", f"{NS30} CAEX_ClassModel_V.3.0.xsd", order)
    elif root.get("xsi:noNamespaceSchemaLocation") is None:
        root.set("xsi:noNamespaceSchemaLocation", "CAEX_ClassModel_V2.15.xsd", order)

    infos = [c for c in root.elements if c.tag == "AdditionalInformation"]
    if caex == "3.0":
        if not any(c.tag == "SuperiorStandardVersion" for c in root.elements):
            _insert(root, Node("SuperiorStandardVersion", text="AutomationML 2.10"))
            notes.append("added the AutomationML version (2.10)")
        if not any(c.tag == "SourceDocumentInformation" for c in root.elements):
            _insert(root, Node("SourceDocumentInformation", [
                ("OriginName", WRITER), ("OriginID", WRITER), ("OriginVersion", version or "0"),
                ("OriginRelease", version or "0"), ("LastWritingDateTime", stamp), ("OriginVendor", VENDOR),
                ("OriginVendorURL", VENDOR_URL)]))
            notes.append("added SourceDocumentInformation")
        return
    if not any(c.get("AutomationMLVersion") for c in infos):
        _insert(root, Node("AdditionalInformation", [("AutomationMLVersion", "2.0")]))
        notes.append("added the AutomationML version (2.0)")
    if not any(any(x.tag == "WriterHeader" for x in c.elements) for c in infos):
        fields = [("WriterName", WRITER), ("WriterID", WRITER), ("WriterVendor", VENDOR),
                  ("WriterVendorURL", VENDOR_URL), ("WriterVersion", version or "0"), ("WriterRelease", version or "0"),
                  ("LastWritingDateTime", stamp)]
        wh = Node("WriterHeader", children=[Node(k, text=v) for k, v in fields])
        # after the AutomationMLVersion entry
        info = Node("AdditionalInformation", children=[wh])
        last = max((i for i, c in enumerate(root.children) if isinstance(c, Node) and c.tag == "AdditionalInformation"),
                   default=None)
        if last is None:
            _insert(root, info)
        else:
            root.children.insert(last + 1, info)
        notes.append("added a WriterHeader")
