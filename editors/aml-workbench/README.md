# AML Workbench (prototype)

An MIT-licensed editor extension for the AML Control Bridge toolchain. It uses only the public VS Code extension API, so the same `.vsix` installs in VS Code, VSCodium, any Code-OSS build and Eclipse Theia.

## What it does

- **AutomationML language** for `.aml`: XML highlighting with CAEX structure, link and reference attributes emphasised, folding, and snippets (`ie`, `attr`, `ei`, `link`, `role`, `signal`) that insert fresh UUIDs.
- **Outline** of the CAEX file: instance hierarchy, internal elements, system unit, role and interface classes, attributes, interfaces and links.
- **Inline diagnostics** from `amlbridge validate` on open and save. Each finding is placed on the element whose `ID` it names and shows in Problems. The status bar shows the result.
- **Hover** on `RefPartnerSideA/B` shows the element and interface the link points to.
- **Commands** (`AML:` in the command palette, editor title bar, Explorer context menu): Validate baseline, Show build plan, Generate 4diac project (profile picker), Run headless FORTE test (task), New AR APC baseline. "Generate IEC 61131-3 project" is a placeholder until the PLCopen XML / truST generator exists.
- **Structured Text** (`.st`) highlighting, folding and indentation.
- **AML Workbench Dark** colour theme and a getting-started walkthrough.

## Setup

1. Install amlbridge (`pip install -e .` from the amlbridge bundle) and set `amlbridge.path` if it is not on `PATH`.
2. Install the extension: `code --install-extension aml-workbench-0.0.1.vsix` (or `codium`, or Theia's "Install from VSIX").
3. Open `examples/sorting-station/station.aml`.

## Branding note

The icon and colours are placeholders, deliberately not the AutomationML logo. Using the AutomationML name or logo in the product name needs permission from AutomationML e.V.

## Develop

`node test/outline.test.js` runs the scanner tests. `npx @vscode/vsce package --no-dependencies` builds the `.vsix`.

## AMLT and AML Canvas (0.0.3, 0.0.4)

- **AMLT** (`.amlt`): a readable text notation for CAEX that converts both ways without loss. Needs amlbridge with the `text` and `xml` commands (the amlt branch for now). See `amlt.md` in the project files.
- **AML Canvas**: "Open in AML Canvas" on any `.aml` file shows signal wiring, hardware channels and sequences as diagrams. Each diagram edit is a small text edit on the open document.
