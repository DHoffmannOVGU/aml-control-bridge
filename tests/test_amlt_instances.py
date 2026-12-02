"""Instances of a SystemUnitClass of the model get the class's content."""

import re

import pytest

from amlbridge.amlt import check, ids, parse_text, to_text, to_xml

MODEL = '''caex 3.0 file "plant.aml"
from CellLib import units Cell

instances Plant {
  Cell Cell1 { CycleTime = 12 }
  Cell Cell2 {
    CycleTime = 9
    element Robot { Payload = 5 }
    element Camera
  }
  link Cell1/Belt.Out -> Cell2/Belt.In "hand over"
}
unitclasslib CellLib {
  unitclass Cell {
    CycleTime: double unit "s"
    element Robot {
      Payload: double = 6 unit "kg"
      interface Out
    }
    element Belt {
      interface In
      interface Out
    }
    link Robot.Out -> Belt.In "feed"
  }
}
'''


def _cell(xml: str, name: str) -> str:
    return re.search(rf'<InternalElement Name="{name}".*?\n\t\t</InternalElement>', xml, re.S).group(0)


def test_an_instance_gets_the_class_content_with_its_own_ids():
    xml = to_xml(MODEL).decode()
    c1, c2 = _cell(xml, "Cell1"), _cell(xml, "Cell2")
    assert "<Value>12</Value>" in c1 and "<Value>6</Value>" in c1      # class default kept
    assert "<Value>9</Value>" in c2 and "<Value>5</Value>" in c2      # values set by the instance
    assert 'Name="Camera"' in c2 and 'Name="Camera"' not in c1        # added only to Cell2
    robots = re.findall(r'Name="Robot" ID="([^"]+)"', xml)
    assert len(set(robots)) == 3                                      # class, Cell1, Cell2
    # the copied link joins the copy's own robot and belt
    for c in (c1, c2):
        robot = re.search(r'Name="Robot" ID="([^"]+)"', c).group(1)
        belt = re.search(r'Name="Belt" ID="([^"]+)"', c).group(1)
        assert f'Name="feed" RefPartnerSideA="{robot}:Out" RefPartnerSideB="{belt}:In"' in c


def test_xml_to_text_writes_only_the_differences_and_round_trips():
    xml = to_xml(MODEL)
    text = to_text(xml)
    assert "Cell Cell1 { CycleTime = 12 }" in text
    assert "element Robot { Payload = 5 }" in text
    head = text.split("unitclasslib")[0]
    assert "feed" not in head and "Belt" in head  # the copied link is not repeated
    assert to_xml(text) == xml


def test_an_instance_that_does_not_follow_its_class_is_written_exact():
    xml = to_xml(MODEL).decode()
    # an element of the class deleted from Cell1: no body can say that
    c1 = _cell(xml, "Cell1")
    cut = re.sub(r'\t\t\t<InternalElement Name="Belt".*?</InternalElement>\n', "", c1, flags=re.S)
    cut = re.sub(r'\t\t\t<InternalLink Name="feed"[^\n]*\n', "", cut)
    xml2 = xml.replace(c1, cut).replace('<InternalLink Name="hand over"', '<InternalLink Name="x"', 1)
    xml2 = re.sub(r'\t\t<InternalLink Name="x"[^\n]*\n', "", xml2)
    text = to_text(xml2.encode())
    assert "Cell Cell1 exact {" in text
    assert to_xml(text) == xml2.encode()


def test_a_value_the_class_leaves_open_must_be_set():
    src = MODEL.replace("Cell Cell1 { CycleTime = 12 }", "Cell Cell1")
    found = [f for f in check(parse_text(src)) if f.code == "missing-value"]
    assert len(found) == 1 and "CycleTime" in found[0].message and found[0].line == 5


def test_a_class_change_reaches_every_instance():
    src = MODEL.replace("      interface In\n      interface Out\n    }",
                        "      Speed: double = 0.5 unit \"m/s\"\n      interface In\n      interface Out\n    }")
    xml = to_xml(src).decode()
    assert xml.count('Name="Speed"') == 3


def test_rename_in_the_class_renames_the_copies_and_keeps_their_ids():
    pinned = ids.sync(MODEL).text
    before = to_xml(pinned).decode()
    res = ids.rename(pinned, "CellLib/Cell/Robot", "Arm")
    assert "element Arm { Payload = 5 }" in res.text
    assert "Plant/Cell1/Arm" in res.text and "Plant/Cell2/Arm" in res.text
    assert to_xml(res.text).decode() == before.replace('"Robot"', '"Arm"')
    with pytest.raises(ValueError, match="rename it in the class"):
        ids.rename(pinned, "Plant/Cell2/Robot", "Gripper")
