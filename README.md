# AML Control Bridge

*Working title; the repository name is the project's first use case, not its scope.*
AutomationML as code: a readable, typed text notation for AutomationML (AMLT), a strict
type check, the AutomationML standard libraries built in, a lossless CAEX XML round trip,
editors for text and diagrams, and **domain packs** on top that bring one engineering
discipline each.

```
                    ┌──────────── domain packs ─────────────┐
                    │ control (AR APC -> 4diac, PLCopen XML, │   later: PPR, electrical, ...
                    │ truST)                                 │
                    └───────────────────┬────────────────────┘
                                        │ commands, libraries, editor features
┌───────────────────────────────────────┴───────────────────────────────────────┐
│ core: AMLT text notation · typed check · standard libraries · CAEX round trip │
│       · diagnostics · AML Workbench editor (XML, AMLT, Canvas)                │
└───────────────────────────────────────────────────────────────────────────────┘
```

The core knows nothing about any one discipline. Control with AR APC is the first pack and
the flagship demo: write the plant, press a button, the controller runs. How a pack plugs
in is described in [docs/packs.md](docs/packs.md).

## Repository layout

| Path | What |
|---|---|
| `src/amlbridge` | Core Python package `amlbridge`, no dependencies. `amlt/`: the text notation (`notation`), typed check (`check`), standard libraries (`stdlib`, `libs`), class instances (`expand`), stable IDs (`ids`), multi-file projects (`project`), calculations (`calc`, `units`), XML model (`xmlmodel`, also writes a changed file in its original layout). `container.py`: `.amlx` containers and safe saving. `cli/`: the command line, one module per command group. `packs.py`: pack loading |
| `tests` | Core tests (no pack needed) |
| `docs` | [amlt.md](docs/amlt.md): the AMLT notation and every command. [packs.md](docs/packs.md): how a domain pack plugs in. [real-world-files.md](docs/real-world-files.md): files from other tools, `.amlx`, what was tested |
| `examples` | Example models shared by core and packs, see [examples/README.md](examples/README.md) |
| `packs/control` | Control pack `amlbridge-control`: AR APC reader, build plan, 4diac / PLCopen XML / truST generators, FORTE and truST tests. See [packs/control/README.md](packs/control/README.md) |
| `tools/realworld-corpus` | Runs amlbridge over public AutomationML files from other tools (fetched at fixed commits, not stored here) |
| `editors/aml-workbench` | AML Workbench core extension (VS Code / Theia): `.aml` and `.amlt` editing, IDs, multi-file models, calculations, AML Canvas diagrams, pack API |
| `editors/aml-control` | AML Control extension: the control pack in the editor (AR APC check, build plan, generators, FORTE test, Structured Text) |
| `editors/theia-app` | AML Workbench app: branded Eclipse Theia shell bundling the core extension and the control pack |

All names (amlbridge, AML Workbench, AML Control, AMLT, AML Canvas) and artwork are
placeholders. Using the AutomationML name or logo needs permission from AutomationML e.V.

CI: `.github/workflows/ci.yml` runs the core tests with no pack installed, then the core and
control pack tests, the FORTE runtime test and the editor extension tests on every push.
`.github/workflows/desktop.yml` builds the desktop app for Windows, macOS and Linux.

## Quick start

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"                  # the core
pip install -e packs/control             # the control pack (optional)

amlbridge text examples/sorting-station/station.aml -o station.amlt   # readable text
amlbridge xml station.amlt -o station.aml                              # back to CAEX XML, lossless
amlbridge check examples/typed/01-typed-elements.amlt                  # strict type check
amlbridge calc examples/calc/05-class-instances.amlt                   # formulas and requirements
amlbridge ids sync station.amlt                                        # keep IDs after renames and moves by hand
amlbridge split station.amlt SortingStation/ControlApplication         # move a body into a file of its own
amlbridge xml examples/split-station/control/application.amlt          # any file of a multi-file model
amlbridge files examples/split-station/station.amlt                    # the files of that model
amlbridge roundtrip some-tool-export.aml                               # lossless, and saved back byte-identical?
amlbridge amlx plant.amlx                                              # the parts of an AutomationML container
amlbridge libs                                                         # installed libraries
amlbridge packs                                                        # installed domain packs
pytest
```

AMLT is described in [docs/amlt.md](docs/amlt.md). Files from other tools (CAEX 2.15 and 3.0,
`.amlx` containers, saving without changing what was not edited) and what has been tested
with them: [docs/real-world-files.md](docs/real-world-files.md). The control pack's commands
(`validate`, `plan`, `generate`) are in [packs/control/README.md](packs/control/README.md).

## Open decisions

Overall name (it should not say "Control Bridge" any more), licence (MIT is a placeholder chosen to match the AutomationML Python
SDK; Apache 2.0 or EPL 2.0 are equally possible), and the
hardware target for the FORTE demo (spec section 14).
