"""A small, order-preserving XML model for CAEX files.

ElementTree loses things the text notation must keep (attribute order relative to
namespace declarations, comments outside the root element), so this module reads
XML with expat into plain nodes and writes it back in the layout amlbridge uses
(tab indentation, ``<Tag a="b" />`` for empty elements).

Whitespace-only text in elements that have child elements is layout and is not
kept. Text in leaf elements (``<Value>``) is kept exactly.

Every parsed node also remembers where it was in the source bytes. ``serialize(doc,
like=original)`` uses that to write a changed document in the layout of the file it came
from: whatever did not change is copied byte for byte (BOM, XML declaration, line endings,
indentation, quoting, entity spelling), and only what changed is written anew, in the
indentation of its neighbours. That is what keeps a diff of a saved file down to the edit.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from xml.parsers import expat


@dataclass
class Comment:
    text: str
    line: int = 0
    span: tuple | None = field(default=None, repr=False, compare=False)  # (start, end) in the source


@dataclass
class Node:
    tag: str
    attrs: list[tuple[str, str]] = field(default_factory=list)
    children: list = field(default_factory=list)  # Node | Comment
    text: str | None = None
    line: int = 0
    # (start, start-tag end, end-tag start, end) in the source bytes; start-tag end == end for <X/>
    span: tuple | None = field(default=None, repr=False, compare=False)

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
    source: bytes | None = field(default=None, repr=False, compare=False)  # the parsed bytes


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
        at = p.CurrentByteIndex
        n = Node(tag, list(zip(attrs[0::2], attrs[1::2])), line=p.CurrentLineNumber)
        n.span = (at, _tag_end(data, at))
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
        a, b = n.span
        if data[b - 2:b - 1] == b"/":  # <X ... />
            n.span = (a, b, b, b)
        else:
            at = p.CurrentByteIndex
            n.span = (a, b, at, data.index(b">", at) + 1)

    def chars(s):
        if stack:
            texts[-1].append(s)

    def comment(s):
        at = p.CurrentByteIndex
        c = Comment(s, p.CurrentLineNumber, (at, data.index(b"-->", at) + 3))
        if stack:
            _flush(stack[-1], texts[-1], child_follows=True)
            stack[-1].children.append(c)
        elif root:
            epilog.append(c)
        else:
            prolog.append(c)

    def pi(target, data):
        raise XmlError(f"line {p.CurrentLineNumber}: processing instructions are not supported")

    p.StartElementHandler = start
    p.EndElementHandler = end
    p.CharacterDataHandler = chars
    p.CommentHandler = comment
    p.ProcessingInstructionHandler = pi
    try:
        p.Parse(data, True)
    except expat.ExpatError as e:
        raise XmlError(str(e)) from None
    return Document(root[0], prolog, epilog, data)


def _tag_end(data: bytes, at: int) -> int:
    """The offset just after the '>' that ends the tag starting at ``at`` (quotes respected)."""
    q = None
    i = at + 1
    n = len(data)
    while i < n:
        c = data[i]
        if q is not None:
            if c == q:
                q = None
        elif c in (0x22, 0x27):  # " '
            q = c
        elif c == 0x3E:  # >
            return i + 1
        i += 1
    raise XmlError("unterminated tag")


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
    # a raw CR would be read back as a line feed (XML end-of-line handling), so it is a reference
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("\r", "&#13;")


def _esc_attr(s: str) -> str:
    return (_esc_text(s).replace('"', "&quot;").replace("\r", "&#13;")
            .replace("\n", "&#10;").replace("\t", "&#09;"))


def serialize(doc: Document, like: Document | None = None) -> bytes:
    """The XML of ``doc``. With ``like`` (a parsed earlier version of the same file), in its layout.

    Without ``like``: amlbridge's own layout (UTF-8, tab indentation). With ``like``: every part
    of ``doc`` that equals a part of ``like`` is copied from ``like.source`` byte for byte, and
    new or changed parts are written in the file's encoding, line ending and indentation.
    The result always has exactly the content of ``doc``; when that cannot be guaranteed
    (an encoding we do not write, a source without positions), the own layout is used.
    """
    if like is not None and like.source is not None and like.root.span is not None:
        enc = _encoding(like.source)
        if enc is not None:
            return _Patcher(like, enc).document(doc)
    out = ['<?xml version="1.0" encoding="utf-8"?>\n']
    for c in doc.prolog:
        out.append(f"<!--{c.text}-->\n")
    _write(doc.root, 0, out)
    for c in doc.epilog:
        out.append(f"<!--{c.text}-->\n")
    return "".join(out).encode("utf-8")


def _write(n: Node, depth: int, out: list[str], ind1: str = "\t", nl: str = "\n") -> None:
    ind = ind1 * depth
    attrs = "".join(f' {k}="{_esc_attr(v)}"' for k, v in n.attrs)
    if not n.children:
        if n.text:
            out.append(f"{ind}<{n.tag}{attrs}>{_esc_text(n.text)}</{n.tag}>{nl}")
        else:
            out.append(f"{ind}<{n.tag}{attrs} />{nl}")
        return
    out.append(f"{ind}<{n.tag}{attrs}>{nl}")
    for c in n.children:
        if isinstance(c, Comment):
            out.append(f"{ind}{ind1}<!--{c.text}-->{nl}")
        else:
            _write(c, depth + 1, out, ind1, nl)
    out.append(f"{ind}</{n.tag}>{nl}")


def _encoding(src: bytes) -> str | None:
    """The codec to write new parts of ``src`` in, or None for encodings we do not patch (UTF-16/32)."""
    if src[:2] in (b"\xff\xfe", b"\xfe\xff") or src[:4] in (b"\x00\x00\xfe\xff", b"\xff\xfe\x00\x00"):
        return None
    if src[:5] == b"<?xml":
        end = src.find(b"?>")
        import re

        m = re.search(rb"""encoding\s*=\s*["']([A-Za-z0-9._-]+)["']""", src[:end])
        if m:
            name = m.group(1).decode("ascii").lower()
            if name.replace("-", "").replace("_", "") in ("utf16", "utf32", "ucs2", "ucs4"):
                return None
            import codecs

            try:
                codecs.lookup(name)
            except LookupError:
                return None
            return name
    return "utf-8"


def _same(a, b) -> bool:
    """Same content (attribute order and layout aside)."""
    if type(a) is not type(b):
        return False
    if isinstance(a, Comment):
        return a.text == b.text
    if a.tag != b.tag or (a.text or "") != (b.text or "") or len(a.children) != len(b.children):
        return False
    if a.attrs != b.attrs and dict(a.attrs) != dict(b.attrs):
        return False
    return all(_same(x, y) for x, y in zip(a.children, b.children))


def _key(c):
    if isinstance(c, Comment):
        return ("#comment", c.text)
    return (c.tag, c.get("ID") or c.get("Name") or c.get("RefPartnerSideA") or "", c.get("Name") or "")


class _Patcher:
    """Writes a document into the layout of an earlier version of it (see ``serialize``)."""

    def __init__(self, like: Document, enc: str):
        self.like = like
        self.src = like.source
        self.enc = enc
        src = self.src
        self.nl = "\r\n" if b"\r\n" in src[:4096] or (b"\n" not in src[:4096] and b"\r\n" in src) else "\n"
        self.ind = self._indent_unit(like.root)

    def _indent_unit(self, root: Node) -> str:
        for n in self._first_nodes(root):
            kids = n.elements
            if not kids or kids[0].span is None:
                continue
            gap = self.src[n.span[1]:kids[0].span[0]].decode(self.enc, "replace")
            outer = self._line_indent(n)
            inner = gap.rsplit("\n", 1)[-1]
            if "\n" in gap and inner.startswith(outer) and len(inner) > len(outer):
                return inner[len(outer):]
        return "\t"

    @staticmethod
    def _first_nodes(root: Node, limit: int = 50):
        out, todo = [], [root]
        while todo and len(out) < limit:
            n = todo.pop(0)
            out.append(n)
            todo.extend(n.elements)
        return out

    def _line_indent(self, n: Node) -> str:
        i = self.src.rfind(b"\n", 0, n.span[0]) + 1
        ws = self.src[i:n.span[0]].decode(self.enc, "replace")
        return ws if ws.strip() == "" else ""

    def enc_(self, s: str) -> bytes:
        return s.encode(self.enc, "xmlcharrefreplace")

    def fresh(self, n, depth: int) -> bytes:
        out: list[str] = []
        if isinstance(n, Comment):
            return self.enc_(f"<!--{n.text}-->")
        _write(n, depth, out, self.ind, self.nl)
        return self.enc_("".join(out).strip("\r\n").lstrip(" \t"))

    def document(self, doc: Document) -> bytes:
        like, src = self.like, self.src
        r = like.root.span
        if [c.text for c in doc.prolog] == [c.text for c in like.prolog]:
            head = src[:r[0]]
        else:
            decl = src[:src.find(b"?>") + 2] if src.lstrip(b"\xef\xbb\xbf")[:5] == b"<?xml" else b""
            head = decl + b"".join(self.enc_(self.nl + f"<!--{c.text}-->") for c in doc.prolog) + self.enc_(self.nl)
            if not decl:
                head = head[len(self.enc_(self.nl)):]
        if [c.text for c in doc.epilog] == [c.text for c in like.epilog]:
            tail = src[r[3]:]
        else:
            tail = b"".join(self.enc_(self.nl + f"<!--{c.text}-->") for c in doc.epilog) + self.enc_(self.nl)
        out: list[bytes] = [head]
        self.node(doc.root, like.root, 0, out)
        out.append(tail)
        return b"".join(out)

    def node(self, n: Node, o: Node | None, depth: int, out: list[bytes]) -> None:
        src = self.src
        if o is None or o.span is None or o.tag != n.tag:
            out.append(self.fresh(n, depth))
            return
        if _same(n, o):
            out.append(src[o.span[0]:o.span[3]])
            return
        a, b, c, d = o.span
        selfclosing = b == d
        same_attrs = n.attrs == o.attrs or dict(n.attrs) == dict(o.attrs)
        if not n.children and not o.children:
            if same_attrs and not selfclosing and (n.text or "") != (o.text or ""):
                out.append(src[a:b] + self.enc_(_esc_text(n.text or "")) + src[c:d])
                return
            if not same_attrs and (n.text or "") == (o.text or ""):
                out.append(self.stag(n, o, selfclosing) + src[b:d])
                return
            out.append(self.fresh(n, depth))
            return
        if not n.children:  # all children removed
            out.append(self.fresh(n, depth))
            return
        # children: keep the start tag if it can stay, align the children with the old ones
        if selfclosing:
            out.append(self.stag(n, o, False))
        else:
            out.append(src[a:b] if same_attrs else self.stag(n, o, False))
        old = o.children
        pairs = self._align(old, n.children)
        for nc, oi in zip(n.children, pairs):
            if oi is not None and old[oi].span is not None:
                oc = old[oi]
                gap_start = b if oi == 0 else old[oi - 1].span[-1]
                out.append(src[gap_start:oc.span[0]])
                if isinstance(nc, Comment):
                    out.append(src[oc.span[0]:oc.span[1]] if nc.text == oc.text else self.fresh(nc, depth + 1))
                else:
                    self.node(nc, oc, depth + 1, out)
            else:
                out.append(self.enc_(self.nl + self._indent_of(o, depth) + self.ind))
                out.append(self.fresh(nc, depth + 1))
        if old and not selfclosing and old[-1].span is not None:
            out.append(src[old[-1].span[-1]:c])
        else:
            out.append(self.enc_(self.nl + self._indent_of(o, depth)))
        out.append(src[c:d] if not selfclosing else self.enc_(f"</{n.tag}>"))

    def _indent_of(self, o: Node, depth: int) -> str:
        ws = self._line_indent(o)
        return ws if ws or depth == 0 else self.ind * depth

    def stag(self, n: Node, o: Node, selfclosing: bool) -> bytes:
        """The start tag of o with n's attributes: changed values replaced where they stand,
        removed attributes cut out, new ones added at the end in o's quote style."""
        import re

        a, b = o.span[0], o.span[1]
        raw = self.src[a:b].decode(self.enc)
        q = "'" if "='" in raw and '="' not in raw else '"'
        newvals = dict(n.attrs)
        oldvals = dict(o.attrs)

        def quoted(v: str, quote: str) -> str:
            v = _esc_attr(v)
            if quote == "'":
                v = v.replace("&quot;", '"').replace("'", "&apos;")
            return f"{quote}{v}{quote}"

        for k in oldvals:
            m = re.search(r"(\s+)" + re.escape(k) + r"""(\s*=\s*)(["'])(.*?)\3""", raw, re.S)
            if m is None:
                return self._stag_fresh(n, o, selfclosing, q)
            if k not in newvals:
                raw = raw[:m.start()] + raw[m.end():]
            elif newvals[k] != oldvals[k]:
                raw = raw[:m.start(3)] + quoted(newvals[k], m.group(3)) + raw[m.end(3) + len(m.group(4)) + 1:]
        added = "".join(f" {k}={quoted(v, q)}" for k, v in n.attrs if k not in oldvals)
        closing = "/>" if raw.endswith("/>") else ">"
        head = raw[:-len(closing)]
        core = head.rstrip()
        ws = head[len(core):]
        if selfclosing:
            end = ws + "/>" if closing == "/>" else " />"
        else:
            end = ">" if closing == "/>" else ws + ">"
        return self.enc_(core + added + end)

    def _stag_fresh(self, n: Node, o: Node, selfclosing: bool, q: str) -> bytes:
        newvals = dict(n.attrs)
        order = [k for k, _ in o.attrs if k in newvals] + [k for k, _ in n.attrs if k not in dict(o.attrs)]
        parts = []
        for k in order:
            v = _esc_attr(newvals[k])
            if q == "'":
                v = v.replace("&quot;", '"').replace("'", "&apos;")
            parts.append(f" {k}={q}{v}{q}")
        end = " />" if selfclosing else ">"
        return self.enc_(f"<{n.tag}{''.join(parts)}{end}")

    @staticmethod
    def _align(old: list, new: list) -> list:
        """For each new child, the index of the old child it continues (or None)."""
        import difflib

        ko = [_key(c) for c in old]
        kn = [_key(c) for c in new]
        res: list = [None] * len(new)
        sm = difflib.SequenceMatcher(None, ko, kn, autojunk=False)
        for tag, i1, i2, j1, j2 in sm.get_opcodes():
            if tag == "equal":
                for k in range(i2 - i1):
                    res[j1 + k] = i1 + k
            elif tag == "replace":
                # same kind of element at the same place: a changed element, keep its layout
                for k in range(min(i2 - i1, j2 - j1)):
                    oc, nc = old[i1 + k], new[j1 + k]
                    if type(oc) is type(nc) and (isinstance(oc, Comment) or oc.tag == nc.tag):
                        res[j1 + k] = i1 + k
        return res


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
