# Virtual conveyor: test the control code against a simulated plant

> **Experimental.** A demo of the idea, not a stable feature: the plant model and the drawing
> know one conveyor kind only (see Limits). Commands, file formats and the view may change.

A small training conveyor (like a Fischertechnik model) as a closed-loop demo. One AML file
describes the plant and the control application; the control code is generated from it and
runs on a real runtime (truST), and a plant simulator that reads the same file closes the
loop. A 2D view shows the box moving, the light barriers switching, the motor direction, the
controller I/O and the active step.

```
                      ┌────────────── conveyor.amlt ──────────────┐
                      │ plant (typed)   wiring        control app │
                      └──────┬───────────┬───────────────┬────────┘
                             │           │               │ amlbridge generate --target trust
             plant simulator │           │               ▼
   belt length, speed,  ◄────┘   device ─► channel ─► tag ─► %IX / %QX
   sensor positions, box                 │               │
             │                           │        truST runtime (generated code,
             │  inputs %IX0.0..0.3       │        simulated I/O driver)
             ├──────────────── io.write ─┼──────────────►│
             │  outputs %QX0.0..0.2      │               │
             │◄─────────────── io.read ──┼───────────────┤
             ▼
   frames ─► Simulation view (editor) / trace file / pytest
```

## The model

[`examples/conveyor/conveyor.amlt`](../examples/conveyor/conveyor.amlt) (the `.aml` next to it
is the same file as CAEX XML). Everything is typed; nothing is a generic `element`.

| Part | Typed as | Attributes used by the simulator |
|---|---|---|
| Belt | `ConveyorBelt` (supports `AutomationMLExtendedRoleClassLib/BeltConveyor`) | `Length` 600 mm, `Speed` 75 mm/s |
| Motor M1 | `ReversibleMotor` (supports `AutomationMLCSRoleClassLib/Actuator`), `SignalInterface Forward, Reverse` | wiring |
| Light barriers B1, B2 | `LightBarrier` (supports `Sensor`), `SignalInterface Detected` | `Position` 60 / 540 mm |
| Push buttons S1, S2 | `PushButton` (supports `Sensor`), `SignalInterface Pressed` | `Contact` NO / NC |
| Box | `Box` (supports `AutomationMLBaseRoleClassLib/Product`) | `Length` 50 mm, start `Position` 220 mm |
| Controller | AR APC: `AutomationProject`, `Device`, `DeviceItem` PLC_1 with tag table, DI and DQ modules with channels | tags give the addresses |
| Control | APC-Bridge-Ext: `StartStop`, `ShuttleSequence` (Idle, ToRight, ToLeft), `ReversingDrive` (interlock) | |

The device classes (`TrainingConveyorLib`) only add attributes and interfaces; roles and
interface classes are the AutomationML standard ones. Field wiring is ordinary InternalLinks:
`B1.Detected -> DI_8.DI_2`, `DQ_8.DQ_0 -> M1.Forward`, and AR APC links each channel to its tag.

The simulator finds the plant **by role**, not by name, and finds each signal's address **by
following the links** (device interface -> channel -> tag -> `LogicalAddress`). Rename a
sensor, move it, rewire it to another channel or change the belt speed in the AML file, and
both the generated code and the simulation follow.

## Running it

```bash
pip install -e ".[dev]" -e packs/control
export AMLBRIDGE_TRUST_RUNTIME=/path/to/trust-runtime      # truST 0.44.x, see trust-spike.md

amlbridge simulate packs/control/examples/conveyor/conveyor.amlt --plant            # the plant as read from the file
amlbridge simulate packs/control/examples/conveyor/conveyor.amlt \
    --scenario packs/control/examples/conveyor/scenario.json --record trace.json   # scripted run, recorded
amlbridge simulate packs/control/examples/conveyor/conveyor.amlt --stream          # JSON frames out, commands in (editor)
pytest -m trust packs/control/tests/test_sim.py                                    # the same run as a test
```

`simulate` reads the file, generates the PLCopen XML and the truST project (`trust-sim`
profile, 50 ms task), imports and builds it, starts `trust-runtime run`, and then every
20 ms (40 ms in stream mode) reads the outputs, moves the box and writes the inputs over the
runtime's control endpoint (one connection, newline-delimited JSON, the protocol that
`trust-runtime ctl` uses). Commands: `{"press": "S1"}`, `{"release": "S1"}`,
`{"place": 300}`, `{"reset": true}`, `{"cmd": "stop"}`.

## Plant rules

* The box moves at belt speed in the motor direction; both directions at once is a fault and
  the belt stops.
* A light barrier is TRUE while its beam is inside the box (|x - position| <= length / 2).
* Past either belt end the box falls off and stays off until it is placed again.
* NO button: TRUE while pressed. NC button: TRUE while not pressed.

## The editor

*AML: Simulate (virtual plant, truST)* (editor title bar, explorer context menu) opens the
Simulation view beside the model. It has three sources, and always says which one is showing:

| Source | What runs the control logic |
|---|---|
| **Live on truST** | the generated code on truST, through `amlbridge simulate --stream` |
| **Recorded truST run** | a trace file from `--record` (the standalone demo page uses this) |
| **Browser preview** | a small interpreter of the build plan inside the view (ST subset: assignments, IF/ELSIF/ELSE, boolean and arithmetic expressions; sequences with the generator's scan semantics). For trying things without a runtime; it is not truST. |

Hold Start / Stop to press the buttons, drag the box to place it.

## Limits

* 2D schematic and kinematics only (position along the belt), no physics engine, no motor
  ramp, no sensor delay.
* The simulator understands one conveyor kind: one belt, one reversible motor, light barriers,
  push buttons, one product. Other plants need their own small plant model; the wiring
  lookup and the runtime link are generic.
* The loop runs in wall-clock time next to the runtime's own 50 ms task, so a reversal lands
  a few millimetres into the beam, not at an exact point. The test allows 10 mm.
* The same I/O link could drive a real conveyor instead of the simulator (Modbus TCP or GPIO
  driver in truST, no change to the code); that is not built yet.
