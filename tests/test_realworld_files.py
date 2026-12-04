"""Files from other tools: they open, round-trip, and saving changes only what was edited.

``tests/data/foreign`` holds files in layouts other tools write (BOM, CRLF, two-space
indentation, no XML declaration, single quotes, multi-line attributes, character
references, ISO-8859-1, CAEX 2.15). ``tools/realworld-corpus`` runs the same checks on
public files from the AutomationML association and others.
"""

import difflib
import json
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

from amlbridge.amlt import differences, parse_xml, serialize, to_text, to_xml
from amlbridge.amlt.xmlmodel import Comment, Node
from amlbridge.container import ContainerError, extract, open_container, read_model, write_model

DATA = Path(__file__).resolve().parent / "data"
FOREIGN = sorted((DATA / "foreign").glob("*.aml")) + [DATA / "caex3-edge-cases.aml"]


def run(*args, cwd=None):
    return subprocess.run([sys.executable, "-m", "amlbridge", *map(str, args)], capture_output=True, text=True,
                          cwd=cwd)


def changed_lines(a: bytes, b: bytes) -> list[str]:
    x = a.decode("utf-8-sig", "replace").splitlines()
    y = b.decode("utf-8-sig", "replace").splitlines()
    return [l for l in difflib.unified_diff(x, y, n=0, lineterm="") if l[:1] in "+-" and l[:3] not in ("+++", "---")]


@pytest.mark.parametrize("path", FOREIGN, ids=lambda p: p.name)
def test_unchanged_document_is_written_byte_identical(path):
    data = path.read_bytes()
    doc = parse_xml(data)
    assert serialize(doc, like=doc) == data


@pytest.mark.parametrize("path", FOREIGN, ids=lambda p: p.name)
def test_text_round_trip_saves_byte_identical(path):
    data = path.read_bytes()
    back = to_xml(to_text(data))
    assert differences(parse_xml(data), parse_xml(back)) == []
    assert serialize(parse_xml(back), like=parse_xml(data)) == data


def test_carriage_return_in_text_survives():
    data = (DATA / "foreign" / "foreign-2.15.aml").read_bytes()
    back = to_xml(to_text(data))
    assert b"&#13;" in back
    assert differences(parse_xml(data), parse_xml(back)) == []


def test_edits_change_only_their_lines():
    path = DATA / "foreign" / "foreign-2.15.aml"
    data = path.read_bytes()
    old = parse_xml(data)
    new = parse_xml(data)
    line = new.root.elements[3].elements[1]  # InstanceHierarchy Plant / InternalElement Line 1
    assert line.get("Name") == "Line 1"
    line.set("Name", "Line A")
    speed = line.elements[1].elements[0]
    speed.text = "0.6"
    line.children.insert(4, Node("InternalElement", [("Name", "Sensor"), ("ID", "s1")],
                                 [Node("Attribute", [("Name", "Range")], [Node("Value", text="10")])]))
    line.children.insert(0, Comment(" checked "))
    out = serialize(new, like=old)
    assert differences(new, parse_xml(out)) == []
    assert out.startswith(b"\xef\xbb\xbf<CAEXFile FileName='foreign-2.15.aml'")
    assert b"\n" not in out.replace(b"\r\n", b"")  # still CRLF everywhere
    diff = changed_lines(data, out)
    assert diff == [
        '-    <InternalElement Name="Line 1" ID="{4C1E0001-0000-0000-0000-000000000001}"',
        '+    <InternalElement Name="Line A" ID="{4C1E0001-0000-0000-0000-000000000001}"',
        '+      <!-- checked -->',
        '-        <Value>0.5</Value>',
        '+        <Value>0.6</Value>',
        '+      <InternalElement Name="Sensor" ID="s1">',
        '+        <Attribute Name="Range">',
        '+          <Value>10</Value>',
        '+        </Attribute>',
        '+      </InternalElement>',
    ]


def test_quotes_and_encoding_of_the_file_are_kept():
    path = DATA / "foreign" / "latin1.aml"
    data = path.read_bytes()
    old = parse_xml(data)
    new = parse_xml(data)
    ie = new.root.elements[1].elements[0]
    ie.set("Name", "Förderband 2")
    ie.elements[0].text = "Größeres Förderband"
    out = serialize(new, like=old)
    assert differences(new, parse_xml(out)) == []
    assert "Förderband 2".encode("latin-1") in out  # written in the file's own encoding
    assert len(changed_lines(data.decode("latin-1").encode(), out.decode("latin-1").encode())) == 4
    # a character the encoding lacks becomes a character reference
    ie.elements[0].text = "Förderband €"
    out = serialize(new, like=old)
    assert b"&#8364;" in out and differences(new, parse_xml(out)) == []


def test_cli_xml_into_existing_file_keeps_its_layout(tmp_path):
    src = DATA / "foreign" / "foreign-2.15.aml"
    aml = tmp_path / "foreign.aml"
    aml.write_bytes(src.read_bytes())
    amlt = tmp_path / "foreign.amlt"
    assert run("text", aml, "-o", amlt).returncode == 0
    r = run("xml", amlt, "-o", aml, "--no-pin")
    assert r.returncode == 0, r.stderr
    assert aml.read_bytes() == src.read_bytes()
    amlt.write_text(amlt.read_text(encoding="utf-8").replace('Speed: double = 0.5 unit "m/s"',
                                                              'Speed: double = 0.7 unit "m/s"'), encoding="utf-8")
    assert run("xml", amlt, "-o", aml, "--no-pin").returncode == 0
    assert changed_lines(src.read_bytes(), aml.read_bytes()) == ["-        <Value>0.5</Value>",
                                                                  "+        <Value>0.7</Value>"]
    assert run("xml", amlt, "-o", aml, "--no-pin", "--fresh-layout").returncode == 0
    assert aml.read_bytes().startswith(b'<?xml version="1.0" encoding="utf-8"?>\n')


def test_cli_roundtrip_reports_byte_identical():
    r = run("roundtrip", DATA / "foreign" / "foreign-2.15.aml")
    assert r.returncode == 0 and "byte-identical" in r.stdout


def test_malformed_file_gives_a_clear_error(tmp_path):
    bad = tmp_path / "bad.aml"
    bad.write_text('<CAEXFile SchemaVersion="3.0"><InstanceHierarchy Name="x"></CAEXFile>')
    r = run("text", bad)
    assert r.returncode == 1 and "bad.aml: error: mismatched tag: line 1" in r.stderr


def test_writing_into_a_file_that_is_not_xml_replaces_it(tmp_path):
    target = tmp_path / "out.aml"
    target.write_text("not xml")
    data = (DATA / "foreign" / "latin1.aml").read_bytes()
    write_model(target, data)
    assert target.read_bytes() == data


# ---- .amlx containers

ROOT_REL = "http://schemas.automationml.org/container/relationship/RootDocument"
LIB_REL = "http://schemas.automationml.org/container/relationship/Library"


def make_container(path: Path, root_xml: bytes, lib_xml: bytes) -> None:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", '<?xml version="1.0" encoding="utf-8"?><Types xmlns='
                   '"http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" '
                   'ContentType="application/vnd.openxmlformats-package.relationships+xml" /><Default '
                   'Extension="aml" ContentType="model/vnd.automationml+xml" /></Types>')
        z.writestr("_rels/.rels", '<?xml version="1.0" encoding="utf-8"?><Relationships xmlns="http://schemas.'
                   f'openxmlformats.org/package/2006/relationships"><Relationship Type="{ROOT_REL}" '
                   'Target="/model/plant.aml" Id="R1" /></Relationships>')
        z.writestr("model/_rels/plant.aml.rels", '<?xml version="1.0" encoding="utf-8"?><Relationships xmlns='
                   '"http://schemas.openxmlformats.org/package/2006/relationships"><Relationship '
                   f'Type="{LIB_REL}" Target="../lib/Devices.aml" Id="L1" /></Relationships>')
        z.writestr(zipfile.ZipInfo("model/plant.aml", (2024, 5, 6, 7, 8, 10)), root_xml,
                   compress_type=zipfile.ZIP_DEFLATED)
        z.writestr(zipfile.ZipInfo("lib/Devices.aml", (2024, 5, 6, 7, 8, 10)), lib_xml)
        z.writestr(zipfile.ZipInfo("geometry/cell.dae", (2023, 1, 2, 3, 4, 6)), b"<COLLADA/>" * 50,
                   compress_type=zipfile.ZIP_DEFLATED)


LIB = b"""<?xml version="1.0" encoding="utf-8"?>
<CAEXFile FileName="Devices.aml" SchemaVersion="3.0" xmlns="http://www.dke.de/CAEX">
\t<SuperiorStandardVersion>AutomationML 2.10</SuperiorStandardVersion>
\t<RoleClassLib Name="DeviceRoles">
\t\t<RoleClass Name="Drive" RefBaseClassPath="AutomationMLBaseRoleClassLib/AutomationMLBaseRole">
\t\t\t<Attribute Name="Power" AttributeDataType="xs:double" Unit="kW" />
\t\t</RoleClass>
\t</RoleClassLib>
</CAEXFile>
"""
PLANT = """﻿<?xml version="1.0" encoding="utf-8"?>
<CAEXFile FileName="plant.aml" SchemaVersion="3.0" xmlns="http://www.dke.de/CAEX">
  <SuperiorStandardVersion>AutomationML 2.10</SuperiorStandardVersion>
  <InstanceHierarchy Name="Plant">
    <InternalElement Name="M1" ID="m1">
      <Attribute Name="Power" AttributeDataType="xs:double" Unit="kW">
        <Value>0.75</Value>
      </Attribute>
      <RoleRequirements RefBaseRoleClassPath="DeviceRoles/Drive" />
    </InternalElement>
  </InstanceHierarchy>
</CAEXFile>
""".replace("\n", "\r\n").encode("utf-8")


def test_container_is_read_through_its_root_relationship(tmp_path):
    f = tmp_path / "plant.amlx"
    make_container(f, PLANT, LIB)
    c = open_container(f)
    assert c.root == "model/plant.aml"
    assert c.caex_parts == ["lib/Devices.aml"]
    assert {p.name: p.kind for p in c.parts}["lib/Devices.aml"] == "library"
    assert read_model(f) == PLANT
    r = run("amlx", f, "--json")
    parts = json.loads(r.stdout)
    assert parts["root"] == "model/plant.aml" and len(parts["parts"]) == 6


def test_container_libraries_are_used_by_check(tmp_path):
    f = tmp_path / "plant.amlx"
    make_container(f, PLANT, LIB)
    r = run("check", f)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "0 error(s)" in r.stdout


def test_writing_into_a_container_keeps_every_other_part(tmp_path):
    f = tmp_path / "plant.amlx"
    make_container(f, PLANT, LIB)
    before = zipfile.ZipFile(f)
    amlt = tmp_path / "plant.amlt"
    assert run("text", f, "-o", amlt).returncode == 0
    assert run("roundtrip", f).stdout.strip().endswith("lossless round trip, byte-identical")
    amlt.write_text(amlt.read_text(encoding="utf-8").replace("= 0.75", "= 1.1"), encoding="utf-8")
    r = run("xml", amlt, "-o", f, "--no-pin")
    assert r.returncode == 0, r.stderr
    after = zipfile.ZipFile(f)
    assert [i.filename for i in after.infolist()] == [i.filename for i in before.infolist()]
    for i in before.infolist():
        j = after.getinfo(i.filename)
        assert j.compress_type == i.compress_type
        if i.filename != "model/plant.aml":
            assert after.read(j) == before.read(i) and j.date_time == i.date_time
    assert changed_lines(PLANT, after.read("model/plant.aml")) == ["-        <Value>0.75</Value>",
                                                                   "+        <Value>1.1</Value>"]


def test_new_container_gets_a_package_around_the_document(tmp_path):
    f = tmp_path / "new.amlx"
    write_model(f, LIB)
    c = open_container(f)
    assert c.root == "new.aml" and read_model(f) == LIB


def test_container_without_root_document_is_an_error(tmp_path):
    f = tmp_path / "x.amlx"
    with zipfile.ZipFile(f, "w") as z:
        z.writestr("a.aml", LIB)
        z.writestr("b.aml", LIB)
    with pytest.raises(ContainerError, match="no root document"):
        open_container(f)
    r = run("text", f)
    assert r.returncode == 1 and "no root document" in r.stderr


def test_extract_refuses_paths_outside_the_folder(tmp_path):
    f = tmp_path / "evil.amlx"
    with zipfile.ZipFile(f, "w") as z:
        z.writestr("ok.aml", LIB)
        z.writestr("../escape.txt", b"x")
    with pytest.raises(ContainerError, match="outside"):
        extract(f, tmp_path / "out")
    assert not (tmp_path / "escape.txt").exists()
