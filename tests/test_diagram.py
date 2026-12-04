"""The AML Diagram model and the text edits the diagram view makes (amlbridge diagram)."""

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from amlbridge.amlt import check, diagram, installed, parse_text

ROOT = Path(__file__).resolve().parent.parent
TYPED = ROOT / "examples" / "typed"
CS = "AutomationMLCSRoleClassLib/ControlEquipment/"
SIGNAL = "AutomationMLInterfaceClassLib/AutomationMLBaseInterface/Communication/SignalInterface"


@pytest.fixture()
def model_file(tmp_path):
    shutil.copytree(TYPED / "libs", tmp_path / "libs")
    f = tmp_path / "plant.amlt"
    f.write_text((TYPED / "04-signals-and-links.amlt").read_text())
    return f


def libs_for(f):
    return installed(f)


def apply(f, op):
    res = diagram.edit(f.read_text(), op, libs_for(f), path=f)
    f.write_text(res["text"])
    return res


def strict(f):
    libs = libs_for(f)
    return [x for x in check(parse_text(f.read_text(), libs, path=f), libs) if x.severity == "error"]


def test_model_has_elements_ports_from_the_class_and_links(model_file):
    m = diagram.model(model_file.read_text(), libs_for(model_file), path=model_file)
    assert m["format"] == "amlbridge-diagram" and m["editable"]
    by_name = {e["name"]: e for e in m["elements"].values()}
    assert by_name["M1"]["type"]["path"] == "DeviceLib/Motor"
    assert by_name["M1"]["type"]["keyword"] == "Motor"
    assert [p["name"] for p in by_name["M1"]["ports"]] == ["Run", "Fault"]  # from the library class
    assert all(p["inherited"] for p in by_name["M1"]["ports"])
    assert [r["name"] for r in by_name["M1"]["supports"]] == ["Actuator"]
    assert by_name["Cabinet"]["type"]["kind"] == "role"
    assert by_name["K1"]["parent"] == by_name["Cabinet"]["id"]
    assert len(m["links"]) == 4
    link = next(x for x in m["links"] if x["name"] == "conveyor on")
    assert m["elements"][link["a"]["element"]]["name"] == "A2" and link["a"]["port"] == "DO0"
    assert link["editable"] and link["at"] > 0
    # what can be picked: classes from libraries, never created here
    pal = m["palette"]
    assert any(u["path"] == "DeviceLib/GearMotor" for u in pal["units"])
    assert any(r["path"] == CS + "Sensor" and r["origin"] == "standard library" for r in pal["roles"])
    assert any(i["path"] == SIGNAL for i in pal["interfaces"])


def test_add_instance_imports_its_class_and_link_it(model_file):
    res = apply(model_file, {"op": "addElement", "parent": "Plant/Sorting/Cabinet", "cls": "DeviceLib/GearMotor"})
    text = model_file.read_text()
    assert "imported GearMotor from DeviceLib" in res["notes"]
    assert "from DeviceLib import Controller, DigitalInputModule, DigitalOutputModule, LightBarrier, Motor, GearMotor" in text
    assert "      GearMotor GearMotor1\n" in text
    apply(model_file, {"op": "addLink", "a": "Plant/Sorting/Cabinet/GearMotor1.Fault", "b": "Plant/Sorting/Cabinet/A1.DI3"})
    text = model_file.read_text()
    assert 'link GearMotor1.Fault -> A1.DI3 "Link 05"' in text
    # the new link is written inside Cabinet, the element both ends are in
    cab = text.index("ControlCabinet Cabinet")
    assert cab < text.index("link GearMotor1.Fault") < text.index('link B1.Detected')
    assert strict(model_file) == []


def test_link_between_top_level_elements_goes_into_an_element(model_file):
    """CAEX keeps links inside an element; with no common element the link goes into the
    top-level element of its first end, not into the instance hierarchy (schema error)."""
    apply(model_file, {"op": "addElement", "parent": "Plant", "cls": "DeviceLib/Motor", "name": "M9"})
    apply(model_file, {"op": "addLink", "a": "Plant/M9.Fault", "b": "Plant/Sorting/Cabinet/A1.DI3"})
    assert strict(model_file) == []


def test_role_typed_element_and_new_hierarchy(model_file):
    apply(model_file, {"op": "addElement", "parent": "Plant/Sorting", "cls": CS + "Sensor", "kind": "role", "name": "S9"})
    apply(model_file, {"op": "addHierarchy", "name": "Line2"})
    apply(model_file, {"op": "addElement", "parent": "Line2", "cls": "DeviceLib/Motor"})
    text = model_file.read_text()
    assert "from AutomationMLCSRoleClassLib import Sensor" in text
    assert "    Sensor S9\n" in text
    assert "instances Line2 {\n  Motor Motor1\n}" in text


def test_class_with_role_interface_attribute_then_instance(model_file):
    res = apply(model_file, {"op": "addClass", "name": "Gripper", "role": CS + "Actuator"})
    assert any("Gripper" in n for n in res["notes"])
    apply(model_file, {"op": "addPort", "owner": "PlantClasses/Gripper", "cls": SIGNAL, "name": "Close"})
    apply(model_file, {"op": "addAttribute", "owner": "PlantClasses/Gripper", "name": "Force", "type": "double",
                       "unit": "N"})
    apply(model_file, {"op": "addElement", "parent": "Plant/Sorting", "cls": "PlantClasses/Gripper", "name": "G1"})
    apply(model_file, {"op": "setAttribute", "owner": "Plant/Sorting/G1", "name": "Force", "value": "20"})
    apply(model_file, {"op": "setAttribute", "owner": "Plant/Sorting/G1", "name": "Force", "value": "25"})
    text = model_file.read_text()
    assert ("unitclasslib PlantClasses {\n  unitclass Gripper {\n    supports Actuator\n    SignalInterface Close\n"
            '    Force: double unit "N"\n  }\n}') in text
    assert "from PlantClasses import units Gripper" in text
    assert 'Gripper G1 {\n      Force: double = 25 unit "N"\n    }' in text
    m = diagram.model(text, libs_for(model_file), path=model_file)
    g1 = next(e for e in m["elements"].values() if e["name"] == "G1")
    assert [p["name"] for p in g1["ports"]] == ["Close"]
    assert next(a for a in g1["attributes"] if a["name"] == "Force")["value"] == "25"
    assert [c["name"] for c in m["classes"]] == ["Gripper"]
    assert strict(model_file) == []


def test_set_value_of_a_library_attribute_keeps_its_type(model_file):
    apply(model_file, {"op": "setAttribute", "owner": "Plant/Sorting/M1", "name": "RatedPower", "value": "1.5"})
    apply(model_file, {"op": "setAttribute", "owner": "Plant/Sorting/Cabinet/K1", "name": "FirmwareVersion",
                       "value": "V3"})
    text = model_file.read_text()
    assert 'Motor M1 {\n      RatedPower: double = 1.5 unit "kW"\n    }' in text
    assert 'Controller K1 { FirmwareVersion = "V3" }' in text
    assert strict(model_file) == []


def test_delete_takes_links_and_ids_with_it_and_rename_keeps_ids(model_file):
    apply(model_file, {"op": "rename", "path": "Plant/Sorting/Cabinet/A1", "name": "Inputs"})
    text = model_file.read_text()
    assert "DigitalInputModule Inputs" in text and "-> Inputs.DI0" in text
    assert "Plant/Sorting/Cabinet/Inputs = " in text  # the ID is pinned under the new name
    res = apply(model_file, {"op": "delete", "path": "Plant/Sorting/Cabinet/Inputs"})
    text = model_file.read_text()
    assert "Inputs" not in text
    assert "deleted Plant/Sorting/Cabinet/Inputs and 3 link(s) to it" in res["notes"]
    assert text.count("    link ") == 1
    m = diagram.model(text, libs_for(model_file), path=model_file)
    apply(model_file, {"op": "delete", "linkAt": m["links"][0]["at"]})
    assert "    link " not in model_file.read_text()


def test_edits_that_would_break_the_model_are_refused(model_file):
    with pytest.raises(diagram.EditError, match="no element"):
        diagram.edit(model_file.read_text(), {"op": "delete", "path": "Plant/Nope"}, libs_for(model_file),
                     path=model_file)
    with pytest.raises(diagram.EditError, match="not a role class"):
        diagram.edit(model_file.read_text(), {"op": "addElement", "parent": "Plant", "cls": "DeviceLib/Motor",
                                              "kind": "role"}, libs_for(model_file), path=model_file)
    with pytest.raises(diagram.EditError, match="unknown operation"):
        diagram.edit(model_file.read_text(), {"op": "addRoleClass"}, libs_for(model_file), path=model_file)


def test_cli_model_and_edit_and_xml_is_read_only(model_file):
    def run(*args, text=None):
        return subprocess.run([sys.executable, "-m", "amlbridge", "diagram", *map(str, args)], input=text,
                              capture_output=True, text=True, cwd=model_file.parent, check=False)

    r = run(model_file, "--stdin", text=model_file.read_text())
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout)["file"] == "plant.amlt"
    r = run(model_file, "--stdin", "--edit", json.dumps({"op": "addHierarchy", "name": "X"}),
            text=model_file.read_text())
    assert r.returncode == 0, r.stderr
    assert "instances X {" in json.loads(r.stdout)["text"]
    xml = ROOT / "examples" / "sorting-station" / "station.aml"
    r = run(xml)
    assert r.returncode == 0, r.stderr
    m = json.loads(r.stdout)
    assert not m["editable"] and m["elements"] and m["links"]
    r = run(xml, "--edit", "{}")
    assert r.returncode == 1 and "AMLT" in r.stderr


def test_diagram_example_passes_the_strict_check():
    f = ROOT / "examples" / "diagram" / "packaging-cell.amlt"
    assert strict(f) == []
    m = diagram.model(f.read_text(), libs_for(f), path=f)
    assert {c["name"] for c in m["classes"]} == {"Conveyor", "Gripper", "VacuumGripper", "Camera", "IOModule"}
    assert all(c["supports"] or c["base"] for c in m["classes"])  # every class plays a library role
    assert len(m["links"]) == 6


def test_model_of_a_file_with_formulas_is_json():
    # the view gets the formula text, not the CAEX node it is stored in
    f = ROOT / "examples" / "calc" / "05-class-instances.amlt"
    m = json.loads(json.dumps(diagram.model(f.read_text(), libs_for(f), path=f)))
    formulas = {a["name"]: a["formula"] for c in m["classes"] for a in c["attributes"] if "formula" in a}
    assert formulas["TransitTime"] == "Length / Speed"
