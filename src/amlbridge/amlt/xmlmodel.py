"""A small, order-preserving XML model for CAEX files.

ElementTree loses things the text notation must keep (attribute order relative to
namespace declarations, comments outside the root element), so this module reads
XML with expat into plain nodes and writes it back in the layout amlbridge uses
(tab indentation, ``<Tag a="b" />`` for empty elements).

Whitespace-only text in elements that have child elements is layout and is not
kept. Text in leaf elements (``<Value>``) is kept exactly.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from xml.parsers import expat


@dataclass
class Comment:
    text: str
    line: int = 0


@dataclass
class Node:
    tag: str
    attrs: list[tuple[str, str]] = field(default_factory=list)
    children: list = field(default_factory=list)  # Node | Comment
    text: str | None = None
    line: int = 0

    def get(self, key: str, default: str | None = None) -> str | None:
        for k, v in self.attrs:
            if k == key:
                return v
        return default

    def set(self, key: str, value: str, order: list[str] | None = None) -> None:
        """Sets an attribute. A new key goes to its place in ``order`` (if given), else last."""
        for i, (k, _) in enumerate(self.attrs):
            if k == key:
                self.attrs[i] = (key, value)
                return
        if order and key in order:
            rank = order.index(key)
            for i, (k, _) in enumerate(self.attrs):
                if k not in order or order.index(k) > rank:
                    self.attrs.insert(i, (key, value))
                    return
        self.attrs.append((key, value))

    @property
    def elements(self) -> list["Node"]:
        return [c for c in self.children if isinstance(c, Node)]


@dataclass
class Document:
    root: Node
    prolog: list[Comment] = field(default_factory=list)
    epilog: list[Comment] = field(default_factory=list)


class XmlError(ValueError):
    pass


def parse(data: bytes | str) -> Document:
    if isinstance(data, str):
        data = data.encode("utf-8")
    p = expat.ParserCreate()
    p.ordered_attributes = True
    stack: list[Node] = []
    texts: list[list[str]] = []
    prolog: list[Comment] = []
    epilog: list[Comment] = []
    root: list[Node] = []

    def start(tag, attrs):
        n = Node(tag, list(zip(attrs[0::2], attrs[1::2])), line=p.CurrentLineNumber)
        if stack:
            _flush(stack[-1], texts[-1], child_follows=True)
            stack[-1].children.append(n)
        else:
            root.append(n)
        stack.append(n)
        texts.append([])

    def end(tag):
        n = stack.pop()
        _flush(n, texts.pop(), child_follows=False)

    def chars(s):
        if stack:
            texts[-1].append(s)

    def comment(s):
        c = Comment(s, p.CurrentLineNumber)
        if stack:
            _flush(stack[-1], texts[-1], child_follows=True)
            stack[-1].children.append(c)
        elif root:
            epilog.append(c)
        else:
            prolog.append(c)

    def pi(target, data):
        raise XmlError(f"line {p.CurrentLineNumber}: processing instructions are not supported")

    def doctype(*_):
        # like the AutomationML engine: a DTD can define entities that expand to huge or
        # external content, and CAEX never needs one
        raise XmlError(f"line {p.CurrentLineNumber}: a DOCTYPE (DTD) is not allowed in a CAEX file")

    p.StartDoctypeDeclHandler = doctype
    p.StartElementHandler = start
    p.EndElementHandler = end
    p.CharacterDataHandler = chars
    p.CommentHandler = comment
    p.ProcessingInstructionHandler = pi
    try:
        p.Parse(data, True)
    except expat.ExpatError as e:
        raise XmlError(str(e)) from None
    return Document(root[0], prolog, epilog)


def _flush(node: Node, buf: list[str], child_follows: bool) -> None:
    s = "".join(buf)
    buf.clear()
    if node.children or child_follows:
        if s.strip():
            raise XmlError(f"line {node.line}: mixed content in <{node.tag}> is not supported")
        if node.text is not None and not node.children:
            node.text = None
        return
    node.text = (node.text or "") + s if (node.text or s) else None


def _esc_text(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _esc_attr(s: str) -> str:
    return (_esc_text(s).replace('"', "&quot;").replace("\r", "&#13;")
            .replace("\n", "&#10;").replace("\t", "&#09;"))


def serialize(doc: Document) -> bytes:
    out = ['<?xml version="1.0" encoding="utf-8"?>\n']
    for c in doc.prolog:
        out.append(f"<!--{c.text}-->\n")
    _write(doc.root, 0, out)
    for c in doc.epilog:
        out.append(f"<!--{c.text}-->\n")
    return "".join(out).encode("utf-8")


def _write(n: Node, depth: int, out: list[str]) -> None:
    ind = "\t" * depth
    attrs = "".join(f' {k}="{_esc_attr(v)}"' for k, v in n.attrs)
    if not n.children:
        if n.text:
            out.append(f"{ind}<{n.tag}{attrs}>{_esc_text(n.text)}</{n.tag}>\n")
        else:
            out.append(f"{ind}<{n.tag}{attrs} />\n")
        return
    out.append(f"{ind}<{n.tag}{attrs}>\n")
    for c in n.children:
        if isinstance(c, Comment):
            out.append(f"{ind}\t<!--{c.text}-->\n")
        else:
            _write(c, depth + 1, out)
    out.append(f"{ind}</{n.tag}>\n")


def differences(a: Document, b: Document, limit: int = 10) -> list[str]:
    """Semantic differences: tags, attribute sets, leaf text, child order, comments.

    Attribute order and indentation are not semantic and are ignored.
    """
    diffs: list[str] = []

    def cmp(x, y, path):
        if len(diffs) >= limit:
            return
        if type(x) is not type(y):
            diffs.append(f"{path}: {type(x).__name__} vs {type(y).__name__}")
            return
        if isinstance(x, Comment):
            if x.text != y.text:
                diffs.append(f"{path}: comment text differs")
            return
        if x.tag != y.tag:
            diffs.append(f"{path}: <{x.tag}> vs <{y.tag}>")
            return
        if dict(x.attrs) != dict(y.attrs):
            diffs.append(f"{path}/{x.tag}: attributes {dict(x.attrs)} vs {dict(y.attrs)}")
        if (x.text or "") != (y.text or ""):
            diffs.append(f"{path}/{x.tag}: text {x.text!r} vs {y.text!r}")
        if len(x.children) != len(y.children):
            diffs.append(f"{path}/{x.tag}[{x.get('Name', '')}]: {len(x.children)} vs {len(y.children)} children")
            return
        for i, (cx, cy) in enumerate(zip(x.children, y.children)):
            cmp(cx, cy, f"{path}/{x.tag}[{x.get('Name', i)}]")

    for name, xa, xb in (("prolog", a.prolog, b.prolog), ("epilog", a.epilog, b.epilog)):
        if [c.text for c in xa] != [c.text for c in xb]:
            diffs.append(f"{name} comments differ")
    cmp(a.root, b.root, "")
    return diffs
