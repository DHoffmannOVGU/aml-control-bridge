"""Read the product / process / resource structure of a model into a flow net.

The flow net is the PPR pack's intermediate, like the build plan is the control pack's:
a small JSON document that the simulator, the Behaviour view and later generators (PPR to
Structured Text, views built from library graphics) read instead of CAEX.

What counts is decided by role classes and interface classes only, never by names:

* an element is a **process**, **product** or **resource** when one of its role classes
  derives from the AutomationML base role Process, Product or Resource. Energy and
  Information (OpenPPR) derive from Product and become places of their own family.
* a link to a process interface whose class derives from OpenPPR ``ProcessInput``,
  ``ProcessOutput`` or ``ResourceUse`` makes the other end an input, output or resource of
  the process. A link between two ``Order`` interfaces (Successor -> Predecessor) orders
  two processes.
* models that only use the standard ``PPRConnector`` read by the arrow:
  product -> process is an input, process -> product an output, process - resource uses
  the resource, process -> process is an order.

Attributes: ``Duration`` (s) of a process is the time for one run; ``Quantity`` of a
product is its stock at the start. A product that no process makes and that has no
Quantity is unlimited (energy from the grid, information that is always there).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from amlbridge.amlt import Libraries, installed, parse_text, parse_xml
from amlbridge.amlt.xmlmodel import Document, Node
from amlbridge.diagnostics import Diagnostics

from . import NET_FORMAT, NET_VERSION

BASE = "AutomationMLBaseRoleClassLib/AutomationMLBaseRole/"
KINDS = {BASE + "Process": "process", BASE + "Product": "product", BASE + "Resource": "resource"}
FAMILIES = ("Energy", "Information")  # OpenPPR product roles that get their own family
IFACE_KINDS = ("ProcessInput", "ProcessOutput", "ResourceUse", "Order", "PPRConnector")
DEFAULT_DURATION = 1.0


@dataclass
class _El:
    node: Node
    id: str
    name: str
    path: str
    kind: str | None
    roles: list[str]          # class names, most specific first
    role: str                 # most specific class path
    classes: list = field(default_factory=list)


def load(path: Path, libs: Libraries | None = None) -> tuple[Document, Libraries]:
    path = Path(path)
    libs = libs or installed(path)
    if path.suffix.lower() == ".amlt":
        doc = parse_text(path.read_text(encoding="utf-8-sig"), libs)
    else:
        doc = parse_xml(path.read_bytes())
    libs = libs.copy()
    libs.add(doc)
    return doc, libs


def _attr(node: Node, name: str) -> str | None:
    for a in node.elements:
        if a.tag == "Attribute" and a.get("Name") == name:
            v = next((x.text for x in a.elements if x.tag == "Value"), None)
            if v is None:
                v = next((x.text for x in a.elements if x.tag == "DefaultValue"), None)
            return v.strip() if v is not None else None
    return None


def _number(s: str | None) -> float | None:
    try:
        return float(s) if s not in (None, "") else None
    except ValueError:
        return None


def _symbol(libs: Libraries, el_node: Node, classes) -> str | None:
    """A graphic attached to the element or its role class: an ExternalDataConnector
    interface whose refURI points at an .svg. This is the hook for building views from
    library graphics; nothing in the shipped libraries uses it yet."""
    candidates = [el_node] + [c.node for cls in classes for c in libs.chain(cls)]
    for owner in candidates:
        for i in owner.elements:
            if i.tag != "ExternalInterface":
                continue
            ref = i.get("RefBaseClassPath") or ""
            icls = libs.resolve(ref) if ref else None
            names = [c.path.rsplit("/", 1)[-1] for c in libs.chain(icls)] if icls else [ref.rsplit("/", 1)[-1]]
            if "ExternalDataConnector" in names:
                uri = _attr(i, "refURI")
                if uri and uri.lower().split("#")[0].endswith(".svg"):
                    return uri
    return None


def build(path: Path, libs: Libraries | None = None) -> dict:
    """The flow net of a model file (.aml or .amlt)."""
    doc, libs = load(path, libs)
    return build_doc(doc, libs, Path(path).name)


def build_doc(doc: Document, libs: Libraries, name: str = "") -> dict:
    diags = Diagnostics()
    els: dict[str, _El] = {}
    order: list[str] = []

    def visit(n: Node, prefix: str):
        for c in n.elements:
            if c.tag not in ("InternalElement", "InstanceHierarchy"):
                continue
            p = f"{prefix}/{c.get('Name')}" if prefix else (c.get("Name") or "")
            if c.tag == "InternalElement" and c.get("ID"):
                refs = [r.get("RefBaseRoleClassPath") for r in c.elements if r.tag == "RoleRequirements"]
                refs += [r.get("RefRoleClassPath") for r in c.elements if r.tag == "SupportedRoleClass"]
                classes = [x for x in (libs.resolve(r) for r in refs if r) if x]
                unit = c.get("RefBaseSystemUnitPath")
                ucls = libs.resolve(unit) if unit else None
                if ucls:
                    # roles a system unit class supports count too
                    for s in (e for k in libs.chain(ucls) for e in k.node.elements if e.tag == "SupportedRoleClass"):
                        r = libs.resolve(s.get("RefRoleClassPath") or "")
                        if r:
                            classes.append(r)
                kind, chain_names, role = None, [], ""
                for cls in classes:
                    chain = libs.chain(cls)
                    for k in chain:
                        if k.path in KINDS and kind is None:
                            kind = KINDS[k.path]
                            chain_names = [x.path.rsplit("/", 1)[-1] for x in chain]
                            role = cls.path
                el = _El(c, c.get("ID"), c.get("Name") or "", p, kind, chain_names, role, classes + ([ucls] if ucls else []))
                els[el.id] = el
                if kind:
                    order.append(el.id)
            visit(c, p)

    visit(doc.root, "")

    def iface_kind(el: _El, iname: str) -> tuple[str | None, Node | None]:
        node = next((i for i in el.node.elements if i.tag == "ExternalInterface" and i.get("Name") == iname), None)
        if node is None:
            node = libs.interfaces(el.classes).get(iname)
        if node is None:
            return None, None
        ref = node.get("RefBaseClassPath") or ""
        icls = libs.resolve(ref) if ref else None
        names = [c.path.rsplit("/", 1)[-1] for c in libs.chain(icls)] if icls else [ref.rsplit("/", 1)[-1]]
        return next((k for k in IFACE_KINDS if k in names), None), node

    procs = {i: {"inputs": [], "outputs": [], "resources": [], "after": []} for i in order if els[i].kind == "process"}

    def add(lst, x):
        if x not in lst:
            lst.append(x)

    def links(n: Node):
        for c in n.elements:
            if c.tag == "InternalLink":
                yield c
            yield from links(c)

    for ln in links(doc.root):
        ends = []
        for side in ("RefPartnerSideA", "RefPartnerSideB"):
            id_, _, iname = (ln.get(side) or "").partition(":")
            el = els.get(id_)
            ends.append((el, iname) + (iface_kind(el, iname) if el else (None, None)))
        (a, ai, ak, an), (b, bi, bk, bn) = ends
        if a is None or b is None or not a.kind or not b.kind:
            continue  # not a PPR link (wiring, signals, ...)
        lname = ln.get("Name") or ""
        # VDI 3682 interfaces on the process side say what the link means.
        handled = False
        for p, pk, o in ((a, ak, b), (b, bk, a)):
            if p.kind != "process" or pk not in ("ProcessInput", "ProcessOutput", "ResourceUse"):
                continue
            handled = True
            want = "resource" if pk == "ResourceUse" else "product"
            if o.kind != want:
                diags.warning("ppr-link-kind", f"link '{lname}': {p.name}.{ai if p is a else bi} expects a {want}, "
                              f"but {o.name} is a {o.kind}", ln_id(ln))
                break
            key = {"ProcessInput": "inputs", "ProcessOutput": "outputs", "ResourceUse": "resources"}[pk]
            add(procs[p.id][key], o.id)
            break
        if handled:
            continue
        if a.kind == "process" and b.kind == "process":
            if ak == "Order" and bk == "Order":
                da, db = (_attr(an, "Direction") or "").lower(), (_attr(bn, "Direction") or "").lower()
                first, second = (b, a) if (da == "in" or db == "out") else (a, b)
            else:
                first, second = a, b
            add(procs[second.id]["after"], first.id)
        elif a.kind == "product" and b.kind == "process":
            add(procs[b.id]["inputs"], a.id)
        elif a.kind == "process" and b.kind == "product":
            add(procs[a.id]["outputs"], b.id)
        elif "resource" in (a.kind, b.kind) and "process" in (a.kind, b.kind):
            p, r = (a, b) if a.kind == "process" else (b, a)
            add(procs[p.id]["resources"], r.id)
        # product - resource links (where a product is) do not change the flow

    def common(el: _El) -> dict:
        d = {"id": el.id, "name": el.name, "path": el.path, "role": el.role, "roles": el.roles}
        sym = _symbol(libs, el.node, el.classes)
        if sym:
            d["symbol"] = sym
        return d

    places, processes, resources = [], [], []
    made = {o for p in procs.values() for o in p["outputs"]}
    used = {i for p in procs.values() for i in p["inputs"]}
    for i in order:
        el = els[i]
        if el.kind == "product":
            q = _number(_attr(el.node, "Quantity"))
            if q is not None and q < 0:
                diags.warning("ppr-quantity", f"product '{el.name}' has a negative Quantity; using 0", i)
                q = 0
            fam = next((f.lower() for f in FAMILIES if f in el.roles), "product")
            if q is None and i not in made:
                initial = None  # unlimited source
            else:
                initial = int(q or 0)
            places.append(common(el) | {"family": fam, "initial": initial,
                                        "producedBy": [p for p in procs if i in procs[p]["outputs"]],
                                        "consumedBy": [p for p in procs if i in procs[p]["inputs"]]})
            if i not in made and i not in used:
                diags.info("ppr-unused", f"product '{el.name}' is not an input or output of any process", i)
        elif el.kind == "resource":
            resources.append(common(el) | {"capacity": 1})
        else:
            d = _number(_attr(el.node, "Duration"))
            if d is None:
                diags.warning("ppr-duration", f"process '{el.name}' has no Duration; the simulation uses "
                              f"{DEFAULT_DURATION:g} s", i)
                d = DEFAULT_DURATION
            pr = procs[i]
            if not pr["resources"]:
                diags.info("ppr-no-resource", f"process '{el.name}' uses no resource", i)
            if not pr["inputs"] and not pr["after"]:
                diags.warning("ppr-no-input", f"process '{el.name}' has no input and no predecessor, so it can run "
                              f"without limit", i)
            processes.append(common(el) | {"duration": d} | pr)

    processes = _dispatch_order(processes)
    res_used = {r for p in procs.values() for r in p["resources"]}
    for r in resources:
        if r["id"] not in res_used:
            diags.info("ppr-idle-resource", f"resource '{r['name']}' is not used by any process", r["id"])

    return {
        "format": NET_FORMAT,
        "version": NET_VERSION,
        "model": name,
        "places": places,
        "processes": processes,
        "resources": resources,
        "diagnostics": [d.to_dict() for d in diags],
    }


def _dispatch_order(processes: list[dict]) -> list[dict]:
    """Order in which the simulation tries processes: the ones closer to the end product
    first (pull, so work in progress does not pile up), then model order. The engines
    simply follow the list, which keeps the Python and JavaScript runs identical."""
    by_id = {p["id"]: p for p in processes}
    nxt = {p["id"]: set() for p in processes}
    for q in processes:
        for a in q["after"]:
            if a in nxt:
                nxt[a].add(q["id"])
        for p in processes:
            if set(p["outputs"]) & set(q["inputs"]):
                nxt[p["id"]].add(q["id"])
    depth: dict[str, int] = {}

    def down(i: str, stack: frozenset) -> int:
        if i in depth:
            return depth[i]
        d = 0
        for j in nxt[i]:
            if j not in stack:  # ignore cycles
                d = max(d, 1 + down(j, stack | {i}))
        depth[i] = d
        return d

    for i in by_id:
        down(i, frozenset())
    rank = {p["id"]: k for k, p in enumerate(processes)}
    return sorted(processes, key=lambda p: (depth[p["id"]], rank[p["id"]]))


def ln_id(ln: Node) -> str | None:
    return ln.get("ID")
