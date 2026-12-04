"""Writing a changed model back onto an existing CAEX file without touching the rest.

``amlbridge xml`` lays a file out the way amlbridge writes XML (tab indentation, one element per
line). That is right for a file amlbridge made, but a file from another tool (the AutomationML
Editor, EPLAN, TIA Portal) has its own layout: other indentation, line ends, attribute quoting,
character references, an XML declaration of its own. Writing such a file through ``serialize``
would change every line of it, although the user changed one value.

``write_onto(base, doc)`` writes ``doc`` using the bytes of ``base`` wherever the content is
the same. Only the elements that changed are written anew, in the indentation of their
surroundings:

* an element whose content did not change is copied byte for byte (whatever its layout);
* an element whose attributes changed gets a new start tag; its children are handled one by one;
* children are matched by tag and ID (or Name, or the referenced class), so that a rename,
  a moved block or an inserted element leaves its neighbours alone;
* new elements are written with the indentation, indent step and line ends of the file.

The result is checked: read again, it must have the same content as ``doc``. If not (or if the
base cannot be read), the plain ``serialize`` layout is the fallback, so the content is always
right and only the layout is at stake.
"""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field
from xml.parsers import expat

from .xmlmodel import Comment, Document, Node, XmlError, differences, parse, serialize


@dataclass
class _Span:
    """An element or comment of the base file with its byte positions."""

    kind: str  # "element" | "comment"
    tag: str = ""
    attrs: list = field(default_factory=list)
    text: str | None = None  # leaf text (elements) or comment text
    children: list = field(default_factory=list)  # _Span
    start: int = 0  # '<'
    tag_end: int = 0  # after the '>' of the start tag
    close: int = 0  # '</' of the end tag (== tag_end when self-closing)
    end: int = 0  # after the element
    self_closing: bool = False


def _tag_end(data: bytes, i: int) -> int:
    """The position after the '>' that ends the tag starting at ``i`` (quotes respected)."""
    q = None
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


def _read(data: bytes) -> tuple[_Span, list[_Span], list[_Span]]:
    p = expat.ParserCreate()
    p.ordered_attributes = True
    stack: list[_Span] = []
    texts: list[list[str]] = []
    prolog: list[_Span] = []
    epilog: list[_Span] = []
    root: list[_Span] = []

    def start(tag, attrs):
        i = p.CurrentByteIndex
        s = _Span("element", tag, list(zip(attrs[0::2], attrs[1::2])), start=i, tag_end=_tag_end(data, i))
        (stack[-1].children if stack else root).append(s)
        stack.append(s)
        texts.append([])

    def end(tag):
        s = stack.pop()
        t = "".join(texts.pop())
        i = p.CurrentByteIndex
        if i == s.tag_end and data[s.tag_end - 2:s.tag_end] == b"/>":
            s.self_closing, s.close, s.end = True, s.tag_end, s.tag_end
        else:
            s.close, s.end = i, _tag_end(data, i)
        if not s.children and t:
            s.text = t

    def chars(t):
        if texts:
            texts[-1].append(t)

    def comment(t):
        i = p.CurrentByteIndex
        c = _Span("comment", text=t, start=i, end=data.index(b"-->", i + 4) + 3)
        if stack:
            stack[-1].children.append(c)
        else:
            (epilog if root else prolog).append(c)

    p.StartElementHandler = start
    p.EndElementHandler = end
    p.CharacterDataHandler = chars
    p.CommentHandler = comment
    try:
        p.Parse(data, True)
    except expat.ExpatError as e:
        raise XmlError(str(e)) from None
    return root[0], prolog, epilog


# ---- content equality, memoised per object

def _sig(x, memo: dict) -> tuple:
    k = id(x)
    if k in memo:
        return memo[k][1]
    if isinstance(x, Comment) or (isinstance(x, _Span) and x.kind == "comment"):
        s = ("#c", x.text)
    else:
        s = (x.tag, tuple(sorted(x.attrs)), x.text or "",
             tuple(_sig(c, memo) for c in (x.children if isinstance(x, _Span) else x.children)))
    memo[k] = (x, s)  # keep x alive so that id() stays unique
    return s


_KEY_ATTRS = ("ID", "Name", "RefBaseRoleClassPath", "RefRoleClassPath", "RefBaseClassPath", "Path")


def _key(x) -> tuple:
    if isinstance(x, Comment) or (isinstance(x, _Span) and x.kind == "comment"):
        return ("#c", x.text)
    d = dict(x.attrs)
    for a in _KEY_ATTRS:
        if a in d:
            return (x.tag, a, d[a])
    return (x.tag,)


# ---- writing

def _esc_text(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _esc_attr(s: str) -> str:
    return (_esc_text(s).replace('"', "&quot;").replace("\r", "&#13;")
            .replace("\n", "&#10;").replace("\t", "&#09;"))


class _Writer:
    def __init__(self, data: bytes, enc: str):
        self.data = data
        self.enc = enc
        self.memo: dict = {}
        s = data.decode(enc, errors="replace")
        self.nl = "\r\n" if "\r\n" in s else "\n"
        self.unit = _indent_unit(s)

    def b(self, s: str) -> bytes:
        return s.encode(self.enc, errors="xmlcharrefreplace")

    def raw(self, a: int, b: int) -> bytes:
        return self.data[a:b]

    def line_indent(self, pos: int) -> str:
        ls = self.data.rfind(b"\n", 0, pos) + 1
        m = re.match(rb"[ \t]*", self.data[ls:pos])
        return self.data[ls:ls + len(m.group(0))].decode(self.enc) if m else ""

    # a fresh element (or comment), first line not indented, later lines at ``ind``
    def fresh(self, x, ind: str) -> str:
        if isinstance(x, Comment):
            return f"<!--{x.text}-->"
        attrs = "".join(f' {k}="{_esc_attr(v)}"' for k, v in x.attrs)
        if not x.children:
            if x.text:
                return f"<{x.tag}{attrs}>{_esc_text(x.text)}</{x.tag}>"
            return f"<{x.tag}{attrs} />"
        inner = ind + self.unit
        body = "".join(self.nl + inner + self.fresh(c, inner) for c in x.children)
        return f"<{x.tag}{attrs}>{body}{self.nl}{ind}</{x.tag}>"

    def start_tag(self, old: _Span, new: Node, closing: bool) -> bytes:
        if not closing and not old.self_closing and sorted(old.attrs) == sorted(new.attrs):
            return self.raw(old.start, old.tag_end)
        return self.b(f"<{new.tag}" + "".join(f' {k}="{_esc_attr(v)}"' for k, v in new.attrs)
                      + (" />" if closing else ">"))

    def element(self, old: _Span, new: Node) -> bytes:
        if _sig(old, self.memo) == _sig(new, self.memo):
            return self.raw(old.start, old.end)
        ind = self.line_indent(old.start)
        if not new.children:
            text_leaf = not old.children and not old.self_closing
            if new.text:
                if text_leaf:
                    # the start tag may stay; the text is new
                    return self.start_tag(old, new, False) + self.b(_esc_text(new.text)) + self.raw(old.close, old.end)
                return self.b(self.fresh(new, ind))
            if old.self_closing:
                return self.start_tag(old, new, closing=True)
            if text_leaf and old.text is None:  # <X></X>
                return self.start_tag(old, new, False) + self.raw(old.close, old.end)
            return self.b(self.fresh(new, ind))
        if not old.children:
            # it gains children: write it anew (it was a leaf or empty)
            return self.b(self.fresh(new, ind))
        return self.start_tag(old, new, False) + self.children(old, new, ind) + self.raw(old.close, old.end)

    def children(self, old: _Span, new: Node, ind: str) -> bytes:
        oc, nc = old.children, new.children
        # gaps[i]: the bytes before old child i; gaps[len]: before the end tag
        gaps = []
        pos = old.tag_end
        for c in oc:
            gaps.append(self.raw(pos, c.start))
            pos = c.end
        tail = self.raw(pos, old.close)
        child_ind = self.line_indent(oc[0].start) if oc else ind + self.unit
        sep = self.b(self.nl + child_ind)
        out: list[bytes] = []
        first = True

        def put(gap: bytes, body: bytes):
            nonlocal first
            out.append(gaps[0] if first else gap)
            out.append(body)
            first = False

        sm = difflib.SequenceMatcher(None, [_key(c) for c in oc], [_key(c) for c in nc], autojunk=False)
        for op, i1, i2, j1, j2 in sm.get_opcodes():
            if op == "equal":
                for i, j in zip(range(i1, i2), range(j1, j2)):
                    put(gaps[i] if i else sep, self.child(oc[i], nc[j], child_ind))
            elif op == "replace" and i2 - i1 == j2 - j1:
                # same count: pair them up in order (an element of the same kind, renamed)
                for i, j in zip(range(i1, i2), range(j1, j2)):
                    put(gaps[i] if i else sep, self.child(oc[i], nc[j], child_ind))
            else:
                for j in range(j1, j2):
                    put(sep, self.b(self.fresh(nc[j], child_ind)))
        if first:  # no children left
            return self.b(self.nl + ind)
        return b"".join(out) + tail

    def child(self, old: _Span, new, ind: str) -> bytes:
        if isinstance(new, Comment):
            if old.kind == "comment" and old.text == new.text:
                return self.raw(old.start, old.end)
            return self.b(self.fresh(new, ind))
        if old.kind != "element" or old.tag != new.tag:
            return self.b(self.fresh(new, ind))
        return self.element(old, new)


def _indent_unit(s: str) -> str:
    """The indent step of a file: the most common increase from one line to a deeper one."""
    counts: dict[str, int] = {}
    prev = ""
    for line in s.splitlines():
        if not line.strip():
            continue
        cur = line[:len(line) - len(line.lstrip(" \t"))]
        if len(cur) > len(prev) and cur.startswith(prev):
            step = cur[len(prev):]
            counts[step] = counts.get(step, 0) + 1
        prev = cur
    return max(counts, key=counts.get) if counts else "\t"


def _encoding(data: bytes) -> str | None:
    if data.startswith(b"\xef\xbb\xbf"):
        return "utf-8"
    if data[:2] in (b"\xff\xfe", b"\xfe\xff") or data[:4] in (b"\x00<\x00?", b"<\x00?\x00"):
        return None  # UTF-16: not handled here
    m = re.match(rb"\s*<\?xml[^>]*encoding\s*=\s*[\"']([A-Za-z0-9._-]+)[\"']", data)
    enc = m.group(1).decode("ascii").lower() if m else "utf-8"
    try:
        "x".encode(enc)
    except LookupError:
        return None
    return enc


def write_onto(base: bytes, doc: Document) -> tuple[bytes, bool]:
    """``doc`` as XML, keeping the bytes of ``base`` wherever the content did not change.

    Returns ``(data, kept)``: ``kept`` is False when the base layout could not be used and the
    result is the plain ``serialize`` layout.
    """
    enc = _encoding(base)
    if enc is None:
        return serialize(doc), False
    try:
        root, prolog, epilog = _read(base)
    except (XmlError, ValueError):
        return serialize(doc), False
    w = _Writer(base, enc)
    if root.tag != doc.root.tag:
        return serialize(doc), False
    parts: list[bytes] = []
    if [c.text for c in prolog] == [c.text for c in doc.prolog]:
        parts.append(base[:root.start])
    else:
        m = re.match(rb"(\xef\xbb\xbf)?\s*<\?xml.*?\?>", base, re.S)
        decl = m.group(0) if m else b""
        parts.append(decl + w.b((w.nl if decl else "") + "".join(f"<!--{c.text}-->{w.nl}" for c in doc.prolog)))
    parts.append(w.element(root, doc.root))
    if [c.text for c in epilog] == [c.text for c in doc.epilog]:
        parts.append(base[root.end:])
    else:
        parts.append(w.b("".join(f"{w.nl}<!--{c.text}-->" for c in doc.epilog) + w.nl))
    out = b"".join(parts)
    try:
        if differences(parse(out), doc, limit=1):
            return serialize(doc), False
    except XmlError:
        return serialize(doc), False
    return out, True


def changed_lines(a: bytes, b: bytes) -> int:
    """How many lines differ between two versions of a file (for messages)."""
    sm = difflib.SequenceMatcher(None, a.splitlines(), b.splitlines(), autojunk=False)
    return sum(max(i2 - i1, j2 - j1) for op, i1, i2, j1, j2 in sm.get_opcodes() if op != "equal")
