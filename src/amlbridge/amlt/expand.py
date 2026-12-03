"""Instances get the content of their SystemUnitClass.

An InternalElement whose RefBaseSystemUnitPath names a SystemUnitClass of the same model
(``Cell Cell1`` with ``Cell`` from a unit class library of the model) receives a copy of the
class's content when the XML is written: attributes, interfaces, inner elements and links.
Its body in the text lists only what differs:

* ``CycleTime = 12`` sets the value of an attribute the class declares,
* an attribute written with a type, unit, default or block replaces the class's attribute,
* ``element Robot { Payload = 5 }`` changes something inside the copied element ``Robot``,
* anything the class does not have is added.

Each copy gets its own IDs: they are keyed by the copy's own path in the ids table, like any
other element. Links inside the class are re-pointed to the copy's elements.

``Cell Cell1 exact { ... }`` turns this off for one instance: the body is the whole content,
as written. The XML -> text direction writes ``exact`` for instances that do not follow
from their class (an element of the class deleted, a different order, ...), so existing
CAEX files come back byte for byte.
"""

from __future__ import annotations

from .xmlmodel import Comment, Node

# CAEX order of the children of an InternalElement / SystemUnitClass (CAEX 3.0).
RANK = {t: i for i, t in enumerate([
    "Description", "Version", "Revision", "Copyright", "AdditionalInformation",
    "Attribute", "ExternalInterface", "InternalElement", "SupportedRoleClass",
    "RoleRequirements", "InternalLink", "MappingObject"])}
SINGLE = {"Description", "Version", "Copyright"}
MATCHED = {"Attribute", "ExternalInterface", "InternalElement", "InternalLink"}


def class_index(root: Node) -> dict[str, Node]:
    """SystemUnitClass path ('Lib/Class', 'Lib/Class/Nested') -> node, for this model."""
    out: dict[str, Node] = {}

    def walk(n: Node, path: str):
        for c in n.elements:
            if c.tag == "SystemUnitClass" and c.get("Name") is not None:
                p = f"{path}/{c.get('Name')}"
                out[p] = c
                walk(c, p)

    for lib in root.elements:
        if lib.tag == "SystemUnitClassLib" and lib.get("Name") is not None:
            walk(lib, lib.get("Name"))
    return out


def _rank(n) -> int:
    return RANK.get(n.tag, len(RANK)) if isinstance(n, Node) else -1


def copy_node(n, line=None, file=None):
    """A deep copy of class content for an instance: no IDs, no text positions."""
    if isinstance(n, Comment):
        return n
    c = Node(n.tag, [(k, v) for k, v in n.attrs if k != "ID"], [copy_node(x, line, file) for x in n.children],
             n.text, line if line is not None else n.line)
    c.copied = True
    c.origin = n
    if file is not None:
        c.file = file
    if getattr(n, "no_id", False):
        c.no_id = True
    if getattr(n, "computed", False):
        c.computed = True  # a formula of the class: worked out again for each instance
    return c


def set_value(attr: Node, text: str) -> None:
    """Sets the Value of an Attribute node, where the parser would put it."""
    for x in attr.children:
        if isinstance(x, Node) and x.tag == "Value":
            x.text = text
            x.children = []
            x.attrs = []
            return
    i = 0
    ch = attr.children
    while i < len(ch) and (isinstance(ch[i], Comment) or ch[i].tag in ("Description", "DefaultValue")):
        i += 1
    attr.children.insert(i, Node("Value", text=text))


def _value(n: Node):
    for x in n.children:
        if isinstance(x, Node) and x.tag == "Value":
            return x.text or ""
    return None


def merge(base: list, body: list, on_added=None) -> list:
    """The children of an instance: ``base`` (a copy of the class content) changed by ``body``
    (what the instance writes). Both are lists of Node/Comment; base is changed in place."""
    out = list(base)
    from_class = {id(x) for x in out}
    waiting: list = []

    def find(b):
        for i, x in enumerate(out):
            if id(x) in from_class and isinstance(x, Node) and x.tag == b.tag:
                if b.tag in SINGLE or (b.tag in MATCHED and x.get("Name") == b.get("Name") is not None):
                    return i
        return None

    def insert(b):
        r = _rank(b)
        at = 0
        for i, x in enumerate(out):
            if isinstance(x, Node) and _rank(x) <= r:
                at = i + 1
        out[at:at] = waiting + [b]
        waiting.clear()

    for b in body:
        if isinstance(b, Comment):
            waiting.append(b)
            continue
        i = find(b)
        if i is None:
            insert(b)
            if on_added is not None:
                on_added(b)
            continue
        x = out[i]
        from_class.discard(id(x))
        if waiting:
            out[i:i] = waiting
            i += len(waiting)
            waiting.clear()
        if b.tag == "Attribute" and getattr(b, "value_only", False) and getattr(b, "computed", False):
            # 'Name = <formula>' on an instance: the instance's own formula replaces the class's
            from .calc import formula_of

            x.children = [c for c in x.children if c is not formula_of(x)
                          and not (isinstance(c, Node) and c.tag == "Value")] + [formula_of(b)]
            x.computed, x.override, x.inherited = True, None, False
            for k in ("formula_line", "formula_col", "formula_file", "formula_span"):
                setattr(x, k, getattr(b, k))
            x.copied = False
            _take_place(x, b)
        elif b.tag == "Attribute" and getattr(b, "value_only", False):
            if getattr(x, "computed", False):
                x.override = b  # setting a calculated value: reported by the calculation
            set_value(x, _value(b) or "")
            x.inherited = False
            _take_place(x, b)
        elif b.tag in ("InternalElement", "ExternalInterface"):
            for k, v in b.attrs:
                if k != "Name":
                    x.set(k, v)
            x.children = merge(x.children, b.children, on_added)
            if b.text is not None:
                x.text = b.text
            _take_place(x, b)
            x.copied = False
        else:
            out[i] = b
    out += waiting
    return out


def _take_place(x: Node, b: Node) -> None:
    """The merged node stands where the instance writes it (for errors, rename, editor)."""
    for k in ("name_span", "block_span", "stmt_span", "id_at", "id_src", "id_tok", "file", "no_id", "name_col"):
        if hasattr(b, k):
            setattr(x, k, getattr(b, k))
    x.line = b.line


class Expander:
    """Expands every instance of a class of the model, classes first."""

    def __init__(self, root: Node):
        self.classes = class_index(root)
        self.done: set[int] = set()
        self.busy: set[int] = set()
        self.links: list[tuple[Node, Node, Node, Node]] = []  # (copy, class link, class, instance)

    def run(self, root: Node) -> None:
        self.walk(root)

    def walk(self, n: Node) -> None:
        for c in list(n.elements):
            if c.tag == "InternalElement":
                self.element(c)
            elif c.tag == "SystemUnitClass":
                self.cls(c)
            else:
                self.walk(c)

    def cls(self, c: Node) -> None:
        if id(c) in self.done:
            return
        if id(c) in self.busy:
            raise ValueError(f"the class {c.get('Name')} contains an instance of itself")
        self.busy.add(id(c))
        self.walk(c)
        self.busy.discard(id(c))
        self.done.add(id(c))

    def element(self, n: Node) -> None:
        cls = self.classes.get(n.get("RefBaseSystemUnitPath") or "")
        if cls is None or getattr(n, "exact", False) or getattr(n, "copied", False):
            self.walk(n)
            return
        self.cls(cls)
        line, file = n.line, getattr(n, "file", None)
        base = [copy_node(x, line, file) for x in cls.children]
        for x in base:
            self._mark(x)
        body = n.children
        n.children = merge(base, body, on_added=self._added)
        n.expanded_from = cls
        for cp in _walk_all(n):
            if getattr(cp, "copied", False) and cp.tag == "InternalLink":
                self.links.append((cp, cp.origin, cls, n))

    def _added(self, b: Node) -> None:
        if b.tag == "InternalElement":
            self.element(b)

    @staticmethod
    def _mark(x) -> None:
        if isinstance(x, Node):
            if x.tag == "Attribute":
                x.inherited = True
            for c in x.children:
                Expander._mark(c)


def _walk_all(n: Node):
    for c in n.children:
        if isinstance(c, Node):
            yield c
            yield from _walk_all(c)


def relink(links, entries) -> None:
    """After IDs and links are resolved: a copied link points to the copy's elements."""
    seg_of = {id(e.node): e.segs for e in entries if e.is_container}
    by_id = {}
    for e in entries:
        if e.is_container and e.node.get("ID"):
            by_id.setdefault(e.node.get("ID"), e)
    by_segs = {e.segs: e for e in entries if e.is_container}
    for cp, orig, cls, inst in links:
        cseg, iseg = seg_of.get(id(cls)), seg_of.get(id(inst))
        if cseg is None or iseg is None:
            continue
        for side in ("RefPartnerSideA", "RefPartnerSideB"):
            ref = orig.get(side) or ""
            id_, sep, iface = ref.partition(":")
            e = by_id.get(id_)
            if not sep or e is None or e.segs[:len(cseg)] != cseg:
                cp.set(side, ref)
                continue
            twin = by_segs.get(iseg + e.segs[len(cseg):])
            if twin is not None and twin.node.get("ID"):
                cp.set(side, f"{twin.node.get('ID')}:{iface}")
            else:
                cp.set(side, ref)


# ------------------------------------------------------------- XML -> text

def same(a, b) -> bool:
    """Is a the same as b? An attribute b whose value is what its formula gives matches an a
    with the same formula whatever a's value is: the value is worked out again per instance."""
    if isinstance(a, Comment) or isinstance(b, Comment):
        return isinstance(a, Comment) and isinstance(b, Comment) and a.text == b.text
    if a.tag == "Attribute" == b.tag and getattr(b, "formula_fresh", False):
        sa, sb = _strip_value(a), _strip_value(b)
        if sa is not None and sb is not None:
            return same(sa, sb)
    return (a.tag == b.tag and a.attrs == b.attrs and (a.text or None) == (b.text or None)
            and len(a.children) == len(b.children) and all(same(x, y) for x, y in zip(a.children, b.children)))


def _strip_value(attr: Node):
    """attr without its Value (and the Value's text), or None if the Value has extras."""
    c = Node(attr.tag, list(attr.attrs), [x for x in attr.children if not (isinstance(x, Node) and x.tag == "Value")],
             attr.text, attr.line)
    for x in attr.children:
        if isinstance(x, Node) and x.tag == "Value" and (x.attrs or x.children):
            return None
    return c


def id_map(cls_children: list, actual: list) -> dict:
    """Class element ID -> ID of the same element in the instance."""
    m = {}

    def walk(c_list, a_list):
        for x in c_list:
            if isinstance(x, Node):
                a = _match(x, a_list)
                if a is not None:
                    if x.get("ID") and a.get("ID"):
                        m[x.get("ID")] = a.get("ID")
                    walk(x.children, a.children)

    walk(cls_children, actual)
    return m


def _mapped_link(c: Node, m: dict) -> Node:
    n = Node(c.tag, list(c.attrs), c.children, c.text, c.line)
    for side in ("RefPartnerSideA", "RefPartnerSideB"):
        v = n.get(side) or ""
        i, sep, rest = v.partition(":")
        if sep and i in m:
            n.set(side, f"{m[i]}:{rest}")
    return n


def diff(cls_children: list, actual: list, m: dict | None = None):
    """What an instance body has to say so that merge(class content, body) == actual, or
    None if no body says it (then the instance is written 'exact'). Body items are the
    actual nodes (additions, replacements), ``View`` nodes for changes inside a copied
    element, and value-only attributes."""
    if m is None:
        m = id_map(cls_children, actual)
    out = []
    used = set()
    for a in actual:
        if isinstance(a, Comment):
            out.append(a)
            continue
        c = None
        for x in cls_children:
            if id(x) in used or not isinstance(x, Node) or x.tag != a.tag:
                continue
            if a.tag in SINGLE or (a.tag in MATCHED and x.get("Name") == a.get("Name") is not None):
                c = x
                break
        if c is None:
            out.append(a)
            continue
        used.add(id(c))
        if a.tag == "Attribute":
            if same(c, a):
                continue
            sa, sc = _strip_value(a), _strip_value(c)
            from .calc import formula_of

            stale = formula_of(a) is not None and not getattr(a, "formula_fresh", False)
            if sa is not None and sc is not None and same(sa, sc) and _value(a) is not None and not stale:
                v = Node("Attribute", [("Name", a.get("Name"))], [Node("Value", text=_value(a))], line=a.line)
                v.value_only = True
                out.append(v)
            else:
                out.append(a)
        elif a.tag in ("InternalElement", "ExternalInterface"):
            ca = [(k, v) for k, v in c.attrs if k != "ID"]
            aa = [(k, v) for k, v in a.attrs if k != "ID"]
            if ca != aa or (c.text or None) != (a.text or None):
                return None
            sub = diff(c.children, a.children, m)
            if sub is None:
                return None
            if sub:
                out.append(View(a, sub))
        else:
            if not same(_mapped_link(c, m) if c.tag == "InternalLink" else c, a):
                out.append(a)
    if len(used) != sum(1 for x in cls_children if isinstance(x, Node)):
        return None  # something of the class is missing in the instance
    return out


class View(Node):
    """An element of the instance, printed with only the children that differ."""

    def __init__(self, real: Node, children: list):
        super().__init__(real.tag, list(real.attrs), children, real.text, real.line)
        self.real = real


def check_diff(cls_children: list, actual: list, body: list) -> bool:
    """Does merge(copy of class content, body) give actual back? IDs of the copies come from
    the actual nodes at the same place (that is what the ids table does)."""
    base = [_with_ids(copy_node(x), a) for x, a in _pairs(cls_children, actual)]
    got = merge(base, [_plain(b) for b in body])
    _relink_like(cls_children, actual, got)
    return len(got) == len(actual) and all(same(x, y) for x, y in zip(got, actual))


def _pairs(cls_children, actual):
    for x in cls_children:
        yield x, _match(x, actual)


def _match(x, actual):
    if not isinstance(x, Node):
        return None
    for a in actual:
        if isinstance(a, Node) and a.tag == x.tag and (x.tag in SINGLE or (x.tag in MATCHED and a.get("Name") == x.get("Name"))):
            return a
    return None


def _with_ids(cp, a):
    if isinstance(cp, Comment):
        return cp
    if a is not None and a.get("ID") is not None and cp.tag in ("InternalElement", "ExternalInterface"):
        order = ["Name", "ID", "RefBaseSystemUnitPath"] if cp.tag == "InternalElement" else ["Name", "RefBaseClassPath", "ID"]
        cp.set("ID", a.get("ID"), order)
    elif cp.tag == "InternalElement" and not getattr(cp, "no_id", False):
        cp.set("ID", "(derived)", ["Name", "ID", "RefBaseSystemUnitPath"])
    kids = []
    for x in cp.children:
        kids.append(_with_ids(x, _match(x, a.children) if a is not None and isinstance(x, Node) else None))
    cp.children = kids
    return cp


def _plain(b):
    """A body item as the parser would make it: a View becomes an element with its body."""
    if isinstance(b, View):
        n = Node(b.tag, list(b.attrs), [_plain(x) for x in b.children], b.text, b.line)
        return n
    return b


def _relink_like(cls_children, actual, got):
    """Copied links: class IDs -> the IDs of the same elements in the instance."""
    m = {}

    def ids(c_list, a_list):
        for x in c_list:
            if isinstance(x, Node):
                a = _match(x, a_list)
                if a is not None:
                    if x.get("ID") and a.get("ID"):
                        m[x.get("ID")] = a.get("ID")
                    ids(x.children, a.children)

    ids(cls_children, actual)

    def fix(lst):
        for n in lst:
            if isinstance(n, Node):
                if getattr(n, "copied", False) and n.tag == "InternalLink":
                    for side in ("RefPartnerSideA", "RefPartnerSideB"):
                        v = n.get(side) or ""
                        i, sep, rest = v.partition(":")
                        if sep and i in m:
                            n.set(side, f"{m[i]}:{rest}")
                fix(n.children)

    fix(got)
