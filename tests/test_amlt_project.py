"""AMLT projects: one model in several files (element X from "x.amlt")."""

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from amlbridge.amlt import AmltError, check, installed, parse_text, to_text, to_xml
from amlbridge.amlt import ids, project

ROOT = Path(__file__).resolve().parents[1]
STATION = ROOT / "examples" / "sorting-station"
SPLIT = ROOT / "examples" / "split-station"


def _cli(*args, input=None, cwd=None):
    return subprocess.run([sys.executable, "-m", "amlbridge.cli", *args], input=input, capture_output=True,
                          text=True, cwd=cwd)


def _write(base: Path, files: dict) -> Path:
    for rel, text in files.items():
        f = base / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text, encoding="utf-8")
    return base / next(iter(files))


SMALL = {
    "plant.amlt": """caex 3.0 file "plant.aml"
from AutomationMLCSRoleClassLib import Sensor

instances Plant {
  element Cell from "cell/cell.amlt"
  link B1.Out -> M1.In "power"
}
unitclasslib DeviceLib from "types/devices.amlt"
""",
    "cell/cell.amlt": """fragment
from AutomationMLCSRoleClassLib import Sensor
from DeviceLib import Motor

Sensor B1 { interface Out : AutomationMLInterfaceClassLib/AutomationMLBaseInterface }
Motor M1 from "m1.amlt"
""",
    "cell/m1.amlt": """fragment

interface In : AutomationMLInterfaceClassLib/AutomationMLBaseInterface
RatedPower: double = 0.75 unit "kW"
""",
    "types/devices.amlt": """fragment

unitclass Motor { RatedPower: double unit "kW" }
""",
}

FLAT = """caex 3.0 file "plant.aml"
from AutomationMLCSRoleClassLib import Sensor
from DeviceLib import units Motor

instances Plant {
  element Cell {
    Sensor B1 { interface Out : AutomationMLInterfaceClassLib/AutomationMLBaseInterface }
    Motor M1 {
      interface In : AutomationMLInterfaceClassLib/AutomationMLBaseInterface
      RatedPower: double = 0.75 unit "kW"
    }
  }
  link B1.Out -> M1.In "power"
}
unitclasslib DeviceLib {
  unitclass Motor { RatedPower: double unit "kW" }
}
"""


def test_a_project_gives_the_same_xml_as_one_file(tmp_path):
    entry = _write(tmp_path, SMALL)
    split = to_xml(entry.read_text(), path=entry)
    assert split == to_xml(FLAT)
    # a project library is importable by name ("from DeviceLib import Motor"), nested parts work


def test_moving_an_element_into_a_file_keeps_its_id(tmp_path):
    # IDs derived from the path, and the ids table keyed by path, do not see files at all
    entry = _write(tmp_path, SMALL)
    xml = to_xml(entry.read_text(), path=entry).decode()
    flat_xml = to_xml(FLAT).decode()
    assert xml == flat_xml and 'Name="M1" ID="' in xml


def test_any_file_of_the_project_finds_its_entry(tmp_path):
    entry = _write(tmp_path, SMALL)
    assert project.entry_of(tmp_path / "cell" / "m1.amlt") == entry.resolve()
    p = project.load(tmp_path / "cell" / "m1.amlt")
    assert [f.name for f in project.files(p)] == ["plant.amlt", "cell.amlt", "m1.amlt", "devices.amlt"]


def test_errors_name_the_part_file(tmp_path):
    files = dict(SMALL)
    files["cell/m1.amlt"] = files["cell/m1.amlt"].replace("RatedPower: double", "RatedPower double")
    entry = _write(tmp_path, files)
    with pytest.raises(AmltError) as e:
        to_xml(entry.read_text(), path=entry)
    assert Path(e.value.file).name == "m1.amlt" and e.value.line == 4


def test_check_findings_name_the_part_file(tmp_path):
    files = dict(SMALL)
    files["cell/m1.amlt"] = files["cell/m1.amlt"].replace("RatedPower: double = 0.75", "Torque: double = 3")
    entry = _write(tmp_path, files)
    doc = parse_text(entry.read_text(), installed(entry), path=entry)
    bad = [f for f in check(doc, installed(entry)) if f.code == "undeclared-attribute"]
    assert bad and Path(bad[0].file).name == "m1.amlt" and bad[0].line == 4


@pytest.mark.parametrize("change, message", [
    (("cell/m1.amlt", 'fragment', ""), "starts with 'fragment'"),
    (("cell/cell.amlt", 'Motor M1 from "m1.amlt"', 'Motor M1 from "m1.amlt" { }'), "not both"),
    (("cell/cell.amlt", 'Motor M1 from "m1.amlt"', 'Motor M1 from "missing.amlt"'), "cannot read the fragment"),
    (("cell/m1.amlt", 'interface In', 'element Loop from "../cell/cell.amlt"\ninterface In'), "includes itself"),
    (("cell/m1.amlt", 'RatedPower', 'ids { }\nRatedPower'), "the ids table lives in the model file"),
])
def test_part_file_mistakes_are_explained(tmp_path, change, message):
    files = dict(SMALL)
    rel, old, new = change
    files[rel] = files[rel].replace(old, new)
    entry = _write(tmp_path, files)
    with pytest.raises(AmltError) as e:
        to_xml(entry.read_text(), path=entry)
    assert message in e.value.msg


def test_text_without_a_location_cannot_include():
    with pytest.raises(AmltError, match="read it from a file"):
        to_xml(SMALL["plant.amlt"])


def test_xml_back_into_the_same_files(tmp_path):
    entry = _write(tmp_path, SMALL)
    p = project.load(entry)
    texts = project.to_project(to_xml(entry.read_text(), path=entry), layout=project.layout(p), entry="plant.amlt")
    assert list(texts) == ["plant.amlt", "cell/cell.amlt", "cell/m1.amlt", "types/devices.amlt"]
    out = tmp_path / "again"
    project.write_files(out, texts)
    again = out / "plant.amlt"
    assert to_xml(again.read_text(), path=again) == to_xml(FLAT)
    # every file imports what it uses, and only that
    assert texts["cell/m1.amlt"].startswith('fragment\n\nfrom AutomationMLInterfaceClassLib import '
                                            'AutomationMLBaseInterface\n\nAutomationMLBaseInterface In\n')
    assert "from DeviceLib import units Motor" in texts["cell/cell.amlt"]
    assert "Motor" not in texts["plant.amlt"].split("instances")[0]


def test_split_and_join_change_nothing_in_the_xml(tmp_path):
    entry = tmp_path / "station.amlt"
    shutil.copy(STATION / "station.amlt", entry)
    before = to_xml(entry.read_text(), installed(entry), path=entry)
    ch = project.split(entry, "SortingStation/ControlApplication", "control/app.amlt", installed(entry))
    ch.apply()
    part = tmp_path / "control" / "app.amlt"
    assert part.read_text().startswith('fragment\n\nusing ')
    assert 'ControlApplication ControlApplication from "control/app.amlt"' in entry.read_text()
    assert to_xml(entry.read_text(), installed(entry), path=entry) == before
    with pytest.raises(ValueError, match="already lives in its own file"):
        project.split(entry, "SortingStation/ControlApplication", None, installed(entry))
    ch = project.join(entry, "SortingStation/ControlApplication", installed(entry))
    ch.apply()
    assert not part.exists()
    assert to_xml(entry.read_text(), installed(entry), path=entry) == before
    assert entry.read_text() == (STATION / "station.amlt").read_text()


def test_rename_in_a_part_file_updates_links_and_ids_in_the_entry(tmp_path):
    entry = _write(tmp_path, SMALL)
    src = ids.sync(entry.read_text(), path=entry).text
    entry.write_text(src)
    m1 = tmp_path / "cell" / "m1.amlt"
    cell = tmp_path / "cell" / "cell.amlt"
    before = to_xml(src, path=entry).decode()
    res = ids.rename(src, "Cell/M1", "Drive", path=entry)
    assert "Plant/Cell/Drive" in res.text and "link B1.Out -> Drive.In" in res.text
    assert res.files[cell.resolve()].count("Motor Drive from") == 1
    # by offset inside the part file
    off = cell.read_text().index("M1") + 1
    res2 = ids.rename(src, off, "Drive", path=entry, file=cell)
    assert res2.text == res.text
    entry.write_text(res.text)
    cell.write_text(res.files[cell.resolve()])
    after = to_xml(res.text, path=entry).decode()
    assert before.replace('"M1"', '"Drive"') == after  # same IDs
    assert m1.exists()


def test_hand_rename_in_a_part_file_is_synced_from_any_file(tmp_path):
    entry = _write(tmp_path, SMALL)
    entry.write_text(ids.sync(entry.read_text(), path=entry).text)
    before = to_xml(entry.read_text(), path=entry).decode()
    cell = tmp_path / "cell" / "cell.amlt"
    cell.write_text(cell.read_text().replace("Sensor B1", "Sensor B2"))
    entry.write_text(entry.read_text().replace("link B1.", "link B2."))
    with pytest.raises(AmltError, match="It looks renamed"):
        to_xml(entry.read_text(), path=entry)
    r = _cli("ids", "sync", str(cell))
    assert r.returncode == 0, r.stderr
    assert "kept the ID of Plant/Cell/B2" in r.stderr
    assert to_xml(entry.read_text(), path=entry).decode() == before.replace('"B1"', '"B2"')


def test_inline_ids_of_new_twins_in_a_part_file_go_into_that_file(tmp_path):
    files = dict(SMALL)
    files["cell/cell.amlt"] += 'Sensor Twin\nSensor Twin\n'
    entry = _write(tmp_path, files)
    res = ids.sync(entry.read_text(), path=entry)
    cell = (tmp_path / "cell" / "cell.amlt").resolve()
    assert res.files[cell].count('Sensor Twin id "') == 2
    assert "Twin" not in res.text.split("ids {")[1]


def test_cli_for_projects(tmp_path):
    entry = _write(tmp_path, SMALL)
    m1 = tmp_path / "cell" / "m1.amlt"
    r = _cli("xml", str(m1), "-o", str(tmp_path / "plant.aml"))
    assert r.returncode == 0, r.stderr
    assert (tmp_path / "plant.aml").read_bytes() == to_xml(FLAT)
    assert "ids {" in entry.read_text()  # the IDs were pinned in the entry, not in m1.amlt
    r = _cli("roundtrip", str(m1))
    assert r.returncode == 0 and "lossless round trip over 4 file(s)" in r.stdout, r.stdout + r.stderr
    r = _cli("files", str(m1), "--json")
    assert [Path(f).name for f in json.loads(r.stdout)["files"]] == ["plant.amlt", "cell.amlt", "m1.amlt", "devices.amlt"]
    r = _cli("locate", str(entry), "M1", "--json")
    assert json.loads(r.stdout)["file"].endswith("cell.amlt")
    # text: XML back into the existing files
    (tmp_path / "cell" / "m1.amlt").write_text("fragment\n\n// stale\n" + m1.read_text().split("\n", 1)[1])
    r = _cli("text", str(tmp_path / "plant.aml"), "-o", str(entry))
    assert r.returncode == 0, r.stderr
    assert "stale" not in m1.read_text()
    r = _cli("check", str(m1))  # checks the whole project; Cell (in plant.amlt) has no type
    assert r.returncode == 1 and "plant.amlt:4: error: untyped-element" in r.stdout, r.stdout


def test_cli_ids_json_reports_edits_in_other_files(tmp_path):
    entry = _write(tmp_path, SMALL)
    entry.write_text(ids.sync(entry.read_text(), path=entry).text)
    cell = tmp_path / "cell" / "cell.amlt"
    off = cell.read_text().index("B1") + 1
    r = _cli("ids", "rename", str(cell), "--at", str(off), "Probe", "--stdin", "--json", input=cell.read_text())
    out = json.loads(r.stdout)
    assert out["changed"] and out["edits"][0]["text"].startswith("Sensor Probe")
    assert [Path(o["file"]).name for o in out["others"]] == ["plant.amlt"]


def test_the_split_station_example_is_the_sorting_station(tmp_path):
    entry = SPLIT / "station.amlt"
    libs = installed(entry)
    assert to_xml(entry.read_text(), libs, path=entry) == (STATION / "station.aml").read_bytes()
    r = _cli("roundtrip", str(entry))
    assert r.returncode == 0, r.stdout + r.stderr
    assert ids.check(entry.read_text(), libs, path=entry).notes == []


REUSE = {
    "plant.amlt": """caex 3.0 file "plant.aml"

instances Plant {
  element Cell1 from "cell.amlt"
  element Cell2 from "cell.amlt"
  link Cell1/Belt.Out -> Cell2/Belt.In "hand over"
}
""",
    "cell.amlt": """fragment

element Robot { interface Out }
element Belt { interface In
  interface Out }
link Robot.Out -> Belt.In "feed"
""",
}


def test_a_fragment_used_twice_gives_two_copies_with_their_own_ids(tmp_path):
    entry = _write(tmp_path, REUSE)
    xml = to_xml(entry.read_text(), path=entry).decode()
    assert xml.count('Name="Robot"') == 2
    ids_ = re.findall(r'Name="Robot" ID="([^"]+)"', xml)
    assert len(set(ids_)) == 2
    # the link inside the fragment stays inside each use
    doc = parse_text(entry.read_text(), path=entry)
    cells = [e for e in doc.root.elements[0].elements if e.tag == "InternalElement"]
    for c in cells:
        link = next(x for x in c.elements if x.tag == "InternalLink")
        robot = next(x for x in c.elements if x.get("Name") == "Robot")
        assert link.get("RefPartnerSideA") == robot.get("ID") + ":Out"
    p = project.load(entry)
    assert project.uses(p, tmp_path / "cell.amlt") == 2 and len(project.files(p)) == 2


def test_rename_in_a_reused_fragment_renames_every_use(tmp_path):
    entry = _write(tmp_path, REUSE)
    entry.write_text(ids.sync(entry.read_text(), path=entry).text)
    before = to_xml(entry.read_text(), path=entry).decode()
    res = ids.rename(entry.read_text(), "Cell1/Belt", "Conveyor", path=entry)
    cell = (tmp_path / "cell.amlt").resolve()
    assert res.files[cell].count("Conveyor") == 2  # the element and the link end, written once
    assert "Plant/Cell1/Conveyor" in res.text and "Plant/Cell2/Conveyor" in res.text
    assert "Cell1/Conveyor.Out -> Cell2/Conveyor.In" in res.text
    entry.write_text(res.text)
    cell.write_text(res.files[cell])
    assert to_xml(entry.read_text(), path=entry).decode() == before.replace('"Belt"', '"Conveyor"')


def test_a_reused_fragment_round_trips_and_cannot_be_joined(tmp_path):
    entry = _write(tmp_path, REUSE)
    xml = to_xml(entry.read_text(), path=entry)
    texts = project.to_project(xml, layout=project.layout(project.load(entry)), entry="plant.amlt")
    assert list(texts) == ["plant.amlt", "cell.amlt"]
    assert texts["plant.amlt"].count('from "cell.amlt"') == 2
    with pytest.raises(ValueError, match="used 2 times"):
        project.join(entry, "Cell1")


def test_a_fragment_finds_its_model_by_searching(tmp_path):
    entry = _write(tmp_path, SMALL)
    assert project.entry_of(tmp_path / "cell" / "m1.amlt") == entry.resolve()
    (tmp_path / "other.amlt").write_text(SMALL["plant.amlt"].replace('"cell/cell.amlt"', '"cell/cell.amlt"'))
    with pytest.raises(ValueError, match="used by several models"):
        project.entry_of(tmp_path / "cell" / "m1.amlt")
    lone = tmp_path / "lone.amlt"
    lone.write_text("fragment\nelement X\n")
    with pytest.raises(project.NotUsed):
        project.entry_of(lone)
    r = _cli("xml", "--check", str(lone))
    assert r.returncode == 0 and "no model uses yet" in r.stdout


def test_including_a_complete_model_is_explained(tmp_path):
    entry = _write(tmp_path, {"a.amlt": 'caex 3.0 file "a.aml"\ninstances P { element X from "b.amlt" }\n',
                              "b.amlt": 'caex 3.0 file "b.aml"\n'})
    with pytest.raises(AmltError, match="is a complete model"):
        to_xml(entry.read_text(), path=entry)
