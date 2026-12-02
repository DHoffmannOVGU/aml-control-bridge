"""AMLT projects: one model written in several files.

A container (instance hierarchy, element, class or library) can take its body from a
file of its own, the way a Rust ``mod`` takes its body from a file::

    instances "APC Instance Hierarchy" {
      AutomationProject SortingStation {
        Device "Station controller" from "hardware/controller.amlt"
        ControlApplication ControlApplication from "control/application.amlt"
      }
    }
    unitclasslib SortingStationComponents from "types/components.amlt"

The fragment file starts with ``fragment``, has its own ``using``/``from`` lines, and
then holds what would otherwise be written between the braces. A fragment can be used by
several elements; each use is a copy with its own path and so its own IDs. The file with the ``caex`` header is the entry of the project. It is the only
file with an ``ids`` table, keyed by the full element path, so moving an element into
another file never changes its ID: its path stays the same.

The project is one CAEX document: ``amlbridge xml`` writes one standard .aml file, and
``amlbridge text`` writes an existing project back into the same files.
"""

from __future__ import annotations

import json
import os
import posixpath
import re
from dataclasses import dataclass, field
from pathlib import Path

from .notation import (
    AmltError, IDENT, KEYWORDS, NAMED, Part, STDLIB, _libraries, _norm, _Parser, _Printer, _rel, fmt_key, lex,
)
from .xmlmodel import parse as parse_xml, serialize


# ------------------------------------------------------------------ reading

class Reader:
    """Reads project files from disk, or from ``overrides`` (unsaved editor buffers)."""

    def __init__(self, overrides: dict | None = None):
        self.overrides = {str(_norm(k)): v for k, v in (overrides or {}).items()}

    def __call__(self, path) -> str:
        k = str(_norm(path))
        if k in self.overrides:
            return self.overrides[k]
        return Path(k).read_bytes().decode("utf-8-sig")


def is_fragment(text: str) -> bool:
    """True for a file that starts with 'fragment': the body of an element, not a whole model."""
    try:
        toks = [t for t in lex(text) if t.kind not in ("lcomment", "bcomment")]
    except AmltError:
        return re.match(r"\s*(?://[^\n]*\n\s*)*fragment\b", text) is not None
    return bool(toks) and toks[0].kind == "ident" and toks[0].val == "fragment"


class NotUsed(ValueError):
    """A fragment that no model in reach uses."""


_SKIP = {".git", "node_modules", ".venv", "venv", "__pycache__", "dist", "build", "out"}
_BODY_REF = re.compile(r'\bfrom\s+"((?:[^"\\]|\\.)*\.amlt)"')


def models_using(path, read=None, levels: int = 4, limit: int = 3000) -> list[Path]:
    """The model files (with 'caex') that use the fragment at path, directly or through other
    fragments. A fragment does not name its model, so the folders above it are searched, up to
    the repository root (a folder with .git) or ``levels`` folders up."""
    read = read or Reader()
    target = _norm(path)
    top = target.parent
    for _ in range(levels):
        if (top / ".git").exists() or top.parent == top:
            break
        top = top.parent
    found: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(top):
        dirnames[:] = sorted(d for d in dirnames if d not in _SKIP and not d.startswith("."))
        found += [_norm(Path(dirpath) / f) for f in sorted(filenames) if f.lower().endswith(".amlt")]
        if len(found) > limit:
            break
    for k in getattr(read, "overrides", {}):
        if k.lower().endswith(".amlt") and _norm(k) not in found:
            found.append(_norm(k))
    refs, models = {}, []
    for f in found:
        try:
            text = read(f)
        except OSError:
            continue
        refs[f] = [_norm(f.parent / json.loads(f'"{m}"')) for m in _BODY_REF.findall(text)]
        if not is_fragment(text):
            models.append(f)
    out = []
    for m in models:
        seen, todo = set(), [m]
        while todo:
            f = todo.pop()
            for g in refs.get(f, []):
                if g not in seen:
                    seen.add(g)
                    todo.append(g)
        if target in seen:
            out.append(m)
    return out


def entry_of(path, read=None) -> Path:
    """The model file of the project that ``path`` belongs to (``path`` itself for a model file)."""
    read = read or Reader()
    p = _norm(path)
    if not is_fragment(read(p)):
        return p
    users = models_using(p, read)
    if len(users) == 1:
        return users[0]
    if not users:
        raise NotUsed(f"{path} is a fragment that no model uses yet (no .amlt file with 'caex' in the folders "
                      f"above includes it)")
    names = ", ".join(os.path.relpath(str(u)) for u in users)
    raise ValueError(f"{path} is used by several models ({names}); run the command on one of them")


def check_fragment(path, libraries=STDLIB, read=None) -> None:
    """Syntax and imports of a fragment on its own (links and IDs need the model)."""
    from .notation import Node

    read = read or Reader()
    p = _norm(path)
    root = _Parser("", _libraries(libraries))
    root.fpath = p
    sub = _Parser(read(p), _libraries(libraries), True, p, read, root=root)
    try:
        sub.part_body(Node("InternalElement", [("Name", "fragment")]), None, p.name)
    except AmltError as e:
        if e.file is None:
            e.file = p
        raise


def load(path, libraries=STDLIB, read=None, lenient_ids: bool = False) -> _Parser:
    """Parses the project that ``path`` belongs to; returns the parser of its entry file."""
    read = read or Reader()
    entry = entry_of(path, read)
    p = _Parser(read(entry), _libraries(libraries), lenient_ids, entry, read)
    p.document()
    return p


def files(parser: _Parser) -> list[Path]:
    """The model file and every fragment it uses, in order, each once."""
    out = [parser.fpath]
    for pt in parser.parts:
        if pt.path not in out:
            out.append(pt.path)
    return out


def uses(parser: _Parser, path) -> int:
    """How often the fragment at path is used in the project."""
    return sum(1 for pt in parser.parts if pt.path == _norm(path))


def layout(parser: _Parser) -> dict[str, str]:
    """Container key -> part file as written: where the bodies live, for writing the project again."""
    keys = {id(e.node): fmt_key(e.segs, e.ifaces) for e in parser.entries}
    return {keys[id(pt.node)]: pt.literal for pt in parser.parts if id(pt.node) in keys}


# ------------------------------------------------------------------ writing

def to_project(xml: bytes | str, libraries=STDLIB, layout: dict | None = None,
               entry: str = "model.amlt") -> dict[str, str]:
    """CAEX XML -> AMLT files: {path relative to the entry's folder: text}. The entry comes first."""
    pr = _Printer(parse_xml(xml), _libraries(libraries), layout or {}, entry)
    out = {entry: pr.run()}
    out.update(pr.part_files())
    return out


def write_files(base: Path, texts: dict[str, str]) -> list[Path]:
    written = []
    for rel, text in texts.items():
        f = base / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        if not f.exists() or f.read_text(encoding="utf-8") != text:
            f.write_text(text, encoding="utf-8", newline="\n")
            written.append(f)
    return written


# ------------------------------------------------------------- refactorings

@dataclass
class Change:
    """The result of a refactoring: new texts by file, files to create and to delete."""
    texts: dict = field(default_factory=dict)     # Path -> new text (changed or new files)
    created: list = field(default_factory=list)   # Path
    deleted: list = field(default_factory=list)   # Path
    notes: list = field(default_factory=list)

    def apply(self) -> None:
        for p, t in self.texts.items():
            Path(p).parent.mkdir(parents=True, exist_ok=True)
            Path(p).write_text(t, encoding="utf-8", newline="\n")
        for p in self.deleted:
            Path(p).unlink()


def head_at(parser: _Parser, file, src: str, offset: int):
    """The container whose name is on the line of offset in file (for editors)."""
    a = src.rfind("\n", 0, offset) + 1
    b = src.find("\n", offset)
    b = len(src) if b < 0 else b
    f = None if _norm(file) == parser.fpath else _norm(file)
    for e in parser.entries:
        nf = getattr(e.node, "file", None)
        if e.ifaces or (nf is None) != (f is None) or (f is not None and _norm(nf) != f):
            continue
        s0 = getattr(e.node, "name_span", (-1, -1))[0]
        if a <= s0 <= b:
            return e
    return None


def _find(parser: _Parser, path: str):
    from .ids import find_entry

    e = find_entry(parser, path)
    if e.ifaces or e.node.tag not in NAMED:
        raise ValueError("only an instance hierarchy, element, class or library can have a file of its own")
    return e


def _src(parser: _Parser, read, file) -> str:
    return read(file if file is not None else parser.fpath)


def default_file_name(name: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9]+", "-", re.sub(r"([a-z0-9])([A-Z])", r"\1-\2", name)).strip("-").lower()
    return (slug or "part") + ".amlt"


def _import_lines(p: _Parser, used: set | None) -> list[str]:
    """The using / from lines of p, reduced to the names in used (None: all)."""
    froms = []
    for alias, names, kind, parent, _span in p.imports:
        if alias is None:
            keep = [n for n in names if used is None or n in used]
            if keep:
                froms.append(f"from {parent} import {kind + ' ' if kind else ''}{', '.join(keep)}")
    need = set(used or ()) | {f.split()[1].split("/")[0] for f in froms}
    usings = [(alias, parent) for alias, names, kind, parent, _span in p.imports
              if alias is not None and (used is None or alias in need)]
    out = []
    if usings:
        w = max(len(lib) for _, lib in usings)
        out += [f"using {lib.ljust(w)} as {a}" for a, lib in usings]
    if froms:
        out += ([""] if usings else []) + froms
    return out


def _part_text(head: list[str], body: str) -> str:
    return "\n".join(["fragment"] + ([""] + head if head else []) + [""] + body.split("\n")) + "\n"


def _overrides(read) -> dict:
    return dict(read.overrides) if isinstance(read, Reader) else {}


def _parser_of(root: _Parser, file, read=None) -> _Parser:
    """A parser for one project file alone (for its imports)."""
    if file is None or _norm(file) == root.fpath:
        return root
    from .notation import Node

    read = read or root.read
    sub = _Parser(read(file), root.libraries, True, _norm(file), read, root=_Parser("", root.libraries))
    sub.root.fpath = root.fpath
    holder = Node("InternalElement")
    sub.part_body(holder, None, "")
    return sub


def _dedent(body: str) -> str:
    lines = body.split("\n")
    widths = [len(l) - len(l.lstrip(" ")) for l in lines if l.strip()]
    m = min(widths) if widths else 0
    return "\n".join(l[m:] if l.strip() else "" for l in lines).strip("\n")


def _verify(before: bytes, libraries, entry: Path, read) -> None:
    p = _Parser(read(entry), libraries, False, entry, read)
    after = serialize(p.document())
    if after != before:
        raise AssertionError("internal error: the refactoring would change the CAEX XML; nothing was written")


def split(path, element: str, target: str | None = None, libraries=STDLIB, read=None) -> Change:
    """Moves the body of an element (or hierarchy, class, library) into a file of its own.

    ``target`` is the new file, relative to the file that holds the element (default: the
    element's name in kebab case, next to it). The CAEX XML stays byte for byte the same,
    IDs included: the element's path does not change, so neither does its ids entry."""
    libraries = _libraries(libraries)
    read = read or Reader()
    p = load(path, libraries, read)
    before = serialize(_Parser(read(p.fpath), libraries, False, p.fpath, read).document())
    e = _find(p, element)
    n = e.node
    if any(pt.node is n for pt in p.parts):
        raise ValueError(f"{fmt_key(e.segs)} already lives in its own file")
    holder = getattr(n, "file", None) or p.fpath
    if not hasattr(n, "block_span"):
        raise ValueError(f"{fmt_key(e.segs)} has no body {{ ... }} to move")
    src = read(holder)
    a, b = n.block_span
    body = _dedent(src[a + 1:b - 1])
    literal = target or default_file_name(n.get("Name") or "part")
    new_file = _norm(Path(holder).parent / literal)
    if new_file.exists() or (isinstance(read, Reader) and str(new_file) in read.overrides):
        raise ValueError(f"{literal} exists already")
    hp = _parser_of(p, holder)
    # parse the body with all imports of its file to learn which it needs
    trial = _part_text(_import_lines(hp, None), body)
    probe = _parser_of(p, new_file, Reader({**_overrides(read), str(new_file): trial}))
    text = _part_text(_import_lines(hp, probe.used), body)
    # ' {...}' (with the space before it) becomes ' from "file"'
    start = a
    while start > 0 and src[start - 1] in " \t":
        start -= 1
    new_src = src[:start] + f" from {json.dumps(literal)}" + src[b:]
    ch = Change({_norm(holder): new_src, new_file: text}, created=[new_file])
    over = _overrides(read)
    over.update({str(k): v for k, v in ch.texts.items()})
    _verify(before, libraries, p.fpath, Reader(over))
    ch.notes.append(f"moved the body of {fmt_key(e.segs)} to {_rel(new_file, p.fpath)}; the CAEX XML and all "
                    f"IDs are unchanged")
    return ch


def join(path, element: str, libraries=STDLIB, read=None) -> Change:
    """The reverse of split: writes the body of a part file back into the including file
    and deletes the part file."""
    libraries = _libraries(libraries)
    read = read or Reader()
    p = load(path, libraries, read)
    before = serialize(_Parser(read(p.fpath), libraries, False, p.fpath, read).document())
    e = _find(p, element)
    pt = next((x for x in p.parts if x.node is e.node), None)
    if pt is None:
        raise ValueError(f"{fmt_key(e.segs)} does not live in a file of its own")
    if uses(p, pt.path) > 1:
        raise ValueError(f"{pt.literal} is used {uses(p, pt.path)} times; writing it back into one place would "
                         f"change the others")
    if any(x.includer is not None and _norm(x.includer) == _norm(pt.path) for x in p.parts):
        raise ValueError(f"{pt.literal} includes other part files; join those first")
    holder = _norm(pt.includer)
    src, part_src = read(holder), read(pt.path)
    sub = _parser_of(p, pt.path)
    hp = _parser_of(p, holder)
    # the body: the fragment after 'fragment' and its imports (comments right after them belong to it)
    k = sub.body_at
    while k > 0 and sub.t[k - 1].kind in ("lcomment", "bcomment") and sub.t[k - 1].pos > (
            sub.imports[-1][4][1] if sub.imports else sub.t[0].end):
        k -= 1
    body_start = sub.t[k].pos if sub.t[k].kind != "eof" else len(part_src)
    body = part_src[body_start:].strip("\n")
    # imports the part has and the including file lacks
    add, have_types, have_alias = [], dict(hp.types), dict(hp.aliases)
    for name, v in sub.types.items():
        if name in have_types and have_types[name] != v:
            raise ValueError(f"'{name}' means {v[1]} in {pt.literal} but {have_types[name][1]} in "
                             f"{_rel(holder, p.fpath)}; rename one import first")
    for alias, lib in sub.aliases.items():
        if alias in have_alias and have_alias[alias] != lib:
            raise ValueError(f"the alias '{alias}' means {lib} in {pt.literal} but {have_alias[alias]} in "
                             f"{_rel(holder, p.fpath)}")
    for alias, names, kind, parent, _span in sub.imports:
        if alias is not None and alias not in have_alias:
            add.append(f"using {parent} as {alias}")
        elif alias is None:
            missing = [nm for nm in names if nm not in have_types]
            if missing:
                add.append(f"from {parent} import {kind + ' ' if kind else ''}{', '.join(missing)}")
    line_start = src.rfind("\n", 0, pt.span[0]) + 1
    indent = re.match(r"[ \t]*", src[line_start:]).group(0)
    inner = indent + "  "
    block = " {\n" + "\n".join(inner + l if l.strip() else "" for l in body.split("\n")) + "\n" + indent + "}"
    edits = [(pt.span[0], pt.span[1], block)]
    if add:
        if hp.imports:
            at = hp.imports[-1][4][1]
            edits.append((at, at, "".join(l + "\n" for l in add)))
        else:
            nl = src.find("\n") + 1 if hp is p else 0
            edits.append((nl, nl, "\n" + "".join(l + "\n" for l in add)))
    new_src = src
    for a, b, t in sorted(edits, reverse=True):
        new_src = new_src[:a] + t + new_src[b:]
    ch = Change({holder: new_src}, deleted=[_norm(pt.path)])
    over = _overrides(read)
    over[str(holder)] = new_src
    _verify(before, libraries, p.fpath, Reader(over))
    ch.notes.append(f"wrote the body of {fmt_key(e.segs)} back into {_rel(holder, p.fpath)} and removed "
                    f"{_rel(pt.path, p.fpath)}; the CAEX XML and all IDs are unchanged")
    return ch
