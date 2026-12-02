# AML Control (prototype)

The control domain pack for AML Workbench (`editors/aml-workbench`). It needs AML Workbench
(declared as an extension dependency) and the amlbridge control pack on the Python side:

```bash
pip install -e ".[dev]" -e packs/control    # from the repository root
```

## What it adds

- **AR APC check** on open and save of `.aml` / `.amlt` (`amlbridge validate`), registered with the core's validation, so findings land on the element they name.
- **Commands** (`AML:` in the command palette, editor title bar, Explorer context menu): Show build plan, Generate 4diac project (profile picker), Generate IEC 61131-3 project (PLCopen XML for truST), Run headless FORTE test (task), New AR APC baseline.
- **Structured Text** (`.st`) highlighting, folding and indentation; also used for ST blocks inside AMLT.
- An AR APC `signal` snippet and the getting-started walkthrough from baseline to running controller.

Settings: `amlbridge.defaultProfile`, `amlbridge.forteSource`.

## Develop

`npm test` activates the core and this pack against a stand-in for the vscode API and checks the
pack contract. With `AMLBRIDGE=/path/to/amlbridge` set it also validates the example station end to end.
