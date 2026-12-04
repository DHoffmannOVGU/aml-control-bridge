"""Installed libraries: the AutomationML standard libraries ship with amlbridge as
AMLT files (like a language's standard library) and are always importable.
Libraries added or downloaded on this machine live in the user's library folder (see
``store``) and replace a bundled library of the same name. Project libraries come from a
``libs`` folder next to the model or from ``--lib``.
"""

from __future__ import annotations

from functools import lru_cache
from importlib import resources
from pathlib import Path

from .check import Libraries
from .xmlmodel import Document, parse as parse_xml


def _load(path, libraries) -> Document:
    """Load a library from a path or an importlib.resources traversable (pack libraries)."""
    from .notation import parse_text

    f = path if hasattr(path, "read_bytes") else Path(path)
    if f.name.lower().endswith(".amlt"):
        return parse_text(f.read_bytes().decode("utf-8-sig"), libraries)
    return parse_xml(f.read_bytes())


@lru_cache(maxsize=1)
def stdlib() -> Libraries:
    """The pre-installed standard libraries (they may import from each other)."""
    libs = Libraries()
    folder = resources.files("amlbridge.amlt").joinpath("stdlib")
    files = sorted((f for f in folder.iterdir() if f.name.endswith(".amlt")), key=lambda p: p.name)
    _add_all([(f, "standard library") for f in files], libs)
    return libs


@lru_cache(maxsize=1)
def pack_libraries() -> Libraries:
    """Standard libraries plus the libraries of the installed domain packs."""
    from ..packs import installed as installed_packs

    libs = stdlib().copy()
    for pack in installed_packs():
        files = sorted(pack.libraries(), key=lambda f: f.name)
        _add_all([(f, f"pack {pack.name}") for f in files], libs)
    return libs


def user_libraries(libs: Libraries) -> Libraries:
    """``libs`` plus the libraries in the user's library folder, which replace same-named ones."""
    from . import store

    out = libs.copy()
    for f in store.files():
        try:
            out.add(_load(f, out), origin="your library folder", replace=True, file=str(f))
        except ValueError:
            continue  # a broken file in the folder must not stop every command; `library list` shows it
    return out


def _path(f) -> str | None:
    try:
        return str(Path(f).resolve()) if Path(str(f)).exists() else None
    except (TypeError, OSError):
        return None


def _add_all(items, libs: Libraries) -> None:
    # Libraries may import from each other, so load until nothing new resolves.
    pending, last_error = list(items), None
    while pending:
        rest = []
        for f, origin in pending:
            try:
                libs.add(_load(f, libs), origin=origin, file=_path(f))
            except ValueError as e:
                rest.append((f, origin))
                last_error = (f, e)
        if len(rest) == len(pending):
            f, e = last_error
            raise ValueError(f"library {f}: {e}")
        pending = rest


def installed(model: Path | None = None, extra: list[Path] = ()) -> Libraries:
    """Standard libraries, pack libraries and project libraries for a model file."""
    sources = list(extra)
    if model is not None and (Path(model).parent / "libs").is_dir():
        sources.append(Path(model).parent / "libs")
    files: list[Path] = []
    for s in sources:
        s = Path(s)
        files += sorted(p for p in s.iterdir() if p.suffix.lower() in (".aml", ".amlt")) if s.is_dir() else [s]
    libs = user_libraries(pack_libraries())
    _add_all([(f, str(f)) for f in files], libs)
    return libs


KINDS = {"role": "roles", "unit": "units", "interface": "interfaces"}


def _text(node, tag: str) -> str:
    for c in node.elements:
        if c.tag == tag:
            return (c.text or "").strip()
    return ""


def describe(libs: Libraries) -> list[dict]:
    """Every library with where it comes from and its classes and attribute types (for editors:
    ``amlbridge libs --json``)."""
    from . import store

    shipped, user = store.bundled(), store.manifest()
    known = {d["id"]: d for d in store.catalogue()}
    out = []
    for name, origin in sorted(libs.libs.items()):
        node = libs.nodes.get(name)
        info = {"name": name, "origin": origin,
                "version": _text(node, "Version") if node is not None else "",
                "description": _text(node, "Description") if node is not None else "",
                "file": libs.files.get(name)}
        if origin == "standard library" and name in shipped:
            s = shipped[name]
            info.update(source=s["source"], licence=s["licence"], status=s["status"])
        elif origin == "your library folder" and name in user:
            u = user[name]
            d = known.get(u.get("download") or "")
            info.update(source=u["source"] + (f" ({u['member']})" if u.get("member") else ""),
                        licence=d["licence"] if d else "as stated by its publisher", status="added",
                        added=u.get("added"))
        prefix = name + "/"
        info["classes"] = [
            {"name": p.rsplit("/", 1)[-1], "path": p, "kind": KINDS.get(c.kind, c.kind),
             "parent": c.parent.path if c.parent else None,
             "base": c.node.get("RefBaseClassPath"), "description": _text(c.node, "Description")}
            for p, c in libs.classes.items() if p.startswith(prefix)]
        info["attributeTypes"] = [
            {"name": p.rsplit("/", 1)[-1], "path": p, "dataType": t.get("AttributeDataType"),
             "unit": t.get("Unit"), "description": _text(t, "Description")}
            for p, t in libs.attribute_types.items() if p.startswith(prefix)]
        out.append(info)
    return out
