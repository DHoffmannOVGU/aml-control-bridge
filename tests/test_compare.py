"""Model-level diff and three-way merge (amlbridge diff / merge / git)."""

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from amlbridge.amlt import parse_text, parse_xml
from amlbridge.amlt.compare import diff, layout_of, merge, model, render, write
from amlbridge.amlt.xmlmodel import Node
from amlbridge.cli import main

ROOT = Path(__file__).resolve().parents[1]
STATION = ROOT / "examples" / "sorting-station" / "station.aml"
CELL = ROOT / "examples" / "diagram" / "packaging-cell.amlt"


def station():
    return parse_xml(STATION.read_bytes())


def el(doc, name):
    return next(o for o in model(doc).objs if o.tag == "InternalElement" and o.name == name)


def set_value(doc, element, attr, value):
    a = next(c for c in el(doc, element).children if c.tag == "Attribute" and c.name == attr)
    next(c for c in a.node.elements if c.tag == "Value").text = value


def add_element(doc, parent, name, id_):
    n = Node("InternalElement", [("Name", name), ("ID", id_),
                                 ("RefBaseSystemUnitPath", "SortingStationComponents/ConveyorDrive")])
    kids = el(doc, parent).node.children
    last = max(i for i, c in enumerate(kids) if getattr(c, "tag", "") == "InternalElement")
    kids.insert(last + 1, n)


def move(doc, name, to):
    o = el(doc, name)
    o.parent.node.children.remove(o.node)
    el(doc, to).node.children.append(o.node)


def ops(changes):
    return sorted((c.op, c.kind, c.path.rsplit("/", 1)[-1]) for c in changes)


# ------------------------------------------------------------------ diff

def test_layout_and_order_are_not_changes():
    a, b = station(), station()
    ca = el(b, "ControlApplication").node.children
    ca.reverse()
    again = parse_xml(write(b, {"indent": "  ", "newline": "\r\n"}))
    assert diff(a, again) == []


def test_model_changes_are_told_in_model_terms():
    a, b = station(), station()
    set_value(b, "PN_1", "Type", "PROFINET")
    el(b, "PN_1").node.set("Name", "Profinet_1")
    move(b, "Lights", "SortingStation")
    add_element(b, "ControlApplication", "B3", "33333333-0000-0000-0000-000000000003")
    ch = diff(a, b)
    assert ops(ch) == [("added", "element", "B3"), ("changed", "attribute", "Type"),
                       ("moved", "element", "Lights"), ("renamed", "element", "Profinet_1")]
    text = render(ch)
    assert "~ renamed PN_1 -> Profinet_1" in text
    assert "~ Type = Ethernet -> PROFINET" in text
    assert "> moved from SortingStation/ControlApplication to SortingStation" in text
    assert "1 element added, 1 renamed, 1 moved, 1 value changed" in text


def test_removed_element_and_the_links_it_breaks():
    a, b = station(), station()
    o = el(b, "PusherCyl")
    o.parent.node.children.remove(o.node)
    ch = diff(a, b)
    assert [c.path.rsplit("/", 1)[-1] for c in ch if c.op == "removed"] == ["PusherCyl"]
    broken = [c for c in ch if c.op == "broken"]
    assert broken and all("points to nothing" in c.detail for c in broken)


def test_new_ids_from_an_export_are_matched_by_name_and_reported():
    a, b = station(), station()
    el(b, "Conveyor").node.set("ID", "99999999-0000-0000-0000-000000000000")
    ch = diff(a, b)
    assert [(c.op, c.prop) for c in ch if c.op != "broken"] == [("changed", "ID")]
    assert "links to the old ID break" in ch[0].detail
    # CAEX 2.15 links name the element ID: the links to the conveyor now point to nothing
    assert {c.op for c in ch[1:]} == {"broken"}


def test_amlt_rename_without_pinned_ids_is_a_rename():
    src = CELL.read_text(encoding="utf-8")
    new = (src.replace("Conveyor Infeed {", "Conveyor InfeedBelt {")
              .replace("link Infeed.", "link InfeedBelt.").replace("-> Infeed.", "-> InfeedBelt."))
    a = parse_text(src, path=CELL)
    b = parse_text(new, path=CELL)
    ch = diff(a, b, ids=False)
    assert ops(ch) == [("renamed", "element", "InfeedBelt")]


# ------------------------------------------------------------------ merge

def test_merge_combines_changes_to_different_elements():
    base, ours, theirs = station(), station(), station()
    el(ours, "PN_1").node.set("Name", "Profinet_1")
    add_element(ours, "ControlApplication", "B3", "33333333-0000-0000-0000-000000000003")
    move(theirs, "Lights", "SortingStation")
    set_value(theirs, "PN_1", "Type", "PROFINET")
    add_element(theirs, "ControlApplication", "B4", "44444444-0000-0000-0000-000000000004")
    res = merge(base, ours, theirs)
    assert res.conflicts == []
    got = parse_xml(write(res.doc))
    assert ops(diff(base, got)) == [("added", "element", "B3"), ("added", "element", "B4"),
                                    ("changed", "attribute", "Type"), ("moved", "element", "Lights"),
                                    ("renamed", "element", "Profinet_1")]
    names = [c.get("Name") for c in el(got, "ControlApplication").node.elements if c.tag == "InternalElement"]
    assert set(names[-2:]) == {"B3", "B4"}  # theirs' addition goes among the elements


def test_same_value_changed_two_ways_is_a_conflict():
    base, ours, theirs = station(), station(), station()
    set_value(ours, "PN_1", "Type", "PROFINET")
    set_value(theirs, "PN_1", "Type", "EtherCAT")
    res = merge(base, ours, theirs)
    assert len(res.conflicts) == 1 and "Value changed both ways" in str(res.conflicts[0])
    assert "PROFINET" in write(res.doc).decode()
    res = merge(base, ours, theirs, prefer="theirs")
    assert "EtherCAT" in write(res.doc).decode()


def test_removed_on_one_side_changed_on_the_other_is_a_conflict():
    base, ours, theirs = station(), station(), station()
    set_value(ours, "PN_1", "Type", "PROFINET")
    o = el(theirs, "PN_1")
    o.parent.node.children.remove(o.node)
    res = merge(base, ours, theirs)
    assert any("removed in theirs but changed in ours" in str(c) for c in res.conflicts)
    assert el(parse_xml(write(res.doc)), "PN_1")  # ours kept


def test_link_to_an_element_the_other_side_removed_is_reported():
    base, ours, theirs = station(), station(), station()
    o = el(ours, "PusherCyl")
    o.parent.node.children.remove(o.node)
    links = [x for x in model(ours).objs if x.tag == "InternalLink" and "PusherCyl" in x.name]
    for x in links:  # ours removes the element and its links ...
        x.parent.node.children.remove(x.node)
    # ... theirs adds a new link to it
    ss = el(theirs, "ControlApplication").node
    pusher = el(theirs, "PusherCyl")
    iface = next(c for c in pusher.children if c.tag == "ExternalInterface")
    sorter = next(c for c in el(theirs, "Sorter").children if c.tag == "ExternalInterface")
    ss.children.append(Node("InternalLink", [("Name", "new link"), ("RefPartnerSideA", iface.id),
                                             ("RefPartnerSideB", sorter.id)]))
    res = merge(base, ours, theirs)
    assert any("no longer in the model" in str(c) for c in res.conflicts)


def test_merge_keeps_the_layout_of_ours():
    data = write(station(), {"indent": "  ", "newline": "\r\n"})
    lay = layout_of(data)
    assert lay["indent"] == "  " and lay["newline"] == "\r\n"
    assert write(parse_xml(data), lay) == data


# ------------------------------------------------------------------ command line and git

def test_diff_command_two_files(tmp_path, capsys):
    b = station()
    set_value(b, "PN_1", "Type", "PROFINET")
    new = tmp_path / "new.aml"
    new.write_bytes(write(b))
    assert main(["diff", str(STATION), str(new), "--color", "never"]) == 0
    out = capsys.readouterr().out
    assert "~ Type = Ethernet -> PROFINET" in out
    assert main(["diff", str(STATION), str(new), "--exit-code"]) == 1
    capsys.readouterr()
    assert main(["diff", str(STATION), str(new), "--json"]) == 0
    import json
    data = json.loads(capsys.readouterr().out)
    assert data["changes"][0]["op"] == "changed" and data["changes"][0]["new"] == "PROFINET"


def _git(cwd, *args):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], cwd=cwd,
                          capture_output=True, text=True, check=False)


@pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")
def test_git_merge_by_element_where_a_line_merge_conflicts(tmp_path, monkeypatch, capsys):
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    f = repo / "station.aml"
    f.write_bytes(write(station()))
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "base")
    monkeypatch.chdir(repo)
    assert main(["git", "setup"]) == 0
    assert "*.aml diff=aml merge=aml" in (repo / ".gitattributes").read_text()
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "attributes")

    def edit(fn):
        d = parse_xml(f.read_bytes())
        fn(d)
        f.write_bytes(write(d))

    _git(repo, "checkout", "-q", "-b", "feature")
    edit(lambda d: (add_element(d, "ControlApplication", "B4", "44444444-0000-0000-0000-000000000004"),
                    set_value(d, "PN_1", "Type", "PROFINET")))
    _git(repo, "commit", "-qam", "feature")
    _git(repo, "checkout", "-q", "main")
    edit(lambda d: (add_element(d, "ControlApplication", "B3", "33333333-0000-0000-0000-000000000003"),
                    el(d, "PN_1").node.set("Name", "Profinet_1")))
    _git(repo, "commit", "-qam", "ours")

    r = _git(repo, "merge", "-m", "merge", "feature")
    assert r.returncode == 0, r.stdout + r.stderr
    got = parse_xml(f.read_bytes())
    assert ops(diff(station(), got)) == [("added", "element", "B3"), ("added", "element", "B4"),
                                         ("changed", "attribute", "Type"), ("renamed", "element", "Profinet_1")]

    # the readable diff: git shows AMLT text, and 'amlbridge diff' works on commits
    shown = _git(repo, "show", "HEAD~1", "--", "station.aml").stdout
    assert "+      ConveyorDrive B3" in shown or "B3" in shown
    assert "<InternalElement" not in shown
    capsys.readouterr()
    assert main(["diff", "station.aml", "--rev", "HEAD~2", "--color", "never"]) == 0
    assert "renamed PN_1 -> Profinet_1" in capsys.readouterr().out


def test_merge_command_reports_conflicts(tmp_path, capsys):
    ours, theirs = station(), station()
    set_value(ours, "PN_1", "Type", "PROFINET")
    set_value(theirs, "PN_1", "Type", "EtherCAT")
    (tmp_path / "o.aml").write_bytes(write(ours))
    (tmp_path / "t.aml").write_bytes(write(theirs))
    out = tmp_path / "m.aml"
    rc = main(["merge", str(STATION), str(tmp_path / "o.aml"), str(tmp_path / "t.aml"), "-o", str(out)])
    assert rc == 1
    assert "conflict:" in capsys.readouterr().err
    assert b"PROFINET" in out.read_bytes()


def test_textconv_falls_back_to_the_file(tmp_path, capsys):
    bad = tmp_path / "x.aml"
    bad.write_text("<CAEXFile><Broken></CAEXFile>", encoding="utf-8")
    assert main(["git", "textconv", str(bad)]) == 0
    assert "could not show this file as AMLT" in capsys.readouterr().out


def test_module_runs_as_git_would_start_it():
    r = subprocess.run([sys.executable, "-m", "amlbridge", "diff", str(STATION), str(STATION)],
                       capture_output=True, text=True, check=False)
    assert r.returncode == 0 and "no model changes" in r.stdout


def test_conflicts_are_marked_in_the_file_with_a_comment():
    base, ours, theirs = station(), station(), station()
    set_value(ours, "PN_1", "Type", "PROFINET")
    set_value(theirs, "PN_1", "Type", "EtherCAT")
    text = write(merge(base, ours, theirs).doc).decode()
    i = text.index("CONFLICT (amlbridge merge)")
    assert text.index('<Attribute Name="Type"', i) - i < 300  # right before the attribute
    assert "ours PROFINET, theirs EtherCAT" in text
    parse_xml(text)  # still a valid file
    assert "CONFLICT" not in write(merge(base, ours, theirs, mark=False).doc).decode()


@pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")
def test_versions_example_does_what_its_readme_says(tmp_path, monkeypatch):
    import runpy

    demo = runpy.run_path(str(ROOT / "examples" / "versions" / "make_demo.py"))
    repo = tmp_path / "demo"
    assert demo["main"]([str(repo)]) == 0
    assert _git(repo, "merge", "electrics").returncode != 0  # plain Git: a line conflict
    _git(repo, "merge", "--abort")
    monkeypatch.chdir(repo)
    assert main(["git", "setup"]) == 0
    _git(repo, "add", ".gitattributes")
    _git(repo, "commit", "-qm", "setup")
    assert _git(repo, "merge", "-m", "m", "electrics").returncode == 0
    r = _git(repo, "merge", "lengths")
    assert r.returncode != 0 and "Value changed both ways" in r.stdout + r.stderr
    assert "CONFLICT (amlbridge merge)" in (repo / "packaging-cell.aml").read_text()
