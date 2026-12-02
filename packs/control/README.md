# Control pack (amlbridge-control)

The first domain pack on top of the amlbridge core. It treats an AutomationML file
(AR APC V1.4.0 plus a small project extension) as the vendor-neutral source of truth for a
control project and generates projects for PLC engineering tools from it.

```
AR APC 1.4.0 file ──> reader ──> build plan (JSON) ──┬─> gen-4diac ──> .sys / .fbt / .fboot ──> 4diac FORTE
                    validate     JSON Schema         └─> genplcopen ──> PLCopen XML (TC6 V2.01)
                                                            └─> gentrust ──> truST project ──> trust-runtime
```

What the pack adds to the core:

| | |
|---|---|
| Commands | `amlbridge validate`, `amlbridge plan`, `amlbridge generate --target 4diac / plcopen / trust`, `amlbridge simulate` (**experimental**: generated code on truST against a virtual conveyor, see [docs/simulation.md](docs/simulation.md)) |
| Libraries | `APCBridgeExtRoleClassLib`, `APCBridgeExtInterfaceClassLib` become importable in every AMLT model (`amlbridge libs`) |
| Editor | the AML Control extension (`editors/aml-control`): AR APC check on save, build plan, generators, FORTE test, Structured Text, Simulation view (experimental) |

## Install

```bash
pip install -e ".[dev]" -e packs/control     # from the repository root: core + this pack
amlbridge packs                               # control 0.1.0  Control (AR APC 1.4.0 -> ...)
```

## Quick start

```bash
amlbridge validate examples/sorting-station/station.aml
amlbridge plan examples/sorting-station/station.aml -o plan.json
amlbridge generate --target 4diac --profile forte-sim examples/sorting-station/station.aml -o out/
amlbridge generate --target plcopen examples/sorting-station/station.aml -o out/station.plcopen.xml
pytest                                        # core and pack tests
```

Generated folder `out/SortingStation/`: `.project`, `MANIFEST.MF`,
`SortingStation.sys`, `Type Library/amlbridge/...` and `forte/PLC_1.fboot`.
Import it into the 4diac IDE 3.x with *File > Import > Existing Projects*.

## Status (0.1.0)

| Part | State |
|---|---|
| Baseline extension library `APC-Bridge-Ext 0.1.0` | Done (CAEX 2.15), see [docs/baseline.md](docs/baseline.md) |
| Mapping table baseline -> 61499 / 61131 | Done; 61131 column is design only, see [docs/mapping-table.md](docs/mapping-table.md) |
| Reader + validation (AR APC 1.4.0 profile) | Works on the example and on real AR APC 1.4.0 exports |
| Build plan + JSON Schema | Done (`src/amlbridge_control/plan/build-plan-0.1.schema.json`) |
| gen-4diac | Generates system, FB types (component interfaces, sequence as ECC), I/O binding, FORTE boot file |
| Headless FORTE test | Passes on FORTE 3.3.0 with the simulated target |
| Opening in the 4diac IDE | **Not verified** (no IDE in CI yet); approximated by structural reference checks |
| Real hardware target | Raspberry Pi / GPIOChip profile is generated but **untested** |
| genplcopen (PLCopen XML, IEC 61131-3) | Spike: schema-valid TC6 V2.01 with types, FBs, sequences as ST state machines, program, configuration and addressed signals |
| gentrust + headless truST test | Spike: imports, builds and passes the same 9-step scenario on truST 0.44.1 (simulated I/O); see [docs/trust-spike.md](docs/trust-spike.md) |
| gen-codesys4 | Not started; CODESYS 4 is no longer the preferred Phase 2 target |

What the M0 checks found, including where reality differs from the spec, is in
[docs/m0-findings.md](docs/m0-findings.md).

## Runtime test on 4diac FORTE

```bash
git clone --depth 1 --branch 3.3.0 https://github.com/eclipse-4diac/4diac-forte
pip install cmake ninja          # FORTE 3.3 needs CMake >= 3.30
AMLBRIDGE_FORTE_SRC=$PWD/4diac-forte pytest -m forte
```

The test compiles FORTE with the generated FB types (`--forte-cpp`), boots it
with the generated `.fboot`, writes simulated inputs over the management
interface and checks outputs, following
`examples/sorting-station/runtime-test.json` (repository root).

## Design rules

* Generators read only the build plan, never AML.
* No baseline concept exists for only one target. Events, the cyclic scan and
  the cycle time are derived by the 4diac generator or come from the target
  profile (`src/amlbridge_control/targets/*.json`).
* Every generated element carries the ID of its AML source element
  (`amlbridge::AmlSourceId` in 4diac).
* Output is deterministic: same input, byte-identical files (tested).
* Hardware that the target profile does not map is reported, never guessed.
* Only published formats and standards; nothing reverse engineered.

## Layout

```
src/amlbridge_control/__init__.py  the Pack object the core discovers (entry point amlbridge.packs)
src/amlbridge_control/cli.py       validate, plan, generate (added to the amlbridge command)
src/amlbridge_control/baseline/    APC-Bridge-Ext library (AML), also installed as an AMLT library
src/amlbridge_control/reader/      caex.py (SDK access), apc14.py (all AR APC 1.4.0 specifics), ext01.py
src/amlbridge_control/plan/        build plan schema and canonical JSON
src/amlbridge_control/gen4diac/    4diac generator
src/amlbridge_control/genforte/    FORTE C++ exporter for generated FB types (test harness)
src/amlbridge_control/genplcopen/  PLCopen XML (IEC 61131-3) generator
src/amlbridge_control/gentrust/    truST project around the PLCopen XML
src/amlbridge_control/forte/       FORTE management interface client
src/amlbridge_control/targets/     target profiles
tests/                             pack tests (run from the repository root)
docs/                              baseline, mapping table, M0 findings, truST spike
tools/forte-harness/               CMake wrapper that builds FORTE with generated types
```

The example station lives in `examples/sorting-station/` at the repository root, because the
core uses it too (AMLT round trip).

