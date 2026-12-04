"""Export for other tools (``amlbridge xml --self-contained``): the written file needs nothing
beside it. These checks mirror what the AutomationML reference engine (Aml.Engine) reported on
plain exports: unresolvable class paths, links to interfaces the instance does not have, and no
AutomationML version or writer header."""

import re
from pathlib import Path

import pytest

from amlbridge.amlt import check, installed, parse_xml, project, serialize, to_xml
from amlbridge.amlt.export import self_contained

EXAMPLES = Path(__file__).parent.parent / "examples"
CLEAN = ["typed/01-typed-elements", "typed/02-device-library", "typed/04-signals-and-links",
         "typed/05-product-process-resource", "calc/01-formula", "calc/02-units", "calc/03-children",
         "calc/04-requirement", "calc/05-class-instances", "diagram/packaging-cell", "ppr/gearbox-assembly"]
REFS = ("RefBaseSystemUnitPath", "RefBaseRoleClassPath", "RefBaseClassPath", "RefRoleClassPath")


def _export(name, monkeypatch):
    monkeypatch.setenv("SOURCE_DATE_EPOCH", "1796400000")
    path = EXAMPLES / f"{name}.amlt"
    libs = installed(path)
    read = project.Reader()
    doc = parse_xml(to_xml(read(path), libs, path=path, read=read))
    notes = self_contained(doc, libs, "0.1.0")
    return doc, notes


def _walk(n):
    yield n
    for c in n.elements:
        yield from _walk(c)


@pytest.mark.parametrize("name", CLEAN)
def test_every_reference_resolves_inside_the_file(name, monkeypatch):
    doc, notes = _export(name, monkeypatch)
    assert not [n for n in notes if n.startswith("warning")]
    libs = {c.get("Name") for c in doc.root.elements if c.tag.endswith("Lib")}
    for n in _walk(doc.root):
        for k in REFS:
            v = n.get(k)
            if v:
                assert "@" not in v and v.split("/")[0] in libs, f"{n.tag} {n.get('Name')}: {k}={v}"


@pytest.mark.parametrize("name", CLEAN)
def test_every_link_end_is_an_interface_of_the_file(name, monkeypatch):
    doc, _ = _export(name, monkeypatch)
    caex = doc.root.get("SchemaVersion")
    by_id = {n.get("ID"): n for n in _walk(doc.root) if n.get("ID")}
    for n in _walk(doc.root):
        if n.tag == "ExternalInterface":
            assert n.get("ID"), f"interface {n.get('Name')} has no ID"
        if n.tag != "InternalLink":
            continue
        for side in ("RefPartnerSideA", "RefPartnerSideB"):
            ref = n.get(side)
            if caex == "3.0":
                assert by_id.get(ref) is not None and by_id[ref].tag == "ExternalInterface", ref
            else:
                owner, _, iface = ref.partition(":")
                assert any(c.tag == "ExternalInterface" and c.get("Name") == iface for c in by_id[owner].elements), ref


def test_instances_get_the_interfaces_of_their_library_class(monkeypatch):
    doc, _ = _export("typed/04-signals-and-links", monkeypatch)
    b1 = next(n for n in _walk(doc.root) if n.get("Name") == "B1" and n.tag == "InternalElement")
    assert [c.get("Name") for c in b1.elements if c.tag == "ExternalInterface"] == ["Detected"]
    # attributes with the class's default come along too
    assert any(c.tag == "Attribute" and c.get("Name") == "SwitchingMode" for c in b1.elements)


def test_inherited_interfaces_of_model_classes(monkeypatch):
    doc, _ = _export("diagram/packaging-cell", monkeypatch)
    picker = next(n for n in _walk(doc.root) if n.get("Name") == "Picker")  # VacuumGripper : Gripper
    names = {c.get("Name") for c in picker.elements if c.tag == "ExternalInterface"}
    assert {"Close", "Closed"} <= names


@pytest.mark.parametrize("name", ["typed/04-signals-and-links", "diagram/packaging-cell"])
def test_header(name, monkeypatch):
    doc, _ = _export(name, monkeypatch)
    xml = serialize(doc).decode()
    if doc.root.get("SchemaVersion") == "3.0":
        assert 'xmlns="http://www.dke.de/CAEX"' in xml
        assert "<SuperiorStandardVersion>AutomationML 2.10</SuperiorStandardVersion>" in xml
        assert 'OriginName="amlbridge"' in xml
    else:
        assert 'AutomationMLVersion="2.0"' in xml
        assert "<WriterName>amlbridge</WriterName>" in xml
    assert "2026-12-04T16:00:00Z" in xml  # SOURCE_DATE_EPOCH


@pytest.mark.parametrize("name", ["typed/04-signals-and-links", "diagram/packaging-cell"])
def test_export_is_reproducible_and_reads_back_clean(name, monkeypatch):
    a = serialize(_export(name, monkeypatch)[0])
    b = serialize(_export(name, monkeypatch)[0])
    assert a == b
    doc = parse_xml(a)
    errors = [f for f in check(doc, installed(None)) if f.severity == "error"]
    assert errors == []


def test_missing_library_is_a_warning_not_a_failure(monkeypatch):
    doc = parse_xml(b'<CAEXFile FileName="x.aml" SchemaVersion="2.15"><InstanceHierarchy Name="P">'
                    b'<InternalElement Name="A" ID="1"><RoleRequirements RefBaseRoleClassPath="NoSuchLib/X" />'
                    b'</InternalElement></InstanceHierarchy></CAEXFile>')
    notes = self_contained(doc, installed(None))
    assert any(n.startswith("warning: library NoSuchLib") for n in notes)


def test_plain_xml_stays_as_written():
    """Without --self-contained nothing is added (the text view on an .aml relies on that)."""
    path = EXAMPLES / "typed/04-signals-and-links.amlt"
    read = project.Reader()
    xml = to_xml(read(path), installed(path), path=path, read=read).decode()
    assert "<RoleClassLib" not in xml and "WriterHeader" not in xml
    assert re.search(r'<InternalElement Name="B1"[^>]*/>', xml)
