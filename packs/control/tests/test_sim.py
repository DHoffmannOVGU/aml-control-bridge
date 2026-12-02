"""Virtual conveyor: plant read from the AML file, plant physics, and the closed loop with the
generated code running on truST (the last test needs trust-runtime, marker ``trust``)."""

from __future__ import annotations

import json

import pytest

from amlbridge_control.reader import read
from amlbridge_control.sim.plant import PlantError, PlantState, read_plant
from conftest import PACK

CONVEYOR = PACK / "examples" / "conveyor" / "conveyor.amlt"
SCENARIO = PACK / "examples" / "conveyor" / "scenario.json"


def test_conveyor_model_is_valid_control_baseline():
    plan, diags = read(CONVEYOR)
    assert not diags.has_errors, diags
    assert [s["name"] for s in plan["signals"]] == ["S1_Start", "S2_Stop", "B1_Left", "B2_Right",
                                                     "Q1_Forward", "Q2_Reverse", "H1_Running"]
    assert {t["name"]: t["kind"] for t in plan["componentTypes"]}["ShuttleSequence"] == "sequence"


def test_aml_and_amlt_give_the_same_plant():
    assert read_plant(CONVEYOR).to_dict() == read_plant(CONVEYOR.with_suffix(".aml")).to_dict()


def test_plant_comes_from_roles_and_wiring():
    p = read_plant(CONVEYOR)
    assert (p.belt, p.length, p.speed) == ("Belt", 600.0, 75.0)
    assert [(s.name, s.position, s.signal.tag, s.signal.address) for s in p.sensors] == [
        ("B1", 60.0, "B1_Left", "%IX0.2"), ("B2", 540.0, "B2_Right", "%IX0.3")]
    assert (p.forward.tag, p.forward.address, p.reverse.tag, p.reverse.address) == ("Q1_Forward", "%QX0.0", "Q2_Reverse", "%QX0.1")
    assert [(b.name, b.normally_closed, b.signal.address) for b in p.buttons] == [("S1", False, "%IX0.0"), ("S2", True, "%IX0.1")]
    assert (p.product, p.product_length, p.product_start) == ("Box1", 50.0, 220.0)


def test_unwired_sensor_is_reported(tmp_path):
    text = CONVEYOR.read_text(encoding="utf-8").replace('    link B2.Detected  -> DI_8.DI_3   "B2 to DI_3"\n', "")
    f = tmp_path / "conveyor.amlt"
    f.write_text(text, encoding="utf-8")
    with pytest.raises(PlantError, match="B2.Detected is not wired"):
        read_plant(f)


def test_physics_moves_detects_and_drops():
    p = read_plant(CONVEYOR)
    st = PlantState.start(p)
    fwd = {p.forward.address: True}
    assert st.inputs()["%IX0.1"] is True          # NC stop button reads TRUE when not pressed
    st.step(1.0, fwd)
    assert st.x == pytest.approx(295) and st.direction == 1
    st.place(530)
    assert st.inputs()[p.sensors[1].signal.address] is True
    st.step(1.0, {p.reverse.address: True})
    assert st.reversals == 1 and st.x == pytest.approx(455)
    st.step(0.1, {p.forward.address: True, p.reverse.address: True})
    assert st.fault and st.x == pytest.approx(455)
    st.place(590)
    st.step(1.0, fwd)
    assert not st.on_belt and not any(st.sensor_values().values())


@pytest.mark.trust
def test_box_shuttles_between_light_barriers_on_trust(tmp_path):
    """The proof: the generated code on truST, closed loop with the plant, for the recorded
    scenario: start, shuttle, stop."""
    from amlbridge_control.sim.runner import Event, Simulation, save_trace
    from amlbridge_control.sim.trust import TrustRuntime, build_project, find_trust

    trust = find_trust()
    if not trust:
        pytest.skip("trust-runtime not found; set AMLBRIDGE_TRUST_RUNTIME or put it on PATH")
    plant = read_plant(CONVEYOR)
    project, signals, steps = build_project(CONVEYOR, tmp_path, trust, log=lambda m: None)
    scenario = json.loads(SCENARIO.read_text(encoding="utf-8"))
    rt = TrustRuntime(project, trust)
    rt.start()
    try:
        sim = Simulation(plant, rt, step_paths=steps, signals=signals)
        trace = sim.run(scenario["duration"], [Event.from_dict(e) for e in scenario["events"]])
    finally:
        rt.stop()
    save_trace(trace, tmp_path / "trace.json")
    frames = trace.frames
    b1, b2 = (s.position for s in plant.sensors)
    half = plant.product_length / 2

    assert all(f["onBelt"] for f in frames), "the box fell off the belt"
    assert not any(f.get("fault") for f in frames), "forward and reverse at once"
    # Nothing moves before Start.
    assert all(f["dir"] == 0 for f in frames if f["t"] < 1.0)
    # The box turns around inside each light barrier's beam, never beyond it.
    turns = [(a, b) for a, b in zip(frames, frames[1:]) if a["dir"] and b["dir"] and a["dir"] != b["dir"]]
    assert len(turns) >= 3, f"only {len(turns)} reversals"
    for a, b in turns:
        edge = b2 if a["dir"] > 0 else b1
        assert abs(b["x"] - edge) <= half + 10, f"reversed at {b['x']:.0f} mm, light barrier at {edge:.0f} mm"
    assert max(f["x"] for f in frames) <= b2 + half + 10
    assert min(f["x"] for f in frames) >= b1 - half - 10
    # Stop: the motor is off shortly after S2 and stays off.
    after = [f for f in frames if f["t"] > 23.5]
    assert after and all(f["dir"] == 0 for f in after)
    assert not after[-1]["io"]["H1_Running"]
    # The active step read back from truST follows the motor.
    moving = [f for f in frames if 2.0 < f["t"] < 22.5]
    # (a frame reads outputs and step a few ms apart, so allow a frame at each turn)
    off = [f for f in moving if f["dir"] and f["step"] != ("ToRight" if f["dir"] > 0 else "ToLeft")]
    assert len(off) <= len(turns) + 1, [(f["t"], f["step"], f["dir"]) for f in off]
    assert after[-1]["step"] == "Idle"
