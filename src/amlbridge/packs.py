"""Domain packs: how a discipline plugs into the domain-neutral core.

The core (AMLT text notation, strict type check, standard libraries, CAEX round trip,
diagnostics) knows nothing about any engineering discipline. A *pack* adds one: control
with AR APC, later PPR, electrical design and so on. A pack is an ordinary Python
distribution that declares an entry point in the ``amlbridge.packs`` group pointing at a
:class:`Pack` object::

    [project.entry-points."amlbridge.packs"]
    control = "amlbridge_control:PACK"

A pack can contribute

* command line commands (``add_commands``), for example ``validate`` and ``generate``,
* libraries (``libraries``): .aml or .amlt files that become importable in every model
  once the pack is installed, the same way the AutomationML standard libraries are.

The core never imports a pack; packs import the core. Several packs can be installed
side by side, and one model can use the libraries of all of them.
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass, field
from functools import lru_cache
from importlib.metadata import entry_points
from typing import Callable, Iterable

GROUP = "amlbridge.packs"


@dataclass(frozen=True)
class Pack:
    name: str
    """Short id, for example ``control``."""
    title: str
    """One line for ``amlbridge packs``, for example ``Control (AR APC 1.4.0)``."""
    version: str
    add_commands: Callable[[argparse._SubParsersAction], None] | None = None
    """Adds sub-commands to the ``amlbridge`` command line. Each command sets ``func``
    (``parser.set_defaults(func=...)``), a function taking the parsed arguments and
    returning the exit code."""
    libraries: Callable[[], Iterable] = field(default=lambda: ())
    """Returns the library files the pack installs (paths or ``importlib.resources``
    traversables ending in .aml or .amlt)."""


@lru_cache(maxsize=1)
def installed() -> tuple[Pack, ...]:
    """All installed packs, sorted by name. A pack that fails to load is reported and skipped."""
    packs = []
    for ep in entry_points(group=GROUP):
        try:
            pack = ep.load()
        except Exception as e:  # a broken pack must not take the core down
            print(f"warning: pack '{ep.name}' could not be loaded: {e}", file=sys.stderr)
            continue
        if not isinstance(pack, Pack):
            print(f"warning: entry point '{ep.name}' in {GROUP} is not an amlbridge.packs.Pack", file=sys.stderr)
            continue
        packs.append(pack)
    return tuple(sorted(packs, key=lambda p: p.name))
