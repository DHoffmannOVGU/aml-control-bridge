"""Calculations in AMLT: formulas, units, requirements, and how they are stored in CAEX."""

import json
import re
import subprocess
import sys

import pytest

from amlbridge.amlt import AmltError, check, parse_text, parse_xml, to_text, to_xml
from amlbridge.amlt import calc
from amlbridge.amlt import units as U


def model(body: str, extra: str = "") -> str:
    return f'caex 3.0 file "m.aml"\n{extra}instances Plant {{\n{body}\n}}\n'


BELT = model('''  element Belt1 {
    Length: double = 1200 unit "mm"
    Speed: double = 0.3 unit "m/s"
    TransitTime: double = Length / Speed unit "s"
  }''')


def attr_xml(xml: str, name: str) -> str:
    return re.search(rf'\t*<Attribute Name="{name}".*?\n\t*</Attribute>\n(?=\t*<(?!Attribute Name="Formula"|/Attribute))', xml, re.S).group(0)


def results(text: str) -> dict:
    from amlbridge.amlt.notation import STDLIB, _libraries, _Parser

    p = _Parser(text, _libraries(STDLIB))
    p.document()
    return {(it.owner.get("Name"), it.node.get("Name")): it for it in p.calc.items if it.kind == "formula"}


# ---------------------------------------------------------------- storage

def test_value_and_formula_are_stored_in_caex():
    xml = to_xml(BELT).decode()
    a = attr_xml(xml, "TransitTime")
    assert '<Attribute Name="TransitTime" AttributeDataType="xs:double" Unit="s">' in a
    assert "<Value>4</Value>" in a  # 1200 mm / 0.3 m/s, worked out in SI units
    assert '<Attribute Name="Formula" AttributeDataType="xs:string">' in a
    assert "<Value>Length / Speed</Value>" in a
    assert a.index("<Value>4</Value>") < a.index('Name="Formula"')  # the plain value comes first


def test_round_trip_keeps_formulas():
    xml = to_xml(BELT)
    text = to_text(xml)
    assert "TransitTime: double = Length / Speed unit \"s\"" in text
    assert "Formula" not in text
    assert to_xml(text) == xml


def test_existing_nested_attribute_named_formula_stays_as_it_is():
    # written by another tool, value out of date: kept, reported as stale, round trip exact
    xml = to_xml(BELT).decode().replace("<Value>4</Value>", "<Value>3.5</Value>").encode()
    text = to_text(xml)
    assert 'TransitTime: double = 3.5 unit "s" { Formula = "Length / Speed" }' in text
    assert to_xml(text) == xml
    f = [x for x in check(parse_xml(xml)) if x.code == "stale-value"]
    assert len(f) == 1 and "gives 4 s" in f[0].message and f[0].severity == "warning"


def test_formula_text_that_is_not_a_formula_stays_a_nested_attribute():
    xml = to_xml(model('  element A { X: double = 1 { Formula = "see manual" } }'))
    assert 'Formula = "see manual"' in to_text(xml)
    assert to_xml(to_text(xml)) == xml


def test_formula_and_a_nested_formula_attribute_conflict():
    with pytest.raises(AmltError, match="cannot also have a nested attribute named Formula"):
        to_xml(model('  element A { L: double = 2\n X: double = L * 2 { Formula = "x" } }'))


def test_plain_values_are_unchanged():
    text = model('  element A { X: double = 5 unit "m"\n Y = "text"\n Z: boolean = true }')
    assert "Formula" not in to_xml(text).decode()


# ---------------------------------------------------------------- expressions

def test_arithmetic_functions_and_conditions():
    r = results(model('''  element Cell {
    A: double = 2
    B: double = 3
    Sum: double = A + B * 2
    Pow: double = A ^ 3
    Max: double = max(A, B)
    Rounded: int = round(B / A)
    Sel: double = 10 if A > B else 20
    Both: boolean = A < B and not (B < A)
    Chain: boolean = 0 <= A < B
    Text: boolean = Mode == "fast"
    Mode = "fast"
  }'''))
    shown = {k[1]: v.shown for k, v in r.items()}
    assert shown == {"Sum": "8", "Pow": "8", "Max": "3", "Rounded": "2", "Sel": "20", "Both": "true", "Chain": "true",
                     "Text": "true"}


def test_names_are_looked_up_outward_and_by_path():
    r = results(model('''  element Line {
    LineSpeed: double = 0.5 unit "m/s"
    element Belt1 { Speed: double = LineSpeed * 2 }
    element Belt2 { Speed: double = Belt1.Speed + 0.1 "m/s" }
    "Station controller" { Power: double = 1 unit "kW" }
    Check: double = "Station controller".Power * 2
  }'''.replace('"Station controller" {', 'element "Station controller" {')))
    assert r[("Belt1", "Speed")].shown == "1 m/s"
    assert r[("Belt2", "Speed")].shown == "1.1 m/s"
    assert r[("Line", "Check")].shown == "2 kW"


def test_aggregates_over_children():
    r = results(model('''  element Cell {
    TotalPower: double = sum(children.RatedPower) unit "kW"
    Motors: int = count(children)
    Biggest: double = max(descendants.RatedPower) unit "W"
    element M1 { RatedPower: double = 0.75 unit "kW" }
    element M2 { RatedPower: double = 250 unit "W"
      element Fan { RatedPower: double = 1.5 unit "kW" } }
  }'''))
    assert r[("Cell", "TotalPower")].shown == "1 kW"
    assert r[("Cell", "Motors")].shown == "2"
    assert r[("Cell", "Biggest")].shown == "1500 W"


def test_untyped_formula_gets_type_and_unit():
    xml = to_xml(model('  element A { L: double = 2 unit "m"\n T: double = 4 unit "s"\n V = L / T\n Ok = V > 0.1 "m/s" }')).decode()
    assert '<Attribute Name="V" AttributeDataType="xs:double" Unit="m/s">' in xml
    assert '<Attribute Name="Ok" AttributeDataType="xs:boolean">' in xml


def test_formula_on_several_lines():
    text = model('  element A {\n    L: double = 2\n    X: double = (L +\n      3) * 2\n  }')
    xml = to_xml(text).decode()
    assert "<Value>10</Value>" in xml and "<Value>(L + 3) * 2</Value>" in xml


# ---------------------------------------------------------------- units

@pytest.mark.parametrize("unit, factor, dim", [
    ("mm", 1e-3, (("m", 1),)), ("kW", 1e3, (("kg", 1), ("m", 2), ("s", -3))), ("1/min", 1 / 60, (("s", -1),)),
    ("m/s2", 1, (("m", 1), ("s", -2))), ("kg*m^2", 1, (("kg", 1), ("m", 2))), ("pcs/h", 1 / 3600, (("pcs", 1), ("s", -1))),
])
def test_unit_strings(unit, factor, dim):
    u = U.parse(unit)
    assert u.factor == pytest.approx(factor) and u.dim == dim


def test_units_convert_into_the_attribute_unit():
    r = results(model('  element A { L: double = 1.2 unit "m"\n T: double = 4 unit "s"\n V: double = L / T unit "mm/s" }'))
    assert r[("A", "V")].shown == "300 mm/s"


# ---------------------------------------------------------------- errors

ERRORS = model('''  element Belt1 {
    Length: double = 1.2 unit "m"
    Speed: double = 0.3 unit "m/s"
    Bad: double = Length + Speed unit "m"
    Typo: double = Length / Sped unit "s"
    A: double = B * 2
    B: double = A + 1
    Wrong: double = Length / Speed unit "m"
    Count: int = Length / 0.7 "m"
  }''')


def test_unit_mismatch_unknown_name_circular():
    r = results(ERRORS)
    assert re.search(r"unit mismatch: cannot add 1.2 m \(length\) and 0.3 m/s \(speed\)", r[("Belt1", "Bad")].error)
    assert r[("Belt1", "Typo")].error == "unknown name 'Sped' (did you mean Speed?)"
    assert r[("Belt1", "A")].error == r[("Belt1", "B")].error == "circular: A -> B -> A"
    assert "the formula gives time (s), but 'Wrong' is in m (length)" in r[("Belt1", "Wrong")].error
    assert "but 'Count' is int; use round" in r[("Belt1", "Count")].error


def test_xml_stops_at_the_first_formula_error_with_its_position():
    with pytest.raises(AmltError) as e:
        to_xml(ERRORS)
    assert (e.value.line, e.value.col) == (6, 26)  # the '+'
    assert "unit mismatch" in e.value.msg


def test_check_reports_every_formula_error():
    codes = [f.code for f in check(parse_text(ERRORS.replace('Bad: double = Length + Speed unit "m"', 'Bad = 1')))
             if f.code not in ("untyped-element",)]
    # parse_text does not stop at formula errors: check lists them all
    assert codes.count("unknown-name") == 1 and codes.count("circular") == 2 and codes.count("unit-mismatch") == 1


def test_syntax_error_in_a_formula():
    with pytest.raises(AmltError, match="formula: unexpected"):
        to_xml(model('  element A { X: double = 2 * * 3 }'))


# ---------------------------------------------------------------- requirements

REQ = model('''  element Cell1 {
    Supply: double = 3 unit "kW"
    TotalPower: double = sum(children.RatedPower) unit "kW"
    require TotalPower <= Supply "power budget"
    element M1 { RatedPower: double = 2 unit "kW" }
    element M2 { RatedPower: double = 1.25 unit "kW" }
  }''')


def test_requirement_is_a_caex_constraint_of_its_attribute():
    xml = to_xml(REQ).decode()
    a = attr_xml(xml, "TotalPower")
    assert ('<Constraint Name="power budget">\n\t\t\t\t\t<UnknownType>\n\t\t\t\t\t\t<Requirements>TotalPower &lt;= Supply'
            '</Requirements>') in a
    assert a.index("<Constraint") < a.index('Name="Formula"')
    assert to_xml(to_text(xml.encode())) == xml.encode()
    assert 'require TotalPower <= Supply "power budget"' in to_text(xml.encode())


def test_requirement_not_met_is_reported_with_values():
    f = [x for x in check(parse_text(REQ)) if x.code == "requirement"]
    assert len(f) == 1
    assert f[0].message == ("requirement not met: TotalPower <= Supply (power budget): "
                            "TotalPower is 3.25 kW, Supply is 3 kW")
    assert f[0].line == 6


def test_requirement_inside_an_attribute_block_and_without_name():
    text = model('  element A { Speed: double = 0.5 unit "m/s" {\n require 0 "m/s" < Speed\n } }')
    xml = to_xml(text).decode()
    assert '<Constraint Name="0 &quot;m/s&quot; &lt; Speed">' in xml
    assert to_xml(to_text(xml.encode())).decode() == xml


def test_requirement_must_name_an_attribute_first():
    with pytest.raises(AmltError, match="has no attribute 'Missing'"):
        to_xml(model('  element A { X: double = 1\n require Missing < X }'))
    with pytest.raises(AmltError, match="a requirement is a comparison or a condition"):
        to_xml(model('  element A { X: double = 1\n require X + 1 }'))


def test_caex_ordinal_constraints_are_checked():
    xml = to_xml(model('''  element A {
    Speed: double = 2.5 unit "m/s" {
      <Constraint>(Name = "range") { <OrdinalScaledType> { RequiredMaxValue = "2"; RequiredMinValue = "0" } }
    }
  }''')).decode()
    assert "<RequiredMaxValue>2</RequiredMaxValue>" in xml
    f = [x for x in check(parse_xml(xml)) if x.code == "constraint"]
    assert len(f) == 1 and "must be at most 2" in f[0].message


# ---------------------------------------------------------------- classes and instances

CELLS = '''caex 3.0 file "cells.aml"
from CellLib import units Cell

instances Plant {
  Cell Cell1 { Length = 2 }
  Cell Cell2 {
    Length = 3
    element Robot { Payload = 5 }
  }
}
unitclasslib CellLib {
  unitclass Cell {
    Length: double unit "m"
    Speed: double = 0.5 unit "m/s"
    TransitTime: double = Length / Speed unit "s"
    TotalLoad: double = sum(children.Payload) unit "kg"
    element Robot { Payload: double = 6 unit "kg" }
    element Gripper { Payload: double = 1.5 unit "kg" }
  }
}
'''


def test_a_formula_in_a_class_is_worked_out_per_instance():
    xml = to_xml(CELLS).decode()
    cell = lambda n: re.search(rf'<InternalElement Name="{n}".*?\n\t\t</InternalElement>', xml, re.S).group(0)
    assert re.search(r'Name="TransitTime".*?<Value>4</Value>', cell("Cell1"), re.S)
    assert re.search(r'Name="TransitTime".*?<Value>6</Value>', cell("Cell2"), re.S)
    assert re.search(r'Name="TotalLoad".*?<Value>7.5</Value>', cell("Cell1"), re.S)
    assert re.search(r'Name="TotalLoad".*?<Value>6.5</Value>', cell("Cell2"), re.S)
    # the class itself has no Length, so no TransitTime value; the formula is there
    cls = xml[xml.index("<SystemUnitClassLib"):]
    t = attr_xml(cls, "TransitTime")
    assert "<Value>Length / Speed</Value>" in t and t.count("<Value>") == 1


def test_instances_do_not_repeat_calculated_values():
    xml = to_xml(CELLS)
    text = to_text(xml)
    plant = text[text.index("instances Plant"):text.index("unitclasslib")]
    assert "TransitTime" not in plant and "TotalLoad" not in plant
    assert to_xml(text) == xml
    assert not [f for f in check(parse_text(CELLS)) if f.severity == "error"]


def test_an_instance_cannot_set_a_calculated_value():
    with pytest.raises(AmltError, match="'TransitTime' is calculated by its class"):
        to_xml(CELLS.replace("Cell Cell1 { Length = 2 }", "Cell Cell1 { Length = 2; TransitTime = 9 }"))


def test_an_instance_can_give_its_own_formula():
    text = CELLS.replace("Cell Cell1 { Length = 2 }", "Cell Cell1 {\n    Length = 2\n    TransitTime = Length / Speed * 2\n  }")
    xml = to_xml(text).decode()
    c1 = re.search(r'<InternalElement Name="Cell1".*?\n\t\t</InternalElement>', xml, re.S).group(0)
    assert "<Value>8</Value>" in c1 and "<Value>Length / Speed * 2</Value>" in c1
    assert to_xml(to_text(xml.encode())).decode() == xml


def test_an_instance_can_require_something_of_a_class_attribute():
    text = CELLS.replace("Cell Cell1 { Length = 2 }", 'Cell Cell1 {\n    Length = 2\n    require TransitTime <= 3 "s"\n  }')
    f = [x for x in check(parse_text(text)) if x.code == "requirement"]
    assert len(f) == 1 and "TransitTime is 4 s" in f[0].message
    xml = to_xml(text)
    assert to_xml(to_text(xml)) == xml


def test_stale_instance_value_round_trips():
    xml = to_xml(CELLS).decode()
    i = xml.index("<Value>2</Value>")
    stale = (xml[:i] + "<Value>3</Value>" + xml[i + 16:]).encode()  # Length changed, TransitTime not
    text = to_text(stale)
    assert 'TransitTime: double = 4 unit "s" { Formula = "Length / Speed" }' in text
    assert to_xml(text) == stale


# ---------------------------------------------------------------- the station example is untouched

def test_sorting_station_still_round_trips_byte_for_byte():
    from pathlib import Path

    xml = (Path(__file__).parent.parent / "examples" / "sorting-station" / "station.aml").read_bytes()
    assert to_xml(to_text(xml)) == xml


# ---------------------------------------------------------------- command line

def test_calc_command(tmp_path):
    f = tmp_path / "belt.amlt"
    f.write_text(REQ)
    r = subprocess.run([sys.executable, "-m", "amlbridge", "calc", str(f)], capture_output=True, text=True)
    assert r.returncode == 1
    assert "Plant/Cell1.TotalPower = sum(children.RatedPower)  ->  3.25 kW" in r.stdout
    assert "require TotalPower <= Supply  ->  error: requirement not met" in r.stdout
    r = subprocess.run([sys.executable, "-m", "amlbridge", "calc", str(f), "--json"], capture_output=True, text=True)
    items = json.loads(r.stdout)["items"]
    tp = next(i for i in items if i["attribute"] == "TotalPower" and i["kind"] == "formula")
    assert tp["value"] == "3.25 kW" and tp["start"] == {"line": 4, "character": 25}
    req = next(i for i in items if i["kind"] == "require")
    assert req["code"] == "requirement" and req["start"]["line"] == 5 and req["line"] == 6
