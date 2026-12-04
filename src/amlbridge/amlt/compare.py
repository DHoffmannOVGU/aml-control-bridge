"""Model-level comparison and three-way merge of CAEX documents.

A line diff of two versions of an .aml file mostly shows XML noise: re-indented
blocks, moved elements that look like a delete and an add, IDs instead of names.
This module compares the *model*: CAEX objects (instance hierarchies, internal
elements, classes, libraries, interfaces, links and attributes) are matched between
the two versions and the differences are told in model terms: added, removed,
renamed, moved, and which values changed.

Matching
    1. by ID, where an ID is unique in both versions (IDs are the identity of CAEX
       objects; AMLT keeps them through renames and moves);
    2. otherwise by kind and name under the matched parent (classes and attributes
       have no ID; some tools give new IDs on every export). An object matched this
       way whose ID differs is reported as "ID changed", because links that point to
       the old ID break.

Order of children and comments are not compared (both are layout to CAEX readers).

The same matching drives ``merge``: the changes from a common ancestor to "theirs"
are applied onto "ours" object by object. Changes to different objects or different
values of one object combine; the same value changed two ways, a rename or move done
two ways, or a change to something the other side removed, is a conflict. Conflicts
keep "ours" (or "theirs" with ``prefer="theirs"``) and are reported, never silently
chosen. Links left pointing to an element that is no longer there are reported too.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field

from .xmlmodel import Comment, Document, Node

OBJECT_TAGS = {
    "InstanceHierarchy": "instance hierarchy",
    "InternalElement": "element",
    "SystemUnitClassLib": "unit class library",
    "SystemUnitClass": "unit class",
    "RoleClassLib": "role class library",
    "RoleClass": "role class",
    "InterfaceClassLib": "interface class library",
    "InterfaceClass": "interface class",
    "AttributeTypeLib": "attribute type library",
    "AttributeType": "attribute type",
    "ExternalInterface": "interface",
    "InternalLink": "link",
    "Attribute": "attribute",
}

# Child elements that are told apart by one of their attributes when a tag repeats.
_DISCRIMINATORS = ("Name", "RefBaseRoleClassPath", "RefRoleClassPath", "Alias", "DocumentIdentifier",
                   "RefBaseClassPath", "AutomationMLVersion", "DocumentVersions")

# CAEX 2.15 and 3.0 child order (xs:sequence), merged into one list; for inserting.
_RANK = {t: i for i, t in enumerate([
    "Description", "Version", "Revision", "Copyright", "AdditionalInformation", "SuperiorStandardVersion",
    "SourceDocumentInformation", "ExternalReference", "DefaultValue", "Value", "RefSemantic", "Constraint",
    "Attribute", "ExternalInterface", "InternalElement", "SupportedRoleClass", "InternalLink",
    "RoleRequirements", "MappingObject", "InstanceHierarchy", "InterfaceClassLib", "RoleClassLib",
    "SystemUnitClassLib", "AttributeTypeLib", "InterfaceClass", "RoleClass", "SystemUnitClass", "AttributeType",
])}

# File header values that every writing tool changes; a clash there is not worth a conflict.
_HEADER = ("AdditionalInformation", "SourceDocumentInformation", "@FileName")


# ------------------------------------------------------------------ object model

@dataclass(eq=False)
class Obj:
    node: Node
    tag: str
    name: str
    parent: Obj | None
    props: dict = field(default_factory=dict)        # key -> compact value
    prop_nodes: dict = field(default_factory=dict)   # child-element key -> Node
    children: list = field(default_factory=list)

    @property
    def id(self) -> str | None:
        return self.props.get("@ID")

    @property
    def kind(self) -> str:
        return OBJECT_TAGS.get(self.tag, "file")

    @property
    def line(self) -> int:
        return self.node.line

    @property
    def file(self):
        return getattr(self.node, "file", None)

    def path(self) -> str:
        """Names from the hierarchy or library down; attributes as ``Element/Attr.Sub``."""
        if self.parent is None:
            return ""
        up = self.parent.path()
        if not up:
            return self.name
        sep = "." if self.tag == "Attribute" and self.parent.tag == "Attribute" else "/"
        return f"{up}{sep}{self.name}"

    def owner(self) -> Obj:
        """The nearest element, class, hierarchy or library: where a change is listed."""
        o = self
        while o.tag in ("Attribute", "ExternalInterface", "InternalLink") and o.parent is not None:
            o = o.parent
        return o

    def walk(self):
        yield self
        for c in self.children:
            yield from c.walk()


@dataclass
class Model:
    root: Obj
    objs: list
    by_id: dict  # unique IDs only


def model(doc: Document) -> Model:
    root = Obj(doc.root, "CAEXFile", "", None)
    _fill(root)
    objs = list(root.walk())
    seen: dict = {}
    for o in objs:
        if o.id:
            seen.setdefault(o.id, []).append(o)
    return Model(root, objs, {k: v[0] for k, v in seen.items() if len(v) == 1})


def _fill(o: Obj) -> None:
    for k, v in o.node.attrs:
        if k != "Name":
            o.props["@" + k] = v
    count: dict = {}
    for c in o.node.children:
        if isinstance(c, Comment):
            continue
        if c.tag in OBJECT_TAGS:
            child = Obj(c, c.tag, c.get("Name", "") or "", o)
            _fill(child)
            o.children.append(child)
            continue
        key = _prop_key(c)
        count[key] = count.get(key, 0) + 1
        if count[key] > 1:
            key = f"{key}#{count[key]}"
        o.props[key] = compact(c)
        o.prop_nodes[key] = c


def _prop_key(n: Node) -> str:
    for d in _DISCRIMINATORS:
        v = n.get(d)
        if v:
            return f"{n.tag}[{v}]"
    return n.tag


def compact(n: Node) -> str:
    """A child element as one readable line."""
    els = n.elements
    if not els and not n.attrs:
        return n.text or ""
    if len(n.attrs) == 1 and not els and not n.text:
        return n.attrs[0][1]
    parts = [f"{k}={v}" for k, v in n.attrs]
    if n.text:
        parts.append(repr(n.text))
    parts += [f"{c.tag}({compact(c)})" for c in els]
    return ", ".join(parts)


# ------------------------------------------------------------------ matching

class Matching:
    """Pairs the objects of two models (a: older, b: newer)."""

    def __init__(self, a: Model, b: Model):
        self.a, self.b = a, b
        self.ab: dict = {}
        self.ba: dict = {}
        self.by_name: set = set()  # b objects matched by name although both have (different) IDs
        self._pair(a.root, b.root)
        for i, oa in a.by_id.items():
            ob = b.by_id.get(i)
            if ob is not None and ob.tag == oa.tag:
                self._pair(oa, ob)
        for ob in b.objs:  # pre-order: a parent is paired before its children are looked at
            if ob in self.ba or ob.parent is None:
                continue
            pa = self.ba.get(ob.parent)
            if pa is None:
                continue
            hits = [c for c in pa.children if c not in self.ab and c.tag == ob.tag and c.name == ob.name]
            if len(hits) == 1:
                self._pair(hits[0], ob)
                if hits[0].id and ob.id and hits[0].id != ob.id:
                    self.by_name.add(ob)
        # 3. renamed without a stable ID (classes, attributes, unpinned AMLT): same parent,
        #    same kind, same content, and the only such pair there
        for ob in b.objs:
            if ob in self.ba or ob.parent is None or ob.parent not in self.ba:
                continue
            pa = self.ba[ob.parent]
            sig = _signature(ob)
            hits = [c for c in pa.children if c not in self.ab and c.tag == ob.tag and _signature(c) == sig]
            if len(hits) == 1:
                twins = [c for c in ob.parent.children if c not in self.ba and c.tag == ob.tag and _signature(c) == sig]
                if len(twins) == 1:
                    self._pair_tree(hits[0], ob)

    def _pair_tree(self, oa, ob):
        self._pair(oa, ob)
        for cb in ob.children:
            if cb in self.ba:
                continue
            hits = [c for c in oa.children if c not in self.ab and c.tag == cb.tag and c.name == cb.name]
            if len(hits) == 1:
                self._pair_tree(hits[0], cb)

    def _pair(self, oa, ob):
        self.ab[oa] = ob
        self.ba[ob] = oa


_TYPE_KEYS = ("@RefBaseSystemUnitPath", "@RefBaseClassPath", "@RefAttributeType", "@AttributeDataType",
              "@RefBaseRoleClassPath")


def _signature(o: Obj):
    """What kind of thing an object is, without its name, IDs and values: to recognise a
    rename (perhaps with changed values) where no ID tells it."""
    typ = tuple((k, v) for k, v in sorted(o.props.items())
                if k in _TYPE_KEYS or k.startswith(("RoleRequirements", "SupportedRoleClass")))
    return typ, tuple(sorted((c.tag, c.name) for c in o.children))


# ------------------------------------------------------------------ diff

@dataclass
class Change:
    op: str          # added | removed | renamed | moved | changed | broken (a link end that points to nothing)
    kind: str        # element, interface, link, attribute, unit class, ..., file
    path: str        # where the object is now (before, for removed)
    group: str       # the element, class or library it is listed under
    prop: str | None = None
    old: str | None = None
    new: str | None = None
    detail: str = ""  # one readable line
    line_a: int = 0
    line_b: int = 0
    file_a: str | None = None
    file_b: str | None = None
    id: str | None = None
    size: dict = field(default_factory=dict)  # added/removed: what the subtree holds

    def as_dict(self) -> dict:
        d = {k: v for k, v in self.__dict__.items() if v not in (None, "", {}, 0)}
        d.setdefault("op", self.op)
        return d


def diff(a: Document, b: Document, ids: bool = True) -> list[Change]:
    """``ids=False``: do not report IDs that changed on objects matched by name (for two
    AMLT texts whose IDs are derived from paths, a renamed parent gives its children new IDs)."""
    ma, mb = model(a), model(b)
    m = Matching(ma, mb)
    out: list[Change] = []
    for ob in mb.objs:
        oa = m.ba.get(ob)
        if oa is None:
            if ob.parent is not None and ob.parent in m.ba:
                out.append(_whole("added", ob, mb, None, ob))
            continue
        if oa.name != ob.name and ob.parent is not None:
            out.append(_ch("renamed", ob, oa, ob, old=oa.name, new=ob.name,
                           detail=f"renamed {_q(oa.name)} -> {_q(ob.name)}"))
        if ob.parent is not None and m.ab.get(oa.parent) is not ob.parent:
            frm, to = oa.parent.path() or "(top level)", ob.parent.path() or "(top level)"
            sf, st = _short(frm, to)
            out.append(_ch("moved", ob, oa, ob, old=frm, new=to, detail=f"moved from {sf} to {st}"))
        out += [c for c in _props(oa, ob, ma, mb, m) if ids or c.prop != "ID"]
    for oa in ma.objs:
        if oa not in m.ab and oa.parent is not None and oa.parent in m.ab:
            out.append(_whole("removed", oa, ma, oa, None))
    for ob in mb.objs:  # links left pointing to something that is gone
        oa = m.ba.get(ob)
        if ob.tag != "InternalLink":
            continue
        for side in ("@RefPartnerSideA", "@RefPartnerSideB"):
            ref = ob.props.get(side)
            if ref and _end(ref, mb) == ref and (oa is None or _end(oa.props.get(side), ma) != oa.props.get(side)):
                was = f" (was {_end(oa.props.get(side), ma)})" if oa is not None else ""
                out.append(_ch("broken", ob, oa, ob, prop=side[1:], old=oa.props.get(side) if oa else None, new=ref,
                               detail=f"link {_label(ob)}: {side[1:]} points to nothing{was}"))
    return out


def _ch(op, o, oa, ob, **kw) -> Change:
    if o.tag in ("Attribute", "ExternalInterface", "InternalLink"):
        group = o.owner().path()
    elif op in ("added", "removed", "renamed"):
        group = o.parent.path() if o.parent is not None else ""
    else:
        group = o.path()
    c = Change(op, o.kind, o.path(), group, **kw)
    if oa is not None:
        c.line_a, c.file_a = oa.line, _fs(oa.file)
    if ob is not None:
        c.line_b, c.file_b = ob.line, _fs(ob.file)
    c.id = (ob or oa).id
    return c


def _short(a: str, b: str) -> tuple[str, str]:
    """Two paths without the part they share, keeping one shared name for orientation."""
    sa, sb = a.split("/"), b.split("/")
    k = 0
    while k < min(len(sa), len(sb)) - 1 and sa[k] == sb[k]:
        k += 1
    k = max(0, min(k, len(sa) - 1, len(sb) - 1))
    if k and (sa[k] != sb[k]):
        k -= 1
    return "/".join(sa[k:]), "/".join(sb[k:])


def _label(o: Obj) -> str:
    """An object's name as seen from the element it is listed under (``Dims.Length``)."""
    if o.tag in ("Attribute", "ExternalInterface", "InternalLink"):
        own = o.owner().path()
        p = o.path()
        return _q(p[len(own) + 1:] if own and p.startswith(own + "/") else o.name)
    return _q(o.name)


def _fs(f):
    return str(f) if f is not None else None


def _whole(op, o, mdl, oa, ob) -> Change:
    c = _ch(op, o, oa, ob)
    sub: dict = {}
    for d in list(o.walk())[1:]:
        sub[d.kind] = sub.get(d.kind, 0) + 1
    c.size = sub
    c.detail = f"{op} {o.kind} {_label(o)}{_describe(o, mdl)}"
    if sub:
        parts = [f"{n} {_plural(k, n)}" for k, n in sub.items() if k != "attribute"]
        if parts:
            c.detail += " with " + ", ".join(parts)
    return c


def _describe(o: Obj, mdl: Model) -> str:
    """What one sees first of an object: its class, value, or link ends."""
    p = o.props
    if o.tag == "Attribute":
        s = ""
        if "Value" in p:
            s += f" = {p['Value']}"
        if "@Unit" in p:
            s += f" {p['@Unit']}"
        return s
    if o.tag == "InternalLink":
        return f": {_end(p.get('@RefPartnerSideA'), mdl)} <-> {_end(p.get('@RefPartnerSideB'), mdl)}"
    for k in ("@RefBaseSystemUnitPath", "@RefBaseClassPath", "@RefAttributeType"):
        if p.get(k):
            return f" ({p[k]})"
    roles = [v for k, v in p.items() if k.startswith(("RoleRequirements", "SupportedRoleClass"))]
    return f" ({roles[0]})" if roles else ""


def _end(ref: str | None, mdl: Model) -> str:
    """A link end (``ID:Interface`` in CAEX 2.15, an interface ID in 3.0) as a readable path."""
    if not ref:
        return "?"
    if ref in mdl.by_id:
        return mdl.by_id[ref].path()
    if ":" in ref:
        i, iface = ref.split(":", 1)
        if i in mdl.by_id:
            return f"{mdl.by_id[i].path()}/{iface}"
    return ref


def _target(ref: str | None, mdl: Model):
    """The interface (or element, for a 2.15 ``ID:Name`` end) a link end points to."""
    if not ref:
        return None
    if ref in mdl.by_id:
        return mdl.by_id[ref]
    if ":" in ref:
        i, iface = ref.split(":", 1)
        el = mdl.by_id.get(i)
        if el is not None:
            hit = [c for c in el.children if c.tag == "ExternalInterface" and c.name == iface]
            return hit[0] if len(hit) == 1 else None
    return None


def _props(oa: Obj, ob: Obj, ma: Model, mb: Model, m: Matching | None = None) -> list[Change]:
    out = []
    for k in list(oa.props) + [k for k in ob.props if k not in oa.props]:
        va, vb = oa.props.get(k), ob.props.get(k)
        if va == vb:
            continue
        label = k.removeprefix("@")
        if k in ("@RefPartnerSideA", "@RefPartnerSideB"):
            ta, tb = _target(va, ma), _target(vb, mb)
            if m is not None and ta is not None and m.ab.get(ta) is tb:
                continue  # the same interface (renamed, moved or under a new ID): told elsewhere
            ra, rb = _end(va, ma), _end(vb, mb)
            if ra == rb:
                continue
            va, vb = ra, rb
        c = _ch("changed", ob, oa, ob, prop=label, old=va, new=vb)
        if k == "@ID":
            c.detail = f"ID changed {va} -> {vb} (matched by name; links to the old ID break)"
        elif ob.tag == "Attribute" and k == "Value":
            c.detail = f"{_label(ob)} = {_v(va)} -> {_v(vb)}{(' ' + ob.props['@Unit']) if ob.props.get('@Unit') else ''}"
        elif va is None:
            c.detail = f"{_who(ob)}{label} set to {_v(vb)}"
        elif vb is None:
            c.detail = f"{_who(ob)}{label} removed (was {_v(va)})"
        else:
            c.detail = f"{_who(ob)}{label}: {_v(va)} -> {_v(vb)}"
        out.append(c)
    return out


def _who(o: Obj) -> str:
    return f"{o.kind} {_label(o)}: " if o.tag in ("Attribute", "ExternalInterface", "InternalLink") else ""


def _q(s: str) -> str:
    return s if s and all(ch.isalnum() or ch in "_-." for ch in s) else f'"{s}"'


def _v(s: str | None) -> str:
    if s is None:
        return "(none)"
    if s == "":
        return '""'
    return s if len(s) <= 80 else s[:77] + "..."


def _plural(kind: str, n: int) -> str:
    if n == 1:
        return kind
    return kind[:-1] + "ies" if kind.endswith("y") and not kind.endswith("ey") else kind + "s"


def summary(changes: list[Change]) -> str:
    n: dict = {}
    for c in changes:
        if c.op in ("added", "removed"):
            key = (c.kind, c.op)
        elif c.op == "changed":
            key = ("ID", "changed") if c.prop == "ID" else ("value", "changed")
        elif c.op == "broken":
            key = ("link end", "broken")
        else:
            key = ("", c.op)
        n[key] = n.get(key, 0) + 1
    if not n:
        return "no model changes"
    order = {"added": 0, "removed": 1, "renamed": 2, "moved": 3, "changed": 4, "broken": 5}
    parts = []
    for (kind, op), k in sorted(n.items(), key=lambda kv: (order[kv[0][1]], kv[0][0])):
        parts.append(f"{k} {_plural(kind, k)} {op}" if kind else f"{k} {op}")
    return ", ".join(parts)


def render(changes: list[Change], color: bool = False, id_limit: int = 10) -> str:
    """Changes grouped by the element or class they belong to."""
    if not changes:
        return "no model changes\n"
    sign = {"added": "+", "removed": "-", "renamed": "~", "moved": ">", "changed": "~", "broken": "!"}
    col = {"+": "32", "-": "31", "~": "33", ">": "36", "!": "1;31"}
    ids = [c for c in changes if c.prop == "ID"]
    hide_ids = len(ids) > id_limit
    groups: dict = {}
    for c in changes:
        if hide_ids and c.prop == "ID":
            continue
        groups.setdefault(c.group, []).append(c)
    lines = []
    for g in sorted(groups, key=lambda s: (s == "", s.lower())):
        head = g or "(file)"
        lines.append(f"\x1b[1m{head}\x1b[0m" if color else head)
        for c in groups[g]:
            s = sign[c.op]
            text = c.detail or f"{c.op} {c.kind}"
            if g:
                text = text.replace(f" {g}/", " ").replace(f"({g}/", "(")
            lines.append(f"  \x1b[{col[s]}m{s} {text}\x1b[0m" if color else f"  {s} {text}")
    if hide_ids:
        lines.append(f"(and {len(ids)} elements matched by name whose ID changed; links to their old IDs break)")
    lines.append("")
    lines.append(summary(changes))
    return "\n".join(lines) + "\n"


# ------------------------------------------------------------------ merge

@dataclass
class Conflict:
    path: str
    what: str
    ours: str | None = None
    theirs: str | None = None
    base: str | None = None
    node: object = field(default=None, repr=False, compare=False)  # where it is marked in the result

    def __str__(self) -> str:
        s = f"{self.path or '(file)'}: {self.what}"
        if self.ours is not None or self.theirs is not None:
            s += f" (base {_v(self.base)}, ours {_v(self.ours)}, theirs {_v(self.theirs)})"
        return s


@dataclass
class MergeResult:
    doc: Document
    conflicts: list
    notes: list
    applied: int


def merge(base: Document, ours: Document, theirs: Document, prefer: str = "ours", mark: bool = True) -> MergeResult:
    """Applies the changes base -> theirs onto a copy of ours. ``mark``: an XML comment
    ``CONFLICT (amlbridge merge): ...`` goes next to each conflict in the result."""
    merged = copy.deepcopy(ours)
    mo, mm, mt = model(base), model(merged), model(theirs)
    om, ot = Matching(mo, mm), Matching(mo, mt)
    conflicts: list = []
    notes: list = []
    nodes: dict = {}   # id(theirs node) -> node in merged
    applied = 0
    for t in mt.objs:
        o = ot.ba.get(t)
        if o is not None and om.ab.get(o) is not None:
            nodes[id(t.node)] = om.ab[o].node

    def conflict(path, what, ours=None, theirs_v=None, base_v=None, take=None, node=None):
        conflicts.append(Conflict(path, what, ours, theirs_v, base_v, node))
        if prefer == "theirs" and take is not None:
            take()

    # 1. removed in theirs
    for o in mo.objs:
        if o in ot.ab or o.parent is None or o.parent not in ot.ab:
            continue
        m = om.ab.get(o)
        if m is None:
            continue  # removed on both sides
        if _changed_below(o, m, om):
            conflict(o.path(), f"{o.kind} removed in theirs but changed in ours",
                     take=lambda m=m: _detach(m.node, merged.root), node=m.node)
            continue
        _detach(m.node, merged.root)
        applied += 1

    # 2. renames, values (objects both sides still have)
    moved: list = []
    for t in mt.objs:
        o = ot.ba.get(t)
        if o is None or t.parent is None:
            continue
        m = om.ab.get(o)
        if m is None:
            if o.parent in om.ab and _changed_below(o, t, ot):
                conflict(o.path(), f"{o.kind} removed in ours but changed in theirs", node=om.ab[o.parent].node)
            continue
        if not _alive(m.node, merged.root):
            continue
        if t.name != o.name:
            if m.name == o.name:
                m.node.set("Name", t.name)
                applied += 1
            elif m.name != t.name:
                conflict(o.path(), f"{o.kind} renamed both ways", m.name, t.name, o.name,
                         take=lambda m=m, t=t: m.node.set("Name", t.name), node=m.node)
        if ot.ab.get(o.parent) is not t.parent:
            moved.append((o, t, m))
        for k in list(o.props) + [k for k in t.props if k not in o.props]:
            vo, vt, vm = o.props.get(k), t.props.get(k), m.props.get(k)
            if vo == vt or vm == vt:
                continue
            if vm == vo:
                _set_prop(m, k, t, nodes)
                applied += 1
            elif m.parent is None and k.startswith(_HEADER):
                notes.append(f"file header {k.lstrip('@')}: both sides changed it; kept {prefer}")
                if prefer == "theirs":
                    _set_prop(m, k, t, nodes)
            else:
                label = k.lstrip("@")
                conflict(t.path() or m.path(), f"{label} changed both ways", vm, vt, vo,
                         take=lambda m=m, k=k, t=t: _set_prop(m, k, t, nodes), node=m.node)

    # 3. added in theirs (the top of each added subtree)
    for t in mt.objs:
        if t in ot.ba or t.parent is None or t.parent not in ot.ba:
            continue
        if t.id and t.id in mm.by_id and mm.by_id[t.id] not in om.ba:
            same = _same_tree(t.node, mm.by_id[t.id].node)
            if not same:
                conflict(t.path(), f"{t.kind} added on both sides with the same ID {t.id} but different content",
                         node=mm.by_id[t.id].node)
            continue
        parent = nodes.get(id(t.parent.node))
        if parent is None or not _alive(parent, merged.root):
            conflict(t.path(), f"{t.kind} added in theirs under {t.parent.kind} {t.parent.path()}, which ours removed",
                     node=parent if isinstance(parent, Node) else None)
            continue
        new = _copy_new(t, ot, nodes)
        _insert(parent, new, t.node, t.parent.node, nodes)
        applied += 1

    # 4. moved in theirs
    for o, t, m in moved:
        target = nodes.get(id(t.parent.node))
        if target is None or not _alive(target, merged.root):
            conflict(t.path(), f"{t.kind} moved in theirs to {t.parent.path()}, which ours removed",
                     node=parent if isinstance(parent, Node) else None)
            continue
        if om.ab.get(o.parent) is not m.parent:  # ours moved it too
            if m.parent is not None and m.parent.node is target:
                continue
            conflict(o.path(), f"{o.kind} moved both ways", m.parent.path(), t.parent.path(), o.parent.path(),
                     take=lambda m=m, target=target, t=t: (_detach(m.node, merged.root),
                                                            _insert(target, m.node, t.node, t.parent.node, nodes)),
                     node=m.node)
            continue
        _detach(m.node, merged.root)
        _insert(target, m.node, t.node, t.parent.node, nodes)
        applied += 1

    # 5. what the combination may have broken
    final = model(merged)
    for o in final.objs:
        if o.tag != "InternalLink":
            continue
        for side in ("@RefPartnerSideA", "@RefPartnerSideB"):
            ref = o.props.get(side)
            if ref and _end(ref, final) == ref and (ref.split(":", 1)[0] not in final.by_id):
                conflicts.append(Conflict(o.path(), f"link end {side[1:]} points to {ref}, which is no longer in the model",
                                          node=o.node))
    dup: dict = {}
    for o in final.objs:
        if o.id:
            dup.setdefault(o.id, []).append(o)
    for i, os_ in dup.items():
        if len(os_) > 1:
            conflicts.append(Conflict(os_[0].path(), f"ID {i} is used {len(os_)} times after the merge",
                                      node=os_[1].node))
    if mark:
        for c in conflicts:
            _mark(merged, c, prefer)
    return MergeResult(merged, conflicts, notes, applied)


MARK = "CONFLICT (amlbridge merge)"


def marks(doc: Document) -> list[dict]:
    """The conflict comments a merge left in a file: [{"text", "line"}]."""
    out = []

    def walk(n):
        for c in n.children:
            if isinstance(c, Comment) and c.text.strip().startswith(MARK):
                out.append({"text": c.text.strip()[len(MARK) + 1:].strip(), "line": c.line})
            elif isinstance(c, Node):
                walk(c)

    walk(doc.root)
    return out


def _mark(doc: Document, c: Conflict, prefer: str) -> None:
    """Puts an XML comment next to a conflict, as a conflict marker that keeps the file valid."""
    kept = f" The file holds {prefer}." if c.ours is not None or c.theirs is not None else ""
    text = f" {MARK}: {c}.{kept} Resolve, then remove this comment. ".replace("--", "- -")
    node = c.node if isinstance(c.node, Node) else None
    parent = _parent_of(node, doc.root) if node is not None else None
    if parent is None:
        doc.root.children.insert(0, Comment(text))
    else:
        parent.children.insert(parent.children.index(node), Comment(text))


def _alive(node: Node, root: Node) -> bool:
    return _parent_of(node, root) is not None or node is root


def _parent_of(node: Node, root: Node):
    stack = [root]
    while stack:
        n = stack.pop()
        for c in n.children:
            if c is node:
                return n
            if isinstance(c, Node):
                stack.append(c)
    return None


def _detach(node: Node, root: Node) -> None:
    p = _parent_of(node, root)
    if p is not None:
        p.children.remove(node)


def _changed_below(o: Obj, x: Obj, match: Matching) -> bool:
    """Whether the other side (x, matched to base object o) changed anything in o's subtree."""
    if x.name != o.name or x.props != o.props:
        return True
    xs = {match.ab.get(c) for c in o.children}
    if None in xs or any(c not in match.ba for c in x.children):
        return True
    return any(_changed_below(c, match.ab[c], match) for c in o.children)


def _same_tree(a: Node, b: Node) -> bool:
    if a.tag != b.tag or dict(a.attrs) != dict(b.attrs) or (a.text or "") != (b.text or ""):
        return False
    ea, eb = a.elements, b.elements
    return len(ea) == len(eb) and all(_same_tree(x, y) for x, y in zip(ea, eb))


def _copy_new(t: Obj, ot: Matching, nodes: dict) -> Node:
    """A copy of an added subtree. Objects in it that exist in base were moved here: they
    are left out and moved in step 4, so that ours' changes to them are kept."""
    def cp(n: Node) -> Node:
        new = Node(n.tag, list(n.attrs), [], n.text, n.line)
        nodes[id(n)] = new
        for c in n.children:
            if isinstance(c, Comment):
                new.children.append(Comment(c.text, c.line))
            elif id(c) in moved_in:
                continue
            else:
                new.children.append(cp(c))
        return new

    moved_in = {id(d.node) for d in list(t.walk())[1:] if d in ot.ba}
    return cp(t.node)


def _set_prop(m: Obj, key: str, t: Obj, nodes: dict) -> None:
    if key.startswith("@"):
        name = key[1:]
        if key in t.props:
            m.node.set(name, t.props[key])
        else:
            m.node.attrs = [(k, v) for k, v in m.node.attrs if k != name]
        return
    old = m.prop_nodes.get(key)
    new = t.prop_nodes.get(key)
    if old is not None and old not in m.node.children:
        old = None
    if new is None:
        if old is not None:
            m.node.children.remove(old)
        return
    fresh = copy.deepcopy(new)
    if old is not None:
        m.node.children[m.node.children.index(old)] = fresh
    else:
        _insert(m.node, fresh, new, t.node, nodes)
    m.prop_nodes[key] = fresh


def _insert(parent: Node, new: Node, t_node: Node, t_parent: Node, nodes: dict) -> None:
    """Inserts ``new`` into ``parent`` where its counterpart ``t_node`` sits in theirs:
    after the same sibling, else among children of its tag, else in CAEX schema order."""
    sibs = [c for c in t_parent.children if isinstance(c, Node)]
    i = next((k for k, c in enumerate(sibs) if c is t_node), -1)
    kids = parent.children
    for c in reversed(sibs[:i] if i >= 0 else []):
        if c.tag == t_node.tag:
            n = nodes.get(id(c))
            if n is not None and n in kids:
                kids.insert(kids.index(n) + 1, new)
                return
    for c in sibs[i + 1:] if i >= 0 else []:
        if c.tag == t_node.tag:
            n = nodes.get(id(c))
            if n is not None and n in kids:
                kids.insert(kids.index(n), new)
                return
    same = [k for k, c in enumerate(kids) if isinstance(c, Node) and c.tag == new.tag]
    if same:
        kids.insert(same[-1] + 1, new)
        return
    rank = _RANK.get(new.tag, len(_RANK))
    for k, c in enumerate(kids):
        if isinstance(c, Node) and _RANK.get(c.tag, len(_RANK)) > rank:
            kids.insert(k, new)
            return
    kids.append(new)


# ------------------------------------------------------------------ writing in the input's layout

def layout_of(data: bytes) -> dict:
    """Indentation, line ending, BOM and XML declaration of a file, to write a merge result
    the way the file was written (a reformatted file makes the next line diff useless)."""
    text = data.decode("utf-8-sig", errors="replace")
    nl = "\r\n" if "\r\n" in text else "\n"
    indent = "\t"
    for line in text.splitlines()[1:]:
        stripped = line.lstrip(" \t")
        if stripped.startswith("<") and len(stripped) < len(line):
            indent = line[: len(line) - len(stripped)]
            break
    first = text.lstrip().splitlines()[0] if text.strip() else ""
    decl = first if first.startswith("<?xml") else ""
    return {"indent": indent, "newline": nl, "bom": data.startswith(b"\xef\xbb\xbf"), "decl": decl,
            "space_close": " />" in text or "/>" not in text}


def write(doc: Document, layout: dict | None = None) -> bytes:
    from .xmlmodel import _esc_attr, _esc_text

    lay = {"indent": "\t", "newline": "\n", "bom": False, "decl": '<?xml version="1.0" encoding="utf-8"?>',
           "space_close": True}
    lay.update({k: v for k, v in (layout or {}).items() if v or k in ("bom", "space_close")})
    ind_unit, nl, close = lay["indent"], lay["newline"], " />" if lay["space_close"] else "/>"
    out = [lay["decl"] + nl] if lay["decl"] else []

    def w(n: Node, depth: int):
        ind = ind_unit * depth
        attrs = "".join(f' {k}="{_esc_attr(v)}"' for k, v in n.attrs)
        if not n.children:
            if n.text:
                out.append(f"{ind}<{n.tag}{attrs}>{_esc_text(n.text)}</{n.tag}>{nl}")
            else:
                out.append(f"{ind}<{n.tag}{attrs}{close}{nl}")
            return
        out.append(f"{ind}<{n.tag}{attrs}>{nl}")
        for c in n.children:
            if isinstance(c, Comment):
                out.append(f"{ind}{ind_unit}<!--{c.text}-->{nl}")
            else:
                w(c, depth + 1)
        out.append(f"{ind}</{n.tag}>{nl}")

    for c in doc.prolog:
        out.append(f"<!--{c.text}-->{nl}")
    w(doc.root, 0)
    for c in doc.epilog:
        out.append(f"<!--{c.text}-->{nl}")
    data = "".join(out).encode("utf-8")
    return (b"\xef\xbb\xbf" + data) if lay["bom"] else data
