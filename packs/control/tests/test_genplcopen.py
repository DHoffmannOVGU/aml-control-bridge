"""PLCopen XML generator and truST project shell: structure, traceability, determinism.

Schema validation runs when AMLBRIDGE_TC6_XSD names a local copy of
tc6_xml_v201.xsd (the schema is PLCopen/IEC copyright and not shipped).
"""

import filecmp
import json
import os
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from amlbridge_control import genplcopen, gentrust
from amlbridge.diagnostics import Diagnostics
from conftest import target

NS = {"p": genplcopen.NS, "a": genplcopen.SRC_NS}


def _xml(plan, tmp_path, name="plc.xml"):
    res = genplcopen.generate(plan, target("trust-sim"), tmp_path / name)
    assert not res.diagnostics.has_errors, res.diagnostics
    return res, ET.parse(res.path).getroot()


def test_pous_and_types(example_plan, tmp_path):
    _, root = _xml(example_plan, tmp_path)
    pous = {p.get("name"): p.get("pouType") for p in root.iterfind(".//p:pous/p:pou", NS)}
    for t in example_plan["componentTypes"]:
        assert pous[t["name"]] == "functionBlock"
    assert pous["ControlApplication"] == "program"
    enums = [d.get("name") for d in root.iterfind(".//p:dataTypes/p:dataType", NS)]
    assert "SortSequence_Step" in enums


def test_signals_are_addressed_globals(example_plan, tmp_path):
    _, root = _xml(example_plan, tmp_path)
    gv = {v.get("name"): v.get("address") for v in root.iterfind(".//p:resource/p:globalVars/p:variable", NS)}
    assert gv["S1_Start"] == "%IX0.0"
    assert gv["K1_Conveyor"].startswith("%QX")
    assert "S3_Reset" not in gv  # unused signals are not generated


def test_every_pou_and_signal_has_source_id(example_plan, tmp_path):
    _, root = _xml(example_plan, tmp_path)
    for el in list(root.iterfind(".//p:pous/p:pou", NS)) + list(root.iterfind(".//p:globalVars/p:variable", NS)):
        src = el.find("p:addData/p:data/a:source", NS)
        assert src is not None and src.get("id"), el.get("name")


def test_sequence_state_machine(example_plan, tmp_path):
    seq = next(t for t in example_plan["componentTypes"] if t["kind"] == "sequence")
    body, literals, enum_name = genplcopen.sequence_body(seq)
    assert literals[0] == "SortSequence_NONE" and len(literals) == len(seq["sequence"]["steps"]) + 1
    # listed priority: T2 before T3 in the Transport step
    assert body.index("T2_Transport_Push") < body.index("T3_Transport_Idle")
    assert "ActiveStep := SortSequence_Idle;" in body and "#" not in body
    assert "SortSequence_Return" in literals


@pytest.mark.parametrize("sig,expected", [
    ({"direction": "input", "dataType": "BOOL", "address": "0.1"}, "%IX0.1"),
    ({"direction": "output", "dataType": "BOOL", "address": "4"}, "%QX4.0"),
    ({"direction": "input", "dataType": "INT", "address": "64"}, "%IW64"),
    ({"direction": "input", "dataType": "BOOL", "address": "%IX2.3"}, "%IX2.3"),
    ({"direction": "internal", "dataType": "BOOL", "address": ""}, None),
])
def test_direct_address(sig, expected):
    sig = {"name": "s", "sourceId": "x", **sig}
    assert genplcopen.direct_address(sig, Diagnostics()) == expected


def test_deterministic(example_plan, tmp_path):
    a = gentrust.generate(example_plan, target("trust-sim"), tmp_path / "a")
    b = gentrust.generate(example_plan, target("trust-sim"), tmp_path / "b")
    cmp = filecmp.dircmp(a.out_dir, b.out_dir)
    assert not cmp.diff_files and not cmp.left_only and not cmp.right_only
    assert filecmp.cmp(a.plcopen, b.plcopen, shallow=False)


def test_trust_shell(example_plan, tmp_path):
    res = gentrust.generate(example_plan, target("trust-sim"), tmp_path)
    assert not res.diagnostics.has_errors
    runtime = (res.out_dir / "runtime.toml").read_text()
    assert "cycle_interval_ms = 50" in runtime
    io = (res.out_dir / "io.toml").read_text()
    assert 'driver = "simulated"' in io and '"%QX' in io
    sig = json.loads((res.out_dir / "amlbridge-signals.json").read_text())
    assert {s["name"] for s in sig["signals"]} == {s["name"] for s in res.signals}


def test_unsupported_driver_is_reported(example_plan, tmp_path):
    prof = dict(target("trust-sim"), io={"driver": "modbus-tcp"})
    res = gentrust.generate(example_plan, prof, tmp_path)
    assert any(d.code == "io-driver-unsupported" for d in res.diagnostics)


@pytest.mark.skipif(not os.environ.get("AMLBRIDGE_TC6_XSD"), reason="AMLBRIDGE_TC6_XSD not set")
def test_schema_valid(example_plan, tmp_path):
    import xmlschema

    res, _ = _xml(example_plan, tmp_path)
    schema = xmlschema.XMLSchema(os.environ["AMLBRIDGE_TC6_XSD"])
    errors = [f"{e.path}: {e.reason}" for e in schema.iter_errors(str(res.path))]
    assert not errors, errors[:5]
