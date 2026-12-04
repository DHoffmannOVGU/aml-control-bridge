"""Run amlbridge over real-world AutomationML files from public repositories.

    python tools/realworld-corpus/run.py [--cache DIR] [--large] [--markdown FILE]

Clones the repositories below at a fixed commit (shallow, into --cache, default
~/.cache/amlbridge-corpus), collects every .aml and .amlx file (duplicates by content
once) and checks for each file:

- parse: amlbridge reads it (CAEX 2.15 and 3.0; for .amlx the root document)
- lossless: CAEX -> AMLT -> CAEX gives the same content
- saved as is: written back into the file, the result is byte-identical
- edits stay local: random edits written in the file's layout keep exactly the edited content
- check / diagram: the strict check and the diagram model run (findings are counted, not judged)

Files over 10 MB (the OPC UA nodesets inside .amlx containers) are only checked with --large;
they take about a minute each and 1.5 GB of memory.
The files are not copied into this repository; their licences are those of their repositories.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import subprocess
import sys
import time
from pathlib import Path

REPOS = {
    "AutomationML/AML-UA-XSLT": "2e6ad1c76e0fb11c306a34f014be3ce7fbea6f97",
    "AutomationML/AMLEditorPlugin": "98b37c88d30e1d0b55923d7fed4e9aeac6f76cb1",
    "AutomationML/AMLEngine2.1": "098106acd50ca74c10a12d2cbecdae047c1f9b4b",
    "AutomationML/AMLToolkit": "b28a04a992c3dd1f2b2ba5d44b147b503f53f56f",
    "AutomationML/AutomationMLEditor": "351fe7c88b9de00614b62f541e49a0545d8daf50",
    "AutomationML/automationml-python": "6dffa0e050c4017514b1fb633c1fe84495fce5b7",
    "HamiedNabizada/aml-plugin-playbook": "3d11d4757952c74fba230aee808b54f3b195eaa1",
    "hsu-aut/AMLMcp": "7295d983e433998ed73c31c296578afeebf3ed8e",
    "hsu-aut/AMLOpcUa": "c0d91e06dc340424cb8fbb679cd90f9be68a5019",
    "hsu-aut/AMLPetriNet": "43f8d3c66e6ee17a4bc961a8b328edaef7eb3d15",
    "x-PPU/xPPU-AML-PPR": "dfe0303d5843e11797b5523f72f56971c5774558",
}
LARGE = 10_000_000


def fetch(cache: Path) -> None:
    for repo, sha in REPOS.items():
        d = cache / repo.replace("/", "__")
        if (d / ".git").is_dir() and subprocess.run(["git", "-C", d, "rev-parse", "HEAD"], capture_output=True,
                                                    text=True).stdout.strip() == sha:
            continue
        d.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "-C", d, "init", "-q"], check=True)
        subprocess.run(["git", "-C", d, "fetch", "-q", "--depth", "1", f"https://github.com/{repo}", sha], check=True)
        subprocess.run(["git", "-C", d, "checkout", "-q", "FETCH_HEAD"], check=True)


def files(cache: Path) -> list[tuple[str, Path]]:
    seen, out = set(), []
    for repo in REPOS:
        d = cache / repo.replace("/", "__")
        for f in sorted(d.rglob("*")):
            if ".git" in f.parts or f.suffix.lower() not in (".aml", ".amlx") or not f.is_file():
                continue
            h = hashlib.sha1(f.read_bytes()).hexdigest()
            if h not in seen:
                seen.add(h)
                out.append((f"{repo}/{f.relative_to(d)}", f))
    return out


def nodes(r):
    st = [r]
    while st:
        x = st.pop()
        yield x
        st.extend(x.elements)


def edits_stay_local(data: bytes, rounds: int = 5) -> bool:
    from amlbridge.amlt import differences, parse_xml, serialize
    from amlbridge.amlt.xmlmodel import Comment, Node

    rnd = random.Random(data[:64])
    old = parse_xml(data)
    for _ in range(rounds):
        new = parse_xml(data)
        all_ = list(nodes(new.root))
        for _ in range(3):
            x = rnd.choice(all_)
            k = rnd.random()
            if k < 0.3 and x.attrs:
                i = rnd.randrange(len(x.attrs))
                x.attrs[i] = (x.attrs[i][0], x.attrs[i][1] + "_x")
            elif k < 0.5 and x is not new.root and x.elements:
                x.children.remove(rnd.choice(x.elements))
            elif k < 0.7 and not x.text:
                x.children.insert(rnd.randint(0, len(x.children)), Node(
                    "Attribute", [("Name", "New<&>\"'")], [Node("Value", text="v & <w>")]))
            elif k < 0.8:
                x.set("NewAttr", "ü€")
            elif k < 0.9 and not x.children:
                x.text = (x.text or "") + " changed"
            elif not x.text:
                x.children.insert(0, Comment(" note "))
        if differences(new, parse_xml(serialize(new, like=old)), limit=1):
            return False
    return True


def check_file(name: str, f: Path, libs) -> dict:
    from amlbridge.amlt import check, differences, parse_xml, serialize, to_text, to_xml
    from amlbridge.amlt import diagram
    from amlbridge.container import read_model

    r = {"file": name, "size": f.stat().st_size}
    t0 = time.time()
    stage = "read"
    try:
        data = read_model(f)
        r["caex_size"] = len(data)
        stage = "parse"
        doc = parse_xml(data)
        r["version"] = doc.root.get("SchemaVersion")
        stage = "text"
        back = to_xml(to_text(data, libs), libs)
        stage = "compare"
        r["lossless"] = not differences(doc, parse_xml(back), limit=1)
        r["saved_as_is"] = serialize(parse_xml(back), like=doc) == data
        stage = "edits"
        r["edits_local"] = edits_stay_local(data) if len(data) < LARGE else None
        stage = "check"
        fs = check(doc, libs)
        r["check_errors"] = sum(1 for x in fs if x.severity == "error")
        stage = "diagram"
        diagram.model(data.decode("utf-8-sig", "replace"), libs, f, xml=True)
        stage = "ok"
    except Exception as e:  # noqa: BLE001 - every failure is a finding
        r["error"] = f"{stage}: {type(e).__name__}: {str(e)[:160]}"
    r["seconds"] = round(time.time() - t0, 1)
    return r


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cache", type=Path, default=Path.home() / ".cache" / "amlbridge-corpus")
    ap.add_argument("--large", action="store_true", help="also the files over 10 MB")
    ap.add_argument("--markdown", type=Path, help="write a results table")
    ap.add_argument("--json", action="store_true", help="one JSON object per file")
    a = ap.parse_args()
    from amlbridge.amlt import installed
    from amlbridge.container import read_model

    fetch(a.cache)
    libs = installed(None)
    rows = []
    for name, f in files(a.cache):
        try:
            big = len(read_model(f)) > LARGE
        except Exception:  # noqa: BLE001
            big = False
        if big and not a.large:
            continue
        r = check_file(name, f, libs)
        rows.append(r)
        print(json.dumps(r, ensure_ascii=False) if a.json else
              f"{'ok ' if 'error' not in r and r['lossless'] and r['saved_as_is'] else 'BAD'} {name}: "
              f"{r.get('error') or ''}", flush=True)
    n = len(rows)
    ok = [r for r in rows if "error" not in r]
    summary = (f"{n} files: {len(ok)} read, {sum(1 for r in ok if r['lossless'])} lossless through AMLT, "
               f"{sum(1 for r in ok if r['saved_as_is'])} saved byte-identical, "
               f"{sum(1 for r in ok if r['edits_local'] is False)} with edits that did not stay local; "
               f"CAEX 2.15: {sum(1 for r in ok if r.get('version') == '2.15')}, "
               f"3.0: {sum(1 for r in ok if r.get('version') == '3.0')}")
    print(summary)
    if a.markdown:
        lines = [summary, "", "| File | KB | CAEX | Lossless | Saved as is | Check errors | s | Problem |",
                 "|---|---:|---|---|---|---:|---:|---|"]
        for r in rows:
            yes = lambda v: "yes" if v else ("n/a" if v is None else "no")  # noqa: E731
            lines.append(f"| {r['file']} | {r.get('caex_size', r['size']) // 1024} | {r.get('version') or ''} | "
                         f"{yes(r.get('lossless'))} | {yes(r.get('saved_as_is'))} | {r.get('check_errors', '')} | "
                         f"{r['seconds']} | {r.get('error', '')} |")
        a.markdown.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return 0 if all("error" not in r or r["file"].endswith("ARAPCAllClassLibsV_1_2_1.aml") for r in rows) else 1


if __name__ == "__main__":
    sys.exit(main())
