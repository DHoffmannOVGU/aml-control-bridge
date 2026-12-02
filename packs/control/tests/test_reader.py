"""Reader and validation (milestone M2)."""

import re

from amlbridge_control.reader import read


def codes(plan, severity=None):
    return {d["code"] for d in plan["diagnostics"] if severity is None or d["severity"] == severity}


def test_example_reads_without_errors_or_warnings(example_plan):
    assert codes(example_plan, "error") == set()
    assert codes(example_plan, "warning") == set()


def test_profiles_detected(example_plan):
    prof = example_plan["source"]["profiles"]
    assert prof["apc"]["declaredVersion"] == "1.4.0"
    assert prof["extension"]["declaredVersion"] == "0.1.0"
    assert example_plan["source"]["caexSchemaVersion"] == "2.15"


def test_hardware_from_apc(example_plan):
    hw = example_plan["hardware"]
    assert [c["name"] for c in hw["controllers"]] == ["PLC_1"]
    assert len(hw["devices"]) == 1
    node = hw["nodes"][0]
    assert node["networkAddress"] == "192.168.0.10"
    assert hw["subnets"][0]["nodes"] == [node["sourceId"]]


def test_signals_are_tags_linked_to_channels(example_plan):
    sigs = {s["name"]: s for s in example_plan["signals"]}
    assert len(sigs) == 20
    assert all(s["channel"] for s in sigs.values())
    assert sigs["S1_Start"]["dataType"] == "BOOL"  # "Bool" in the file
    assert sigs["S1_Start"]["direction"] == "input"
    assert sigs["K1_Conveyor"]["direction"] == "output"
    assert sigs["K1_Conveyor"]["address"] == "0.0"


def test_component_types_and_sequence(example_plan):
    types = {t["name"]: t for t in example_plan["componentTypes"]}
    assert set(types) == {"StartStop", "ConveyorDrive", "StackLight", "Pusher", "SortSequence"}
    assert "Running := TRUE;" in types["StartStop"]["body"]["text"]
    seq = types["SortSequence"]["sequence"]
    assert [s["name"] for s in seq["steps"] if s["initial"]] == ["Idle"]
    assert [t["condition"] for t in seq["transitions"]][:2] == ["Enable AND PartPresent", "PartAtSorter AND PartIsMetal"]


def test_connections_normalised_source_to_sink(example_plan):
    conns = example_plan["connections"]
    assert len(conns) == 24
    first = conns[0]
    assert first["from"] == {"signal": "S1_Start"} and first["to"] == {"component": "Operation", "port": "Start"}
    assert {"from": {"component": "Conveyor", "port": "MotorOn"}, "to": {"signal": "K1_Conveyor"}} in [
        {"from": c["from"], "to": c["to"]} for c in conns]


def test_every_element_has_source_id(example_plan):
    def walk(x, path="$"):
        if isinstance(x, dict):
            if "name" in x and path.split(".")[-1] not in ("generator", "values"):
                parent = path.rsplit(".", 1)[-1]
                if not parent.startswith("parameters"):
                    assert x.get("sourceId"), f"{path} has no sourceId"
            for k, v in x.items():
                if k not in ("diagnostics", "generator", "source"):
                    walk(v, f"{path}.{k}")
        elif isinstance(x, list):
            for i, v in enumerate(x):
                walk(v, f"{path}[{i}]")

    walk(example_plan)


# ------------------------------------------------------------------ negative cases
def test_unknown_step_in_transition(variant):
    p = variant([('<Value>Transport</Value>', '<Value>Transprot</Value>')])
    plan, _ = read(p)
    assert "transition-unknown-step" in codes(plan, "error")


def test_undeclared_identifier_in_condition(variant):
    p = variant([("Enable AND PartPresent", "Enable AND PartThere")])
    plan, _ = read(p)
    assert "st-undeclared" in codes(plan, "error")


def test_unknown_tag_data_type(variant):
    p = variant([('<Value>Bool</Value>', '<Value>Boolean</Value>')])
    plan, _ = read(p)
    assert "tag-data-type" in codes(plan, "error")


def test_output_driven_twice(variant, example_path):
    text = example_path.read_text(encoding="utf-8")
    # Duplicate the link that drives the conveyor contactor, but from another output.
    m = re.search(r'<InternalLink Name="Link 13 Conveyor.MotorOn -&gt; Tag:K1_Conveyor" RefPartnerSideA="([^"]+)" RefPartnerSideB="([^"]+)" />', text)
    assert m
    lights_red = re.search(r'Name="Link 23 Lights.Red -&gt; Tag:H2_Red" RefPartnerSideA="([^"]+)"', text).group(1)
    extra = f'<InternalLink Name="extra" RefPartnerSideA="{lights_red}" RefPartnerSideB="{m.group(2)}" />'
    p = variant([(m.group(0), m.group(0) + extra)])
    plan, _ = read(p)
    assert "multiple-drivers" in codes(plan, "error")


def test_channel_direction_mismatch(tmp_path, example_path):
    """An output tag that claims to be an input, while its channel is an output."""
    text = example_path.read_text(encoding="utf-8")
    start = text.index('<ExternalInterface Name="K1_Conveyor"')
    end = text.index("</ExternalInterface>", start)
    block = text[start:end].replace("<Value>Output</Value>", "<Value>Input</Value>")
    p = tmp_path / "dir.aml"
    p.write_text(text[:start] + block + text[end:], encoding="utf-8")
    plan, _ = read(p)
    assert "tag-channel-direction" in codes(plan, "error")


def test_layering_apc_only_reader_view(variant, example_path):
    """A file without the extension (plain AR APC 1.4.0) still gives hardware and signals."""
    text = example_path.read_text(encoding="utf-8")
    start = text.index('\t\t\t<InternalElement Name="ControlApplication"')
    end = text.index("</InternalElement>", text.index('<RoleRequirements RefBaseRoleClassPath="APCBridgeExtRoleClassLib/ControlApplication"'))
    stripped = text[:start] + text[end + len("</InternalElement>\n"):]
    stripped = re.sub(r'\t\t\t<InternalLink Name="Link \d\d [^"]*" [^>]*/>\n', "", stripped)
    stripped = stripped[: stripped.index("\t<InterfaceClassLib")] + "</CAEXFile>\n"
    p = example_path.parent / "_tmp_apc_only.aml"
    try:
        p.write_text(stripped, encoding="utf-8")
        plan, _ = read(p)
    finally:
        p.unlink()
    assert codes(plan, "error") == set()
    assert len(plan["signals"]) == 20 and plan["applications"] == []
