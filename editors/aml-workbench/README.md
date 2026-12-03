# AML Workbench (prototype)

An MIT-licensed editor extension for AutomationML as code: the domain-neutral core of the toolchain. Domain packs such as AML Control (`editors/aml-control`) are separate extensions that plug into it. It uses only the public VS Code extension API, so the same `.vsix` installs in VS Code, VSCodium, any Code-OSS build and Eclipse Theia (`editors/theia-app` bundles it).

Every feature calls the `amlbridge` command line, so the editor and the command line always agree. The notation and the commands are described in `docs/amlt.md` in the repository.

## What it does

**CAEX XML (`.aml`)**
- AutomationML language: XML highlighting with CAEX structure, link and reference attributes emphasised, folding, snippets (`ie`, `attr`, `ei`, `link`, `role`) that insert fresh UUIDs.
- Outline of the CAEX file; hover on `RefPartnerSideA/B` shows the element and interface a link points to.
- **AML Canvas**: "Open in AML Canvas" shows signal wiring, hardware channels and sequences as diagrams. Each diagram edit is a small text edit on the open document.

**AMLT text (`.amlt`)**
- Highlighting (Structured Text inside text blocks), outline with typed elements, go to definition and hover on link ends, snippets, errors on the right line.
- "Open as text (AMLT)", "Write CAEX XML (.aml) from text", and an optional lossless XML twin written on save.
- **Element IDs that survive edits**: rename (F2) keeps an element's ID and the IDs below it and updates link ends; on save, IDs of elements renamed or moved by hand follow them and new elements get their IDs pinned; names typed over are flagged while typing; unclear cases show as errors with quick fixes.
- **Models in several files**: `from "x.amlt"` and `part of "..."` are links, errors show in the file they are in, and the light bulb on an element line moves its body to a file of its own or back.
- **Calculations**: the result after each formula while you type, class results on each instance line, requirements marked as holding or not, formula errors in Problems.

**Both**
- Inline diagnostics on open and save: AMLT syntax and reference errors (`amlbridge xml --check`) plus the checks of installed packs (for example AML Control's `amlbridge validate`), placed on the element they name. The strict type check (`amlbridge check`) is command-line only for now.
- AML Workbench Dark colour theme.
- **Pack API** for domain packs: `registerValidator`, `run` and helpers, see `docs/packs.md` in the repository.

Settings: `amlbridge.path`, `amlbridge.validateOnSave`, `amlbridge.amlt.syncXmlOnSave`, `amlbridge.amlt.keepIdsOnSave`, `amlbridge.amlt.showResults`, `amlbridge.showInfo`.

## Setup

1. Install amlbridge from the repository root (`pip install -e .`, plus `pip install -e packs/control` for the control pack) and set `amlbridge.path` if it is not on `PATH`.
2. Build and install the extension: `npm run package`, then `code --install-extension aml-workbench-<version>.vsix` (or `codium`, or Theia's "Install from VSIX").
3. Open `examples/sorting-station/station.amlt` or one of the files in `examples/calc`.

## Develop

`npm test` runs the scanner, AMLT, canvas model, ID and calculation flow tests (the last two drive the real `amlbridge` CLI, so install it first). `node tools/canvas-preview/build.js` builds a self-contained AML Canvas page from an `.aml` file, for showing the diagrams without an editor.

## Branding note

The icon and colours are placeholders, deliberately not the AutomationML logo. Using the AutomationML name or logo in the product name needs permission from AutomationML e.V.
