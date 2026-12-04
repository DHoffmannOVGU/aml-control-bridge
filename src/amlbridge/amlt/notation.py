"""AML text notation (AMLT 0.1): a readable, lossless text form of CAEX files.

    to_text(xml_bytes)  -> str     CAEX XML  -> AMLT
    to_xml(text)        -> bytes   AMLT      -> CAEX XML

Design rules
------------
* Every CAEX construct has a short form; anything else uses the generic form
  ``<Tag>(Key = "value") = "text" { ... }``, so no XML file is out of reach.
* IDs do not clutter the model. They are kept in an ``ids { ... }`` table at the
  end of the file, keyed by element path (like a lock file). An element whose path
  is not unique keeps its ID inline (``id "..."``). Renames and moves keep IDs:
  see ``amlbridge.amlt.ids``. An ID problem (an entry without element, an ID used
  twice) is an error, never silently a new ID.
* InternalLinks name their ends by path (``Sorter.PartPresent``) instead of
  ``uuid:Name``. The shortest unique path is printed.
* Long external library names get an alias (``using ... as apcIf``).
* ``xs:string`` is the default attribute type; ``: untyped`` means no
  AttributeDataType.
* Multi-line values (ST code) are written as ``\"\"\"`` text blocks.

The reverse direction gives InternalElements without an ID a deterministic UUID
(version 5, from the file name and the element path), so new elements can be
written without inventing IDs.
"""

from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass

from .expand import View
from .xmlmodel import Comment, Document, Node

VERSION = "0.1"

# ---------------------------------------------------------------- vocabulary

# CAEX tag -> (keyword, reference attribute, canonical attribute order)
NAMED = {
    "InstanceHierarchy": ("instances", None, ["Name", "ID"]),
    "InternalElement": ("element", "RefBaseSystemUnitPath", ["Name", "ID", "RefBaseSystemUnitPath"]),
    "ExternalInterface": ("interface", "RefBaseClassPath", ["Name", "RefBaseClassPath", "ID"]),
    "SystemUnitClassLib": ("unitclasslib", None, ["Name", "ID"]),
    "SystemUnitClass": ("unitclass", "RefBaseClassPath", ["Name", "ID", "RefBaseClassPath"]),
    "RoleClassLib": ("roleclasslib", None, ["Name", "ID"]),
    "RoleClass": ("roleclass", "RefBaseClassPath", ["Name", "ID", "RefBaseClassPath"]),
    "InterfaceClassLib": ("interfaceclasslib", None, ["Name", "ID"]),
    "InterfaceClass": ("interfaceclass", "RefBaseClassPath", ["Name", "ID", "RefBaseClassPath"]),
    "AttributeTypeLib": ("attributetypelib", None, ["Name", "ID"]),
}
KW_TO_TAG = {v[0]: k for k, v in NAMED.items()}
PATHREF = {"RoleRequirements": ("role", "RefBaseRoleClassPath"),
           "SupportedRoleClass": ("supports", "RefRoleClassPath")}
KW_PATHREF = {v[0]: (k, v[1]) for k, v in PATHREF.items()}
LINK_ORDER = ["Name", "RefPartnerSideA", "RefPartnerSideB"]
ATTR_ORDER = ["Name", "AttributeDataType", "Unit"]
ROOT_ORDER = ["FileName", "SchemaVersion"]

KEYWORDS = set(KW_TO_TAG) | set(KW_PATHREF) | {
    "caex", "file", "using", "interfaces", "from", "import", "roles", "units", "none", "installed", "as", "link", "doc", "version", "id", "ids", "unit", "default",
    "automationml", "writer", "recommendations", "untyped", "true", "false", "require"}

# Short aliases for well-known libraries (used only when the library is referenced
# but not defined in the file).
KNOWN_ALIASES = {
    "AutomationMLBaseRoleClassLib": "amlRole",
    "AutomationMLInterfaceClassLib": "amlIf",
    "AutomationMLBaseAttributeTypeLib": "amlAttr",
    "AutomationMLBaseInterfaceClassLib": "amlIf",
    "AutomationProjectConfigurationRoleClassLib": "apcRole",
    "AutomationProjectConfigurationInterfaceClassLib": "apcIf",
    "AutomationProjectConfigurationEthernetRoleClassLib": "apcEth",
    "AutomationProjectConfigurationProfinetRoleClassLib": "apcPn",
    "CommunicationInterfaceClassLib": "commIf",
    "APCBridgeExtRoleClassLib": "extRole",
    "APCBridgeExtInterfaceClassLib": "extIf",
}

IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")
NUMBER = re.compile(r"-?\d+(\.\d+)?([eE][+-]?\d+)?\Z")
TYPENAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")


PLURAL = {"role": "roles", "unit": "units", "interface": "interfaces"}
STDLIB = object()  # default for "libraries": the pre-installed standard libraries


def _libraries(libraries):
    if libraries is STDLIB:
        from .libs import stdlib

        return stdlib()
    return libraries


class AmltError(ValueError):
    def __init__(self, line: int, col: int, msg: str, file=None):
        super().__init__(f"{line}:{col}: {msg}")
        self.line, self.col, self.msg = line, col, msg
        self.file = file  # the part file the error is in; None: the file that was read


def _read_file(path) -> str:
    from pathlib import Path

    return Path(path).read_bytes().decode("utf-8-sig")


# --------------------------------------------------------------- shared index

@dataclass
class Entry:
    node: Node
    segs: tuple[str, ...]       # container path, e.g. ("APC Instance Hierarchy", "SortingStation", "PN_1")
    ifaces: tuple[str, ...] = ()  # interface chain below the container

    @property
    def is_container(self) -> bool:
        return not self.ifaces


def index(root: Node) -> list[Entry]:
    """All named containers and interfaces with their paths, in document order."""
    out: list[Entry] = []

    def walk(n: Node, segs: tuple[str, ...], ifaces: tuple[str, ...]):
        for c in n.elements:
            name = c.get("Name")
            if name is None:
                continue
            if c.tag == "ExternalInterface":
                e = Entry(c, segs, ifaces + (name,))
                out.append(e)
                walk(c, segs, e.ifaces)
            elif c.tag in NAMED and not ifaces:
                e = Entry(c, segs + (name,))
                out.append(e)
                walk(c, e.segs, ())

    walk(root, (), ())
    return out


def fmt_seg(s: str) -> str:
    return s if IDENT.match(s) and s not in KEYWORDS else json.dumps(s, ensure_ascii=False)


def fmt_key(segs, ifaces=()) -> str:
    return "/".join(fmt_seg(s) for s in segs) + "".join("." + fmt_seg(i) for i in ifaces)


def _ends_with(segs, tail) -> bool:
    return len(tail) <= len(segs) and tuple(segs[len(segs) - len(tail):]) == tuple(tail)


def find_containers(entries: list[Entry], tail) -> list[Entry]:
    return [e for e in entries if e.is_container and _ends_with(e.segs, tail)]


def scoped(hits: list[Entry], scope) -> list[Entry]:
    """The hits inside the element a link is written in (a link end is looked up there first)."""
    if not scope:
        return []
    return [h for h in hits if h.segs[:len(scope)] == scope]


def auto_id(file_name: str, key: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"amlt:{file_name}:{key}"))


# ------------------------------------------------------------------- printer

class _Printer:
    def __init__(self, doc: Document, libraries=None, layout=None, entry: str = "model.amlt"):
        self.doc = doc
        self.layout = layout or {}     # container key -> part file, as written in the including file
        self.cur_file = entry          # the file being printed, relative to the entry's folder
        self.parts_out: dict[str, tuple[list[str], str]] = {}  # part file -> (body lines, including file)
        self.used: dict[str, set] = {}  # file -> type keywords and aliases its text uses
        self.part_owner: dict[str, int] = {}
        self.libraries = libraries
        self.out: list[str] = []
        self.in_attribute = 0          # > 0 while the nested attributes of an attribute are printed
        self.entries = index(doc.root)
        counts: dict[str, int] = {}
        for e in self.entries:
            k = fmt_key(e.segs, e.ifaces)
            counts[k] = counts.get(k, 0) + 1
        self.key_of = {id(e.node): fmt_key(e.segs, e.ifaces) for e in self.entries}
        self.inline_ids = {id(e.node) for e in self.entries if counts[self.key_of[id(e.node)]] > 1}
        self.by_id = {}
        for e in self.entries:
            if e.is_container and e.node.get("ID"):
                self.by_id.setdefault(e.node.get("ID"), []).append(e)
        self.aliases: dict[str, str] = {}
        self.types = self._choose_types()          # class path -> (kind, name)
        self.type_names = {nm for _, nm in self.types.values()}
        # Types that an installed library provides are imported by name alone.
        self.simple = {p: p.split("/")[0] for p, (kind, name) in self.types.items() if self._installed(p, kind, name)}
        self.aliases = self._choose_aliases()
        from .expand import class_index

        self.classes = class_index(doc.root)
        self.link_scope: dict[int, tuple] = {}
        seg_of = {id(e.node): e.segs for e in self.entries if e.is_container}

        def scopes(n: Node, cur):
            for c in n.elements:
                if c.tag == "InternalLink":
                    self.link_scope[id(c)] = cur
                scopes(c, seg_of.get(id(c), cur) if c.tag != "ExternalInterface" else cur)

        scopes(doc.root, None)

    # -- typed keywords
    def _choose_types(self) -> dict[str, tuple[str, str]]:
        uses: dict[tuple[str, str], int] = {}
        for n in _iter(self.doc.root):
            if n.tag == "InternalElement":
                if n.get("RefBaseSystemUnitPath"):
                    k = ("units", n.get("RefBaseSystemUnitPath"))
                    uses[k] = uses.get(k, 0) + 1
                rr = _head_role(n)
                if rr is not None:
                    k = ("roles", rr.get("RefBaseRoleClassPath"))
                    uses[k] = uses.get(k, 0) + 1
            elif n.tag == "ExternalInterface" and n.get("RefBaseClassPath"):
                k = ("interfaces", n.get("RefBaseClassPath"))
                uses[k] = uses.get(k, 0) + 1
        taken = set(KEYWORDS)
        out: dict[str, tuple[str, str]] = {}
        for (kind, path), _n in sorted(uses.items(), key=lambda x: (-x[1], x[0])):
            segs = path.split("/")
            name = segs[-1]
            if len(segs) < 2 or any(not x for x in segs) or not IDENT.match(name) or name in taken or path in out:
                continue
            taken.add(name)
            out[path] = (kind, name)
        return out

    def _installed(self, path: str, kind: str, name: str) -> bool:
        if self.libraries is None:
            return False
        lib = path.split("/")[0]
        own = {c.get("Name") for c in self.doc.root.elements}
        if lib in own or lib not in self.libraries.libs:
            return False
        hits = self.libraries.find(lib, name)
        return len(hits) == 1 and hits[0].path == path and PLURAL[hits[0].kind] == kind

    def seg(self, s: str) -> str:
        """A name in statement position; quoted when it would read as a type keyword."""
        return json.dumps(s, ensure_ascii=False) if s in self.type_names else fmt_seg(s)

    # -- aliases
    def _all_paths(self):
        for n in _iter(self.doc.root):
            ref = None
            if n.tag in NAMED:
                ref = NAMED[n.tag][1]
            elif n.tag in PATHREF:
                ref = PATHREF[n.tag][1]
            if ref and n.get(ref) is not None:
                yield n.get(ref)

    def _choose_aliases(self) -> dict[str, str]:
        firsts: dict[str, int] = {}
        for p in self._all_paths():
            if p in self.simple:
                continue  # written as a bare type name, needs no alias
            f = p.split("/")[0]
            firsts[f] = firsts.get(f, 0) + 1
        taken = set(firsts) | KEYWORDS | self.type_names
        aliases = {}
        for lib, n in sorted(firsts.items()):
            if n < 2 or not IDENT.match(lib) or not (
                    lib in KNOWN_ALIASES or lib.endswith("ClassLib") or len(lib) >= 30):
                continue
            base = KNOWN_ALIASES.get(lib) or "".join(w[0] for w in re.findall(r"[A-Z][a-z]*|[a-z]+|\d+", lib)).lower()
            a, i = base, 2
            while a in taken:
                a, i = f"{base}{i}", i + 1
            taken.add(a)
            aliases[lib] = a
        return aliases

    def mark(self, name: str) -> str:
        self.used.setdefault(self.cur_file, set()).add(name)
        return name

    def path(self, p: str, short: bool = True) -> str:
        if short and p in self.types:
            return self.mark(self.types[p][1])
        segs = p.split("/")
        if not p or any(s == "" for s in segs) or (len(segs) == 1 and p in self.type_names):
            return json.dumps(p, ensure_ascii=False)
        first = segs[0]
        if first in self.aliases:
            head = self.mark(self.aliases[first])
        elif first in self.aliases.values():
            head = json.dumps(first, ensure_ascii=False)
        else:
            head = fmt_seg(first)
        return "/".join([head] + [fmt_seg(s) for s in segs[1:]])

    def ref(self, r: str, scope=None) -> str:
        """InternalLink end 'ID:Interface' -> shortest path that finds it (inside the element the
        link is written in first, then in the whole model)."""
        if ":" in r:
            id_, iface = r.split(":", 1)
            hits = self.by_id.get(id_, [])
            if len(hits) == 1:
                e = hits[0]
                for k in range(1, len(e.segs) + 1):
                    found = find_containers(self.entries, e.segs[-k:])
                    inside = scoped(found, scope)
                    if (inside or found) == [e]:
                        return fmt_key(e.segs[-k:], (iface,))
        return json.dumps(r, ensure_ascii=False)

    # -- output helpers
    def emit(self, depth: int, s: str):
        self.out.append("  " * depth + s)

    @staticmethod
    def extras(n: Node, used) -> str:
        rest = [(k, v) for k, v in n.attrs if k not in used]
        if not rest:
            return ""
        kv = ", ".join(f"{k if re.match(r'[A-Za-z_][A-Za-z0-9_.:-]*$', k) else json.dumps(k)} = {json.dumps(v, ensure_ascii=False)}"
                       for k, v in rest)
        return f" ({kv})"

    def value(self, text: str | None, depth: int) -> str:
        t = text or ""
        if NUMBER.match(t) or t in ("true", "false"):
            return t
        if _block_ok(t):
            ind = "  " * (depth + 1)
            lines = t.split("\n")
            if t.endswith("\n"):
                body = "\n".join(ind + l if l else "" for l in lines[:-1])
                return '"""\n' + body + "\n" + ind + '"""'
            body = "\n".join(ind + l if l else "" for l in lines)
            return '"""\n' + body + '"""'
        return json.dumps(t, ensure_ascii=False)

    # -- document
    def run(self) -> str:
        d, r = self.doc, self.doc.root
        try:
            from .calc import evaluate

            evaluate(r, write=False)  # marks formulas whose stored value is what they give
        except Exception:  # a model the calculator cannot follow is still printed (without formulas)
            pass
        for c in d.prolog:
            self.comment(c, 0)
        if r.tag != "CAEXFile":
            raise ValueError(f"root element is <{r.tag}>, expected <CAEXFile>")
        head = f"caex {self.value(r.get('SchemaVersion'), 0)}" if r.get("SchemaVersion") is not None else "caex"
        if r.get("FileName") is not None:
            head += f" file {json.dumps(r.get('FileName'), ensure_ascii=False)}"
        self.emit(0, head + self.extras(r, ROOT_ORDER))
        mark = len(self.out)
        self.block_items(r.children, 0, generic=False, root=True)
        body = self.out[mark:]
        del self.out[mark:]
        self.out += self.header(self.cur_file) + body
        table = [(self.key_of[id(e.node)], e.node.get("ID")) for e in self.entries
                 if e.node.get("ID") is not None and id(e.node) not in self.inline_ids]
        if table:
            self.out.append("")
            self.emit(0, "// Element IDs, keyed by path. Kept here so the model above stays readable.")
            self.emit(0, "ids {")
            for k, v in table:
                self.emit(1, f"{k} = {json.dumps(v)}")
            self.emit(0, "}")
        for c in d.epilog:
            self.comment(c, 0)
        return "\n".join(self.out) + "\n"

    def header(self, file: str) -> list[str]:
        """The using and from lines a file needs. Without part files: all of them, as before;
        with part files, each file imports what it uses."""
        aliases, types = self.aliases, self.types
        used = set(self.used.get(file, ()))
        if self.layout:
            types = {p: v for p, v in types.items() if v[1] in used}
        groups: dict[tuple[str, str], list[str]] = {}
        for path, (kind, name) in types.items():
            if path in self.simple:
                groups.setdefault((self.simple[path], ""), []).append(name)
            else:
                groups.setdefault((path.rsplit("/", 1)[0], kind + " "), []).append(name)
        froms = [f"from {self.path(parent, short=False)} import {kind}{', '.join(sorted(names))}"
                 for (parent, kind), names in sorted(groups.items(), key=lambda g: (g[0][1] != "", g[0]))]
        if self.layout:
            used |= {self.aliases[p.split("/")[0]] for p in types
                     if p not in self.simple and p.split("/")[0] in self.aliases}
            aliases = {lib: a for lib, a in aliases.items() if a in used}
        out = []
        if aliases:
            out.append("")
            w = max(len(k) for k in aliases)
            out += [f"using {lib.ljust(w)} as {a}" for lib, a in sorted(aliases.items(), key=lambda x: x[1])]
        if froms:
            out.append("")
            out += froms
        return out

    def part_files(self) -> dict[str, str]:
        """The text of each part file (after run())."""
        import posixpath

        out = {}
        for rel, (body, includer) in self.parts_out.items():
            back = posixpath.relpath(includer, posixpath.dirname(rel) or ".")
            lines = [f"part of {json.dumps(back, ensure_ascii=False)}"] + self.header(rel)
            out[rel] = "\n".join(lines + ([""] if body else []) + body) + "\n"
        return out

    def comment(self, c: Comment, depth: int):
        t = c.text
        if "\n" not in t and t.startswith(" ") and t.endswith(" ") and len(t) >= 2:
            self.emit(depth, "//" + t[:-1])
        else:
            if "*/" in t:
                raise ValueError("XML comment contains '*/'")
            self.emit(depth, "/*" + t + "*/")

    def block_items(self, items, depth, generic, root=False):
        prev_big = False
        items = list(items)
        groups, k = [], 0
        while k < len(items):
            sig = None if generic else _table_sig(items[k], self)
            j = k + 1
            if sig is not None:
                while j < len(items) and _table_sig(items[j], self) == sig:
                    j += 1
            if sig is not None and j - k >= 3:
                groups.append(("table", items[k:j], sig))
            else:
                j = k + 1
                groups.append(("one", items[k], None))
            k = j
        for i, (kind, c, sig) in enumerate(groups):
            if kind == "table":
                if i and depth <= 2:
                    self.out.append("")
                self.table(c, sig, depth)
                prev_big = True
                continue
            big = isinstance(c, Node) and (c.tag in NAMED and c.tag != "ExternalInterface" or c.tag == "AdditionalInformation" and root)
            if i and (big or prev_big) and depth <= 2 or (root and i == 0):
                self.out.append("")
            prev_big = big
            if isinstance(c, Comment):
                self.comment(c, depth)
            else:
                self.node(c, depth, generic)

    def table(self, rows, sig, depth):
        ref, cols = sig
        if ref in self.types:
            head = self.mark(self.types[ref][1])
        else:
            head = "interfaces" + (f" : {self.path(ref)}" if ref is not None else "")
        head += " [" + ", ".join(fmt_seg(nm) + _fmt_type(dt) for nm, dt in cols) + "] {"
        self.emit(depth, head)
        cells = [[fmt_seg(r.get("Name"))] + [self.value_inline(a.children[0].text) for a in r.children] for r in rows]
        widths = [max(len(row[i]) for row in cells) for i in range(len(cells[0]))]
        for row in cells:
            self.emit(depth + 1, "  ".join(c.ljust(w) for c, w in zip(row, widths)).rstrip())
        self.emit(depth, "}")

    def value_inline(self, text):
        t = text or ""
        return t if NUMBER.match(t) or t in ("true", "false") else json.dumps(t, ensure_ascii=False)

    def block(self, head: str, items, depth: int, generic: bool):
        if not items:
            self.emit(depth, head)
            return
        if len(items) == 1 and isinstance(items[0], Node):
            mark = len(self.out)
            self.node(items[0], 0, generic)
            if len(self.out) == mark + 1:
                one = self.out.pop()
                line = f"{head} {{ {one} }}"
                if len(("  " * depth + line).split("\n")[-1]) <= 100 and '"""' not in one:
                    self.emit(depth, line)
                    return
            else:
                del self.out[mark:]
        self.emit(depth, head + " {")
        self.block_items(items, depth + 1, generic)
        self.emit(depth, "}")

    def node(self, n: Node, depth: int, generic: bool):
        t = n.tag
        if t in NAMED and n.get("Name") is not None:
            kw, refattr, _ = NAMED[t]
            used = {"Name"}
            children = n.children
            if t == "InternalElement" and n.get("RefBaseSystemUnitPath") in self.types:
                kw = self.types[n.get("RefBaseSystemUnitPath")][1]
                used.add(refattr)
            elif t == "InternalElement" and _head_role(n) is not None \
                    and _head_role(n).get("RefBaseRoleClassPath") in self.types:
                rr = _head_role(n)
                kw = self.types[rr.get("RefBaseRoleClassPath")][1]
                children = [c for c in children if c is not rr]
            elif t == "ExternalInterface" and n.get(refattr) in self.types:
                kw = self.types[n.get(refattr)][1]
                used.add(refattr)
            if kw in self.type_names:
                self.mark(kw)
            head = f"{kw} {fmt_seg(n.get('Name'))}"
            if refattr and refattr not in used and n.get(refattr) is not None:
                head += f" : {self.path(n.get(refattr))}"
                used.add(refattr)
            if n.get("ID") is not None:
                used.add("ID")
                if id(n) in self.inline_ids or id(n) not in self.key_of:
                    head += f" id {json.dumps(n.get('ID'))}"
            elif t == "InternalElement":
                head += " id none"  # keeps an (invalid) ID-less element ID-less
            cls = self.classes.get(n.get("RefBaseSystemUnitPath") or "") if t == "InternalElement" else None
            if cls is not None and not isinstance(n, View):
                from .expand import check_diff, diff

                body = diff(cls.children, n.children)
                if body is not None and check_diff(cls.children, n.children, body):
                    children = self._views(body)
                else:
                    head += " exact"
            head += self.extras(n, used)
            if n.text:
                head += f" = {self.value(n.text, depth)}"
            literal = self.layout.get(self.key_of.get(id(n))) if t != "ExternalInterface" else None
            if literal is not None:
                return self.part(n, head, literal, children, depth)
            return self.block(head, children, depth, False)
        if t in PATHREF and n.get(PATHREF[t][1]) is not None and n.text is None:
            kw, refattr = PATHREF[t]
            head = f"{kw} {self.path(n.get(refattr))}" + self.extras(n, {refattr})
            return self.block(head, n.children, depth, False)
        if t == "InternalLink" and n.get("Name") is not None and n.get("RefPartnerSideA") is not None \
                and n.get("RefPartnerSideB") is not None and not n.children and n.text is None:
            sc = self.link_scope.get(id(n))
            head = (f"link {self.ref(n.get('RefPartnerSideA'), sc)} -> {self.ref(n.get('RefPartnerSideB'), sc)} "
                    f"{json.dumps(n.get('Name'), ensure_ascii=False)}" + self.extras(n, set(LINK_ORDER)))
            return self.emit(depth, head)
        if t in ("Description", "Version") and not n.attrs and not n.children and n.text is not None:
            kw = "doc" if t == "Description" else "version"
            return self.emit(depth, f"{kw} {self.value(n.text, depth)}")
        if t == "Attribute" and not generic and n.get("Name") is not None and n.text is None:
            return self.attribute(n, depth)
        if t == "Constraint" and not generic:
            from .calc import requirement_of

            text = requirement_of(n)
            if text is not None:
                name = n.get("Name")
                return self.emit(depth, f"require {text}" + (
                    f" {json.dumps(name, ensure_ascii=False)}" if name != text else ""))
        if t == "AdditionalInformation" and n.text is None:
            if n.attrs == [("AutomationMLVersion", n.get("AutomationMLVersion"))] and not n.children:
                return self.emit(depth, f"automationml {self.value(n.get('AutomationMLVersion'), depth)}")
            ch = n.children
            if not n.attrs and len(ch) == 1 and isinstance(ch[0], Node) and ch[0].tag == "WriterHeader" \
                    and not ch[0].attrs and ch[0].text is None and all(_leaf(x) for x in ch[0].children):
                return self.block("writer", ch[0].children, depth, True)
            if n.attrs == [("DocumentVersions", "Recommendations")] and ch and all(
                    isinstance(x, Node) and x.tag == "Document" and not x.children and x.text is None
                    and [k for k, _ in x.attrs] == ["DocumentIdentifier", "Version"] for x in ch):
                self.emit(depth, "recommendations {")
                for x in ch:
                    self.emit(depth + 1, f"{json.dumps(x.get('DocumentIdentifier'), ensure_ascii=False)} = "
                                         f"{json.dumps(x.get('Version'), ensure_ascii=False)}")
                return self.emit(depth, "}")
        # generic
        if generic and _leaf(n) and IDENT.match(t) and t not in KEYWORDS:
            return self.emit(depth, f"{t} = {self.value(n.text, depth)}")
        head = f"<{t}>" + self.extras(n, set())
        if n.text is not None:
            head += f" = {self.value(n.text, depth)}"
        self.block(head, n.children, depth, True)

    def _views(self, items):
        for v in items:
            if isinstance(v, View):
                k = self.key_of.get(id(v.real))
                if k is not None:
                    self.key_of[id(v)] = k
                if id(v.real) in self.inline_ids:
                    self.inline_ids.add(id(v))
                self._views(v.children)
        return items

    def part(self, n: Node, head: str, literal: str, children, depth: int):
        import posixpath

        rel = posixpath.normpath(posixpath.join(posixpath.dirname(self.cur_file), literal))
        owner = self.part_owner.setdefault(rel, id(n))  # block() may print a node twice to try one line
        if owner != id(n) or rel == self.cur_file:
            raise ValueError(f"the layout puts two bodies into {rel}")
        saved = self.out, self.cur_file
        self.out, self.cur_file = [], rel
        self.parts_out[rel] = (self.out, saved[1])  # the order of files is the order of their heads
        self.block_items(children, 0, False)
        self.out, self.cur_file = saved
        self.emit(depth, f"{head} from {json.dumps(literal, ensure_ascii=False)}")

    def attribute(self, n: Node, depth: int):
        if getattr(n, "value_only", False):
            return self.emit(depth, f"{self.seg(n.get('Name'))} = {self.value(n.children[0].text, depth)}")
        used = {"Name"}
        head = self.seg(n.get("Name"))
        bare = n.attrs == [("Name", n.get("Name")), ("AttributeDataType", "xs:string")] and not n.children
        # A declaration without a value shows its type, so it cannot be read as "<type> <name>".
        head += ": string" if bare else _fmt_type(n.get("AttributeDataType"))
        used.add("AttributeDataType")
        ch = list(n.children)
        i = 0
        while i < len(ch) and (isinstance(ch[i], Comment) or ch[i].tag == "Description"):
            i += 1
        dflt = val = None
        if i < len(ch) and _simple(ch[i], "DefaultValue"):
            dflt = ch.pop(i)
        if i < len(ch) and _simple(ch[i], "Value"):
            val = ch.pop(i)
        formula = _printable_formula(n, ch, val)
        if formula is not None:
            ch = [c for c in ch if c is not formula[0]]
            head += f" = {formula[1]}"
        elif val is not None:
            head += f" = {self.value(val.text, depth)}"
        if dflt is not None:
            head += f" default {self.value(dflt.text, depth)}"
        if n.get("Unit") is not None:
            used.add("Unit")
            head += f" unit {json.dumps(n.get('Unit'), ensure_ascii=False)}"
        head += self.extras(n, used)
        after = _element_requires(n, ch) if not self.in_attribute else []
        ch = [c for c in ch if not any(c is r for r in after)]
        self.in_attribute += 1
        try:
            self.block(head, ch, depth, False)
        finally:
            self.in_attribute -= 1
        for r in after:
            self.node(r, depth, False)


def _fmt_type(dt: str | None) -> str:
    if dt is None:
        return ": untyped"
    if dt == "xs:string":
        return ""
    if dt.startswith("xs:") and TYPENAME.match(dt[3:]) and dt[3:] not in KEYWORDS:
        return f": {dt[3:]}"
    return f": {json.dumps(dt, ensure_ascii=False)}"


def _printable_formula(n: Node, ch: list, val):
    """(Formula node, text) when an attribute can be written 'Name = <formula>': its Formula
    nested attribute is last, parses, is not a plain value, and the stored Value (if any)
    is what the formula gives. Else None, and the Formula prints as a nested attribute."""
    from .calc import CalcError, formula_of, is_literal, parse

    f = formula_of(n)
    if f is None or not getattr(n, "formula_fresh", False) or not ch or ch[-1] is not f:
        return None
    if any(isinstance(c, Node) and c.tag == "Value" for c in ch):
        return None  # a Value somewhere else than its usual place
    text = f.children[0].text
    if "\n" in text or text != text.strip():
        return None
    try:
        if is_literal(parse(text)):
            return None
    except CalcError:
        return None
    return f, text


def _element_requires(n: Node, ch: list) -> list:
    """Requirements written next to the attribute (at element level) instead of in its block:
    the Constraints right before its nested attributes whose first name is the attribute."""
    from .calc import first_name, requirement_of

    k = len(ch)
    while k and isinstance(ch[k - 1], Node) and ch[k - 1].tag == "Attribute":
        k -= 1
    out = []
    j = k
    while j and isinstance(ch[j - 1], Node) and ch[j - 1].tag == "Constraint":
        c = ch[j - 1]
        text = requirement_of(c)
        if text is None or first_name(text) != n.get("Name"):
            break
        out.insert(0, c)
        j -= 1
    if any(isinstance(c, Comment) for c in ch[j:]):
        return []
    return out


def _role_slot(children) -> int:
    """Where the RoleRequirements of a typed element goes: before the first MappingObject, else last."""
    for i, c in enumerate(children):
        if isinstance(c, Node) and c.tag == "MappingObject":
            return i
    return len(children)


def _head_role(n: Node):
    """The RoleRequirements that can become the element's type keyword, else None."""
    rrs = [c for c in n.children if isinstance(c, Node) and c.tag == "RoleRequirements"]
    if len(rrs) != 1:
        return None
    rr = rrs[0]
    if rr.children or rr.text is not None or [k for k, _ in rr.attrs] != ["RefBaseRoleClassPath"]:
        return None
    rest = [c for c in n.children if c is not rr]
    return rr if n.children.index(rr) == _role_slot(rest) else None


def _table_sig(n, printer):
    """Signature of an interface that fits a table row, else None."""
    if not isinstance(n, Node) or n.tag != "ExternalInterface" or n.text is not None or n.get("Name") is None:
        return None
    if any(k not in ("Name", "RefBaseClassPath", "ID") for k, _ in n.attrs) or id(n) in printer.inline_ids \
            or (n.get("ID") is not None and id(n) not in printer.key_of):
        return None
    cols = []
    for a in n.children:
        if not (isinstance(a, Node) and a.tag == "Attribute" and a.text is None and a.get("Name") is not None
                and all(k in ("Name", "AttributeDataType") for k, _ in a.attrs)
                and len(a.children) == 1 and _simple(a.children[0], "Value")
                and "\n" not in (a.children[0].text or "")):
            return None
        cols.append((a.get("Name"), a.get("AttributeDataType")))
    if not cols:
        return None
    return (n.get("RefBaseClassPath"), tuple(cols))


def _iter(n: Node):
    yield n
    for c in n.elements:
        yield from _iter(c)


def _leaf(n) -> bool:
    return isinstance(n, Node) and not n.attrs and not n.children and n.text is not None


def _simple(n, tag) -> bool:
    return isinstance(n, Node) and n.tag == tag and not n.attrs and not n.children


def _block_ok(t: str) -> bool:
    if "\n" not in t or '"""' in t or "\r" in t:
        return False
    lines = t.split("\n")
    if any(l != l.rstrip() for l in lines):
        return False  # trailing or whitespace-only lines would not survive editors
    if not t.endswith("\n") and not any(l and not l[0].isspace() for l in lines):
        return False
    return True


def to_text(xml: bytes | str, libraries=STDLIB) -> str:
    from .xmlmodel import parse
    return _Printer(parse(xml), _libraries(libraries)).run()


# ------------------------------------------------------------------- lexer

@dataclass
class Tok:
    kind: str   # ident str tstr num punct tag lcomment bcomment eof
    val: str
    line: int
    col: int
    quoted: bool = False
    pos: int = -1   # offset of the first character in the source
    end: int = -1   # offset after the last character


_PUNCT = ["->", "**", "<=", ">=", "==", "!=", "{", "}", "(", ")", "[", "]", ":", "=", ",", "/", ".", ";",
          "+", "-", "*", "%", "^", "<", ">"]  # the operators are for formulas (see calc.py)


def lex(src: str) -> list[Tok]:
    toks: list[Tok] = []
    i, line, ls = 0, 1, 0
    n = len(src)
    placed, start = 0, 0
    while i < n:
        if len(toks) > placed:  # the previous step produced a token: record where it is
            toks[-1].pos, toks[-1].end = start, i
            placed = len(toks)
        start = i
        ch = src[i]
        col = i - ls + 1
        if ch == "\n":
            line, ls, i = line + 1, i + 1, i + 1
            continue
        if ch in " \t\r":
            i += 1
            continue
        if src.startswith("//", i):
            j = src.find("\n", i)
            j = n if j < 0 else j
            toks.append(Tok("lcomment", src[i + 2:j], line, col))
            i = j
            continue
        if src.startswith("/*", i):
            j = src.find("*/", i + 2)
            if j < 0:
                raise AmltError(line, col, "unterminated /* comment")
            body = src[i + 2:j]
            toks.append(Tok("bcomment", body, line, col))
            line += body.count("\n")
            if "\n" in body:
                ls = i + 2 + body.rfind("\n") + 1
            i = j + 2
            continue
        if src.startswith('"""', i):
            val, i2 = _lex_block(src, i, line, col)
            toks.append(Tok("tstr", val, line, col, True))
            seg = src[i:i2]
            line += seg.count("\n")
            ls = i + seg.rfind("\n") + 1
            i = i2
            continue
        if ch == '"':
            j = i + 1
            while j < n and src[j] != '"':
                if src[j] == "\\":
                    j += 1
                if j < n and src[j] == "\n":
                    raise AmltError(line, col, "line break in string (use a \"\"\" text block)")
                j += 1
            if j >= n:
                raise AmltError(line, col, "unterminated string")
            try:
                val = json.loads(src[i:j + 1])
            except json.JSONDecodeError as e:
                raise AmltError(line, col, f"bad string escape: {e.msg}") from None
            toks.append(Tok("str", val, line, col, True))
            i = j + 1
            continue
        m = re.compile(r"-?\d+(\.\d+)?([eE][+-]?\d+)?").match(src, i)
        if m and (ch.isdigit() or (ch == "-" and not src.startswith("->", i))):
            toks.append(Tok("num", m.group(0), line, col))
            i = m.end()
            continue
        m = re.compile(r"[A-Za-z_][A-Za-z0-9_]*").match(src, i)
        if m:
            toks.append(Tok("ident", m.group(0), line, col))
            i = m.end()
            continue
        m = re.compile(r"<([A-Za-z_][A-Za-z0-9_.:\-]*)>").match(src, i)
        if m:
            toks.append(Tok("tag", m.group(1), line, col))
            i = m.end()
            continue
        for p in _PUNCT:
            if src.startswith(p, i):
                toks.append(Tok("punct", p, line, col))
                i += len(p)
                break
        else:
            raise AmltError(line, col, f"unexpected character {ch!r}")
    if len(toks) > placed:
        toks[-1].pos, toks[-1].end = start, i
    toks.append(Tok("eof", "", line, i - ls + 1, False, i, i))
    return toks


def _lex_block(src: str, i: int, line: int, col: int):
    j = src.find("\n", i + 3)
    if j < 0 or src[i + 3:j].strip():
        raise AmltError(line, col, 'a """ text block must start on the next line')
    pos = j + 1
    lines: list[str] = []
    while True:
        k = src.find("\n", pos)
        raw = src[pos:] if k < 0 else src[pos:k]
        q = raw.find('"""')
        if q >= 0:
            before = raw[:q]
            end = pos + q + 3
            if before.strip() == "":
                closing_indent = len(before)
                own_line = True
            else:
                lines.append(before)
                own_line = False
            break
        lines.append(raw)
        if k < 0:
            raise AmltError(line, col, 'unterminated """ text block')
        pos = k + 1
    widths = [len(l) - len(l.lstrip()) for l in lines if l.strip()]
    if own_line:
        widths.append(closing_indent)
    m = min(widths) if widths else 0
    body = [l[m:] if l.strip() else "" for l in lines]
    text = "\n".join(body) + ("\n" if own_line and lines else "")
    return text, end


# ------------------------------------------------------------------- parser

@dataclass
class _Pending:
    node: Node
    attr: str
    tail: tuple
    iface: str
    tok: Tok
    span: tuple = (-1, -1)      # where the end is written ("Sorter.PartPresent")
    target: "Entry | None" = None
    file: object = None         # the part file it is written in (None: the entry file)
    scope: object = None        # the element the link is written in: its ends are looked up there first


@dataclass(eq=False)
class IdLine:
    """One line of the ids table."""
    segs: tuple
    ifaces: tuple
    value: str
    tok: Tok
    key_span: tuple            # offsets of the key text
    line_span: tuple           # the whole line, newline included
    node: Node | None = None   # the element it gives its ID to


@dataclass
class IdIssue:
    """Something that stops IDs from being assigned with certainty."""
    code: str                  # orphan | twice | not-unique | conflict | duplicate
    message: str
    tok: Tok
    line: IdLine | None = None
    file: object = None        # part file of tok (None: the entry file)


@dataclass(eq=False)
class Part:
    """A file that holds the body of one container: ``element Hardware from "hardware.amlt"``."""
    node: Node                 # the container whose body the file holds
    literal: str               # the path as written, relative to the including file
    path: object               # resolved path of the part file
    includer: object           # path of the including file (None: the entry when read from text)
    tok: Tok                   # the string token in the including file
    span: tuple = (-1, -1)     # offsets of ' from "..."' in the including file


class _Parser:
    def __init__(self, src: str, libraries=None, lenient_ids: bool = False, path=None, read=None, root=None):
        self.libraries = libraries
        self.src = src
        self.fpath = path           # where this text lives (needed when it includes part files)
        self.read = read or _read_file
        self.root = root or self    # the parser of the entry file
        self.parts: list[Part] = []  # entry parser only: every part file of the project, in order
        self.imports: list[tuple] = []  # (alias|None, names, kind, parent text, line span): for split/join
        self.active = {str(path)} if path is not None and root is None else set()
        self.file = None if root is None else path  # None: the entry file
        self.used: set[str] = set()  # imported type keywords and aliases the text uses
        self.lenient_ids = lenient_ids  # collect ID problems in id_issues instead of raising
        self.id_issues: list[IdIssue] = []
        self.entries: list[Entry] = []
        self.t = lex(src)
        self.p = 0
        self.aliases: dict[str, str] = {}
        self.types: dict[str, tuple[str, str]] = {}   # keyword -> (kind, class path)
        self.pending: list[_Pending] = []
        self.ids: list[IdLine] = []
        self.ids_open: Tok | None = None   # the '{' of the ids table
        self.ids_close: Tok | None = None  # its '}'
        self.requires: list[tuple] = []   # entry parser: element-level 'require' lines, attached after expansion
        self.calc = None                  # calc.Result of the whole model (entry parser)

    # -- token helpers
    @property
    def cur(self) -> Tok:
        return self.t[self.p]

    def nxt(self) -> Tok:
        tok = self.t[self.p]
        self.p += 1
        return tok

    def at(self, kind, val=None) -> bool:
        c = self.cur
        return c.kind == kind and (val is None or c.val == val)

    def at_kw(self, *kws) -> bool:
        return self.cur.kind == "ident" and self.cur.val in kws

    def expect(self, kind, val=None) -> Tok:
        if not self.at(kind, val):
            c = self.cur
            want = val or kind
            got = c.val if c.kind != "eof" else "end of file"
            raise AmltError(c.line, c.col, f"expected {want!r}, found {got!r}")
        return self.nxt()

    def err(self, msg, tok=None, file=None):
        tok = tok or self.cur
        return AmltError(tok.line, tok.col, msg, file)

    # -- small grammar pieces
    def name(self) -> str:
        c = self.cur
        if c.kind == "str":
            return self.nxt().val
        if c.kind == "ident" and c.val not in KEYWORDS:
            return self.nxt().val
        if c.kind == "ident":
            raise self.err(f"'{c.val}' is a keyword; write it in quotes to use it as a name")
        raise self.err(f"expected a name, found {c.val!r}")

    def string(self) -> str:
        if self.at("str") or self.at("tstr"):
            return self.nxt().val
        raise self.err(f"expected a string, found {self.cur.val!r}")

    def value(self) -> str:
        c = self.cur
        if c.kind in ("str", "tstr", "num"):
            return self.nxt().val
        if c.kind == "ident" and c.val in ("true", "false"):
            return self.nxt().val
        raise self.err(f"expected a value, found {c.val!r}")

    def path(self) -> str:
        if self.at("ident") and self.cur.val in self.types and self.t[self.p + 1].val != "/":
            self.used.add(self.cur.val)
            return self.types[self.nxt().val][1]
        if self.at("ident") and self.cur.val in self.aliases:
            self.used.add(self.cur.val)
            segs = [self.aliases[self.nxt().val]]
        else:
            segs = [self.name()]
        while self.at("punct", "/"):
            self.nxt()
            segs.append(self.name())
        return "/".join(segs)

    def key(self):
        """seg (/ seg)* (. seg)*  ->  (container segs, interface chain)"""
        segs = [self.name()]
        while self.at("punct", "/"):
            self.nxt()
            segs.append(self.name())
        ifaces = []
        while self.at("punct", "."):
            self.nxt()
            ifaces.append(self.name())
        return tuple(segs), tuple(ifaces)

    def extras(self, n: Node, order=None):
        if not self.at("punct", "("):
            return
        self.nxt()
        while not self.at("punct", ")"):
            if self.at("str"):
                k = self.nxt().val
            else:
                k = self.expect("ident").val
                while self.at("punct", ":") or self.at("punct", "."):
                    k += self.nxt().val + self.expect("ident").val
            self.expect("punct", "=")
            n.set(k, self.string(), order)
            if self.at("punct", ","):
                self.nxt()
        self.nxt()

    # -- document
    def document(self) -> Document:
        prolog = []
        while self.at("lcomment") or self.at("bcomment"):
            prolog.append(self.comment())
        tok = self.cur
        if not self.at_kw("caex"):
            raise self.err("a file starts with 'caex <schema version> file \"<name>\"'")
        self.nxt()
        root = Node("CAEXFile", line=tok.line)
        if self.at("num") or self.at("str"):
            ver = self.value()
            root.set("SchemaVersion", ver, ROOT_ORDER)
        if self.at_kw("file"):
            self.nxt()
            root.set("FileName", self.string(), ROOT_ORDER)
        n_attrs = len(root.attrs)
        self.extras(root, ROOT_ORDER)
        # Root attributes written out in the header mean the text was made from an existing
        # CAEX file (to_text writes them; hand-written AMLT has none): keep that file as it is.
        self.keeps_file = len(root.attrs) > n_attrs
        if self is self.root:
            self.libraries = self._project_libraries()
        self.header(root)
        self.used = set()  # usage in the model, not in the import lines
        epilog: list[Comment] = []
        while not self.at("eof"):
            if self.layout_block():
                continue
            if self.at_kw("ids"):
                self.ids_table()
                while True:
                    while self.at("lcomment") or self.at("bcomment"):
                        epilog.append(self.comment())
                    if not self.layout_block():
                        break
                if not self.at("eof"):
                    raise self.err("the ids table must be last in the file (only a layout block may follow it)")
                break
            self.statement(root, generic=False)
        # Comments directly before 'ids' were written as part of the table header.
        while root.children and isinstance(root.children[-1], Comment) and \
                root.children[-1].text.startswith(" Element IDs, keyed by path"):
            root.children.pop()
        doc = Document(root, prolog, epilog)
        self.doc_root = root
        from .expand import Expander

        self.expander = Expander(root)
        try:
            self.expander.run(root)
        except ValueError as e:
            raise self.err(str(e), Tok("ident", "", 1, 1)) from None
        self.attach_requires()
        self.resolve(doc)
        from .calc import evaluate

        self.calc = evaluate(root, write=True)
        return doc

    def header(self, holder: Node):
        """using / from lines at the top of a file; comments between them go to holder."""
        while self.at_kw("using", "from") or self.at("lcomment") or self.at("bcomment"):
            start = self.cur
            if self.at_kw("using"):
                self.nxt()
                lib = self.name()
                self.expect("ident", "as")
                alias = self.expect("ident").val
                self.aliases[alias] = lib
                self.imports.append((alias, (), None, lib, _line_span(self.src, start.pos, self.t[self.p - 1].end)))
            elif self.at_kw("from"):
                self.nxt()
                ptok = self.cur
                parent = self.path()
                ptext = self.src[ptok.pos:self.t[self.p - 1].end]
                self.expect("ident", "import")
                kind = self.nxt().val if self.at_kw("roles", "units", "interfaces") else None
                names = []
                while True:
                    tok = self.expect("ident")
                    if tok.val in KEYWORDS:
                        raise self.err(f"'{tok.val}' is a keyword and cannot be imported as a type", tok)
                    if tok.val in self.types or tok.val in self.aliases:
                        raise self.err(f"'{tok.val}' is already imported", tok)
                    self.types[tok.val] = (kind, f"{parent}/{tok.val}") if kind else self.lookup(parent, tok)
                    names.append(tok.val)
                    if not self.at("punct", ","):
                        break
                    self.nxt()
                self.imports.append((None, tuple(names), kind, ptext,
                                     _line_span(self.src, start.pos, self.t[self.p - 1].end)))
            else:
                holder.children.append(self.comment())

    # -- part files
    def _project_libraries(self):
        """Libraries that live in their own part file (``unitclasslib Lib from "lib.amlt"``)
        can be imported by name in every file of the project, like installed ones."""
        found, depth, t = [], 0, self.t
        for i, tok in enumerate(t):
            if tok.kind == "punct" and tok.val in "{}":
                depth += 1 if tok.val == "{" else -1
            elif depth == 0 and tok.kind == "ident" and tok.val in LIB_KWS and i + 3 < len(t) \
                    and t[i + 1].kind in ("ident", "str") and t[i + 2].val == "from" and t[i + 3].kind == "str":
                found.append((KW_TO_TAG[tok.val], t[i + 1].val, t[i + 3]))
        if not found or self.fpath is None:
            return self.libraries
        from .check import Libraries

        libs = self.libraries.copy() if self.libraries is not None else Libraries()
        pending = found
        while pending:  # project libraries may import from each other
            rest = []
            for tag, name, tok in pending:
                path = _part_path(self.fpath, tok.val)
                lib = Node(tag, [("Name", name)])
                try:
                    sub = _Parser(self.read(path), libs, True, path, self.read)
                    sub.active = {str(self.fpath), str(path)}
                    sub.part_body(lib, self.fpath, tok.val)
                except (AmltError, OSError):
                    rest.append((tag, name, tok))
                    continue
                libs.add(Document(Node("CAEXFile", children=[lib])), origin="this project")
            if len(rest) == len(pending):
                break  # the real parse reports the error at the right place
            pending = rest
        return libs

    def part_body(self, holder: Node, includer, literal: str):
        """Parses this text as a part file: 'part of "<includer>"', imports, then the body of holder."""
        if not (self.at("ident", "part") and self.t[self.p + 1].kind == "ident" and self.t[self.p + 1].val == "of"):
            want = _rel(includer, self.fpath) if includer is not None else "<the file that includes it>"
            raise self.err(f"a part file starts with 'part of \"{want}\"', naming the file that includes it")
        self.nxt()
        self.nxt()
        tok = self.cur
        named = self.string()
        if includer is not None and _part_path(self.fpath, named) != _norm(includer):
            raise self.err(f"this file is included by {_rel(includer, self.fpath)}, but says 'part of \"{named}\"'", tok)
        self.header(holder)
        self.used = set()
        self.body_at = self.p  # first token of the body
        while not self.at("eof"):
            if self.layout_block():
                continue
            if self.at_kw("ids"):
                raise self.err("the ids table lives in the entry file of the project, not in a part file")
            if self.at_kw("caex"):
                raise self.err("'caex' starts an entry file; a part file has no header of its own")
            self.statement(holder, generic=False)

    def include(self, n: Node, head_end: int):
        """element X from "file.amlt": the body of n is the content of that file."""
        root = self.root
        tok = self.cur
        literal = self.string()
        if self.fpath is None:
            raise self.err(f"this model includes the file {literal!r}; read it from a file (or give its path) "
                           f"so that the part can be found", tok)
        if self.at("punct", "{"):
            raise self.err("a container takes its body from a file or from { ... }, not both")
        path = _part_path(self.fpath, literal)
        if str(path) in root.active:
            raise self.err(f"{literal} includes itself (directly or through other part files)", tok)
        for other in root.parts:
            if str(other.path) == str(path):
                raise self.err(f"{literal} is already the body of '{other.node.get('Name')}' "
                               f"({_norm(other.includer).name}:{other.tok.line}). A part file belongs to one place; "
                               f"to use the same structure twice, make it a SystemUnitClass and write instances of it",
                               tok)
        try:
            text = self.read(path)
        except OSError:
            raise self.err(f"cannot read the part file {literal} ({path})", tok) from None
        part = Part(n, literal, path, self.fpath, tok, (head_end, tok.end))
        root.parts.append(part)
        sub = _Parser(text, self.libraries, self.lenient_ids, path, self.read, root)
        root.active.add(str(path))
        before = len(n.children)
        try:
            sub.part_body(n, self.fpath, literal)
        except AmltError as e:
            if e.file is None:
                e.file = path
            raise
        finally:
            root.active.discard(str(path))
        for c in n.children[before:]:
            _tag_file(c, path)

    def _unknown_type(self, name: str) -> str:
        """The message for a type keyword that is not imported: names the import line to add
        when the class exists in this file or in an installed library, else close matches."""
        import difflib

        local = []  # classes of libraries written in this file: (library, plural kind)
        depth, lib, t = 0, None, self.t
        for i, tok in enumerate(t):
            if tok.kind == "punct" and tok.val in "{}":
                depth += 1 if tok.val == "{" else -1
                if depth == 0:
                    lib = None
            elif depth == 0 and tok.kind == "ident" and tok.val in LIB_KWS and i + 1 < len(t):
                lib = t[i + 1].val
            elif lib and tok.kind == "ident" and tok.val in ("unitclass", "roleclass", "interfaceclass") \
                    and i + 1 < len(t) and t[i + 1].val == name:
                local.append((lib, PLURAL[tok.val[:-5]]))
        if local:
            lib, kind = local[0]
            return (f"unknown type '{name}': it is a class of {lib} in this file, so import it at the top: "
                    f"from {lib} import {kind} {name}")
        libs = self.libraries
        hits = sorted({p.split("/")[0] for p in libs.classes if p.rsplit("/", 1)[-1] == name}) if libs else []
        if len(hits) == 1:
            return f"unknown type '{name}': it is in {hits[0]}, so import it at the top: from {hits[0]} import {name}"
        if hits:
            return (f"unknown type '{name}': it is in {', '.join(hits)}; import it from one of them, "
                    f"for example: from {hits[0]} import {name}")
        close = difflib.get_close_matches(name, sorted(self.types), n=3)
        if close:
            return f"unknown type '{name}'. Did you mean {' or '.join(repr(x) for x in close)}?"
        return (f"unknown type '{name}'. Import its class first, for example: from <library> import {name}. "
                f"(An attribute without a value is written '{name}: string'.)")

    def lookup(self, parent: str, tok: Tok) -> tuple[str, str]:
        """Resolves 'from <library> import <Name>' in the installed libraries."""
        import difflib

        libs = self.libraries
        first = parent.split("/")[0]
        lib = libs.library(first) if libs is not None else None
        if lib is None:
            have = ", ".join(sorted(libs.libs)) if libs is not None else "none"
            raise self.err(f"library '{first}' is not installed (installed: {have}). Put its file in a 'libs' "
                           f"folder next to this file, or spell the import out: "
                           f"from {parent} import roles {tok.val}", tok)
        if "/" in parent:
            want = f"{lib}/{parent.split('/', 1)[1]}/{tok.val}"
            hits = [c for c in libs.find(lib, tok.val) if c.path == want]
        else:
            hits = libs.find(lib, tok.val)
        if len(hits) > 1:
            raise self.err(f"'{tok.val}' exists more than once in {lib}: "
                           f"{', '.join(c.path for c in hits)}. Import it with its full path.", tok)
        if not hits:
            names = sorted({p.rsplit("/", 1)[-1] for p in libs.classes if p.startswith(lib + "/")})
            near = difflib.get_close_matches(tok.val, names, n=1, cutoff=0.6)
            raise self.err(f"{lib} has no class '{tok.val}'." + (f" Did you mean {near[0]}?" if near else ""), tok)
        return PLURAL[hits[0].kind], hits[0].path

    def comment(self) -> Comment:
        tok = self.nxt()
        if tok.kind == "lcomment":
            return Comment(tok.val + " ", tok.line)
        return Comment(tok.val, tok.line)

    def layout_block(self) -> bool:
        """Skips a top-level ``layout { ... }`` block: diagram positions that only editors use
        (the AML Diagram writes it). It is not part of the model and not written to CAEX XML."""
        if not (self.at_kw("layout") and self.t[self.p + 1].val == "{"):
            return False
        self.nxt()
        self.nxt()
        depth = 1
        while depth:
            if self.at("eof"):
                raise self.err("missing '}' at the end of the layout block")
            tok = self.nxt()
            if tok.kind == "punct" and tok.val in "{}":
                depth += 1 if tok.val == "{" else -1
        return True

    def ids_table(self):
        self.nxt()
        self.ids_open = self.expect("punct", "{")
        while not self.at("punct", "}"):
            if self.at("lcomment") or self.at("bcomment"):
                self.nxt()
                continue
            if self.at("eof"):
                raise self.err("missing '}' at the end of the ids table")
            tok = self.cur
            segs, ifaces = self.key()
            key_end = self.t[self.p - 1].end
            self.expect("punct", "=")
            value = self.string()
            if self.at("punct", ","):
                self.nxt()
            self.ids.append(IdLine(segs, ifaces, value, tok, (tok.pos, key_end),
                                   _line_span(self.src, tok.pos, self.t[self.p - 1].end)))
        self.ids_close = self.nxt()

    def block(self, parent: Node, generic: bool):
        if not self.at("punct", "{"):
            return
        self.nxt()
        while not self.at("punct", "}"):
            if self.at("eof"):
                raise self.err("missing '}'")
            self.statement(parent, generic)
        self.nxt()

    def statement(self, parent: Node, generic: bool):
        c = self.cur
        if c.kind in ("lcomment", "bcomment"):
            parent.children.append(self.comment())
            return
        if c.kind == "punct" and c.val in (",", ";"):
            self.nxt()
            return
        n: Node
        nx = self.t[self.p + 1]
        typed = None
        if c.kind == "ident" and not generic and c.val not in KEYWORDS and (
                nx.kind == "str" or (nx.kind == "ident" and nx.val not in ("default", "unit"))
                or (nx.kind == "punct" and nx.val == "[")):
            if c.val not in self.types:
                raise self.err(self._unknown_type(c.val))
            typed = self.types[c.val]
            self.used.add(c.val)
        if typed and nx.val == "[" and typed[0] == "interfaces":
            self.nxt()
            return self.table(parent, typed[1])
        if typed or (c.kind == "ident" and c.val in KW_TO_TAG):
            self.nxt()
            tag = KW_TO_TAG[c.val] if not typed else (
                "ExternalInterface" if typed[0] == "interfaces" else "InternalElement")
            _, refattr, order = NAMED[tag]
            n = Node(tag, line=c.line)
            nt = self.cur
            n.set("Name", self.name(), order)
            n.name_span = (nt.pos, nt.end)
            if typed and typed[0] != "roles":
                n.set(refattr, typed[1], order)
            elif refattr and self.at("punct", ":"):
                self.nxt()
                n.set(refattr, self.path(), order)
            n.id_at = self.t[self.p - 1].end  # where an inline 'id "..."' goes
            if self.at_kw("id"):
                self.nxt()
                if self.at("ident", "none"):
                    self.nxt()
                    n.no_id = True  # keep it without an ID
                else:
                    idt = self.cur
                    n.set("ID", self.string(), order)
                    n.id_src, n.id_tok = "inline", idt
            if self.at("ident", "exact") and tag == "InternalElement" and self.cur.line == nt.line:
                self.nxt()
                n.exact = True  # the body is the whole content; the class adds nothing
            self.extras(n, order)
            if self.at("punct", "="):
                self.nxt()
                n.text = self.value()
            if self.at_kw("from") and self.t[self.p + 1].kind == "str":
                if tag == "ExternalInterface":
                    raise self.err("an interface cannot live in a file of its own; split at the element that has it")
                head_end = self.t[self.p - 1].end
                self.nxt()
                self.include(n, head_end)
            else:
                if self.at("punct", "{"):
                    n.block_span = (self.cur.pos, -1)
                self.block(n, False)
                if hasattr(n, "block_span"):
                    n.block_span = (n.block_span[0], self.t[self.p - 1].end)
            n.file = self.file
            if typed and typed[0] == "roles":
                rr = Node("RoleRequirements", [("RefBaseRoleClassPath", typed[1])], line=c.line)
                n.children.insert(_role_slot(n.children), rr)
        elif c.kind == "ident" and c.val == "require" and not generic:
            return self.requirement(parent)
        elif c.kind == "ident" and c.val == "interfaces":
            self.nxt()
            ref = None
            if self.at("punct", ":"):
                self.nxt()
                ref = self.path()
            return self.table(parent, ref)
        elif c.kind == "ident" and c.val in KW_PATHREF:
            self.nxt()
            tag, refattr = KW_PATHREF[c.val]
            n = Node(tag, line=c.line)
            n.set(refattr, self.path())
            self.extras(n)
            self.block(n, False)
        elif c.kind == "ident" and c.val == "link":
            self.nxt()
            n = Node("InternalLink", line=c.line)
            ends = []
            for side in ("RefPartnerSideA", "RefPartnerSideB"):
                if side == "RefPartnerSideB":
                    self.expect("punct", "->")
                tok = self.cur
                if self.at("str") and self.t[self.p + 1].val not in ("/", "."):
                    ends.append((side, self.nxt().val, None, tok))
                else:
                    segs, ifaces = self.key()
                    if len(ifaces) != 1:
                        raise self.err("a link end is 'Element.Interface'", tok)
                    ends.append((side, None, (segs, ifaces[0], (tok.pos, self.t[self.p - 1].end)), tok))
            n.set("Name", self.string(), LINK_ORDER)
            for side, raw, ref, tok in ends:
                if raw is not None:
                    n.set(side, raw, LINK_ORDER)
                else:
                    n.set(side, "", LINK_ORDER)
                    self.root.pending.append(_Pending(n, side, ref[0], ref[1], tok, ref[2], file=self.file,
                                                     scope=parent))
            self.extras(n, LINK_ORDER)
        elif c.kind == "ident" and c.val in ("doc", "version"):
            self.nxt()
            n = Node("Description" if c.val == "doc" else "Version", line=c.line)
            n.text = self.value()
        elif c.kind == "ident" and c.val == "automationml":
            self.nxt()
            n = Node("AdditionalInformation", [("AutomationMLVersion", self.value())], line=c.line)
        elif c.kind == "ident" and c.val == "writer":
            self.nxt()
            n = Node("AdditionalInformation", line=c.line)
            wh = Node("WriterHeader", line=c.line)
            n.children.append(wh)
            self.block(wh, True)
        elif c.kind == "ident" and c.val == "recommendations":
            self.nxt()
            n = Node("AdditionalInformation", [("DocumentVersions", "Recommendations")], line=c.line)
            self.expect("punct", "{")
            while not self.at("punct", "}"):
                if self.at("punct", ","):
                    self.nxt()
                    continue
                ident = self.string()
                self.expect("punct", "=")
                n.children.append(Node("Document", [("DocumentIdentifier", ident), ("Version", self.string())]))
            self.nxt()
        elif c.kind == "tag":
            self.nxt()
            n = Node(c.val, line=c.line)
            self.extras(n)
            if self.at("punct", "="):
                self.nxt()
                n.text = self.value()
            self.block(n, True)
        elif c.kind in ("ident", "str"):
            if c.kind == "ident" and c.val in KEYWORDS:
                raise self.err(f"'{c.val}' cannot start a statement here")
            if generic:
                if c.kind != "ident":
                    raise self.err("element names cannot be quoted; use <Tag> = value")
                self.nxt()
                self.expect("punct", "=")
                n = Node(c.val, line=c.line, text=self.value())
            else:
                n = self.attribute()
        else:
            raise self.err(f"unexpected {c.val!r}")
        n.stmt_span = (c.pos, self.t[self.p - 1].end)  # the whole statement in its file (for editors)
        parent.children.append(n)

    def table(self, parent: Node, ref):
        self.expect("punct", "[")
        cols = []
        while not self.at("punct", "]"):
            nm = self.name()
            dt = "xs:string"
            if self.at("punct", ":"):
                self.nxt()
                if self.at("str"):
                    dt = self.nxt().val
                else:
                    t = self.expect("ident").val
                    dt = None if t == "untyped" else "xs:" + t
            cols.append((nm, dt))
            if self.at("punct", ","):
                self.nxt()
        self.nxt()
        self.expect("punct", "{")
        order = NAMED["ExternalInterface"][2]
        while not self.at("punct", "}"):
            if self.at("punct", ",") or self.at("punct", ";"):
                self.nxt()
                continue
            row = self.cur
            e = Node("ExternalInterface", line=row.line)
            e.set("Name", self.name(), order)
            e.name_span = (row.pos, row.end)
            if ref is not None:
                e.set("RefBaseClassPath", ref, order)
            for nm, dt in cols:
                a = Node("Attribute", [("Name", nm)] + ([("AttributeDataType", dt)] if dt else []), line=row.line)
                a.children.append(Node("Value", text=self.value()))
                e.children.append(a)
            parent.children.append(e)
        self.nxt()
        return

    def _formula_ahead(self) -> bool:
        """Is the value after '=' a formula rather than a plain value?"""
        c, nx = self.cur, self.t[self.p + 1]
        if c.kind == "tstr":
            return False
        if c.kind in ("str", "num") or (c.kind == "ident" and c.val in ("true", "false")):
            if nx.line != c.line:
                return False
            if nx.kind == "punct" and nx.val in ("+", "-", "*", "/", "%", "^", "**", "<", "<=", ">", ">=", "==", "!=", "."):
                return True
            if c.kind == "num" and nx.kind == "str":
                return True  # 50 "mm"
            if nx.kind == "num" and nx.val.startswith("-"):
                return True  # 5 -1 (the lexer reads -1 as a number)
            return nx.kind == "ident" and nx.val in ("and", "or", "if")
        return c.kind == "ident" or (c.kind == "punct" and c.val in ("(", "-", "+")) or c.kind == "num"

    def formula(self, n: Node) -> str:
        """Reads the formula that starts at the current token; returns its text."""
        from .calc import CalcError, parse_prefix

        start = self.cur.pos
        try:
            _, end = parse_prefix(self.src, start)
        except CalcError as e:
            line, col = _line_col(self.src, e.pos)
            raise AmltError(line, col, f"formula: {e.msg}", self.file) from None
        tok = self.cur
        while self.cur.kind != "eof" and self.cur.pos < end:
            self.nxt()
        n.computed = True
        n.formula_line, n.formula_col, n.formula_file = tok.line, tok.col, self.file
        n.formula_span = (start, end)
        return re.sub(r"\s*\n\s*", " ", self.src[start:end])

    def requirement(self, parent: Node):
        """require <condition> ["name"]: a Constraint of the attribute it is about."""
        from .calc import CalcError, is_condition, parse_prefix

        kw = self.nxt()
        start = self.cur.pos
        try:
            tree, end = parse_prefix(self.src, start)
        except CalcError as e:
            line, col = _line_col(self.src, e.pos)
            raise AmltError(line, col, f"require: {e.msg}", self.file) from None
        if not is_condition(tree):
            raise self.err('a requirement is a comparison or a condition, for example: require Speed <= 2 "m/s"', kw)
        last = self.cur
        while self.cur.kind != "eof" and self.cur.pos < end:
            last = self.nxt()
        text = re.sub(r"\s*\n\s*", " ", self.src[start:end])
        name = text
        if self.at("str") and self.cur.line == last.line:
            name = self.nxt().val
        c = Node("Constraint", [("Name", name)], [Node("UnknownType", children=[Node("Requirements", text=text)])],
                 line=kw.line)
        c.file = self.file
        if parent.tag == "Attribute":
            parent.children.append(c)
        else:
            self.root.requires.append((parent, c, text, kw, self.file))

    def attach_requires(self):
        """Element-level requirements go to the attribute they name first (after instances
        got their class content, so an instance can require something of a class attribute)."""
        from .calc import first_name

        for parent, c, text, kw, file in self.requires:
            name = first_name(text)
            hits = [a for a in parent.children if isinstance(a, Node) and a.tag == "Attribute" and a.get("Name") == name]
            if len(hits) != 1:
                have = ", ".join(a.get("Name") for a in parent.children if isinstance(a, Node) and a.tag == "Attribute") or "none"
                raise self.err(f"require: a requirement is stored with the attribute of this element it starts with, "
                               f"and '{parent.get('Name')}' has no attribute '{name}' (it has: {have}). "
                               f"Start with one of them, or write the requirement inside an attribute's block",
                               kw, file)
            a = hits[0]
            k = len(a.children)
            while k and isinstance(a.children[k - 1], Node) and a.children[k - 1].tag == "Attribute":
                k -= 1
            a.children.insert(k, c)

    def attribute(self) -> Node:
        c = self.cur
        n = Node("Attribute", line=c.line)
        n.name_col = c.col
        n.set("Name", self.name(), ATTR_ORDER)
        if self.at("punct", ":"):
            self.nxt()
            if self.at("str"):
                n.set("AttributeDataType", self.nxt().val, ATTR_ORDER)
            else:
                t = self.expect("ident").val
                if t != "untyped":
                    n.set("AttributeDataType", "xs:" + t, ATTR_ORDER)
        else:
            n.set("AttributeDataType", "xs:string", ATTR_ORDER)
            n.untyped_head = True
        val = dflt = formula = None
        while True:
            if self.at("punct", "="):
                self.nxt()
                if self._formula_ahead():
                    formula = self.formula(n)
                else:
                    val = self.value()
            elif self.at_kw("default"):
                self.nxt()
                dflt = self.value()
            elif self.at_kw("unit"):
                self.nxt()
                n.set("Unit", self.string(), ATTR_ORDER)
            elif self.at("punct", "("):
                self.extras(n, ATTR_ORDER)
            else:
                break
        bare = getattr(n, "untyped_head", False) and dflt is None and len(n.attrs) == 2 and (
            val is not None or formula is not None)
        has_block = self.at("punct", "{")
        self.block(n, False)
        if bare and not has_block:
            n.value_only = True  # 'Name = value': in an instance, sets the value its class declares
        if formula is not None:
            from .calc import FORMULA, formula_of

            if any(isinstance(c, Node) and c.tag == "Attribute" and c.get("Name") == FORMULA for c in n.children):
                raise self.err(f"'{n.get('Name')}' has a formula, so it cannot also have a nested attribute "
                               f"named {FORMULA} (that is where the formula is stored)", c)
            n.children.append(Node("Attribute", [("Name", FORMULA), ("AttributeDataType", "xs:string")],
                                   [Node("Value", text=formula)], line=c.line))
            assert formula_of(n) is not None
        i = 0
        while i < len(n.children) and (isinstance(n.children[i], Comment) or n.children[i].tag == "Description"):
            i += 1
        if val is not None:
            n.children.insert(i, Node("Value", text=val))
        if dflt is not None:
            n.children.insert(i, Node("DefaultValue", text=dflt))
        return n

    # -- second pass: ids and links
    def resolve(self, doc: Document):
        entries = self.entries = index(doc.root)
        by_key: dict[tuple, list[Entry]] = {}
        for e in entries:
            by_key.setdefault((e.segs, e.ifaces), []).append(e)
        issues = self.id_issues
        listed: dict[tuple, IdLine] = {}
        for ln in self.ids:
            key = (ln.segs, ln.ifaces)
            k = fmt_key(ln.segs, ln.ifaces)
            if key in listed:
                if listed[key].value != ln.value:
                    issues.append(IdIssue("twice", f"ids: {k} is listed twice with different IDs "
                                                   f"({listed[key].value} and {ln.value}); keep the right one", ln.tok, ln))
                continue  # the same line twice (for example after a merge) is harmless
            listed[key] = ln
            hits = by_key.get(key, [])
            if not hits:
                issues.append(IdIssue("orphan", f"ids: no element at {k}", ln.tok, ln))
                continue
            if len(hits) > 1:
                issues.append(IdIssue("not-unique", f"ids: {k} is not unique, so it is unclear which of the "
                                                    f"{len(hits)} elements keeps this ID; write the ID inline with "
                                                    f"'id' on the one that keeps it", ln.tok, ln))
                continue
            node = hits[0].node
            if getattr(node, "id_src", None) == "inline":
                if node.get("ID") != ln.value:
                    issues.append(IdIssue("conflict", f"ids: {k} has the inline ID {node.get('ID')} and the "
                                                      f"table ID {ln.value}; keep one", ln.tok, ln))
                continue
            node.set("ID", ln.value, NAMED[node.tag][2])
            node.id_src, ln.node = "table", node
        fname = doc.root.get("FileName") or ""
        derived: dict[str, int] = {}

        def derive(e: Entry):
            # A repeated path (two siblings with the same name) gets a numbered key, so the
            # two never share an ID; 'amlbridge ids sync' then writes their IDs inline.
            k = fmt_key(e.segs)
            derived[k] = derived.get(k, 0) + 1
            if derived[k] > 1:
                k += f"#{derived[k]}"
            e.node.set("ID", auto_id(fname, k), NAMED[e.node.tag][2])
            e.node.id_src = "derived"

        for e in entries:
            if e.node.tag == "InternalElement" and e.node.get("ID") is None \
                    and not getattr(e.node, "no_id", False):
                derive(e)
        seg_of = {id(e.node): e.segs for e in entries if e.is_container}
        for pd in self.pending:
            hits = find_containers(entries, pd.tail)
            inside = scoped(hits, seg_of.get(id(pd.scope)))
            if inside:
                hits = inside
            if not hits:
                raise self.err(f"link: no element ends with {fmt_key(pd.tail)}", pd.tok, pd.file)
            if len(hits) > 1:
                opts = ", ".join(fmt_key(h.segs) for h in hits[:3])
                raise self.err(f"link: {fmt_key(pd.tail)} is ambiguous ({opts}); write more of the path",
                               pd.tok, pd.file)
            pd.target = hits[0]
            tgt = hits[0].node
            if tgt.get("ID") is None:
                derive(hits[0])
            pd.node.set(pd.attr, f"{tgt.get('ID')}:{pd.iface}", LINK_ORDER)
        from .expand import relink

        relink(getattr(self, "expander", None).links if getattr(self, "expander", None) else [], entries)
        owners: dict[str, list[Entry]] = {}
        for e in entries:
            if e.node.get("ID"):
                owners.setdefault(e.node.get("ID"), []).append(e)
        for id_, es in owners.items():
            if len(es) > 1:
                where = " and ".join(fmt_key(e.segs, e.ifaces) for e in es[:3])
                tok = getattr(es[1].node, "id_tok", None) or Tok("ident", "", es[1].node.line, 1)
                issues.append(IdIssue("duplicate", f"ID {id_} is used by {where}; an ID names one element "
                                                   f"(a copied element needs its own ID or none)", tok,
                                      file=getattr(es[1].node, "file", None)))
        if issues and not self.lenient_ids:
            first = next((i for i in issues if i.code != "orphan"), None) or issues[0]
            msg = first.message
            if first.code == "orphan":
                msg += _orphan_hint(self, [i for i in issues if i.code == "orphan"])
            raise self.err(msg, first.tok)


LIB_KWS = {"unitclasslib", "roleclasslib", "interfaceclasslib", "attributetypelib"}


def _line_col(src: str, pos: int) -> tuple[int, int]:
    line = src.count("\n", 0, pos) + 1
    return line, pos - (src.rfind("\n", 0, pos) + 1) + 1


def calc_location(item):
    """(file or None, line, col) of a calculation item, for messages."""
    n = item.node
    if getattr(n, "formula_line", None) is not None and not getattr(n, "copied", False) and item.kind == "formula":
        return getattr(n, "formula_file", None), n.formula_line, n.formula_col
    c = item.constraint
    if c is not None and c.line:
        return getattr(c, "file", None), c.line, 1
    return getattr(n, "file", None), n.line or 1, getattr(n, "name_col", 1)


def calc_errors(parser) -> None:
    """Raises the first formula error of a parsed model as an AmltError."""
    res = parser.calc
    if res is None:
        return
    for it in res.errors:
        file, line, col = calc_location(it)
        if getattr(it.node, "formula_span", None) and not getattr(it.node, "copied", False) and it.pos:
            src = parser.root.src if file is None else parser.read(file)
            line, col = _line_col(src, it.node.formula_span[0] + it.pos)
        nm = f"'{it.node.get('Name')}'"
        raise AmltError(line, col, it.error if nm in it.error else f"{nm}: {it.error}", file)


def _norm(path):
    import os
    from pathlib import Path

    return Path(os.path.normpath(os.path.abspath(str(path))))


def _part_path(includer, literal: str):
    from pathlib import Path

    return _norm(Path(includer).parent / literal)


def _rel(target, start_file) -> str:
    """target as written in start_file: relative, with forward slashes."""
    import os

    return os.path.relpath(str(_norm(target)), str(_norm(start_file).parent)).replace(os.sep, "/")


def _tag_file(n, path):
    if not isinstance(n, Node):
        return
    if getattr(n, "file", None) is None:
        n.file = path
    for c in n.children:
        _tag_file(c, path)


def _line_span(src: str, start: int, end: int) -> tuple[int, int]:
    """The lines holding src[start:end], with the final newline."""
    a = src.rfind("\n", 0, start) + 1
    b = src.find("\n", end)
    return a, (len(src) if b < 0 else b + 1)


def _orphan_hint(parser, orphans) -> str:
    from .ids import match

    m = match(parser)
    first = orphans[0].line
    more = len(orphans) - 1
    tail = f" ({more} more ids entr{'y' if more == 1 else 'ies'} have no element either)" if more else ""
    if first in m.mapped:
        e = m.mapped[first]
        return (f". It looks {m.how[first]} to {fmt_key(e.segs, e.ifaces)}{tail}. Run 'amlbridge ids sync' to keep "
                f"the ID there (the editor does this on save)")
    if first in m.ambiguous:
        opts = ", ".join(fmt_key(e.segs, e.ifaces) for e in m.ambiguous[first][:3])
        return (f". It could have been renamed or moved to {opts}{tail}; edit the key in the ids table to the "
                f"element that keeps this ID, or delete the line if the element is gone")
    return (f". If the element was deleted, delete this line (or run 'amlbridge ids sync --drop-deleted'); if it "
            f"was renamed and moved at once, edit the key to its new path{tail}")


def parse_text(src: str, libraries=STDLIB, path=None, read=None) -> Document:
    """Parses AMLT text. ``path`` is where the text lives; it is needed when the model
    includes part files (``element X from "x.amlt"``), which are read with ``read``
    (default: from disk)."""
    p = _Parser(src, _libraries(libraries), path=_norm(path) if path is not None else None, read=read)
    doc = p.document()
    _normalize(p, doc)
    doc.amlt = True   # read from text: links may name interfaces an element gets from its class
    return doc


def to_xml(src: str, libraries=STDLIB, path=None, read=None, calc: bool = True) -> bytes:
    """AMLT -> CAEX XML. A formula that cannot be worked out is an error (``calc=False``:
    only syntax and references are checked; the value is left out)."""
    from .xmlmodel import serialize
    p = _Parser(src, _libraries(libraries), path=_norm(path) if path is not None else None, read=read)
    doc = p.document()
    if calc:
        calc_errors(p)
    return serialize(_normalize(p, doc))


def _normalize(p, doc: Document) -> Document:
    """Hand-written AMLT gets the CAEX namespace and the child order the schema requires.
    Text made from an existing CAEX file (its header lists the file's root attributes) is
    left as that file had it, so saving unchanged text gives the same file."""
    if getattr(p, "keeps_file", False):
        return doc
    from .schema import normalize

    return normalize(doc)
