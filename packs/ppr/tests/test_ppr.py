"""PPR pack: library, flow net, simulation, commands."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from amlbridge import cli, packs
from amlbridge.amlt import check, installed, parse_text
from amlbridge_ppr import net as netmod
from amlbridge_ppr import sim

HERE = Path(__file__).parent
REPO = HERE.parents[2]
ASSEMBLY = REPO / "packs/ppr/examples/assembly-cell/assembly-cell.amlt"
SYRUP = REPO / "packs/ppr/examples/syrup-batch/syrup-batch.amlt"
PLAIN = REPO / "examples/typed/05-product-process-resource.amlt"
TRACES = {"assembly-cell": (ASSEMBLY, 3600), "syrup-batch": (SYRUP, 3600), "plain-ppr": (PLAIN, 12)}


def by_name(net, kind, name):
    return next(x for x in net[kind] if x["name"] == name)


def names(net, ids):
    lookup = {x["id"]: x["name"] for k in ("places", "processes", "resources") for x in net[k]}
    return [lookup[i] for i in ids]


def test_registered_with_the_openppr_library():
    assert "ppr" in [p.name for p in packs.installed()]
    libs = installed()
    for lib in ("OpenPPRInterfaceClassLib", "OpenPPRProcessRoleClassLib", "OpenPPRProductRoleClassLib",
                "OpenPPRResourceRoleClassLib"):
        assert libs.libs[lib] == "pack ppr"
    drilling = libs.resolve("OpenPPRProcessRoleClassLib/Process/Manufacturing/Separating/Drilling")
    chain = [c.path for c in libs.chain(drilling)]
    assert "AutomationMLBaseRoleClassLib/AutomationMLBaseRole/Process" in chain
    assert set(libs.interfaces([drilling])) >= {"Inputs", "Outputs", "Resources", "Predecessor", "Successor"}


@pytest.mark.parametrize("model", [ASSEMBLY, SYRUP, PLAIN])
def test_examples_pass_the_strict_check(model):
    libs = installed(model)
    findings = check(parse_text(model.read_text(encoding="utf-8"), libs), libs)
    assert [f for f in findings if f.severity == "error"] == []


def test_flow_net_from_vdi3682_interfaces():
    net = netmod.build(ASSEMBLY)
    assert (len(net["places"]), len(net["processes"]), len(net["resources"])) == (10, 6, 5)
    insert = by_name(net, "processes", "InsertShaft")
    assert names(net, insert["inputs"]) == ["HousingAtRobot", "Shaft"]
    assert names(net, insert["outputs"]) == ["ShaftInHousing"]
    assert names(net, insert["resources"]) == ["AssemblyRobot"]
    assert insert["duration"] == 3.0 and insert["roles"][:3] == ["Inserting", "Joining", "Manufacturing"]
    assert by_name(net, "places", "Housing")["initial"] == 6
    assert by_name(net, "places", "GearUnit")["initial"] == 0
    assert by_name(net, "places", "TestReport")["family"] == "information"
    # closer to the end product first
    assert [p["name"] for p in net["processes"]] == ["Pack", "Test", "ScrewCover", "InsertShaft", "Transfer", "Drill"]
    assert net["diagnostics"] == []


def test_flow_net_order_links_and_unlimited_sources():
    net = netmod.build(SYRUP)
    clean = by_name(net, "processes", "Clean")
    assert names(net, clean["after"]) == ["Fill"]
    assert names(net, clean["resources"]) == ["Vessel", "Operator"]
    assert by_name(net, "places", "Water")["initial"] is None
    assert by_name(net, "places", "Steam")["family"] == "energy"


def test_flow_net_from_plain_pprconnector_links():
    net = netmod.build(PLAIN)
    transport = by_name(net, "processes", "Transport")
    assert names(net, transport["inputs"]) == ["MetalPart", "PlasticPart"]
    assert names(net, transport["resources"]) == ["Conveyor"]
    assert {d["code"] for d in net["diagnostics"]} == {"ppr-duration"}


def test_simulation_runs_the_assembly_cell():
    net = netmod.build(ASSEMBLY)
    r = sim.simulate(net)
    assert r["outcome"] == "complete" and r["time"] == 57.0
    ship = by_name(net, "places", "Shipment")["id"]
    assert r["final"][ship] == 6
    op = by_name(net, "resources", "Operator")["id"]
    assert r["utilisation"][op] == pytest.approx(48 / 57, abs=1e-3)  # 6 x (5 s + 3 s): the bottleneck


def test_simulation_reports_a_stall():
    net = netmod.build(SYRUP)
    r = sim.simulate(net)
    assert r["outcome"] == "stalled"
    fill = by_name(net, "processes", "Fill")["id"]
    assert names(net, r["waiting"][fill]) == ["Bottles"]


def test_symbol_hook(tmp_path):
    model = tmp_path / "m.amlt"
    model.write_text("""caex 3.0 file "m.aml"
from AutomationMLInterfaceClassLib import ExternalDataConnector
from OpenPPRProductRoleClassLib import Workpiece
from OpenPPRProcessRoleClassLib import Drilling
instances H {
  Workpiece Blank { Quantity: double = 1  ExternalDataConnector Picture { refURI: anyURI = "blank.svg" } }
  Drilling Drill { Duration: double = 1 unit "s" }
  link Blank.PPRConnector -> Drill.Inputs "in"
}
""", encoding="utf-8")
    net = netmod.build(model)
    assert by_name(net, "places", "Blank")["symbol"] == "blank.svg"
    assert "symbol" not in by_name(net, "processes", "Drill")


def test_commands(tmp_path, capsys):
    assert cli.main(["flow", "check", str(ASSEMBLY)]) == 0
    assert cli.main(["flow", "net", str(SYRUP), "-o", str(tmp_path / "net.json")]) == 0
    assert json.loads((tmp_path / "net.json").read_text())["format"] == "amlbridge-ppr-flow"
    assert cli.main(["flow", "run", str(ASSEMBLY)]) == 0
    out = capsys.readouterr().out
    assert "complete after 57 s" in out and "made 6 x Shipment" in out
    assert cli.main(["flow", "check", str(PLAIN)]) == 0
    assert "ppr-duration" in capsys.readouterr().out


@pytest.mark.parametrize("name", sorted(TRACES))
def test_traces_for_the_editor_engine_are_current(name, request):
    """The editor test replays these with the JavaScript engine. Refresh with
    AMLBRIDGE_UPDATE_TRACES=1 pytest packs/ppr/tests."""
    import os

    model, until = TRACES[name]
    net = netmod.build(model)
    net["model"] = model.name
    data = {"net": net, "until": until, "result": sim.simulate(net, until=until)}
    text = json.dumps(data, indent=1, ensure_ascii=False) + "\n"
    f = HERE / "traces" / f"{name}.json"
    if os.environ.get("AMLBRIDGE_UPDATE_TRACES"):
        f.write_text(text, encoding="utf-8")
    assert f.exists() and f.read_text(encoding="utf-8") == text, f"{f.name} is out of date"
