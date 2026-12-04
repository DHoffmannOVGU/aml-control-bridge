"""Compare amlbridge's standard check with the official AutomationML engine.

    python tools/aml-reference/compare.py REFERENCE.jsonl [--show]

REFERENCE.jsonl is the output of the reference tool (``dotnet run --project
tools/aml-reference -- FILE.aml ...``). For each file the engine's results and amlbridge's
standard findings are put into the same categories and matched by element (line) or, for
categories that amlbridge reports once per library or file, by file. The report lists
what the engine found and amlbridge did not ("missed"), and errors amlbridge found that the
engine does not check ("extra"). tests/test_standard.py runs this on recorded verdicts.
"""

from __future__ import annotations

import json
import sys
from collections import defaultdict
from pathlib import Path

# engine result -> amlbridge category; (type, start of info) is matched in order
ENGINE = [
    (("IDValidation", "not unique"), "duplicate-id"),
    (("IDValidation", ""), "missing-id"),
    (("ClassPathValidation", ""), "ambiguous-path"),
    (("NameValidation", ""), "duplicate-name"),
    (("IDReferenceValidation", ""), "id-reference"),
    (("PathReferenceValidation", ""), "path-reference"),
    (("FileReferenceValidation", ""), "external-file"),
    (("MissingAliasReferenceValidation", "removable"), None),   # style hint: alias of a library already merged
    (("MissingAliasReferenceValidation", ""), "unknown-alias"),
    (("RoleAttributeReferenceValidation", ""), "mapping"),
    (("SystemUnitClassAttributeReferenceValidation", ""), "mapping"),
    (("RoleInterfaceReferenceValidation", ""), "mapping"),
    (("SystemUnitClassInterfaceReferenceValidation", ""), "mapping"),
    (("AutomationMLMetaDataValidation", ""), "metadata"),
]
OURS = {
    "duplicate-id": "duplicate-id", "missing-id": "missing-id", "ambiguous-path": "ambiguous-path",
    "duplicate-name": "duplicate-name", "link-end": "id-reference", "mirror-target": "id-reference",
    "unknown-class": "path-reference", "wrong-kind": "path-reference", "library-not-in-file": "path-reference",
    "library-not-loaded": "path-reference", "empty-reference": "path-reference",
    "external-file": "external-file", "unknown-alias": "unknown-alias",
    "mapping-attribute": "mapping", "mapping-interface": "mapping", "metadata": "metadata", "schema": "schema",
}
# errors amlbridge reports that the engine's validator does not check (docs/standard-coverage.md)
BEYOND_ENGINE = {"cyclic-inheritance", "attribute-value", "link-direction", "link-category", "link-cardinality"}
# categories amlbridge reports once per file (or library) instead of once per reference
PER_FILE = {"metadata", "schema", "external-file"}
# a missing external file explains every unresolved path through its alias
EXPLAINS = {"external-file": {"path-reference", "unknown-alias"}, "unknown-alias": {"path-reference"}}


def engine_quirk(item: dict, node, doc=None, file: Path | None = None) -> str | None:
    """Engine results that are wrong by the standard, so amlbridge does not repeat them.
    Each one is listed in docs/standard-coverage.md."""
    if item["type"] == "PathReferenceValidation" and "alias" in (item.get("info") or "") and file is not None:
        alias = (node.get(item.get("attribute") or "") or "").split("@", 1)[0]
        ext = next((e.get("Path") for e in doc.root.elements if e.tag == "ExternalReference" and e.get("Alias") == alias), None)
        if ext and (file.parent / ext).is_file():
            return "the engine's validator does not open the files an ExternalReference names; amlbridge does"
    if item["type"] == "IDReferenceValidation" and node.tag == "InternalLink":
        side = node.get(item.get("attribute") or "") or ""
        id_, _, name = side.partition(":")
        if id_.startswith("{"):
            return "the engine does not resolve an ID written with braces ({guid}) in a link"
        if "." in name:
            return "the engine reads a dot in an interface name as a path separator"
    return None


def engine_category(item: dict) -> str | None:
    if item.get("attribute") == "RefAttributeType":
        return "path-reference"   # the engine files attribute types under ID references
    for (typ, start), cat in ENGINE:
        if item["type"] == typ and (item.get("info") or "").startswith(start):
            return cat
    return "unmapped:" + item["type"]


def node_at(doc, path: str):
    """The node of ``doc`` at the engine's index path (/CAEXFile/Tag[i]/...)."""
    n = doc.root
    for part in path.strip("/").split("/")[1:]:
        tag, _, rest = part.partition("[")
        i = int(rest.rstrip("]"))
        n = [c for c in n.elements if c.tag == tag][i]
    return n


def compare(ref: dict, file: Path | None = None, libs=None) -> dict:
    """{"missed": [...], "extra": [...], "agreed": n} for one file's reference verdict."""
    from amlbridge.amlt import check, installed, parse_xml

    file = Path(file or ref["file"])
    doc = parse_xml(file.read_bytes())
    libs = libs if libs is not None else installed(file)
    ours = [f for f in check(doc, libs, profile="standard", path=file) if f.rule in ("schema", "aml")]
    mine = defaultdict(set)      # category -> lines
    for f in ours:
        cat = OURS.get(f.code, f.code)
        mine[cat].add(f.line)
    theirs = defaultdict(set)
    unmapped, quirks = [], []
    for item in ref.get("validator", []):
        cat = engine_category(item)
        if cat is None:
            continue
        if cat.startswith("unmapped:"):
            unmapped.append(item)
            continue
        node = node_at(doc, item["path"]) if item.get("path") else doc.root
        quirk = engine_quirk(item, node, doc, file)
        if quirk:
            quirks.append((cat, node.line, quirk))
            continue
        theirs[cat].add(node.line)
    if ref.get("schema"):
        theirs["schema"].add(0)
    missed, extra, agreed = [], [], 0
    explained = set().union(*(EXPLAINS[c] for c in EXPLAINS if mine.get(c)))
    for cat, lines in theirs.items():
        if cat in PER_FILE or cat == "path-reference" and mine.get(cat):
            ok = bool(mine.get(cat)) or cat in explained
            agreed += ok
            if not ok:
                missed.append((cat, sorted(lines)))
            continue
        for line in sorted(lines):
            if line in mine.get(cat, set()) or cat in explained:
                agreed += 1
            else:
                missed.append((cat, line))
    for f in ours:
        cat = OURS.get(f.code, f.code)
        if f.severity != "error" or f.code in BEYOND_ENGINE:
            continue
        if cat in PER_FILE or cat == "path-reference":
            if not theirs.get(cat):
                extra.append((f.code, f.line, f.message))
        elif f.line not in theirs.get(cat, set()) and not (cat == "unknown-alias" and f.line in theirs.get("path-reference", set())):
            extra.append((f.code, f.line, f.message))
    return {"missed": missed, "extra": extra, "agreed": agreed, "unmapped": unmapped, "quirks": quirks}


def main(argv: list[str]) -> int:
    show = "--show" in argv
    total_missed = total_extra = 0
    for line in Path(argv[0]).read_text(encoding="utf-8").splitlines():
        ref = json.loads(line)
        name = Path(ref["file"]).name
        if ref.get("exception"):
            print(f"{name}: the engine cannot read it: {ref['exception'][:120]}")
            continue
        try:
            r = compare(ref)
        except Exception as e:  # noqa: BLE001 - report and go on
            print(f"{name}: amlbridge cannot read it: {e}")
            continue
        total_missed += len(r["missed"])
        total_extra += len(r["extra"])
        verdict = "agrees" if not r["missed"] and not r["extra"] else "DIFFERS"
        q = f", {len(r['quirks'])} engine quirk(s)" if r["quirks"] else ""
        print(f"{name}: {verdict} ({r['agreed']} agreed, {len(r['missed'])} missed, {len(r['extra'])} extra{q})")
        if show:
            for m in r["missed"]:
                print(f"    missed {m}")
            for e in r["extra"]:
                print(f"    extra  {e[0]} line {e[1]}: {e[2][:140]}")
            for q in r["quirks"]:
                print(f"    quirk  {q}")
            for u in r["unmapped"]:
                print(f"    unmapped {u}")
    print(f"total: {total_missed} missed, {total_extra} extra")
    return 1 if total_missed or total_extra else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
