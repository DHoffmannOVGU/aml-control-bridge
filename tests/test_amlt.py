"""AMLT text notation: lossless round trip and authoring without IDs."""

from pathlib import Path

import pytest

from amlbridge.amlt import AmltError, differences, parse_xml, to_text, to_xml

ROOT = Path(__file__).resolve().parents[1]
SAMPLES = [
    ROOT / "examples" / "sorting-station" / "station.aml",
    ROOT / "packs" / "control" / "src" / "amlbridge_control" / "baseline" / "APCBridgeExt_0.1.0.aml",
    ROOT / "tests" / "data" / "caex3-edge-cases.aml",
]


@pytest.mark.parametrize("path", SAMPLES, ids=lambda p: p.name)
def test_round_trip_is_lossless(path):
    xml = path.read_bytes()
    text = to_text(xml)
    back = to_xml(text)
    assert differences(parse_xml(xml), parse_xml(back)) == []
    assert to_text(back) == text  # the text form is stable


def test_station_round_trip_is_byte_identical():
    xml = SAMPLES[0].read_bytes()
    assert to_xml(to_text(xml)) == xml


def test_checked_in_station_text_is_current():
    amlt = ROOT / "examples" / "sorting-station" / "station.amlt"
    assert amlt.read_text(encoding="utf-8") == to_text(SAMPLES[0].read_bytes())


def test_station_text_reads_well():
    text = to_text(SAMPLES[0].read_bytes())
    assert len(text.splitlines()) < 0.5 * len(SAMPLES[0].read_bytes().splitlines())
    assert 'Tag [DataType, IoType, LogicalAddress, Comment] {' in text
    assert 'link "IO tags".S1_Start -> Operation.Start' in text
    assert "IF Start AND Stop AND NOT Fault THEN\n" in text  # ST stays plain text


def test_edge_cases_keep_ids_inline_when_paths_repeat():
    text = to_text(SAMPLES[2].read_bytes())
    assert 'element Twin id "dup-1"' in text
    assert '"element": "string"' in text  # keyword name and non-xs type are quoted
    assert 'link Plant/"Cell 1/A".Port -> "unknown-id:X" "L1"' in text


AUTHORED = '''
caex 2.15 file "mini.aml"
using AutomationProjectConfigurationInterfaceClassLib as apcIf

instances Plant {
  element Station {
    element Tags {
      interfaces : apcIf/Tag [DataType, IoType, LogicalAddress] {
        Start  "Bool"  "Input"   0.0
        Lamp   "Bool"  "Output"  0.0
      }
    }
    element Logic {
      interface Start : apcIf/Tag
      interface Lamp : apcIf/Tag
    }
    link Tags.Start -> Logic.Start "start"
    link Logic.Lamp -> Tags.Lamp "lamp"   // trailing comment
  }
}
'''


def test_authoring_without_ids():
    doc = parse_xml(to_xml(AUTHORED))
    ih = doc.root.elements[0]
    station = ih.elements[0]
    tags, logic = station.elements[0], station.elements[1]
    assert tags.get("ID") and logic.get("ID") and tags.get("ID") != logic.get("ID")
    links = [e for e in station.elements if e.tag == "InternalLink"]
    assert links[0].get("RefPartnerSideA") == f"{tags.get('ID')}:Start"
    assert links[1].get("RefPartnerSideB") == f"{tags.get('ID')}:Lamp"
    assert to_xml(AUTHORED) == to_xml(AUTHORED)  # deterministic IDs
    start = tags.elements[0]
    assert start.get("RefBaseClassPath") == "AutomationProjectConfigurationInterfaceClassLib/Tag"
    assert [(a.get("Name"), a.elements[0].text) for a in start.elements] == [
        ("DataType", "Bool"), ("IoType", "Input"), ("LogicalAddress", "0.0")]


@pytest.mark.parametrize("src,msg", [
    ('caex 2.15\ninstances P { element A { } link A.x -> B.y "l" }', "no element ends with B"),
    ('caex 2.15\ninstances P { element A { element C } element B { element C } link C.x -> A.y "l" }', "ambiguous"),
    ('caex 2.15\ninstances P { element { } }', "expected a name"),
    ('caex 2.15\ninstances P { element A {\n', "missing '}'"),
    ('caex 2.15\ninstances P { Body = """x\n""" }', "next line"),
    ('caex 2.15\ninstances P { }\nids { P/X = "1" }', "no element at P/X"),
])
def test_errors_point_at_the_problem(src, msg):
    with pytest.raises(AmltError, match=msg):
        to_xml(src)


# ---------------------------------------------------------------- typed AML

TYPED = ROOT / "examples" / "typed"


def _libs():
    from amlbridge.amlt import installed
    return installed(TYPED / "x.amlt")


def _load(path):
    from amlbridge.amlt import parse_text
    return parse_text(path.read_text(encoding="utf-8"), _libs())


@pytest.mark.parametrize("path", sorted(TYPED.glob("**/*.amlt")), ids=lambda p: p.name)
def test_typed_examples_round_trip(path):
    xml = to_xml(path.read_text(encoding="utf-8"), _libs())
    assert to_xml(to_text(xml, _libs()), _libs()) == xml


def test_type_keyword_becomes_role_or_unit_reference():
    doc = _load(TYPED / "02-device-library.amlt")
    cell = doc.root.elements[0].elements[0]
    assert cell.tag == "InternalElement" and cell.get("Name") == "Sorting"
    assert cell.elements[-1].get("RefBaseRoleClassPath") == "AutomationMLExtendedRoleClassLib/WorkCell"
    assert cell.elements[0].get("RefBaseSystemUnitPath") == "DeviceLib/Conveyor"


@pytest.mark.parametrize("name", ["01-typed-elements", "02-device-library", "04-signals-and-links",
                                  "05-product-process-resource"])
def test_typed_examples_pass_the_strict_check(name):
    from amlbridge.amlt import check
    assert check(_load(TYPED / f"{name}.amlt"), _libs()) == []


def test_strict_check_finds_the_five_mistakes():
    from amlbridge.amlt import check
    found = check(_load(TYPED / "03-strict-checking.amlt"), _libs())
    assert [(f.line, f.code) for f in found] == [
        (7, "untyped-element"), (9, "attribute-type"), (10, "attribute-value"),
        (11, "undeclared-attribute"), (15, "link-end")]


def test_unknown_type_keyword_is_a_syntax_error():
    with pytest.raises(AmltError, match="unknown type 'Sensor'"):
        to_xml('caex 2.15\ninstances P { Sensor B1 }')


def test_standard_libraries_are_pre_installed():
    from amlbridge.amlt import parse_xml as px, stdlib
    assert "AutomationMLCSRoleClassLib" in stdlib().libs
    xml = to_xml('caex 2.15\nfrom ExtendedRoleClassLib import BeltConveyor\n'
                 'from AutomationMLCSRoleClassLib import Sensor\n'
                 'instances P { BeltConveyor C1 { Sensor B1 } }')
    c1 = px(xml).root.elements[0].elements[0]
    assert c1.elements[-1].get("RefBaseRoleClassPath") == "AutomationMLExtendedRoleClassLib/Conveyor/BeltConveyor"
    assert c1.elements[0].elements[0].get("RefBaseRoleClassPath") == "AutomationMLCSRoleClassLib/ControlEquipment/Sensor"
    assert "from AutomationMLCSRoleClassLib import Sensor\n" in to_text(xml)


@pytest.mark.parametrize("src,msg", [
    ("from AutomationMLCSRoleClassLib import Sensr", "Did you mean Sensor"),
    ("from NoSuchLib import Motor", "library 'NoSuchLib' is not installed"),
])
def test_import_errors(src, msg):
    with pytest.raises(AmltError, match=msg):
        to_xml("caex 2.15\n" + src + "\ninstances P { }")


def test_output_port_may_link_to_input_port_but_not_to_unrelated_interface():
    """Classes that specialise a common base below AutomationMLBaseInterface (an output and an
    input port) are compatible; two unrelated standard interfaces are not."""
    from amlbridge.amlt import check
    src = """caex 2.15
from AutomationMLExtendedRoleClassLib import WorkCell
from AutomationMLInterfaceClassLib import SignalInterface, PPRConnector, PortConnector
instances P {
  WorkCell C {
    WorkCell A { SignalInterface out
                 PPRConnector ppr }
    WorkCell B { PortConnector port }
    WorkCell D { interface o : Ports/Out }
    WorkCell E { interface i : Ports/In }
    link A.ppr -> B.port "unrelated"
    link D.o -> E.i "out to in"
  }
}
interfaceclasslib Ports {
  interfaceclass Port : AutomationMLInterfaceClassLib/AutomationMLBaseInterface
  interfaceclass In : Ports/Port
  interfaceclass Out : Ports/Port
}
"""
    found = check(parse_xml(to_xml(src)), _libs())
    assert [f.code for f in found] == ["link-incompatible"]
