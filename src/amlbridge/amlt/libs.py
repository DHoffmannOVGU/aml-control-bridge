"""Installed libraries: the AutomationML standard libraries ship with amlbridge as
AMLT files (like a language's standard library) and are always importable.
Project libraries come from a ``libs`` folder next to the model or from ``--lib``.
"""

from __future__ import annotations

from functools import lru_cache
from importlib import resources
from pathlib import Path

from .check import Libraries
from .xmlmodel import Document, parse as parse_xml


def _load(path, libraries) -> Document:
    from .notation import parse_text

    if str(path).lower().endswith(".amlt"):
        return parse_text(Path(path).read_text(encoding="utf-8-sig"), libraries)
    return parse_xml(Path(path).read_bytes())


@lru_cache(maxsize=1)
def stdlib() -> Libraries:
    """The pre-installed standard libraries."""
    from .notation import parse_text

    libs = Libraries()
    folder = resources.files("amlbridge.amlt").joinpath("stdlib")
    for f in sorted(folder.iterdir(), key=lambda p: p.name):
        if f.name.endswith(".amlt"):
            # Standard library files use fully spelled imports, so they need no catalogue themselves.
            libs.add(parse_text(f.read_text(encoding="utf-8"), None), origin="standard library")
    return libs


def installed(model: Path | None = None, extra: list[Path] = ()) -> Libraries:
    """Standard libraries plus project libraries for a model file."""
    sources = list(extra)
    if model is not None and (Path(model).parent / "libs").is_dir():
        sources.append(Path(model).parent / "libs")
    files: list[Path] = []
    for s in sources:
        s = Path(s)
        files += sorted(p for p in s.iterdir() if p.suffix.lower() in (".aml", ".amlt")) if s.is_dir() else [s]
    libs = stdlib().copy()
    # Project libraries may import from each other, so load until nothing new resolves.
    pending, last_error = files, None
    while pending:
        rest = []
        for f in pending:
            try:
                libs.add(_load(f, libs), origin=str(f))
            except ValueError as e:
                rest.append(f)
                last_error = (f, e)
        if len(rest) == len(pending):
            f, e = last_error
            raise ValueError(f"library {f}: {e}")
        pending = rest
    return libs
