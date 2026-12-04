"""diff, merge and git: comparing and merging versions of a model in model terms.

    amlbridge diff FILE                    the working copy against the last commit
    amlbridge diff FILE --rev REV          the working copy against a commit
    amlbridge diff OLD NEW                 two files; each may be REV:PATH (a file as of a commit)
    amlbridge merge BASE OURS THEIRS       three-way merge by element, not by line
    amlbridge git setup                    make git diff and git merge use the two above for .aml files
    amlbridge git textconv FILE            what 'git diff' shows for an .aml file (its AMLT text)

All of them read .aml and .amlt. See ``amlbridge.amlt.compare`` for how objects are matched.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

from .common import add_lib_option


def add_parsers(sub) -> None:
    d = sub.add_parser("diff", help="what changed between two versions of a model: elements added, removed, "
                       "renamed or moved, values changed (not XML lines)")
    d.add_argument("old", help="a file, or REV:PATH for a file as of a git commit. Alone: compared with the "
                   "last commit")
    d.add_argument("new", nargs="?", help="the newer version (default: the working copy of OLD)")
    d.add_argument("--rev", help="with one file: compare the working copy with this commit (default HEAD)")
    d.add_argument("--json", action="store_true", help="the changes as JSON (for editors)")
    d.add_argument("--color", choices=("auto", "always", "never"), default="auto")
    d.add_argument("--exit-code", action="store_true", help="exit with 1 if there are changes (like git diff)")
    d.add_argument("--stdin", action="store_true", help="read the newer version from standard input "
                   "(unsaved editor text; NEW or OLD names the file)")
    d.set_defaults(func=diff_cmd)

    m = sub.add_parser("merge", help="three-way merge of two versions of a model by element; conflicts are "
                       "listed, never silently decided")
    m.add_argument("base", type=Path, help="the common ancestor")
    m.add_argument("ours", type=Path)
    m.add_argument("theirs", type=Path)
    m.add_argument("-o", "--output", type=Path, help="output file (default: stdout)")
    m.add_argument("--prefer", choices=("ours", "theirs"), default="ours",
                   help="which side a conflicting value takes in the output (default: ours). Conflicts are "
                        "reported and give exit code 1 either way")
    m.add_argument("--path", help="the file's name in the repository (git passes it; used in messages)")
    m.set_defaults(func=merge_cmd)

    g = sub.add_parser("git", help="git integration: readable diffs and a model-aware merge for .aml files")
    gs = g.add_subparsers(dest="git_cmd", required=True)
    s = gs.add_parser("setup", help="configure this repository (or --global) so that 'git diff' shows .aml "
                      "files as AMLT text and 'git merge' merges them by element")
    s.add_argument("--global", dest="glob", action="store_true",
                   help="configure the drivers for all repositories (the .gitattributes line is still per repository)")
    s.add_argument("--no-merge", action="store_true", help="only the readable diff, keep git's line merge")
    s.add_argument("--amlt", action="store_true", help="also merge .amlt files by element (single-file models "
                   "only; git's line merge of AMLT text is usually fine)")
    s.set_defaults(func=git_setup_cmd)
    t = gs.add_parser("textconv", help="print an .aml file as AMLT text for 'git diff' (falls back to the file "
                      "itself if it cannot be converted)")
    t.add_argument("input", type=Path)
    t.set_defaults(func=textconv_cmd)
    for cmd in (d, m, t):
        add_lib_option(cmd)


# ------------------------------------------------------------------ reading a version

class VersionError(ValueError):
    pass


def _git(args, cwd) -> bytes:
    try:
        r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, check=False)
    except FileNotFoundError:
        raise VersionError("git was not found (needed to read a version from a commit)") from None
    if r.returncode != 0:
        raise VersionError(r.stderr.decode("utf-8", "replace").strip() or f"git {' '.join(args)} failed")
    return r.stdout


def split_rev(spec: str) -> tuple[str | None, str]:
    """'HEAD~1:model.aml' -> ('HEAD~1', 'model.aml'); a plain path (also C:\\x on Windows) -> (None, path)."""
    if Path(spec).exists():
        return None, spec
    m = re.match(r"^([^:]+):(.*)$", spec)
    if not m or (len(m.group(1)) == 1 and m.group(1).isalpha() and os.name == "nt"):
        return None, spec
    return m.group(1), m.group(2)


class GitReader:
    """Reads files as of a commit (for .amlt projects with part files)."""

    def __init__(self, rev: str, top: Path, over: dict | None = None):
        self.rev, self.top, self.over = rev, top, over or {}

    def __call__(self, path) -> str:
        from ..amlt.notation import _norm

        p = Path(str(_norm(path)))
        rel = os.path.relpath(p, self.top).replace(os.sep, "/")
        return _git(["show", f"{self.rev}:{rel}"], self.top).decode("utf-8-sig")


def _toplevel(path: Path) -> Path:
    d = path.parent if path.parent.exists() else Path.cwd()
    return Path(_git(["rev-parse", "--show-toplevel"], d).decode().strip())


def load(spec: str, libs_for, stdin_text: str | None = None):
    """A version of a model -> (Document, raw bytes, label, real path)."""
    from ..amlt import parse_text, parse_xml, project

    rev, p = split_rev(spec)
    path = Path(p).resolve() if not Path(p).is_absolute() else Path(p)
    label = spec if rev else p
    if rev is not None:
        top = _toplevel(path)
        read = GitReader(rev, top)
        try:
            raw = read(path).encode("utf-8")
        except VersionError as e:
            raise VersionError(f"{spec}: {e.args[0].splitlines()[-1]}") from None
    elif stdin_text is not None:
        read = project.Reader({path: stdin_text})
        raw = stdin_text.encode("utf-8")
        label = f"{p} (unsaved)"
    else:
        read = project.Reader()
        raw = path.read_bytes()
    if path.suffix.lower() == ".amlt":
        entry = project.entry_of(path, read)
        return parse_text(read(entry), libs_for(path), path=entry, read=read), raw, label, path
    return parse_xml(raw), raw, label, path


# ------------------------------------------------------------------ commands

def _libs_for(a):
    from ..amlt import installed

    return lambda path: installed(path, getattr(a, "lib", []))


def diff_cmd(a) -> int:
    from ..amlt import AmltError, XmlError
    from ..amlt.compare import diff, marks, render, summary

    old, new = a.old, a.new
    if new is None:
        rev, p = split_rev(old)
        if rev is not None:
            print("error: give the newer version too, or a plain file with --rev", file=sys.stderr)
            return 2
        new, old = p, f"{a.rev or 'HEAD'}:{p}"
    elif a.rev:
        print("error: --rev goes with one file only", file=sys.stderr)
        return 2
    stdin_text = sys.stdin.read() if a.stdin else None
    try:
        da, _, la, _ = load(old, _libs_for(a))
        db, _, lb, _ = load(new, _libs_for(a), stdin_text)
    except (VersionError, AmltError, XmlError, OSError, ValueError) as e:
        msg = e.args[0] if isinstance(e, VersionError) else str(e)
        if isinstance(e, FileNotFoundError):
            msg = f"{e.filename}: file not found"
        print(f"error: {msg}", file=sys.stderr)
        return 2
    both_text = all(split_rev(x)[1].lower().endswith(".amlt") for x in (old, new))
    changes = diff(da, db, ids=not both_text)
    open_conflicts = marks(db)
    if a.json:
        json.dump({"old": la, "new": lb, "summary": summary(changes), "changes": [c.as_dict() for c in changes],
                   "conflicts": open_conflicts}, sys.stdout, indent=1)
        sys.stdout.write("\n")
    else:
        color = a.color == "always" or (a.color == "auto" and sys.stdout.isatty() and not os.environ.get("NO_COLOR"))
        head = f"{la} -> {lb}"
        sys.stdout.write((f"\x1b[1m{head}\x1b[0m" if color else head) + "\n\n")
        for m in open_conflicts:
            line = f"! unresolved merge conflict (line {m['line']}): {m['text']}"
            sys.stdout.write((f"\x1b[1;31m{line}\x1b[0m" if color else line) + "\n")
        if open_conflicts:
            sys.stdout.write("\n")
        sys.stdout.write(render(changes, color=color))
    return 1 if (a.exit_code and changes) else 0


def merge_cmd(a) -> int:
    from ..amlt import AmltError, XmlError, installed, to_text
    from ..amlt.compare import layout_of, merge, write
    from ..amlt.xmlmodel import Document, Node

    name = a.path or str(a.ours)
    try:
        base_raw = a.base.read_bytes()
        ours = _load_as(a.ours, a.ours, a)
        if not base_raw.strip():  # added on both sides: an empty file as ancestor
            base = Document(Node(ours.root.tag, list(ours.root.attrs)))
        else:
            base = _load_as(a.base, a.ours, a)
        theirs = _load_as(a.theirs, a.ours, a)
    except (VersionError, AmltError, XmlError, OSError, ValueError) as e:
        print(f"{name}: error: cannot merge by element: {e}", file=sys.stderr)
        return 2
    res = merge(base, ours, theirs, prefer=a.prefer)
    if _is_amlt(a):
        out = to_text(write(res.doc), installed(a.ours, a.lib)).encode("utf-8")
    else:
        out = write(res.doc, layout_of(a.ours.read_bytes()))
    if a.output:
        a.output.write_bytes(out)
    else:
        sys.stdout.buffer.write(out)
    for n in res.notes:
        print(f"{name}: note: {n}", file=sys.stderr)
    for c in res.conflicts:
        print(f"{name}: conflict: {c}", file=sys.stderr)
    if res.conflicts:
        print(f"{name}: {len(res.conflicts)} conflict(s); the file holds {a.prefer} for each of them. "
              f"Check it, then 'git add' it.", file=sys.stderr)
        return 1
    print(f"{name}: merged by element ({res.applied} change(s) from theirs applied)", file=sys.stderr)
    return 0


def _load_as(path: Path, like: Path, a):
    """git hands merge drivers temporary files without the real extension; read them as ``like``."""
    from ..amlt import parse_text, parse_xml, project

    raw = path.read_bytes()
    if _is_amlt(a):
        text = raw.decode("utf-8-sig")
        return parse_text(text, _libs_for(a)(like), path=like.resolve(), read=project.Reader({like.resolve(): text}))
    return parse_xml(raw)


def _is_amlt(a) -> bool:
    return a.ours.suffix.lower() == ".amlt" or (a.path or "").lower().endswith(".amlt")


def textconv_cmd(a) -> int:
    from ..amlt import installed, to_text

    raw = a.input.read_bytes()
    try:
        sys.stdout.write(to_text(raw, installed(a.input, a.lib)))
    except Exception as e:  # noqa: BLE001  git diff must still show something
        sys.stdout.write(f"// amlbridge could not show this file as AMLT ({e}); the XML follows\n")
        sys.stdout.write(raw.decode("utf-8-sig", "replace"))
    return 0


def _self_command() -> str:
    """How git should start amlbridge: the same Python that runs now, so it works without PATH setup."""
    exe = Path(sys.executable).as_posix()
    return f'"{exe}" -m amlbridge' if " " in exe else f"{shlex.quote(exe)} -m amlbridge"


def git_setup_cmd(a) -> int:
    try:
        top = None if a.glob else Path(_git(["rev-parse", "--show-toplevel"], Path.cwd()).decode().strip())
    except VersionError as e:
        print(f"error: {e} (run this inside a git repository, or use --global)", file=sys.stderr)
        return 2
    cmd = _self_command()
    scope = ["--global"] if a.glob else []
    cwd = top or Path.cwd()
    settings = [
        ("diff.aml.textconv", f"{cmd} git textconv"),
        ("diff.aml.xfuncname", "^[ \t]*((element|instances|unitclass|unitclasslib|roleclass|interfaceclass)[ \t].*)$"),
    ]
    if not a.no_merge:
        settings += [
            ("merge.aml.name", "AutomationML merge by element (amlbridge)"),
            ("merge.aml.driver", f"{cmd} merge %O %A %B -o %A --path %P"),
        ]
    for k, v in settings:
        _git(["config", *scope, k, v], cwd)
        print(f"git config {' '.join(scope + [k])} {v!r}")
    if top is not None:
        attrs = top / ".gitattributes"
        have = attrs.read_text(encoding="utf-8") if attrs.exists() else ""
        want = ["*.aml diff=aml" + ("" if a.no_merge else " merge=aml")]
        if a.amlt and not a.no_merge:
            want.append("*.amlt merge=aml")
        add = [w for w in want if w not in have.splitlines()]
        if add:
            with attrs.open("a", encoding="utf-8", newline="\n") as f:
                if have and not have.endswith("\n"):
                    f.write("\n")
                f.write("# AutomationML: readable diffs and merge by element (amlbridge git setup)\n")
                f.write("\n".join(add) + "\n")
            print(f"{attrs}: added {', '.join(add)} (commit it so that everyone gets the same diffs)")
    else:
        print("now add '*.aml diff=aml merge=aml' to the .gitattributes of each repository")
    print("git diff, git log -p and git show now show .aml files as AMLT text; 'amlbridge diff FILE' lists the "
          "changes by element" + ("" if a.no_merge else "; git merge merges .aml files by element"))
    return 0
