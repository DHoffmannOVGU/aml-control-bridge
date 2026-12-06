"""Diagram positions inside a CAEX file, for the text of an .aml file (the editor's text view).

An ``.amlt`` file keeps the AML Diagram's positions in a ``layout { ... }`` block at its end.
When the text is a view on an ``.aml`` file, the ``.aml`` file is the only file, so the
positions are stored in it, as an attribute on each placed element or system unit class::

    <Attribute Name="DiagramPosition" RefAttributeType="AMLWorkbenchAttributeTypeLib/DiagramPosition">
        <Attribute Name="X" AttributeDataType="xs:double" Unit="px"><Value>420</Value></Attribute>
        <Attribute Name="Y" AttributeDataType="xs:double" Unit="px"><Value>310</Value></Attribute>
    </Attribute>

The attribute type comes from a small attribute type library the editor adds to the file.
This is an interim solution (David, 2026-12-06): an AutomationML association library for
diagram layout is expected, and only the names below need to change for it. CAEX 2.15 has no
attribute type libraries, so there the attribute has no ``RefAttributeType`` and no library.

Reading the file (``extract``) takes the attributes and the library out of the model and returns
the positions, which the text shows as its layout block; writing (``inject``) puts them back. A
file without positions gets nothing added until something is dragged.
"""

from __future__ import annotations

import copy
import re

from .xmlmodel import Document, Node

ATTR = "DiagramPosition"
LIB = "AMLWorkbenchAttributeTypeLib"
TYPE = f"{LIB}/{ATTR}"
HEADER = "// Diagram positions (AML Diagram), keyed by path. Saved in the .aml file as DiagramPosition attributes."
_BEFORE_ATTR = {"Description", "Version", "Revision", "Copyright", "AdditionalInformation", "Attribute"}


def _is_pos(n) -> bool:
    if not isinstance(n, Node) or n.tag != "Attribute" or n.get("Name") != ATTR:
        return False
    ref = n.get("RefAttributeType")
    return ref is None or ref == TYPE


def _xy(n: Node):
    vals = {}
    for c in n.elements:
        if c.tag == "Attribute" and c.get("Name") in ("X", "Y"):
            v = next((x.text for x in c.elements if x.tag == "Value"), None)
            try:
                vals[c.get("Name")] = round(float(v))
            except (TypeError, ValueError):
                return None
    return (vals["X"], vals["Y"]) if len(vals) == 2 else None


def _placed(root: Node):
    """(node, key) for each element of an instance hierarchy and each system unit class.

    Keys are the ones the AML Diagram uses: the AMLT path of an element, ``class:`` and the
    class path for a class.
    """
    from .notation import fmt_key, index

    kinds = {}

    def mark(n: Node, under: str | None):
        for c in n.elements:
            k = under
            if c.tag == "InstanceHierarchy":
                k = "ih"
            elif c.tag == "SystemUnitClassLib":
                k = "lib"
            if c.tag == "InternalElement" and under == "ih":
                kinds[id(c)] = "ih"
            elif c.tag == "SystemUnitClass" and under == "lib":
                kinds[id(c)] = "class"
            mark(c, k)

    mark(root, None)
    for e in index(root):
        kind = kinds.get(id(e.node)) if e.is_container else None
        if kind == "ih":
            yield e.node, fmt_key(e.segs)
        elif kind == "class":
            yield e.node, "class:" + "/".join(e.segs)


def extract(doc: Document) -> tuple[Document, dict, Node | None]:
    """A copy of ``doc`` without position attributes and without the positions library;
    the positions ({key: (x, y)}); the library node as it was in the file (or None)."""
    doc = copy.deepcopy(doc)
    pos: dict = {}
    for n, key in list(_placed(doc.root)):
        for c in [c for c in n.children if _is_pos(c)]:
            xy = _xy(c)
            if xy is not None:
                pos[key] = xy
                n.children.remove(c)
    lib = next((c for c in doc.root.elements if c.tag == "AttributeTypeLib" and c.get("Name") == LIB), None)
    if lib is not None:
        doc.root.children.remove(lib)
    return doc, pos, lib


def _num(v) -> str:
    return str(int(v)) if float(v).is_integer() else str(v)


def _attr(x, y, v3: bool) -> Node:
    def sub(name, v):
        return Node("Attribute", [("Name", name), ("AttributeDataType", "xs:double"), ("Unit", "px")],
                    [Node("Value", text=_num(v))])
    attrs = [("Name", ATTR)] + ([("RefAttributeType", TYPE)] if v3 else [])
    return Node("Attribute", attrs, [sub("X", x), sub("Y", y)])


def _library() -> Node:
    def sub(name):
        return Node("Attribute", [("Name", name), ("AttributeDataType", "xs:double"), ("Unit", "px")])
    return Node("AttributeTypeLib", [("Name", LIB)], [
        Node("Description", text="Positions of elements in the AML Diagram (AML Workbench). Interim, until an "
                                 "AutomationML library for diagram layout is available."),
        Node("Version", text="0.1"),
        Node("AttributeType", [("Name", ATTR)], [
            Node("Description", text="Position of the element in the AML Diagram, in pixels (X to the right, "
                                     "Y down)."),
            sub("X"), sub("Y"),
        ]),
    ])


def inject(doc: Document, pos: dict, lib: Node | None = None) -> Document:
    """``doc`` with the position attributes of ``pos`` (and the library, if anything is placed)."""
    doc = copy.deepcopy(doc)
    v3 = not (doc.root.get("SchemaVersion") or "").startswith("2.")
    placed = 0
    for n, key in list(_placed(doc.root)):
        if key not in pos:
            continue
        for c in [c for c in n.children if _is_pos(c)]:
            n.children.remove(c)
        at = 0
        for i, c in enumerate(n.children):
            if isinstance(c, Node) and c.tag in _BEFORE_ATTR:
                at = i + 1
            elif isinstance(c, Node):
                break
        x, y = pos[key]
        n.children.insert(at, _attr(x, y, v3))
        placed += 1
    if placed and v3 and not any(c.tag == "AttributeTypeLib" and c.get("Name") == LIB for c in doc.root.elements):
        doc.root.children.append(lib if lib is not None else _library())
    return doc


# ---- the layout block of the text (the format of editors/aml-workbench/amlt-layout.js)

_LINE = re.compile(r'^\s*(class\s+)?"((?:[^"\\]|\\.)*)"\s*=\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*$')


def read_block(text: str) -> dict:
    blocks = list(re.finditer(r"^layout[ \t]*\{[ \t]*$", text, re.M))
    if not blocks:
        return {}
    start = blocks[-1].end()
    close = text.find("\n}", start)
    out = {}
    for line in text[start:close if close >= 0 else None].split("\n"):
        m = _LINE.match(line)
        if m:
            key = re.sub(r"\\(.)", r"\1", m.group(2))
            out[("class:" if m.group(1) else "") + key] = (round(float(m.group(3))), round(float(m.group(4))))
    return out


_HEADER_LINE = re.compile(r"^// Diagram positions \(AML Diagram\)[^\n]*\n", re.M)


def strip_header(text: str) -> str:
    """``text`` without the comment line above the layout block (the editor writes one of its
    own); it is about the block and must not become an XML comment in the .aml file."""
    return _HEADER_LINE.sub("", text)


def write_block(text: str, pos: dict) -> str:
    """``text`` (which has no layout block) with one for ``pos`` at its end."""
    if not pos:
        return text
    keys = sorted(pos, key=lambda k: (k.startswith("class:"), k))
    lines = []
    for k in keys:
        cls = k.startswith("class:")
        name = k[6:] if cls else k
        q = '"' + re.sub(r'(["\\])', r"\\\1", name) + '"'
        lines.append(f"  {'class ' if cls else ''}{q} = {pos[k][0]}, {pos[k][1]}")
    if not text.endswith("\n"):
        text += "\n"
    return f"{text}\n{HEADER}\nlayout {{\n" + "\n".join(lines) + "\n}\n"


def to_text(xml: bytes, libraries=None) -> str:
    """The text of an .aml file, with its diagram positions as a layout block."""
    from .notation import STDLIB, to_text as plain
    from .xmlmodel import parse, serialize

    libraries = STDLIB if libraries is None else libraries
    doc, pos, _lib = extract(parse(xml))
    if not pos:
        return plain(xml, libraries)
    return write_block(plain(serialize(doc), libraries), pos)


def to_xml_onto(data: bytes, text: str, base: bytes | None) -> bytes:
    """CAEX written from ``text`` (``data``), with the positions of its layout block added. The
    library is taken from ``base`` (the file being saved) when it has one."""
    from .xmlmodel import XmlError, parse, serialize

    pos = read_block(text)
    lib = None
    if base:
        try:
            lib = extract(parse(base))[2]
        except (XmlError, ValueError):
            lib = None
    if not pos:
        return data
    return serialize(inject(parse(data), pos, lib))

