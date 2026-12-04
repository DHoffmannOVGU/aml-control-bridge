"""What the core commands share: finding the project of an input, the installed libraries,
error reporting in the file:line:col form editors and CI understand, and editor positions."""

from __future__ import annotations

import functools
import os
import sys
from pathlib import Path


def add_lib_option(cmd) -> None:
    cmd.add_argument("--lib", action="append", default=[], type=Path,
                     help="extra library file or folder (.aml/.amlt). The standard libraries and the libraries "
                          "of installed packs are built in; a 'libs' folder next to the input is used automatically")


def model_command(func):
    """Wraps a command ``func(a, libs, read, entry)`` that works on a model.

    ``read`` is the project reader for an .amlt input (``None`` for CAEX XML and for ``text``),
    ``entry`` the entry file of its project (the input itself for XML). Errors in the input
    are printed as ``file:line:col: error: ...`` and give exit code 1.
    """
    from ..amlt import AmltError, XmlError, installed
    from ..container import ContainerError

    @functools.wraps(func)
    def run(a) -> int:
        entry = getattr(a, "input", None)
        try:
            read, entry = project_input(a)
            try:
                libs = installed(entry, getattr(a, "lib", []))
            except ValueError as e:
                print(f"error: {e}", file=sys.stderr)
                return 1
            return func(a, libs, read, entry)
        except AmltError as e:
            print(f"{shown(e.file, entry, getattr(a, 'input', None))}:{e.line}:{e.col}: error: {e.msg}", file=sys.stderr)
            return 1
        except XmlError as e:
            print(f"{a.input}: error: {e}", file=sys.stderr)
            return 1
        except ContainerError as e:
            print(f"error: {e}", file=sys.stderr)
            return 1
        except FileNotFoundError as e:
            given = getattr(a, "input", None)
            missing = e.filename or given
            if given is not None and Path(missing).resolve() == Path(given).resolve():
                missing = given  # as the user typed it
            print(f"{missing}: error: file not found", file=sys.stderr)
            return 1

    return run


def project_input(a):
    """For an .amlt input: (reader, entry file of its project); else (None, input)."""
    from ..amlt import project

    inp = getattr(a, "input", None)
    if inp is None or inp.suffix.lower() != ".amlt" or (a.cmd == "text"):
        return None, inp
    if getattr(a, "stdin", False) and not hasattr(a, "stdin_text"):
        a.stdin_text = sys.stdin.read()
    over = {inp: a.stdin_text} if getattr(a, "stdin", False) else {}
    read = project.Reader(over)
    return read, project.entry_of(inp, read)


def shown(file, entry, given) -> str:
    """The file to name in a message: a part file as given relative to where the user is."""
    if file is None:
        if given is not None and not Path(given).is_absolute():
            return str(given)  # as the user typed it
        return str(entry if entry is not None else given)
    try:
        return os.path.relpath(str(file))
    except ValueError:
        return str(file)


def pos(src: str, i: int) -> dict:
    """0-based line and UTF-16 column, as editors count."""
    ls = src.rfind("\n", 0, i) + 1
    return {"line": src.count("\n", 0, i), "character": len(src[ls:i].encode("utf-16-le")) // 2}
