"""The user's library folder: AutomationML libraries that were added or downloaded on this
machine, next to the ones that ship with amlbridge.

The association's application recommendation (AR), best practice (BPR) and whitepaper
libraries are published by AutomationML e.V. as zip files without stated redistribution
terms, so amlbridge does not ship them. ``amlbridge library download`` fetches one from the
association's download archive on the user's machine instead, and ``amlbridge library add``
takes a file the user already has (.aml, .amlx or .zip).

Every class or attribute type library found in such a file is stored as a CAEX file of its
own (``<folder>/<library>.aml``) with the document's header, so it loads quickly and can be
replaced on its own. ``sources.json`` in the folder records where each library came from.
A library stored here replaces a bundled library of the same name.

The folder is ``~/.amlbridge/libraries`` unless ``AMLBRIDGE_LIBRARIES`` names another.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import zipfile
from datetime import datetime, timezone
from importlib import resources
from pathlib import Path

from .check import ATTRIBUTE_LIB_TAG, LIB_TAGS
from .xmlmodel import Document, Node, XmlError, parse as parse_xml, serialize

MANIFEST = "sources.json"
MAX_BYTES = 256 * 1024 * 1024   # uncompressed bytes read from one archive, nested archives included
MAX_DEPTH = 3                   # zip in zip in zip


def folder() -> Path:
    env = os.environ.get("AMLBRIDGE_LIBRARIES", "").strip()
    return Path(env).expanduser() if env else Path.home() / ".amlbridge" / "libraries"


def manifest(where: Path | None = None) -> dict:
    f = (where or folder()) / MANIFEST
    try:
        return json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def files(where: Path | None = None) -> list[Path]:
    d = where or folder()
    return sorted(p for p in d.glob("*.aml")) if d.is_dir() else []


# ---- what ships, and what can be downloaded


def bundled() -> dict:
    """Where each bundled standard library came from (stdlib/LIBRARIES.json)."""
    f = resources.files("amlbridge.amlt").joinpath("stdlib", "LIBRARIES.json")
    return {x["name"]: x for x in json.loads(f.read_text(encoding="utf-8"))["libraries"]}


def catalogue() -> list[dict]:
    """The association's library downloads that ``download`` knows (stdlib/association-downloads.json)."""
    f = resources.files("amlbridge.amlt").joinpath("stdlib", "association-downloads.json")
    return json.loads(f.read_text(encoding="utf-8"))["downloads"]


def find_download(key: str) -> dict:
    items = catalogue()
    hits = [d for d in items if d["id"].lower() == key.lower()]
    if not hits:
        hits = [d for d in items if key.lower() in d["id"].lower() or key.lower() in d["title"].lower()]
    if len(hits) != 1:
        known = ", ".join(d["id"] for d in items)
        what = "matches more than one download" if hits else "is not a known download"
        raise ValueError(f"'{key}' {what}. Known: {known}")
    return hits[0]


# ---- reading library files out of .aml, .amlx and .zip


def _documents(name: str, data: bytes, depth: int = 0, budget: list[int] | None = None):
    """Yields (name, Document) for every CAEX document in a file, looking into archives."""
    budget = budget if budget is not None else [MAX_BYTES]
    low = name.lower()
    if low.endswith((".zip", ".amlx")) or data[:4] == b"PK\x03\x04":
        if depth >= MAX_DEPTH:
            return
        try:
            z = zipfile.ZipFile(io.BytesIO(data))
        except zipfile.BadZipFile:
            return
        for info in z.infolist():
            inner = info.filename
            if info.is_dir() or "__MACOSX" in inner:
                continue
            if not inner.lower().endswith((".aml", ".amlx", ".zip", ".xml")):
                continue
            if info.file_size > budget[0]:
                raise ValueError(f"{name}: {inner} is too large to read ({info.file_size} bytes)")
            budget[0] -= info.file_size
            yield from _documents(f"{name}!{inner}", z.read(info), depth + 1, budget)
        return
    if not low.endswith((".aml", ".xml")):
        return
    try:
        doc = parse_xml(data)
    except XmlError:
        return
    if doc.root.tag.split(":")[-1] == "CAEXFile":
        yield name, doc


def _library_nodes(doc: Document) -> list[Node]:
    return [n for n in doc.root.elements
            if n.get("Name") and n.tag.split(":")[-1] in (LIB_TAGS | {ATTRIBUTE_LIB_TAG})]


def _single(doc: Document, lib: Node) -> Document:
    """A CAEX document with the header of ``doc`` and only library ``lib``."""
    keep = {"SuperiorStandardVersion", "SourceDocumentInformation", "ExternalReference",
            "AdditionalInformation", "Description", "Version", "Revision", "Copyright"}
    root = Node(doc.root.tag, list(doc.root.attrs))
    for c in doc.root.children:
        if c is lib or (isinstance(c, Node) and c.tag.split(":")[-1] in keep):
            root.children.append(c)
    file_name = f"{lib.get('Name')}.aml"
    if root.get("FileName") is not None:
        root.set("FileName", file_name)
    return Document(root)


def _version(lib: Node) -> str:
    for c in lib.elements:
        if c.tag.split(":")[-1] == "Version":
            return (c.text or "").strip()
    return ""


def add_bytes(name: str, data: bytes, source: str, download: str | None = None,
              where: Path | None = None) -> list[dict]:
    """Stores the libraries found in one file. Returns what was stored: [{name, version, ...}]."""
    d = where or folder()
    d.mkdir(parents=True, exist_ok=True)
    found: dict[str, tuple[str, Document, Node]] = {}
    for inner, doc in _documents(name, data):
        for lib in _library_nodes(doc):
            prev = found.get(lib.get("Name"))
            # The same library in several files of one archive (examples repeat their libraries):
            # keep the newest version, else the first one found.
            if prev is None or _newer(_version(lib), _version(prev[2])):
                found[lib.get("Name")] = (inner, doc, lib)
    if not found:
        raise ValueError(f"{name}: no class or attribute type library found in it")
    sha = hashlib.sha256(data).hexdigest()
    when = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    m = manifest(d)
    out = []
    for lib_name, (inner, doc, lib) in sorted(found.items()):
        (d / f"{lib_name}.aml").write_bytes(serialize(_single(doc, lib)))
        entry = {"name": lib_name, "version": _version(lib), "file": f"{lib_name}.aml",
                 "source": source, "member": inner.split("!", 1)[1] if "!" in inner else None,
                 "sha256": sha, "added": when, "download": download}
        m[lib_name] = entry
        out.append(entry)
    (d / MANIFEST).write_text(json.dumps(m, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return out


def _newer(a: str, b: str) -> bool:
    def key(v):
        return [int(x) if x.isdigit() else 0 for x in v.replace("-", ".").split(".")]
    return key(a) > key(b)


def add_file(path: Path, where: Path | None = None) -> list[dict]:
    path = Path(path)
    return add_bytes(path.name, path.read_bytes(), str(path.resolve()), where=where)


def download(key: str, where: Path | None = None, fetch=None) -> list[dict]:
    """Downloads one of the association's library archives and stores its libraries.
    ``fetch(url) -> bytes`` can be given for tests."""
    entry = find_download(key)
    data = (fetch or _fetch)(entry["url"])
    return add_bytes(entry["url"].rsplit("/", 1)[-1], data, entry["url"], download=entry["id"], where=where)


def _fetch(url: str) -> bytes:
    import urllib.request

    req = urllib.request.Request(url, headers={"User-Agent": "amlbridge"})
    with urllib.request.urlopen(req, timeout=60) as r:
        data = r.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError(f"{url}: larger than {MAX_BYTES} bytes")
    return data


def remove(name: str, where: Path | None = None) -> bool:
    d = where or folder()
    m = manifest(d)
    f = d / f"{name}.aml"
    gone = f.exists()
    if gone:
        f.unlink()
    if m.pop(name, None) is not None:
        (d / MANIFEST).write_text(json.dumps(m, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        gone = True
    return gone
