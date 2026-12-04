"""The tools for AI assistants (amlbridge.agent): the same results through the tool calls,
``amlbridge tool`` and the MCP server on stdin/stdout."""

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from amlbridge.agent import guide
from amlbridge.agent.tools import ToolError, Workspace, call

EXAMPLES = Path(__file__).parent.parent / "examples"


@pytest.fixture()
def ws(tmp_path):
    shutil.copytree(EXAMPLES / "typed" / "libs", tmp_path / "libs")
    shutil.copy(EXAMPLES / "typed" / "04-signals-and-links.amlt", tmp_path / "cell.amlt")
    shutil.copy(EXAMPLES / "sorting-station" / "station.aml", tmp_path / "station.aml")
    return Workspace(tmp_path)


def test_the_guide_example_is_a_clean_model(ws):
    block = re.search(r"```\n(caex .*?)```", guide(), re.S).group(1)
    res = call(ws, "aml_write_model", {"file": "guide.amlt", "text": block})
    assert res["written"] and res["check"]["findings"] == []
    calc = call(ws, "aml_calc", {"file": "guide.amlt"})
    assert calc["errors"] == 0
    assert any(i.get("value") == "4 s" for i in calc["items"])


def test_find_and_describe_classes(ws):
    found = call(ws, "aml_find_classes", {"query": "motor"})["classes"]
    assert found[0]["path"] == "DeviceLib/Motor"  # the workspace's libs folder is searched
    roles = call(ws, "aml_find_classes", {"query": "conveyor", "kind": "role"})["classes"]
    assert "AutomationMLExtendedRoleClassLib/Conveyor/BeltConveyor" in [c["path"] for c in roles]
    d = call(ws, "aml_describe_class", {"path": "GearMotor"})
    assert d["baseChain"] == ["DeviceLib/Motor"]
    assert {a["name"]: a["declaredIn"] for a in d["attributes"]}["RatedPower"] == "DeviceLib/Motor"
    assert [i["name"] for i in d["interfaces"]] == ["Run", "Fault"]
    assert d["usage"].startswith("from DeviceLib import GearMotor")
    with pytest.raises(ToolError, match="not found"):
        call(ws, "aml_describe_class", {"path": "DeviceLib/Nope"})


def test_libraries_and_models(ws):
    libs = {x["name"]: x for x in call(ws, "aml_list_libraries", {})["libraries"]}
    assert libs["DeviceLib"]["classes"]["unit"] >= 5
    assert libs["AutomationMLInterfaceClassLib"]["origin"] == "standard library"
    models = {m["file"]: m for m in call(ws, "aml_list_models", {})["models"]}
    assert models["libs/DeviceLib.amlt"]["library"] and not models["cell.amlt"]["library"]
    assert models["station.aml"]["format"] == "aml"


def test_outline_and_read(ws):
    o = call(ws, "aml_outline", {"file": "cell.amlt"})
    cell = o["hierarchies"][0]["elements"][0]
    assert cell["role"] == "AutomationMLExtendedRoleClassLib/WorkCell"
    assert {"from": "Plant/Sorting/B1.Detected", "to": "Plant/Sorting/Cabinet/A1.DI0",
            "name": "part at infeed"} in o["links"]
    r = call(ws, "aml_read_model", {"file": "station.aml"})
    assert r["readOnly"] and r["text"].startswith("caex 2.15")
    r = call(ws, "aml_read_model", {"file": "cell.amlt", "line_numbers": True})
    assert r["text"].splitlines()[0].startswith("    1| //")


def test_edit_applies_all_operations_or_none(ws):
    before = (ws.root / "cell.amlt").read_text()
    with pytest.raises(ToolError, match="operation 2"):
        call(ws, "aml_edit", {"file": "cell.amlt", "operations": [
            {"op": "addElement", "parent": "Plant/Sorting", "cls": "DeviceLib/Motor", "name": "M2"},
            {"op": "setAttribute", "owner": "Plant/Sorting/Nope", "name": "RatedPower", "value": 1}]})
    assert (ws.root / "cell.amlt").read_text() == before
    dry = call(ws, "aml_edit", {"file": "cell.amlt", "dry_run": True, "operations": [
        {"op": "addElement", "parent": "Plant/Sorting", "cls": "DeviceLib/Motor", "name": "M2"}]})
    assert not dry["written"] and "+    Motor M2" in dry["diff"]
    assert (ws.root / "cell.amlt").read_text() == before
    res = call(ws, "aml_edit", {"file": "cell.amlt", "operations": [
        {"op": "addElement", "parent": "Plant/Sorting", "cls": "DeviceLib/Motor", "name": "M2"},
        {"op": "addLink", "a": "Plant/Sorting/Cabinet/A2.DO1", "b": "Plant/Sorting/M2.Run", "name": "M2 on"},
        {"op": "rename", "path": "Plant/Sorting/M2", "name": "Drive2"}]})
    assert res["written"] and res["check"]["ok"]
    text = (ws.root / "cell.amlt").read_text()
    assert "Motor Drive2" in text and "-> Drive2.Run" in text
    assert text.startswith(before.split("instances")[0])  # comments and imports untouched


def test_role_interface_and_attribute_type_libraries_are_out_of_scope(ws):
    for lib in ("roleclasslib MyRoles {\n  roleclass Foo\n}\n",
                "interfaceclasslib MyIfs {\n  interfaceclass Port\n}\n"):
        with pytest.raises(ToolError, match="outside the editing scope"):
            call(ws, "aml_write_model", {"file": "new.amlt", "text": f'caex 3.0 file "new.aml"\n{lib}'})
    assert not (ws.root / "new.amlt").exists()
    # A file that already carries such libraries (as CAEX files often do) can still be edited
    # elsewhere, as long as those libraries stay as they are.
    call(ws, "aml_convert", {"file": "station.aml"})
    text = (ws.root / "station.amlt").read_text()
    res = call(ws, "aml_write_model", {"file": "station.amlt", "text": text.replace(
        'Type = "Ethernet"', 'Type = "Ethernet"\n      doc "plant network"', 1)})
    assert res["written"]
    with pytest.raises(ToolError, match="RoleClassLib APCBridgeExtRoleClassLib"):
        call(ws, "aml_write_model", {"file": "station.amlt", "text": text.replace(
            'doc "A step of a sequence', 'doc "A changed step of a sequence')})


def test_paths_stay_inside_the_workspace(ws):
    with pytest.raises(ToolError, match="outside the workspace"):
        call(ws, "aml_read_model", {"file": "../x.amlt"})
    with pytest.raises(ToolError, match="read only"):
        call(ws, "aml_edit", {"file": "station.aml", "operations": [{"op": "addHierarchy", "name": "X"}]})
    with pytest.raises(ToolError, match="does not parse"):
        call(ws, "aml_write_model", {"file": "x.amlt", "text": 'caex 3.0 file "x.aml"\ninstances P {\n  Motor M\n}\n'})


def test_check_a_draft_without_writing(ws):
    draft = (ws.root / "cell.amlt").read_text().replace('FirmwareVersion = "V2.1"', 'Colour = "red"')
    res = call(ws, "aml_check", {"file": "cell.amlt", "text": draft})
    assert res["errors"] == 1 and res["findings"][0]["code"] == "undeclared-attribute"
    assert call(ws, "aml_check", {"file": "cell.amlt"})["ok"]


def _run(args, root, stdin=None):
    return subprocess.run([sys.executable, "-m", "amlbridge", *args], cwd=root, input=stdin,
                          capture_output=True, text=True, encoding="utf-8")


def test_tool_command_line(ws):
    p = _run(["tool", "aml_find_classes", '{"query": "light barrier"}'], ws.root)
    assert p.returncode == 0 and json.loads(p.stdout)["classes"][0]["path"] == "DeviceLib/LightBarrier"
    p = _run(["tool", "aml_check", '{"file": "missing.amlt"}'], ws.root)
    assert p.returncode == 1 and "not found" in json.loads(p.stdout)["error"]
    p = _run(["tool", "--list"], ws.root)
    assert "aml_edit" in {t["name"] for t in json.loads(p.stdout)}
    p = _run(["check", "cell.amlt", "--json"], ws.root)
    assert json.loads(p.stdout)["ok"] is True
    assert _run(["guide"], ws.root).stdout == guide()


def test_mcp_server_over_stdio(ws):
    msgs = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize",
         "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
         "params": {"name": "aml_outline", "arguments": {"file": "cell.amlt"}}},
        {"jsonrpc": "2.0", "id": 4, "method": "tools/call",
         "params": {"name": "aml_read_model", "arguments": {"file": "../etc/passwd"}}},
        {"jsonrpc": "2.0", "id": 5, "method": "resources/read", "params": {"uri": "amlbridge://guide"}},
        {"jsonrpc": "2.0", "id": 6, "method": "prompts/get",
         "params": {"name": "review_model", "arguments": {"file": "cell.amlt"}}},
        {"jsonrpc": "2.0", "id": 7, "method": "no/such/method"},
    ]
    p = _run(["mcp"], ws.root, "\n".join(json.dumps(m) for m in msgs) + "\n")
    out = {r["id"]: r for r in map(json.loads, p.stdout.splitlines())}
    assert sorted(out) == [1, 2, 3, 4, 5, 6, 7]  # no reply to the notification
    assert out[1]["result"]["protocolVersion"] == "2025-06-18"
    assert out[1]["result"]["instructions"] == guide()
    tools = {t["name"]: t for t in out[2]["result"]["tools"]}
    assert tools["aml_edit"]["annotations"]["readOnlyHint"] is False
    assert tools["aml_check"]["inputSchema"]["required"] == ["file"]
    assert out[3]["result"]["structuredContent"]["file"] == "cell.amlt"
    assert out[4]["result"]["isError"] and "outside the workspace" in out[4]["result"]["content"][0]["text"]
    assert out[5]["result"]["contents"][0]["text"] == guide()
    assert "cell.amlt" in out[6]["result"]["messages"][0]["content"]["text"]
    assert out[7]["error"]["code"] == -32601
