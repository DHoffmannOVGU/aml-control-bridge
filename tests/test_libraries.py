"""The libraries that ship with amlbridge, where they came from, and the user's library folder."""

import io
import json
import zipfile
from pathlib import Path

import pytest

from amlbridge.amlt import installed, stdlib, store
from amlbridge.amlt.libs import describe
from amlbridge.cli import main

STDLIB = Path(__file__).resolve().parents[1] / "src" / "amlbridge" / "amlt" / "stdlib"

LIB_215 = """<?xml version="1.0" encoding="utf-8"?>
<CAEXFile FileName="Archive.aml" SchemaVersion="2.15" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
  <SuperiorStandardVersion>AutomationML 2.0</SuperiorStandardVersion>
  <InstanceHierarchy Name="Example" />
  <RoleClassLib Name="DemoRoleClassLib">
    <Version>{version}</Version>
    <RoleClass Name="Gripper" RefBaseClassPath="AutomationMLBaseRoleClassLib/AutomationMLBaseRole/Resource" />
  </RoleClassLib>
  <AttributeTypeLib Name="DemoAttributeTypeLib">
    <Version>1.0.0</Version>
    <AttributeType Name="Force" AttributeDataType="xs:double" Unit="N" />
  </AttributeTypeLib>
</CAEXFile>
"""


def _zip(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, data in files.items():
            z.writestr(name, data)
    return buf.getvalue()


def test_every_bundled_library_has_a_recorded_source():
    shipped = {p.stem for p in STDLIB.glob("*.amlt")}
    recorded = store.bundled()
    assert shipped == set(recorded), "stdlib/LIBRARIES.json must list exactly the .amlt files"
    for name, entry in recorded.items():
        assert entry["source"] and entry["licence"] and entry["status"] in ("official", "unverified"), name
    assert set(stdlib().libs) == shipped


def test_attribute_types_ship_and_are_described():
    libs = stdlib()
    assert "AutomationMLBaseAttributeTypeLib/Direction" in libs.attribute_types
    info = {x["name"]: x for x in describe(libs)}["AutomationMLBaseAttributeTypeLib"]
    assert info["licence"] == "MIT" and info["status"] == "official" and info["version"] == "2.10.0"
    assert {"name": "refURI", "path": "AutomationMLBaseAttributeTypeLib/refURI", "dataType": "xs:anyURI",
            "unit": None, "description": ""} in info["attributeTypes"]
    assert info["file"].endswith("AutomationMLBaseAttributeTypeLib.amlt")


def test_logic_and_plcopen_libraries_ship():
    libs = stdlib()
    for name in ("AutomationMLLogicRoleClassLib", "AutomationMLLogicInterfaceClassLib",
                 "AutomationMLPLCopenXMLInterfaceClassLib", "AutomationMLBPRRoleClassLib"):
        assert name in libs.libs
    assert "AutomationMLLogicRoleClassLib/LogicModelObject" in libs.classes


def test_add_archive_stores_one_file_per_library(tmp_path):
    archive = _zip({
        "Libs/Demo.aml": LIB_215.format(version="1.2.0").encode(),
        "Examples/Old.amlx": _zip({"Old.aml": LIB_215.format(version="1.0.0").encode()}),
        "Readme.pdf": b"%PDF",
    })
    stored = store.add_bytes("demo.zip", archive, "https://example.org/demo.zip", where=tmp_path)
    assert {e["name"]: e["version"] for e in stored} == {"DemoRoleClassLib": "1.2.0", "DemoAttributeTypeLib": "1.0.0"}
    assert sorted(p.name for p in tmp_path.iterdir()) == ["DemoAttributeTypeLib.aml", "DemoRoleClassLib.aml", "sources.json"]
    text = (tmp_path / "DemoRoleClassLib.aml").read_text(encoding="utf-8")
    assert "InstanceHierarchy" not in text and "DemoAttributeTypeLib" not in text
    assert 'FileName="DemoRoleClassLib.aml"' in text and "SuperiorStandardVersion" in text
    m = json.loads((tmp_path / "sources.json").read_text())
    assert m["DemoRoleClassLib"]["source"] == "https://example.org/demo.zip"
    assert m["DemoRoleClassLib"]["member"] == "Libs/Demo.aml"


def test_added_library_is_installed_and_replaces_a_bundled_one(tmp_path, monkeypatch):
    monkeypatch.setenv("AMLBRIDGE_LIBRARIES", str(tmp_path))
    store.add_bytes("Demo.aml", LIB_215.format(version="1.0.0").encode(), "local")
    lean = LIB_215.replace("DemoRoleClassLib", "AutomationMLCSRoleClassLib").replace(
        "<AttributeTypeLib", "<!-- --><AttributeTypeLib").format(version="9.9.9")
    store.add_bytes("CS.aml", lean.encode(), "local")
    libs = installed()
    assert libs.libs["DemoRoleClassLib"] == "your library folder"
    assert "DemoAttributeTypeLib/Force" in libs.attribute_types
    # the folder's copy replaces the bundled one completely
    cs = sorted(p for p in libs.classes if p.startswith("AutomationMLCSRoleClassLib/"))
    assert cs == ["AutomationMLCSRoleClassLib/Gripper"]
    assert store.remove("AutomationMLCSRoleClassLib")
    assert "AutomationMLCSRoleClassLib/ControlEquipment/Sensor" in installed().classes


def test_file_without_libraries_is_refused(tmp_path):
    with pytest.raises(ValueError, match="no class or attribute type library"):
        store.add_bytes("x.zip", _zip({"a.txt": b"hello"}), "local", where=tmp_path)


def test_download_uses_the_catalogue(tmp_path):
    entry = store.find_download("ar-apc")
    assert entry["url"].startswith("https://www.automationml.org/") and entry["licence"] == "not stated"
    seen = []

    def fetch(url):
        seen.append(url)
        return _zip({"lib.aml": LIB_215.format(version="1.4.0").encode()})

    stored = store.download("ar-apc", where=tmp_path, fetch=fetch)
    assert seen == [entry["url"]] and stored[0]["download"] == "ar-apc"
    with pytest.raises(ValueError, match="not a known download"):
        store.find_download("no-such-thing")


def test_catalogue_ids_are_unique():
    ids = [d["id"] for d in store.catalogue()]
    assert len(ids) == len(set(ids))


def test_cli_library_add_and_sources(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("AMLBRIDGE_LIBRARIES", str(tmp_path / "lib"))
    f = tmp_path / "Demo.aml"
    f.write_text(LIB_215.format(version="1.0.0"), encoding="utf-8")
    assert main(["library", "add", str(f)]) == 0
    capsys.readouterr()
    assert main(["library", "sources", "--json"]) == 0
    rows = {x["name"]: x for x in json.loads(capsys.readouterr().out)}
    assert rows["DemoRoleClassLib"]["origin"] == "your library folder"
    assert rows["AutomationMLBaseAttributeTypeLib"]["licence"] == "MIT"
    assert main(["libs", "--json"]) == 0
    libs = {x["name"]: x for x in json.loads(capsys.readouterr().out)}
    assert libs["DemoRoleClassLib"]["classes"][0]["base"].endswith("/Resource")
    assert main(["library", "remove", "DemoRoleClassLib"]) == 0
