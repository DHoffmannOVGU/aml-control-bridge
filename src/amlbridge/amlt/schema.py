"""CAEX schema validation (IEC 62424 class model, versions 2.15 and 3.0).

The XSD files in ``schemas/`` are the ones the official AutomationML engine (Aml.Engine,
MIT, AutomationML e.V.) ships and validates against, so a file passes here exactly when
it passes in the AutomationML Editor's schema check. Validation uses the ``xmlschema``
package; without it the check is skipped and says so.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from functools import lru_cache
from importlib import resources

from .xmlmodel import Document, Node

CAEX_NS = "http://www.dke.de/CAEX"
XSI_NS = "http://www.w3.org/2001/XMLSchema-instance"
SCHEMA_FILES = {"2.15": "CAEX_ClassModel_V2.15.xsd", "3.0": "CAEX_ClassModel_V.3.0.xsd"}


class SchemaUnavailable(RuntimeError):
    pass


@lru_cache(maxsize=None)
def _schema(version: str):
    try:
        import xmlschema
    except ImportError:  # pragma: no cover - xmlschema is a dependency, but keep the core usable without it
        raise SchemaUnavailable("the CAEX schema check needs the 'xmlschema' package (pip install xmlschema)") from None
    f = resources.files("amlbridge.amlt").joinpath("schemas", SCHEMA_FILES[version])
    with resources.as_file(f) as path:
        return xmlschema.XMLSchema(str(path))


def version_of(doc: Document) -> str | None:
    v = (doc.root.get("SchemaVersion") or "").strip()
    return v if v in SCHEMA_FILES else None


def _to_etree(n: Node, ns: str, lines: dict) -> ET.Element:
    attrs = {}
    for k, v in n.attrs:
        if k == "xmlns" or k.startswith("xmlns:"):
            continue
        if k.startswith("xsi:"):
            k = f"{{{XSI_NS}}}{k[4:]}"
        attrs[k] = v
    e = ET.Element(f"{{{ns}}}{n.tag}" if ns else n.tag, attrs)
    lines[id(e)] = n
    if n.text is not None and not n.elements:
        e.text = n.text
    for c in n.elements:
        e.append(_to_etree(c, ns, lines))
    return e


_POSITION = re.compile(r"at position (\d+)")


def validate(doc: Document) -> list[tuple[Node, str]]:
    """Schema errors as (node, message). The node is the offending child where the
    validator names one, else the element whose content is wrong."""
    version = version_of(doc)
    if version is None:
        raise ValueError(f"SchemaVersion '{doc.root.get('SchemaVersion')}' is not a CAEX version "
                         f"amlbridge knows (2.15 or 3.0)")
    schema = _schema(version)
    ns = doc.root.get("xmlns") or ""
    if version == "3.0" and ns != CAEX_NS:
        return [(doc.root, f"a CAEX 3.0 file needs xmlns=\"{CAEX_NS}\" on <CAEXFile>")]
    if version == "2.15" and ns:
        return [(doc.root, f"a CAEX 2.15 file has no namespace, but <CAEXFile> declares xmlns=\"{ns}\"")]
    nodes: dict[int, Node] = {}
    tree = _to_etree(doc.root, ns, nodes)
    out = []
    for err in schema.iter_errors(tree):
        node = nodes.get(id(err.elem), doc.root) if err.elem is not None else doc.root
        reason = (err.reason or err.message or "").strip()
        m = _POSITION.search(reason)
        if m and 0 < int(m.group(1)) <= len(node.elements):
            node = node.elements[int(m.group(1)) - 1]
        out.append((node, _readable(reason, ns)))
    return out


def _readable(reason: str, ns: str) -> str:
    """xmlschema messages without namespace noise."""
    s = reason.replace(f"{{{CAEX_NS}}}", "").replace(f"{{{XSI_NS}}}", "xsi:")
    s = re.sub(r" at position \d+", "", s)
    s = re.sub(r"\s+", " ", s)
    return s.rstrip(".")


def _child_order(xsd_elem) -> dict[str, tuple[int, object]]:
    t = xsd_elem.type
    if not t.has_complex_content():
        return {}
    return {e.local_name: (i, e) for i, e in enumerate(t.content.iter_elements())}


def normalize(doc: Document) -> Document:
    """Puts what the CAEX schema fixes into ``doc``, in place: the CAEX 3.0 namespace and the
    order of child elements the schema's sequences require (a stable sort, so a file that
    is already valid does not change; a comment moves with the element after it).
    Without ``xmlschema`` or for an unknown version, ``doc`` is left as it is."""
    version = version_of(doc)
    if version is None:
        return doc
    if version == "3.0" and not doc.root.get("xmlns"):
        doc.root.attrs.insert(min(2, len(doc.root.attrs)), ("xmlns", CAEX_NS))
    try:
        schema = _schema(version)
    except SchemaUnavailable:  # pragma: no cover
        return doc
    _sort(doc.root, schema.elements["CAEXFile"])
    return doc


def _sort(n: Node, xsd_elem) -> None:
    order = _child_order(xsd_elem)
    if not order or not n.children:
        return
    groups, pending = [], []
    for c in n.children:
        pending.append(c)
        if isinstance(c, Node):
            groups.append(pending)
            pending = []
    big = len(order) + 1
    groups.sort(key=lambda g: order.get(g[-1].tag, (big, None))[0])
    n.children = [c for g in groups for c in g] + pending
    for c in n.elements:
        hit = order.get(c.tag)
        if hit is not None:
            _sort(c, hit[1])
