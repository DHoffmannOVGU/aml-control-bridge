"""Keeping element IDs stable while AMLT text is edited.

AMLT keeps IDs in the ``ids { }`` table, keyed by element path. A path changes when an
element is renamed or moved, so this module makes sure an element keeps its ID through
such edits, whichever way they are made:

* ``rename``: a refactoring (the editor's F2). It renames the element and rewrites the
  table keys of the element and everything below it, plus every link end that would
  otherwise point elsewhere or become ambiguous.
* ``sync``: after edits by hand (any text editor, a git merge), it re-attaches table
  entries whose path no longer exists to the element they evidently belong to, and pins
  the IDs of new elements in the table so that a later rename cannot change them.

Rules for re-attaching an orphaned entry (one whose path no longer names an element),
applied from the top of the tree down:

1. Its parent was re-attached and the same relative path exists below the new parent
   (a renamed or moved container takes its children along).
2. Exactly one element without an ID of its own sits under the same parent with a new
   name (renamed), or has the same name under a new parent (moved).
3. Several candidates: the one under which most of the orphan's former children
   reappear wins, if there is a single best one.

Anything else is reported, never guessed: the entry stays and conversion to XML keeps
failing with an explanation until a person decides. New elements are not pinned while
any entry is unresolved, because pinning would hand the element a new ID for good.

A git merge conflict inside the ids table is resolved by keeping the lines of both
sides; lines that turn out stale are dropped when their ID is already attached
elsewhere. Conflicts in the model above the table are left to the person.
"""

from __future__ import annotations

import difflib
import json
import re
from dataclasses import dataclass, field

from .notation import (
    IDENT, KEYWORDS, NAMED, AmltError, Entry, IdLine, _libraries, _norm, _Parser, auto_id, find_containers, fmt_key,
    index, scoped, STDLIB,
)


# ----------------------------------------------------------------- matching

@dataclass
class Match:
    mapped: dict = field(default_factory=dict)      # IdLine -> Entry it belongs to now
    how: dict = field(default_factory=dict)         # IdLine -> "renamed" | "moved" | "renamed and moved"
    ambiguous: dict = field(default_factory=dict)   # IdLine -> [candidate Entry]
    unmatched: list = field(default_factory=list)   # IdLine with no candidate at all
    stale: dict = field(default_factory=dict)       # IdLine -> Entry that already holds its ID


def _key(e) -> tuple:
    return (tuple(e.segs), tuple(e.ifaces))


def _parent(key):
    segs, ifaces = key
    return (segs, ifaces[:-1]) if ifaces else (segs[:-1], ())


def _name(key):
    segs, ifaces = key
    return ifaces[-1] if ifaces else segs[-1]


def _under(key, top) -> tuple | None:
    """The rest of key below top, or None if key is not below top."""
    (ks, ki), (ts, ti) = key, top
    if not ti:
        if len(ks) > len(ts) and ks[:len(ts)] == ts:
            return (ks[len(ts):], ki)
        if ks == ts and ki:
            return ((), ki)
        return None
    if ks == ts and len(ki) > len(ti) and ki[:len(ti)] == ti:
        return ((), ki[len(ti):])
    return None


def _join(top, rest):
    (ts, ti), (rs, ri) = top, rest
    return (ts + rs, ti + ri) if not ti else (ts, ti + ri)


def match(parser: _Parser) -> Match:
    """Works out where orphaned ids entries belong (see the module docstring)."""
    m = Match()
    orphans = [i.line for i in parser.id_issues if i.code == "orphan"]
    if not orphans:
        return m
    entries = parser.entries
    holders = {e.node.get("ID"): e for e in entries if getattr(e.node, "id_src", None) in ("table", "inline")}
    pool = {_key(e): e for e in entries
            if getattr(e.node, "id_src", None) in (None, "derived") and not getattr(e.node, "no_id", False)}
    # a path that occurs twice cannot take a table entry
    counts: dict = {}
    for e in entries:
        counts[_key(e)] = counts.get(_key(e), 0) + 1
    pool = {k: e for k, e in pool.items() if counts[k] == 1}
    todo = []
    for ln in orphans:
        if ln.value in holders:
            m.stale[ln] = holders[ln.value]
        else:
            todo.append(ln)
    okey = {ln: (tuple(ln.segs), tuple(ln.ifaces)) for ln in todo}
    moves: list[tuple] = []  # (old key, new key) of re-attached entries
    # an instance element does not turn into a class: compare the kind of top-level container
    top = {_key(e)[0]: e.node.tag for e in entries if len(e.segs) == 1 and not e.ifaces}

    def remap(key):
        best = None
        for old, new in moves:
            if key == old:
                return new
            rest = _under(key, old)
            if rest is not None and (best is None or len(old[0]) + len(old[1]) > len(best[0][0]) + len(best[0][1])):
                best = (old, new, rest)
        return key if best is None else _join(best[1], best[2])

    for depth in sorted({len(k[0]) + len(k[1]) for k in okey.values()}):
        level = [ln for ln in todo if len(okey[ln][0]) + len(okey[ln][1]) == depth]
        choice: dict = {}
        for ln in level:
            k = okey[ln]
            moved = remap(k)
            if moved != k and moved in pool:
                choice[ln] = (pool[moved], "moved along with its parent")
                continue
            parent, name, iface = remap(_parent(k)), _name(k), bool(k[1])
            cands = []
            for ck, ce in pool.items():
                if bool(ck[1]) != iface or top.get(ck[0][:1]) != top.get(k[0][:1], top.get(ck[0][:1])):
                    continue
                if _parent(ck) == parent and _name(ck) != name:
                    cands.append((ce, "renamed"))
                elif _name(ck) == name and _parent(ck) != parent:
                    cands.append((ce, "moved"))
            if len(cands) > 1:
                # former children that reappear below a candidate are the evidence
                below = [okey[o] for o in todo if _under(okey[o], k) is not None]
                scores = []
                for ce, how in cands:
                    ck = _key(ce)
                    scores.append(sum(1 for b in below if _join(ck, _under(b, k)) in pool))
                best = max(scores)
                if best > 0 and scores.count(best) == 1:
                    cands = [cands[scores.index(best)]]
            if len(cands) == 1:
                choice[ln] = cands[0]
            elif cands:
                m.ambiguous[ln] = [c for c, _ in cands]
            else:
                m.unmatched.append(ln)
        claims: dict = {}
        for ln, (ce, _) in choice.items():
            claims.setdefault(id(ce), []).append(ln)
        for ln, (ce, how) in choice.items():
            if len(claims[id(ce)]) > 1:
                m.ambiguous[ln] = [ce]
                continue
            m.mapped[ln], m.how[ln] = ce, how
            moves.append((okey[ln], _key(ce)))
            pool.pop(_key(ce), None)
    return m


# ------------------------------------------------------------------ editing

@dataclass
class Result:
    text: str                                       # the new text (unchanged if nothing to do)
    notes: list = field(default_factory=list)       # what was done, for people
    problems: list = field(default_factory=list)    # (line, message): what needs a person
    files: dict = field(default_factory=dict)       # part file (Path) -> new text, for multi-file projects
    problem_files: dict = field(default_factory=dict)  # index into problems -> part file it is in
    warnings: list = field(default_factory=list)    # (line, message): worth a look, blocks nothing
    swaps: int = 0                                  # name swaps found (fixable with fix_swaps)

    def changed(self, old: str) -> bool:
        return self.text != old


def _apply(src: str, edits: list[tuple[int, int, str]]) -> str:
    out, last = [], len(src)
    for a, b, t in sorted(edits, key=lambda x: (x[0], x[1]), reverse=True):
        if b > last:
            raise AssertionError("overlapping edits")
        out.append(src[b:last])
        out.append(t)
        last = a
    out.append(src[:last])
    return "".join(reversed(out))


def _load(src: str, libraries, path=None, read=None) -> _Parser:
    p = _Parser(src, _libraries(libraries), lenient_ids=True, path=_norm(path) if path is not None else None,
                read=read)
    p.document()
    return p


def _split_edits(src: str, p: _Parser, edits: list) -> tuple[str, dict]:
    """Applies (file, start, end, text) edits: the entry's text, and {part file: new text}."""
    by: dict = {}
    for f, a, b, t in edits:
        by.setdefault(None if f is None or (p.fpath is not None and _norm(f) == p.fpath) else _norm(f), []).append((a, b, t))
    new = _apply(src, by.pop(None, []))
    return new, {f: _apply(p.read(f), es) for f, es in by.items()}


def _reader(p: _Parser, new_src: str, files: dict):
    if p.fpath is None:
        return p.read
    from .project import Reader

    over = dict(getattr(p.read, "overrides", {}))
    over.update({str(k): v for k, v in files.items()})
    over[str(p.fpath)] = new_src
    return Reader(over)


def _indent(src: str, p: _Parser) -> str:
    for ln in p.ids:
        a = ln.line_span[0]
        return src[a:ln.key_span[0]] if src[a:ln.key_span[0]].strip() == "" else "  "
    return "  "


def _table_edits(src: str, p: _Parser, add: list[tuple[Entry, str]], after_line) -> list:
    """Edits that put 'key = "id"' lines for the given entries into the ids table.

    Each line goes after the table line of the nearest entry before it in document
    order, so additions spread through the table and merge well."""
    if not add:
        return []
    ind = _indent(src, p)
    if p.ids_open is None:
        body = "".join(f"{ind}{fmt_key(e.segs, e.ifaces)} = {json.dumps(v)}\n" for e, v in add)
        lead = "" if src.endswith("\n") else "\n"
        return [(len(src), len(src), f"{lead}\n// Element IDs, keyed by path. Kept here so the model above stays "
                                      f"readable.\nids {{\n{body}}}\n")]
    order = {id(e.node): i for i, e in enumerate(p.entries)}
    anchors = sorted(((order[n], pos) for n, pos in after_line.items() if n in order), key=lambda x: x[0])
    table_start = p.ids_open.end
    nl = src.find("\n", table_start)
    head = nl + 1 if nl >= 0 and src[table_start:nl].strip() == "" else None
    groups: dict[int, list[str]] = {}
    for e, v in add:
        pos = None
        for i, ap in anchors:
            if i < order[id(e.node)]:
                pos = ap
            else:
                break
        if pos is None:
            pos = head if head is not None else table_start
        groups.setdefault(pos, []).append(f"{ind}{fmt_key(e.segs, e.ifaces)} = {json.dumps(v)}\n")
    edits = []
    for pos, lines in groups.items():
        t = "".join(lines)
        if pos == table_start and head is None:
            t = "\n" + t
        edits.append((pos, pos, t))
    return edits


def _inline_edit(e: Entry) -> tuple:
    return (getattr(e.node, "file", None), e.node.id_at, e.node.id_at, f" id {json.dumps(e.node.get('ID'))}")


def _entry(edits) -> list:
    return [(None,) + tuple(x) for x in edits]


def _pin_edits(src: str, p: _Parser, todo: list[Entry], after_line) -> tuple[list, int]:
    counts: dict = {}
    for e in p.entries:
        counts[_key(e)] = counts.get(_key(e), 0) + 1
    table, inline = [], []
    for e in todo:
        if counts[_key(e)] > 1:
            if hasattr(e.node, "id_at"):
                inline.append(_inline_edit(e))
        else:
            table.append((e, e.node.get("ID")))
    return _entry(_table_edits(src, p, table, after_line)) + inline, len(table) + len(inline)


def _drop(src: str, ln: IdLine) -> tuple:
    a, b = ln.line_span
    end = _value_end(src, ln)
    if src[a:ln.key_span[0]].strip() or src[end:b].strip():
        return (ln.key_span[0], end, "")  # shares its line with something else: remove only the entry
    return (a, b, "")


def _value_end(src: str, ln: IdLine) -> int:
    i = src.find('"', ln.key_span[1])
    j = i + 1
    while src[j] != '"':
        j += 2 if src[j] == "\\" else 1
    j += 1
    while j < len(src) and src[j] in " ,":
        j += 1
    return j


_MARK = re.compile(r"^(<<<<<<<|=======|>>>>>>>|\|\|\|\|\|\|\|)( .*)?$")


def resolve_merge_conflicts(src: str) -> tuple[str, int]:
    """Resolves git conflict blocks inside the ids table by keeping both sides.

    Returns the new text and the number of blocks resolved. A conflict above the table
    raises AmltError: that part of the model needs a person."""
    lines = src.split("\n")
    table = next((i for i, l in enumerate(lines) if re.match(r"ids\s*\{", l)), None)
    out, i, n = [], 0, 0
    while i < len(lines):
        l = lines[i]
        if not l.startswith("<<<<<<<"):
            out.append(l)
            i += 1
            continue
        if table is None or i < table:
            raise AmltError(i + 1, 1, "merge conflict in the model; resolve it there first (only conflicts "
                                      "inside the ids table are resolved automatically)")
        ours, base, theirs, part = [], [], [], "ours"
        i += 1
        while i < len(lines) and not lines[i].startswith(">>>>>>>"):
            if lines[i].startswith("|||||||"):
                part = "base"
            elif lines[i].startswith("======="):
                part = "theirs"
            else:
                {"ours": ours, "base": base, "theirs": theirs}[part].append(lines[i])
            i += 1
        if i >= len(lines):
            raise AmltError(len(lines), 1, "unterminated merge conflict")
        i += 1
        n += 1
        seen = set()
        for x in ours + theirs:
            if x.strip() and x not in seen:
                seen.add(x)
                out.append(x)
    return "\n".join(out), n


def sync(src: str, libraries=STDLIB, drop_deleted: bool = False, previous=None,
         fix_swaps: bool = False, path=None, read=None) -> Result:
    """Re-attaches orphaned ids entries and pins new elements (see the module docstring).

    src is the entry file of the project (at path); part files are read with read.

    previous is an earlier version of the text (the last saved one, or one from git). With
    it, names typed over by hand are caught: two elements that swapped names would otherwise
    swap IDs, because the table is keyed by name. fix_swaps gives the IDs back to the elements.
    In a multi-file project, previous may also be {file: earlier text} for any of its files."""
    res = Result(src)
    src2, merged = resolve_merge_conflicts(src)
    if merged:
        res.notes.append(f"resolved {merged} merge conflict(s) in the ids table by keeping the lines of both sides")
    p = _load(src2, libraries, path, read)
    m = match(p)
    edits = []
    allowed: set = set()
    if previous is not None:
        try:
            pp = _load_previous(previous, src2, libraries, p)
        except (AmltError, ValueError):
            pp = None
        if pp is not None:
            pairs, looks = compare(pp, p)
            res.swaps = len(pairs)
            for a, b in pairs:
                ka, kb = fmt_key(a.segs, a.ifaces), fmt_key(b.segs, b.ifaces)
                if fix_swaps:
                    edits.append((None, a.key_span[0], a.key_span[1], kb))
                    edits.append((None, b.key_span[0], b.key_span[1], ka))
                    allowed |= {id(a.node), id(b.node)}
                    res.notes.append(f"kept the IDs with the elements: {ka} and {kb} had swapped names")
                else:
                    res.problems.append((a.tok.line, f"{ka} and {kb} swapped names, so they swapped IDs too (the "
                                                     f"ids table is keyed by name). Sync with --fix-swaps (and the same "
                                                     f"--previous or --since) to give the IDs back to the elements; "
                                                     f"rename (F2) avoids this"))
            for ln, was in looks:
                res.warnings.append((ln.tok.line, f"{fmt_key(ln.segs, ln.ifaces)} now has the content that "
                                                  f"{fmt_key(*was)} had, but keeps the ID of the element that was "
                                                  f"called {_name((tuple(ln.segs), tuple(ln.ifaces)))}. If you renamed "
                                                  f"elements by typing, undo and use rename (F2)"))
    after_line = {id(ln.node): ln.line_span[1] for ln in p.ids if ln.node is not None}
    heads = [ln for ln in m.mapped if m.how[ln] != "moved along with its parent"]
    for ln, e in m.mapped.items():
        edits.append((None, ln.key_span[0], ln.key_span[1], fmt_key(e.segs, e.ifaces)))
        after_line[id(e.node)] = ln.line_span[1]
    for ln in heads:
        e, old = m.mapped[ln], (tuple(ln.segs), tuple(ln.ifaces))
        below = sum(1 for o in m.mapped if o is not ln and m.how[o] == "moved along with its parent"
                    and _under((tuple(o.segs), tuple(o.ifaces)), old) is not None)
        res.notes.append(f"kept the ID of {fmt_key(e.segs, e.ifaces)} ({m.how[ln]} from {fmt_key(ln.segs, ln.ifaces)})"
                         + (f" and the IDs of {below} element(s) below it" if below else ""))
    for ln, e in m.stale.items():
        edits.append((None,) + _drop(src2, ln))
        res.notes.append(f"removed the stale entry {fmt_key(ln.segs, ln.ifaces)}; its ID belongs to "
                         f"{fmt_key(e.segs, e.ifaces)}")
    for ln in m.unmatched:
        if drop_deleted:
            edits.append((None,) + _drop(src2, ln))
            res.notes.append(f"removed the entry of the deleted element {fmt_key(ln.segs, ln.ifaces)}")
        else:
            res.problems.append((ln.tok.line, f"no element at {fmt_key(ln.segs, ln.ifaces)}: if it was deleted, "
                                              f"delete this line (or sync with --drop-deleted); if it was renamed and "
                                              f"moved at once, edit the key to its new path"))
    for ln, cands in m.ambiguous.items():
        opts = ", ".join(fmt_key(c.segs, c.ifaces) for c in cands[:4])
        res.problems.append((ln.tok.line, f"no element at {fmt_key(ln.segs, ln.ifaces)}, and it is not clear which "
                                          f"element took its place ({opts}); edit the key to the right path"))
    for iss in p.id_issues:
        if iss.code != "orphan":
            if iss.file is not None:
                res.problem_files[len(res.problems)] = iss.file
            res.problems.append((iss.tok.line, iss.message))
    if not res.problems:
        mapped_nodes = {id(e.node) for e in m.mapped.values()}
        todo = [e for e in p.entries if getattr(e.node, "id_src", None) == "derived" and id(e.node) not in mapped_nodes]
        pins, count = _pin_edits(src2, p, todo, after_line)
        edits += pins
        if count:
            res.notes.append(f"pinned the IDs of {count} new element(s)")
    elif any(getattr(e.node, "id_src", None) == "derived" for e in p.entries):
        res.notes.append("new elements were not pinned yet, because some IDs above need a decision first")
    res.text, res.files = _split_edits(src2, p, edits)
    if (res.text != src or res.files) and not res.problems:
        _verify_same_ids(res.text, libraries, p, allowed=allowed, read=_reader(p, res.text, res.files))
    return res


def _fingerprint(n) -> str:
    """An element's content without its own name and without IDs, to recognise it."""
    def walk(x, top):
        attrs = [(k, v) for k, v in x.attrs if k != "ID" and not (top and k == "Name")
                 and not k.startswith("RefPartnerSide")]
        kids = [walk(c, False) for c in x.children if hasattr(c, "tag")]
        return f"<{x.tag} {attrs} {x.text!r} {kids}>"
    return walk(n, True)


def compare(prev: _Parser, cur: _Parser):
    """Finds table entries whose element was swapped with another by typing over names.

    Returns (pairs, looks): pairs of IdLines that swapped names exactly, and (IdLine,
    former key) for an entry whose element now has the unique former content of another."""
    old = {}
    for e in prev.entries:
        old.setdefault(_key(e), []).append(e)
    old_fp = {k: _fingerprint(v[0].node) for k, v in old.items() if len(v) == 1}
    by_fp: dict = {}
    for k, f in old_fp.items():
        by_fp.setdefault(f, []).append(k)
    lines = {(tuple(ln.segs), tuple(ln.ifaces)): ln for ln in cur.ids if ln.node is not None}
    old_ids = {k: v[0].node.get("ID") for k, v in old.items() if len(v) == 1}
    moved_to: dict = {}
    for k, ln in lines.items():
        if k not in old_fp or old_ids.get(k) != ln.value:
            continue
        f = _fingerprint(ln.node)
        if f == old_fp[k]:
            continue
        same = by_fp.get(f, [])
        if len(same) == 1 and same[0] != k:
            moved_to[k] = same[0]
    pairs, seen, looks = [], set(), []
    for k, q in moved_to.items():
        if k in seen:
            continue
        if moved_to.get(q) == k and q in lines:
            pairs.append((lines[k], lines[q]))
            seen |= {k, q}
    for k, q in moved_to.items():
        if k not in seen:
            looks.append((lines[k], q))
    return pairs, looks


def _load_previous(previous, src, libraries, p: _Parser) -> _Parser:
    """The project as it was: previous is the entry's earlier text, or {file: earlier text}."""
    if isinstance(previous, str):
        return _load(resolve_merge_conflicts(previous)[0], libraries, p.fpath, p.read)
    from .project import Reader

    over = dict(getattr(p.read, "overrides", {}))
    over.update({str(_norm(k)): v for k, v in previous.items()})
    old = over.get(str(p.fpath), src) if p.fpath is not None else src
    return _load(resolve_merge_conflicts(old)[0], libraries, p.fpath, Reader(over) if p.fpath is not None else None)


def _verify_same_ids(new_src, libraries, old_parser, all_ids=False, allowed=frozenset(), read=None):
    """Safety net: an edit made here never changes an ID that was in the text, and a
    rename (all_ids) changes no ID at all. Raises before anything is written."""
    new = _Parser(new_src, _libraries(libraries), path=old_parser.fpath, read=read or old_parser.read)
    new.document()  # strict: raises if anything is left unresolved
    before, after = old_parser.entries, new.entries
    if len(before) != len(after):
        raise AssertionError("internal error: the edit changed the model; nothing was written")
    for b, a in zip(before, after):
        if id(b.node) in allowed:
            continue
        if b.node.get("ID") != a.node.get("ID") and (all_ids or getattr(b.node, "id_src", None) in ("table", "inline")):
            raise AssertionError(f"internal error: the edit would change the ID of {fmt_key(a.segs, a.ifaces)}; "
                                 f"nothing was written")


# ------------------------------------------------------------------- rename

RENAMABLE = ("InternalElement", "ExternalInterface", "InstanceHierarchy")


def _quote_name(name: str, p: _Parser) -> str:
    return name if IDENT.match(name) and name not in KEYWORDS and name not in p.types else json.dumps(name, ensure_ascii=False)


def entry_at(p: _Parser, offset: int, file=None) -> Entry | None:
    """The element whose name is at offset in file (None or the entry's path: the entry file)."""
    f = None if file is None or (p.fpath is not None and _norm(file) == p.fpath) else _norm(file)
    for e in p.entries:
        a, b = getattr(e.node, "name_span", (-1, -1))
        nf = getattr(e.node, "file", None)
        if a <= offset <= b and (nf is None if f is None else nf is not None and _norm(nf) == f):
            return e
    return None


def find_entry(p: _Parser, path: str) -> Entry:
    """An element by its path, or by the end of its path when that is unique ('Cell/Robot.Power')."""
    from .notation import lex

    toks = [t for t in lex(path) if t.kind != "eof"]
    segs, ifaces, cur = [], [], None
    for t in toks:
        if t.kind == "punct" and t.val in "/.":
            cur = t.val
            continue
        v = t.val
        if cur == "." or (ifaces and cur != "/"):
            ifaces.append(v)
        else:
            segs.append(v)
        cur = None
    hits = [e for e in p.entries if tuple(e.ifaces) == tuple(ifaces)
            and len(segs) <= len(e.segs) and tuple(e.segs[len(e.segs) - len(segs):]) == tuple(segs)]
    if not hits:
        raise ValueError(f"no element at {path}")
    if len(hits) > 1:
        raise ValueError(f"{path} is ambiguous ({', '.join(fmt_key(h.segs, h.ifaces) for h in hits[:3])}); "
                         f"write more of the path")
    return hits[0]


def rename(src: str, target: Entry | str | int, new_name: str, libraries=STDLIB, path=None, read=None,
           file=None) -> Result:
    """Renames an element and keeps its ID and the IDs below it; link ends follow.

    target is a path, an offset (inside the element's name) into src or, in a project, into
    the part file ``file``, or an Entry. src is the entry file of the project (at path)."""
    p = _load(src, libraries, path, read)
    res = Result(src)
    if p.id_issues:
        raise ValueError("the ids table needs attention first (run 'amlbridge ids sync'): " + p.id_issues[0].message)
    if isinstance(target, int):
        e = entry_at(p, target, file)
        if e is None:
            raise ValueError("no element name at this position")
    elif isinstance(target, str):
        e = find_entry(p, target)
    else:
        e = target
    if e.node.tag not in RENAMABLE:
        raise ValueError(f"renaming {e.node.tag} is not supported yet: other elements refer to classes and libraries "
                         f"by path, and that refactoring is not built")
    if getattr(e.node, "origin", None) is not None:
        raise ValueError(f"{e.node.get('Name')} comes from the class of the element it is in; rename it in the "
                         f"class, and every instance follows")
    if not hasattr(e.node, "name_span"):
        raise ValueError("this element has no name in the text to rename")
    if not new_name:
        raise ValueError("the new name is empty")
    old_key = _key(e)
    if _name(old_key) == new_name:
        return res
    if e.ifaces:
        new_key = (old_key[0], old_key[1][:-1] + (new_name,))
    else:
        new_key = (old_key[0][:-1] + (new_name,), ())
    if any(_key(x) == new_key for x in p.entries):
        raise ValueError(f"{fmt_key(*new_key)} exists already")

    # Copies of a class element in the instances of the class are renamed with it.
    def copied_from(n):
        while n is not None:
            if n is e.node:
                return True
            n = getattr(n, "origin", None)
        return False

    twins = [x for x in p.entries if x.node is not e.node and copied_from(getattr(x.node, "origin", None))]
    pairs = [(old_key, new_key)]
    for x in twins:
        tk = _key(x)
        pairs.append((tk, (tk[0], tk[1][:-1] + (new_name,)) if x.ifaces else (tk[0][:-1] + (new_name,), ())))
    for _, nk in pairs[1:]:
        if any(_key(x) == nk for x in p.entries):
            raise ValueError(f"{fmt_key(*nk)} exists already")

    def moved(key):
        for ok, nk in pairs:
            if key == ok:
                return nk
            rest = _under(key, ok)
            if rest is not None:
                return _join(nk, rest)
        return key

    edits = [(getattr(e.node, "file", None), e.node.name_span[0], e.node.name_span[1], _quote_name(new_name, p))]
    for x in twins:
        if hasattr(x.node, "name_span"):  # the instance writes something for this element
            edits.append((getattr(x.node, "file", None), x.node.name_span[0], x.node.name_span[1],
                          _quote_name(new_name, p)))
    after_line = {}
    for ln in p.ids:
        k = (tuple(ln.segs), tuple(ln.ifaces))
        nk = moved(k)
        if nk != k:
            edits.append((None, ln.key_span[0], ln.key_span[1], fmt_key(*nk)))
        if ln.node is not None:
            after_line[id(ln.node)] = ln.line_span[1]
    # IDs that come from the path would change: write them into the table under the new path
    renamed_entries = []
    for x in p.entries:
        nk = moved(_key(x))
        renamed_entries.append(Entry(x.node, nk[0], nk[1]))
    todo = [Entry(x.node, *moved(_key(x))) for x in p.entries
            if getattr(x.node, "id_src", None) == "derived" and moved(_key(x)) != _key(x)]
    counts: dict = {}
    for x in renamed_entries:
        counts[_key(x)] = counts.get(_key(x), 0) + 1
    table = [(x, x.node.get("ID")) for x in todo if counts[_key(x)] == 1]
    edits += _entry(_table_edits(src, p, table, after_line))
    edits += [_inline_edit(x) for x in todo if counts[_key(x)] > 1 and hasattr(x.node, "id_at")]
    new_seg = {id(x.node): x.segs for x in renamed_entries if x.is_container}
    # link ends: keep what is written if it still names the same element, else write the shortest unique path
    for pd in p.pending:
        if pd.target is None:
            continue
        tgt = next(x for x in renamed_entries if x.node is pd.target.node)
        sc = new_seg.get(id(pd.scope))

        def finds(tail):
            hits = find_containers(renamed_entries, tail)
            return scoped(hits, sc) or hits

        hits = finds(pd.tail)
        if len(hits) == 1 and hits[0].node is tgt.node:
            continue
        for k in range(1, len(tgt.segs) + 1):
            if [h.node for h in finds(tgt.segs[-k:])] == [tgt.node]:
                edits.append((pd.file, pd.span[0], pd.span[1], fmt_key(tgt.segs[-k:], (pd.iface,))))
                break
    if e.ifaces and len(e.ifaces) == 1:
        # links name an interface as 'Element.Interface': ends at the renamed interface follow
        owner = next((x for x in p.entries if x.is_container and x.segs == e.segs), None)
        for pd in p.pending:
            if pd.target is not None and owner is not None and pd.target.node is owner.node and pd.iface == old_key[1][0]:
                tgt = next(x for x in renamed_entries if x.node is owner.node)
                written = [ed for ed in edits if ed[0] == pd.file and ed[1:3] == pd.span]
                tail = pd.tail
                if written:
                    edits.remove(written[0])
                    tail = tgt.segs[-len(_parse_tail(written[0][3])):]
                edits.append((pd.file, pd.span[0], pd.span[1], fmt_key(tail, (new_name,))))
    n_links = sum(1 for f, a, b, t in edits if any(pd.file == f and pd.span == (a, b) for pd in p.pending))
    res.text, res.files = _split_edits(src, p, edits)
    _verify_same_ids(res.text, libraries, p, all_ids=True, read=_reader(p, res.text, res.files))
    res.notes.append(f"renamed {fmt_key(*old_key)} to {fmt_key(*new_key)}"
                     + (f"; {len(table)} ID(s) pinned" if table else "")
                     + (f"; {n_links} link end(s) updated" if n_links else ""))
    return res


def _parse_tail(text: str) -> list:
    from .notation import lex

    return [t for t in lex(text.rsplit(".", 1)[0]) if t.kind in ("ident", "str")]


def typed_names(prev: _Parser, cur: _Parser) -> list[tuple[Entry, str]]:
    """Elements whose name was typed over since prev: (entry now, former name).

    The two trees are walked side by side; siblings are paired by position where both
    versions have the same kinds of children in the same order, so a rename by typing (or
    a swap of names) shows up while the structure stays the same."""
    cur_entry = {id(e.node): e for e in cur.entries}
    out = []

    def named(n):
        return [c for c in n.elements if c.get("Name") is not None and (c.tag in NAMED or c.tag == "ExternalInterface")]

    def walk(a, b):
        ka, kb = named(a), named(b)
        if [c.tag for c in ka] != [c.tag for c in kb]:
            by_name = {c.get("Name"): c for c in ka}
            for c in kb:
                if c.get("Name") in by_name:
                    walk(by_name[c.get("Name")], c)
            return
        for x, y in zip(ka, kb):
            if x.get("Name") != y.get("Name") and id(y) in cur_entry and hasattr(y, "name_span") \
                    and y.tag in RENAMABLE:
                out.append((cur_entry[id(y)], x.get("Name")))
            walk(x, y)

    walk(prev.doc_root, cur.doc_root)
    return out


# -------------------------------------------------------------------- check

def check(src: str, libraries=STDLIB, previous=None, path=None, read=None) -> Result:
    """What sync would do, without changing anything."""
    res = sync(src, libraries, previous=previous, path=path, read=read)
    out = Result(src, list(res.notes), list(res.problems), problem_files=dict(res.problem_files),
                 warnings=list(res.warnings), swaps=res.swaps)
    if res.text != src or res.files:
        out.notes.insert(0, "the ids table is not in sync with the model; 'amlbridge ids sync' fixes it")
    return out


# ------------------------------------------------------------- for editors

def line_edits(old: str, new: str) -> list[dict]:
    """The change from old to new as whole-line replacements: {start, end, text},
    where start/end are 0-based line numbers (end exclusive)."""
    a, b = old.splitlines(keepends=True), new.splitlines(keepends=True)
    out = []
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if op != "equal":
            out.append({"start": i1, "end": i2, "text": "".join(b[j1:j2])})
    return out


def utf16_to_index(src: str, offset: int) -> int:
    """An editor offset (UTF-16 code units) as an index into src."""
    n = 0
    for i, ch in enumerate(src):
        if n >= offset:
            return i
        n += 2 if ord(ch) > 0xFFFF else 1
    return len(src)
