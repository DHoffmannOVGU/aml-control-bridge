"""4diac generator (milestones M3/M4): structure, traceability, determinism.

The 4diac IDE is not available headless here, so acceptance criterion 1
("opens without errors") is approximated by a structural check of every
reference in the generated files against the generated types and the
interfaces of the standard library types used (copied from the 4diac IDE
3.x standard library, events/io/system 3.0.0).
"""

import filecmp
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from amlbridge_control.gen4diac import SOURCE_ATTR, generate, ident
from conftest import target

STD_TYPES = {
    "iec61499::events::E_CYCLE": ({"START", "STOP", "DT"}, {"EO"}),
    "eclipse4diac::io::IX": ({"INIT", "REQ", "QI", "PARAMS"}, {"INITO", "CNF", "IND", "QO", "STATUS", "IN"}),
    "eclipse4diac::io::QX": ({"INIT", "REQ", "QI", "PARAMS", "OUT"}, {"INITO", "CNF", "QO", "STATUS"}),
    "eclipse4diac::io::gpiochip::GPIOChip": (
        {"INIT", "QI", "VALUE", "ChipNumber", "LineNumber", "ReadWriteMode", "BiasMode", "ActiveLow"},
        {"INITO", "IND", "QO", "STATUS"}),
}
RESOURCE_PORTS = {"START.COLD", "START.WARM", "START.STOP"}


def _gen(plan, tmp_path, profile="forte-sim", sub="out"):
    r = generate(plan, target(profile), tmp_path / sub)
    assert not r.diagnostics.has_errors, [str(d) for d in r.diagnostics]
    return r


def _type_ports(root_dir: Path) -> dict[str, tuple[set, set]]:
    ports = dict(STD_TYPES)
    for f in (root_dir / "Type Library").rglob("*.fbt"):
        t = ET.parse(f).getroot()
        pkg = t.find("CompilerInfo").get("packageName")
        il = t.find("InterfaceList")
        ins = {e.get("Name") for e in il.iter("Event") if e in list(il.find("EventInputs"))}
        ins |= {v.get("Name") for v in il.findall("InputVars/VarDeclaration")}
        outs = {e.get("Name") for e in il.findall("EventOutputs/Event")}
        outs |= {v.get("Name") for v in il.findall("OutputVars/VarDeclaration")}
        ports[f"{pkg}::{t.get('Name')}"] = (ins, outs)
    return ports


def test_project_layout(example_plan, tmp_path):
    r = _gen(example_plan, tmp_path)
    rel = sorted(p.relative_to(r.out_dir).as_posix() for p in r.files)
    assert rel == [
        ".project", "MANIFEST.MF", "SortingStation.sys",
        "Type Library/amlbridge/AmlSourceId.atp",
        "Type Library/amlbridge/sim/SIM_IX.fbt", "Type Library/amlbridge/sim/SIM_QX.fbt",
        "Type Library/amlbridge/sortingstation/ConveyorDrive.fbt",
        "Type Library/amlbridge/sortingstation/Pusher.fbt",
        "Type Library/amlbridge/sortingstation/SortSequence.fbt",
        "Type Library/amlbridge/sortingstation/StackLight.fbt",
        "Type Library/amlbridge/sortingstation/StartStop.fbt",
        "forte/PLC_1.fboot",
    ]


@pytest.mark.parametrize("profile", ["forte-sim", "raspberrypi-gpiochip"])
def test_all_references_resolve(example_plan, tmp_path, profile):
    r = _gen(example_plan, tmp_path, profile)
    ports = _type_ports(r.out_dir)
    sys_root = ET.parse(r.out_dir / "SortingStation.sys").getroot()
    for app in sys_root.findall("Application"):
        net = app.find("SubAppNetwork")
        fbs = {fb.get("Name"): fb.get("Type") for fb in net.findall("FB")}
        for fb in net.findall("FB"):
            assert fb.get("Type") in ports, f"unknown type {fb.get('Type')}"
            for prm in fb.findall("Parameter"):
                assert prm.get("Name") in ports[fb.get("Type")][0], (fb.get("Name"), prm.get("Name"))
        for c in net.iter("Connection"):
            sfb, sport = c.get("Source").split(".")
            dfb, dport = c.get("Destination").split(".")
            assert sport in ports[fbs[sfb]][1], c.attrib
            assert dport in ports[fbs[dfb]][0], c.attrib
        for c in sys_root.iter("Connection"):
            if c.get("Source") in RESOURCE_PORTS:
                a, f, p = c.get("Destination").split(".")
                assert a == app.get("Name") and p in ports[fbs[f]][0]
        mapped = {m.get("From") for m in sys_root.findall("Mapping")}
        assert mapped == {f"{app.get('Name')}.{n}" for n in fbs}
    devices = {f"{d.get('Name')}.{r_.get('Name')}" for d in sys_root.findall("Device") for r_ in d.findall("Resource")}
    assert {m.get("To") for m in sys_root.findall("Mapping")} <= devices


def test_ecc_and_algorithms_consistent(example_plan, tmp_path):
    r = _gen(example_plan, tmp_path)
    for f in (r.out_dir / "Type Library").rglob("*.fbt"):
        t = ET.parse(f).getroot()
        bfb = t.find("BasicFB")
        states = {s.get("Name") for s in bfb.iter("ECState")}
        algs = {a.get("Name") for a in bfb.findall("Algorithm")}
        events_in = {e.get("Name") for e in t.findall("InterfaceList/EventInputs/Event")}
        events_out = {e.get("Name") for e in t.findall("InterfaceList/EventOutputs/Event")}
        assert list(bfb.iter("ECState"))[0].get("Name") == "START"
        for a in bfb.iter("ECAction"):
            assert a.get("Algorithm") is None or a.get("Algorithm") in algs
            assert a.get("Output") in events_out
        for tr in bfb.iter("ECTransition"):
            assert tr.get("Source") in states and tr.get("Destination") in states
            cond = tr.get("Condition")
            assert cond == "1" or cond.split("[")[0] in events_in, cond
        variables = {v.get("Name") for v in t.iter("VarDeclaration")}
        for w in t.iter("With"):
            assert w.get("Var") in variables


def test_sequence_becomes_ecc(example_plan, tmp_path):
    r = _gen(example_plan, tmp_path)
    t = ET.parse(r.out_dir / "Type Library/amlbridge/sortingstation/SortSequence.fbt").getroot()
    states = [s.get("Name") for s in t.iter("ECState")]
    assert states == ["START", "Idle", "Transport", "Push", "Return"]
    conds = [(tr.get("Source"), tr.get("Destination"), tr.get("Condition")) for tr in t.iter("ECTransition")]
    assert ("Idle", "Transport", "REQ[Enable AND PartPresent]") in conds
    # priority: the explicit transitions come before the stay-in-step loop
    transport = [c for c in conds if c[0] == "Transport"]
    assert transport[-1] == ("Transport", "Transport", "REQ")


def test_source_ids_everywhere(example_plan, tmp_path):
    r = _gen(example_plan, tmp_path)
    plan_ids = set()

    def collect(x):
        if isinstance(x, dict):
            if "sourceId" in x:
                plan_ids.add(x["sourceId"])
            for v in x.values():
                collect(v)
        elif isinstance(x, list):
            for v in x:
                collect(v)

    collect(example_plan)

    def sid(el):
        a = el.find(f"Attribute[@Name='{SOURCE_ATTR}']")
        return a.get("Value").strip("'") if a is not None else None

    sys_root = ET.parse(r.out_dir / "SortingStation.sys").getroot()
    for fb in sys_root.iter("FB"):
        if fb.get("Type") == "iec61499::events::E_CYCLE":
            continue  # derived by the generator, no AML element
        assert sid(fb) in plan_ids, fb.get("Name")
    for c in sys_root.find("Application/SubAppNetwork/DataConnections"):
        assert sid(c) in plan_ids
    assert sid(sys_root.find("Device")) in plan_ids
    for f in (r.out_dir / "Type Library/amlbridge/sortingstation").glob("*.fbt"):
        t = ET.parse(f).getroot()
        assert sid(t) in plan_ids
        for v in t.iter("VarDeclaration"):
            assert sid(v) in plan_ids, (f.name, v.get("Name"))


def test_deterministic_byte_identical(example_path, tmp_path):
    from amlbridge_control.reader import read

    p1, _ = read(example_path)
    p2, _ = read(example_path)
    a = _gen(p1, tmp_path, sub="a")
    b = _gen(p2, tmp_path, sub="b")
    rel_a = [f.relative_to(a.out_dir) for f in a.files]
    assert rel_a == [f.relative_to(b.out_dir) for f in b.files]
    for rel in rel_a:
        assert filecmp.cmp(a.out_dir / rel, b.out_dir / rel, shallow=False), rel
    for f in a.files:
        data = f.read_bytes()
        assert b"\r\n" not in data and not data.startswith(b"\xef\xbb\xbf"), f


def test_fboot_matches_system(example_plan, tmp_path):
    r = _gen(example_plan, tmp_path)
    lines = (r.out_dir / "forte/PLC_1.fboot").read_text().splitlines()
    assert lines[0].startswith(';<Request ID="1" Action="CREATE"><FB Name="EMB_RES" Type="iec61499::system::EMB_RES"')
    assert lines[-1] == 'EMB_RES;<Request ID="%d" Action="START"/>' % len(lines)
    sys_root = ET.parse(r.out_dir / "SortingStation.sys").getroot()
    n_fb = len(sys_root.findall("Application/SubAppNetwork/FB"))
    assert sum('<FB Name=' in l for l in lines) == n_fb + 1
    for l in lines:
        ET.fromstring(l.split(";", 1)[1])  # every request is well-formed XML


def test_unmapped_channel_is_reported_not_guessed(example_plan, tmp_path):
    t = target("raspberrypi-gpiochip")
    t["io"]["modules"] = t["io"]["modules"][:1]  # drop the output module mapping
    r = generate(example_plan, t, tmp_path / "x")
    assert {d.code for d in r.diagnostics if d.severity == "error"} == {"io-unmapped"}


def test_plan_with_errors_is_refused(example_plan, tmp_path):
    bad = dict(example_plan, diagnostics=[{"severity": "error", "code": "x", "message": "x"}])
    r = generate(bad, target("forte-sim"), tmp_path / "x")
    assert r.diagnostics.has_errors and not r.files


def test_ident():
    assert ident("DI 16x24VDC_1") == "DI_16x24VDC_1"
    assert ident("S7-1500/ET200MP station_1") == "S7_1500_ET200MP_station_1"
    assert ident("1st") == "N1st"
