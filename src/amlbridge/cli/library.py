"""``amlbridge library``: where the installed libraries come from, and the user's library folder.

    amlbridge library sources                 every installed library with version, origin and licence
    amlbridge library available               the association's library downloads amlbridge knows
    amlbridge library download ID [ID ...]    download one of them on this machine (or ``all``)
    amlbridge library add FILE [FILE ...]     add the libraries in an .aml, .amlx or .zip file
    amlbridge library remove NAME             remove a library from the user's library folder
    amlbridge library folder                  print the user's library folder

``--json`` gives machine-readable output for editors.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path


def add_parsers(sub) -> None:
    lp = sub.add_parser("library", help="where the installed libraries come from; add or download libraries")
    ls = lp.add_subparsers(dest="library_cmd", required=True)

    s = ls.add_parser("sources", help="every installed library with version, origin and licence")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=sources_cmd)

    v = ls.add_parser("available", help="the AutomationML e.V. library downloads that 'download' knows")
    v.add_argument("--json", action="store_true")
    v.set_defaults(func=available_cmd)

    d = ls.add_parser("download", help="download association libraries on this machine into your library folder")
    d.add_argument("ids", nargs="+", metavar="ID", help="an id from 'amlbridge library available', or 'all'")
    d.add_argument("--json", action="store_true")
    d.set_defaults(func=download_cmd)

    a = ls.add_parser("add", help="add the libraries in .aml, .amlx or .zip files to your library folder")
    a.add_argument("files", nargs="+", type=Path)
    a.add_argument("--json", action="store_true")
    a.set_defaults(func=add_cmd)

    r = ls.add_parser("remove", help="remove a library from your library folder")
    r.add_argument("name")
    r.set_defaults(func=remove_cmd)

    f = ls.add_parser("folder", help="print your library folder")
    f.set_defaults(func=folder_cmd)


def _report(stored: list[dict], as_json: bool, out: list) -> None:
    if as_json:
        out.extend(stored)
        return
    for e in stored:
        print(f"  {e['name']} {e['version']}".rstrip())


def sources_cmd(a) -> int:
    from ..amlt import installed
    from ..amlt.libs import describe

    libs = describe(installed())
    if a.json:
        print(json.dumps([{k: v for k, v in x.items() if k not in ("classes", "attributeTypes")} for x in libs]))
        return 0
    for x in libs:
        print(f"{x['name']} {x.get('version') or ''}".rstrip())
        print(f"    origin:  {x['origin']}")
        if x.get("source"):
            print(f"    source:  {x['source']}")
        if x.get("licence"):
            print(f"    licence: {x['licence']}")
    return 0


def available_cmd(a) -> int:
    from ..amlt import store

    items = store.catalogue()
    have = {e.get("download") for e in store.manifest().values()}
    if a.json:
        print(json.dumps([{**d, "downloaded": d["id"] in have} for d in items]))
        return 0
    print("Library archives of AutomationML e.V. (https://www.automationml.org/download-archive/).")
    print("They are not shipped with amlbridge; 'amlbridge library download ID' fetches one on this machine.\n")
    for d in items:
        mark = "  [downloaded]" if d["id"] in have else ""
        print(f"  {d['id']:<30} {d['title']} {d['version']}{mark}".rstrip())
    return 0


def download_cmd(a) -> int:
    from ..amlt import store

    ids = [d["id"] for d in store.catalogue()] if [x.lower() for x in a.ids] == ["all"] else a.ids
    out, failed = [], 0
    for key in ids:
        try:
            entry = store.find_download(key)
            if not a.json:
                print(f"{entry['title']}: downloading {entry['url']}")
            _report(store.download(key), a.json, out)
        except (ValueError, OSError) as e:
            failed += 1
            print(f"error: {key}: {e}", file=sys.stderr)
    if a.json:
        print(json.dumps(out))
    return 1 if failed else 0


def add_cmd(a) -> int:
    from ..amlt import store

    out, failed = [], 0
    for f in a.files:
        try:
            if not a.json:
                print(f"{f}:")
            _report(store.add_file(f), a.json, out)
        except (ValueError, OSError) as e:
            failed += 1
            print(f"error: {f}: {e}", file=sys.stderr)
    if a.json:
        print(json.dumps(out))
    return 1 if failed else 0


def remove_cmd(a) -> int:
    from ..amlt import store

    if not store.remove(a.name):
        print(f"error: '{a.name}' is not in your library folder ({store.folder()})", file=sys.stderr)
        return 1
    print(f"removed {a.name}")
    return 0


def folder_cmd(a) -> int:
    from ..amlt import store

    print(store.folder())
    return 0
