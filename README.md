# AML Control Bridge

*Working title.* An open toolchain that treats an AutomationML file
(AR APC V1.4.0 plus a small project extension) as the vendor-neutral source of
truth for a control project, and generates projects for PLC engineering tools
from it.

```
AR APC 1.4.0 file ──> reader ──> build plan (JSON) ──┬─> gen-4diac ──> .sys / .fbt / .fboot ──> 4diac FORTE
                    validate     JSON Schema         └─> genplcopen ──> PLCopen XML (TC6 V2.01)
                                                            └─> gentrust ──> truST project ──> trust-runtime
```

## Status (0.1.0)

| Part | State |
|---|---|
| Baseline extension library `APC-Bridge-Ext 0.1.0` | Done (CAEX 2.15), see [docs/baseline.md](docs/baseline.md) |
| Mapping table baseline -> 61499 / 61131 | Done; 61131 column is design only, see [docs/mapping-table.md](docs/mapping-table.md) |
| Reader + validation (AR APC 1.4.0 profile) | Works on the example and on real AR APC 1.4.0 exports |
| Build plan + JSON Schema | Done (`src/amlbridge/plan/build-plan-0.1.schema.json`) |
| gen-4diac | Generates system, FB types (component interfaces, sequence as ECC), I/O binding, FORTE boot file |
| Headless FORTE test | Passes on FORTE 3.3.0 with the simulated target |
| Opening in the 4diac IDE | **Not verified** (no IDE in CI yet); approximated by structural reference checks |
| Real hardware target | Raspberry Pi / GPIOChip profile is generated but **untested** |
| genplcopen (PLCopen XML, IEC 61131-3) | Spike: schema-valid TC6 V2.01 with types, FBs, sequences as ST state machines, program, configuration and addressed signals |
| gentrust + headless truST test | Spike: imports, builds and passes the same 9-step scenario on truST 0.44.1 (simulated I/O); see [docs/trust-spike.md](docs/trust-spike.md) |
| gen-codesys4 | Not started; CODESYS 4 is no longer the preferred Phase 2 target |
| AMLT text notation | Prototype: lossless CAEX XML <-> text, see [docs/amlt.md](docs/amlt.md) |

What the M0 checks found, including where reality differs from the spec, is in
[docs/m0-findings.md](docs/m0-findings.md).

## Repository layout

| Path | What |
|---|---|
| `src/amlbridge`, `tests`, `examples`, `docs` | The `amlbridge` Python toolchain (reader, build plan, generators, AMLT, CLI) |
| `editors/aml-workbench` | AML Workbench: VS Code / Theia extension for `.aml`, `.amlt` and IEC 61131-3 ST, including the AML Canvas views |
| `editors/aml-canvas` | AML Canvas 0.0.1 as a standalone extension (now also built into AML Workbench 0.0.4) |
| `editors/theia-app` | AML Workbench app: branded Eclipse Theia shell, browser and Electron desktop builds |
| `tools/forte-harness` | CMake harness for the headless FORTE runtime test |

All names (amlbridge, AML Workbench, AMLT, AML Canvas) and artwork are placeholders. Using the
AutomationML name or logo needs permission from AutomationML e.V.

CI: `.github/workflows/ci.yml` runs the Python tests, the FORTE runtime test and the editor
extension tests on every push. `.github/workflows/desktop.yml` builds the desktop app for
Windows, macOS and Linux (manually, on `v*` tags, and on pull requests touching the editors).

## Quick start

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"

amlbridge validate examples/sorting-station/station.aml
amlbridge plan examples/sorting-station/station.aml -o plan.json
amlbridge generate --target 4diac --profile forte-sim examples/sorting-station/station.aml -o out/
pytest
```

Generated folder `out/SortingStation/`: `.project`, `MANIFEST.MF`,
`SortingStation.sys`, `Type Library/amlbridge/...` and `forte/PLC_1.fboot`.
Import it into the 4diac IDE 3.x with *File > Import > Existing Projects*.

### Text notation (AMLT)

```bash
amlbridge text examples/sorting-station/station.aml -o station.amlt   # readable text
amlbridge xml station.amlt -o station.aml                              # back to CAEX XML, lossless
```

See [docs/amlt.md](docs/amlt.md).

### Runtime test on 4diac FORTE

```bash
git clone --depth 1 --branch 3.3.0 https://github.com/eclipse-4diac/4diac-forte
pip install cmake ninja          # FORTE 3.3 needs CMake >= 3.30
AMLBRIDGE_FORTE_SRC=$PWD/4diac-forte pytest -m forte
```

The test compiles FORTE with the generated FB types (`--forte-cpp`), boots it
with the generated `.fboot`, writes simulated inputs over the management
interface and checks outputs, following
`examples/sorting-station/runtime-test.json`.

## Design rules

* Generators read only the build plan, never AML.
* No baseline concept exists for only one target. Events, the cyclic scan and
  the cycle time are derived by the 4diac generator or come from the target
  profile (`src/amlbridge/targets/*.json`).
* Every generated element carries the ID of its AML source element
  (`amlbridge::AmlSourceId` in 4diac).
* Output is deterministic: same input, byte-identical files (tested).
* Hardware that the target profile does not map is reported, never guessed.
* Only published formats and standards; nothing reverse engineered.

## Layout

```
src/amlbridge/baseline/   APC-Bridge-Ext library (AML)
src/amlbridge/reader/     caex.py (SDK access), apc14.py (all AR APC 1.4.0 specifics), ext01.py
src/amlbridge/plan/       build plan schema and canonical JSON
src/amlbridge/gen4diac/   4diac generator
src/amlbridge/genforte/   FORTE C++ exporter for generated FB types (test harness)
src/amlbridge/forte/      FORTE management interface client
src/amlbridge/targets/    target profiles
examples/sorting-station/ example station (20 signals, 4 component types, 1 sequence)
tools/forte-harness/      CMake wrapper that builds FORTE with generated types
```

## Open decisions

Name, licence (MIT is a placeholder chosen to match the AutomationML Python
SDK; Apache 2.0 or EPL 2.0 are equally possible), repository home, and the
hardware target for the FORTE demo (spec section 14).
