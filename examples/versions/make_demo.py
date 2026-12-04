"""Makes a small git repository in which two engineers changed the same .aml file.

    python examples/versions/make_demo.py DEMO_FOLDER

The model is the packaging cell from examples/diagram, as CAEX XML (packaging-cell.aml).
Branches:

    main        mechanics: Outfeed is 100 mm longer, the camera "Inspection" is renamed
                "QualityCamera", and a buffer conveyor is added
    electrics   electrics: a label printer next to the outfeed, a second IO module IO2 in
                the cabinet, a link from it to the camera trigger, and more gripper force
    lengths     someone else set the Outfeed length too, to another value (a real conflict)

Git is not set up for AML files in the new repository, so that you can see the difference;
examples/versions/README.md walks through it.
"""

from __future__ import annotations

import subprocess
import sys
import uuid
from pathlib import Path

from amlbridge.amlt import to_xml
from amlbridge.amlt.compare import layout_of, model, write
from amlbridge.amlt.xmlmodel import Node, parse

HERE = Path(__file__).resolve().parent
SOURCE = HERE.parent / "diagram" / "packaging-cell.amlt"
FILE = "packaging-cell.aml"


def git(repo, *args):
    subprocess.run(["git", "-c", "user.name=Demo", "-c", "user.email=demo@example.com", *args], cwd=repo,
                   check=True, capture_output=True)


def new_id(name: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"amlbridge-demo/{name}"))


def element(doc, name):
    return next(o for o in model(doc).objs if o.tag == "InternalElement" and o.name == name)


def set_value(doc, name, attr, value):
    a = next(c for c in element(doc, name).children if c.tag == "Attribute" and c.name == attr)
    next(c for c in a.node.elements if c.tag == "Value").text = value


def copy_element(doc, name, new_name, parent=None):
    """A copy of an element with a new name and new IDs, after the last element of the parent."""
    import copy

    src = element(doc, name)
    n = copy.deepcopy(src.node)
    n.set("Name", new_name)
    n.set("ID", new_id(new_name))
    kids = (element(doc, parent).node if parent else src.parent.node).children
    last = max(i for i, c in enumerate(kids) if getattr(c, "tag", "") == "InternalElement")
    kids.insert(last + 1, n)


def add_link(doc, owner, name, a, b):
    kids = element(doc, owner).node.children
    kids.append(Node("InternalLink", [("Name", name), ("RefPartnerSideA", a), ("RefPartnerSideB", b)]))


def edit(repo, message, *changes):
    f = repo / FILE
    raw = f.read_bytes()
    doc = parse(raw)
    for ch in changes:
        ch(doc)
    f.write_bytes(write(doc, layout_of(raw)))
    git(repo, "commit", "-qam", message)


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1:
        print(__doc__)
        return 2
    repo = Path(argv[0])
    if repo.exists() and any(repo.iterdir()):
        print(f"error: {repo} exists and is not empty", file=sys.stderr)
        return 1
    repo.mkdir(parents=True, exist_ok=True)
    git(repo, "init", "-q", "-b", "main")
    (repo / FILE).write_bytes(to_xml(SOURCE.read_text(encoding="utf-8"), path=SOURCE))
    git(repo, "add", FILE)
    git(repo, "commit", "-qm", "Packaging cell as planned")

    git(repo, "checkout", "-q", "-b", "electrics")
    edit(repo, "Label printer, second IO module for the camera, more gripper force",
         lambda d: copy_element(d, "Picker", "Labeler"),
         lambda d: copy_element(d, "IO1", "IO2"),
         lambda d: add_link(d, "Cell1", "camera trigger", f"{new_id('IO2')}:DO0",
                            f"{element(d, 'Inspection').id}:Trigger"),
         lambda d: set_value(d, "Picker", "Force", "40"))

    git(repo, "checkout", "-q", "-b", "lengths", "main")
    edit(repo, "Outfeed length from the layout drawing", lambda d: set_value(d, "Outfeed", "Length", "1000"))

    git(repo, "checkout", "-q", "main")
    edit(repo, "Longer outfeed, buffer conveyor, camera renamed",
         lambda d: set_value(d, "Outfeed", "Length", "900"),
         lambda d: element(d, "Inspection").node.set("Name", "QualityCamera"),
         lambda d: copy_element(d, "Outfeed", "Buffer"))
    print(f"made {repo}: {FILE} on branches main, electrics and lengths; see examples/versions/README.md")
    return 0


if __name__ == "__main__":
    sys.exit(main())
