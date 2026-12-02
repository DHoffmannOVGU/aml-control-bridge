# AML Workbench (prototype)

An MIT-licensed editor extension for AutomationML as code: the domain-neutral core of the toolchain. Domain packs such as AML Control (`editors/aml-control`) are separate extensions that plug into it. It uses only the public VS Code extension API, so the same `.vsix` installs in VS Code, VSCodium, any Code-OSS build and Eclipse Theia.

## What it does

- **AutomationML language** for `.aml`: XML highlighting with CAEX structure, link and reference attributes emphasised, folding, and snippets (`ie`, `attr`, `ei`, `link`, `role`) that insert fresh UUIDs.
- **Outline** of the CAEX file: instance hierarchy, internal elements, system unit, role and interface classes, attributes, interfaces and links.
- **Inline diagnostics** on open and save from the checks of the installed packs (for example AML Control's `amlbridge validate`). Each finding is placed on the element whose `ID` it names and shows in Problems. The status bar shows the result.
- **Element IDs that survive edits** in `.amlt`: rename (F2) keeps an element's ID and the IDs below it and updates link ends; on save, IDs of elements renamed or moved by hand follow them and new elements get their IDs pinned; unclear cases show as errors with quick fixes (`amlbridge ids`, see `docs/amlt.md`).
- **Hover** on `RefPartnerSideA/B` shows the element and interface the link points to.
- **Commands** (`AML:`): Validate, Open as text (AMLT), Write CAEX XML from text, Open in AML Canvas.
- **AML Workbench Dark** colour theme.
- **Pack API** for domain packs: `registerValidator`, `run` and helpers, see `docs/packs.md` in the repository.

Control features (build plan, 4diac and IEC 61131-3 generators, FORTE test, New AR APC baseline, Structured Text, the getting-started walkthrough) moved to the AML Control extension in 0.0.5.

## Setup

1. Install amlbridge (`pip install -e .` from the repository root, plus `pip install -e packs/control` for the control pack) and set `amlbridge.path` if it is not on `PATH`.
2. Install the extension: `code --install-extension aml-workbench-0.0.1.vsix` (or `codium`, or Theia's "Install from VSIX").
3. Open `examples/sorting-station/station.aml`.

## Branding note

The icon and colours are placeholders, deliberately not the AutomationML logo. Using the AutomationML name or logo in the product name needs permission from AutomationML e.V.

## Develop

`node test/outline.test.js` runs the scanner tests. `npx @vscode/vsce package --no-dependencies` builds the `.vsix`.

## AMLT and AML Canvas (0.0.3, 0.0.4)

- **AMLT** (`.amlt`): a readable text notation for CAEX that converts both ways without loss. Needs amlbridge with the `text` and `xml` commands (the amlt branch for now). See `amlt.md` in the project files.
- **AML Canvas**: "Open in AML Canvas" on any `.aml` file shows signal wiring, hardware channels and sequences as diagrams. Each diagram edit is a small text edit on the open document.
