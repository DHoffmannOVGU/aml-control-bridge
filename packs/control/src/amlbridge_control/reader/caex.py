"""Thin helpers over the automationml-python SDK object model.

Everything that touches SDK classes lives here, so an SDK API change (the SDK
is alpha) is absorbed in one place.
"""

from __future__ import annotations

import warnings
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterator

from automationml import CAEXFile


@dataclass
class Loaded:
    doc: Any
    source_schema_version: str
    import_issues: list[tuple[str, str]]
    document_versions: dict[str, str]
    last_writing: str  # YYYY-MM-DD of the source's writer header, or ""


def load(path: str | Path) -> Loaded:
    path = Path(path)
    text = path.read_text(encoding="utf-8-sig")
    if path.suffix.lower() == ".amlt":
        from amlbridge.amlt import installed, to_xml

        text = to_xml(text, installed(path)).decode("utf-8")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        result = CAEXFile.import_aml_xml(text)
    doc = result.document
    versions: dict[str, str] = {}
    for ai in doc.additional_information or []:
        payload = getattr(ai, "xml", None)
        if getattr(ai, "document_versions", None) and payload is not None:
            for child in payload.children:
                if child.name.endswith("Document"):
                    ident = child.attributes.get("DocumentIdentifier")
                    if ident:
                        versions[ident] = child.attributes.get("Version", "")
    issues = [(i.code, i.message) for i in result.issues]
    last = ""
    for sdi in getattr(doc, "source_document_information", None) or []:
        dt = getattr(sdi, "last_writing_date_time", None)
        if dt is not None:
            last = dt.date().isoformat() if hasattr(dt, "date") else str(dt)[:10]
    return Loaded(doc, str(result.source_schema_version), issues, versions, last)


def attr_value(obj: Any, name: str, default: str | None = None) -> str | None:
    for a in getattr(obj, "attributes", None) or []:
        if a.name == name:
            v = a.value
            return default if v is None else str(v)
    return default


def find_attr(obj: Any, name: str) -> Any | None:
    for a in getattr(obj, "attributes", None) or []:
        if a.name == name:
            return a
    return None


def sub_attrs(obj: Any) -> list[Any]:
    return list(getattr(obj, "attributes", None) or [])


def roles_of(ie: Any) -> list[str]:
    out = []
    for r in getattr(ie, "role_requirements", None) or []:
        if r.ref_base_role_class_path:
            out.append(r.ref_base_role_class_path)
    for r in getattr(ie, "supported_role_classes", None) or []:
        p = getattr(r, "ref_role_class_path", None)
        if p:
            out.append(p)
    return out


@dataclass
class Node:
    ie: Any
    parent: "Node | None"
    depth: int
    children: list["Node"] = field(default_factory=list)

    @property
    def id(self) -> str:
        return self.ie.id

    @property
    def name(self) -> str:
        return self.ie.name

    def ancestors(self) -> Iterator["Node"]:
        n = self.parent
        while n is not None:
            yield n
            n = n.parent


@dataclass
class Index:
    """Flat index of the instance hierarchies."""

    nodes: list[Node]
    by_id: dict[str, Node]
    interfaces: dict[str, tuple[Node, Any]]  # interface ID -> (owner node, ExternalInterface)
    links: list[tuple[Node, Any]]  # (owner node or None for IH level, InternalLink)
    sucs: dict[str, Any]  # "Lib/Class" -> SystemUnitClass


def build_index(doc: Any) -> Index:
    nodes: list[Node] = []
    by_id: dict[str, Node] = {}
    interfaces: dict[str, tuple[Node, Any]] = {}
    links: list[tuple[Node, Any]] = []

    def walk(ie: Any, parent: Node | None, depth: int) -> Node:
        n = Node(ie, parent, depth)
        nodes.append(n)
        if ie.id:
            by_id[ie.id] = n
        for x in ie.external_interfaces or []:
            if x.id:
                interfaces[x.id] = (n, x)
        for l in ie.internal_links or []:
            links.append((n, l))
        for c in ie.internal_elements or []:
            n.children.append(walk(c, n, depth + 1))
        return n

    for ih in doc.instance_hierarchies or []:
        for ie in ih.internal_elements or []:
            walk(ie, None, 0)

    sucs: dict[str, Any] = {}

    def walk_suc(prefix: str, suc: Any) -> None:
        path = f"{prefix}/{suc.name}"
        sucs[path] = suc
        for c in getattr(suc, "system_unit_classes", None) or []:
            walk_suc(path, c)

    for lib in doc.system_unit_class_libs or []:
        for suc in lib.system_unit_classes or []:
            walk_suc(lib.name, suc)
    return Index(nodes, by_id, interfaces, links, sucs)


def suc_roles(suc: Any) -> list[str]:
    return [r.ref_role_class_path for r in (getattr(suc, "supported_role_classes", None) or [])
            if getattr(r, "ref_role_class_path", None)]
