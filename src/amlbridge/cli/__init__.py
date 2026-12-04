"""amlbridge command line: the domain-neutral core plus the commands of installed packs.

Core:
    amlbridge text FILE.aml [-o FILE.amlt]          CAEX XML -> AMLT text notation
    amlbridge xml FILE.amlt [-o FILE.aml]           AMLT text notation -> CAEX XML
    amlbridge roundtrip FILE.aml                     check that XML -> text -> XML loses nothing
    amlbridge check FILE.amlt [--lib DIR_OR_FILE]    strict type check ("typed AML"), formulas, requirements
    amlbridge calc FILE.amlt                         every formula with its result, every requirement
    amlbridge libs [NAME]                            installed libraries / classes of one library
    amlbridge ids check|sync FILE.amlt               keep element IDs stable through renames and moves
    amlbridge ids rename FILE.amlt PATH NEW_NAME     rename an element; its ID and the IDs below stay
    amlbridge split FILE.amlt PATH [--to FILE]       move the body of an element into a file of its own
    amlbridge join FILE.amlt PATH                    write a part file back into the file that includes it
    amlbridge files FILE.amlt                        the files of a multi-file project
    amlbridge locate FILE.amlt PATH                  where an element is written (for editors)
    amlbridge diff FILE [--rev REV] | OLD NEW         what changed, by element (OLD/NEW may be REV:PATH)
    amlbridge merge BASE OURS THEIRS [-o OUT]        three-way merge by element; conflicts are listed
    amlbridge git setup                              readable 'git diff' and merge by element for .aml
    amlbridge packs                                  installed domain packs

Packs add their own commands; the control pack (amlbridge-control) adds
``validate``, ``plan`` and ``generate``. See ``amlbridge.packs``.

Every command that reads an .aml file also reads .amlt. A model can be split into
several .amlt files (``element X from "x.amlt"``); every command accepts any file of
such a project and works on the whole project.
Exit codes: 0 ok, 1 errors in the input, 2 usage error.

One module per group of commands: ``convert`` (text, xml, roundtrip, check, libs),
``calc``, ``ids``, ``files`` (split, join, files, locate), ``versions`` (diff, merge, git); ``common`` holds what they share.
"""

from __future__ import annotations

import argparse

from .. import __version__
from .. import packs as packsmod
from . import calc, convert, diagram, files, ids, versions


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="amlbridge", description="AutomationML as code: text notation, typed checking and domain packs.")
    ap.add_argument("--version", action="version", version=f"amlbridge {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)

    convert.add_parsers(sub)       # text, xml, roundtrip, check
    calc.add_parsers(sub)
    convert.add_libs_parser(sub)
    ids.add_parsers(sub)
    files.add_parsers(sub)         # split, join, files, locate
    diagram.add_parsers(sub)
    versions.add_parsers(sub)       # diff, merge, git
    pk = sub.add_parser("packs", help="list the installed domain packs")
    pk.set_defaults(func=packs_cmd)

    # Packs add their commands next to the core ones; argparse refuses a duplicate name.
    for pack in packsmod.installed():
        if pack.add_commands is not None:
            pack.add_commands(sub)

    a = ap.parse_args(argv)
    return a.func(a)


def packs_cmd(a) -> int:
    packs = packsmod.installed()
    if not packs:
        print("no packs installed (the core alone: text, xml, roundtrip, check, calc, libs, ids, split, join, files, "
              "locate, diagram, diff, merge, git)")
    for p in packs:
        print(f"{p.name} {p.version}  {p.title}")
    return 0
