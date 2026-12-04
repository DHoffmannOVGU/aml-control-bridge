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

**AML Diagram** (`.amlt`; `.aml` read only)
- "Open in AML Diagram": a general visual modeling view built with React Flow. Users model what AutomationML users model: system unit classes and instances of them. Role classes, interface classes and attribute types come from libraries (the AutomationML standard libraries, pack libraries, a `libs` folder) and are only picked.
- **Classes** tab: drag a role onto the canvas to create a system unit class that supports it, drag an interface class onto a class to give it an interface, add attributes in the side panel, derive a class from another one.
- **Instances** tab: the instance hierarchy as nested boxes with their interfaces as ports. Drag a class from the palette onto the canvas or into an element, connect two ports to link them, set attribute values, rename and delete.
- Every change is one operation that `amlbridge diagram --edit` turns into a small edit of the AMLT text (imports are added as needed), so the text stays the model: undo, save, diffs and the text editor work as usual. Dragged positions are kept per editor, not in the file.

**Both**
- Inline diagnostics on open and save: AMLT syntax and reference errors (`amlbridge xml --check`) plus the checks of installed packs (for example AML Control's `amlbridge validate`), placed on the element they name. The strict type check (`amlbridge check`) is command-line only for now.
- AML Workbench Dark colour theme.
- **Starter examples**: "AML: Open an example..." (also on the AML Workbench welcome page and in the empty Explorer) copies an example that ships with the editor to `~/AML Examples` and opens it: a packaging cell (in the AML Diagram), a gearbox assembly (product, process, resource), calculations, typed AML. Packs add theirs (AML Control: the sorting station). An existing copy is reopened as it is, never overwritten.
- **AI assistants**: the AML tools (read, check and edit models, find and describe library classes) are offered to the editor's AI assistants as an MCP server per workspace folder (`amlbridge mcp`), for example to VS Code's agent mode. "AML: Connect an AI assistant..." sets up Claude Code, Cursor or any other MCP client for the open folder and writes `AGENTS.md` with the guide for assistants. No model or key is included. See `docs/ai-assistants.md` in the repository.
- **Pack API** for domain packs: `registerValidator`, `run` and helpers, see `docs/packs.md` in the repository.

Settings: `amlbridge.path`, `amlbridge.examplesFolder`, `amlbridge.validateOnSave`, `amlbridge.amlt.syncXmlOnSave`, `amlbridge.amlt.keepIdsOnSave`, `amlbridge.amlt.showResults`, `amlbridge.ai.mcpServer`, `amlbridge.showInfo`.

## Setup

1. Install amlbridge from the repository root (`pip install -e .`, plus `pip install -e packs/control` for the control pack) The extension looks for it in this order: `amlbridge.path` if you set it, the amlbridge that comes with the desktop app, `amlbridge` on `PATH`, then `python -m amlbridge` (`py -3 -m amlbridge` on Windows), which also finds a pip install whose Scripts folder is not on `PATH`.
2. Build and install the extension: `npm run package`, then `code --install-extension aml-workbench-<version>.vsix` (or `codium`, or Theia's "Install from VSIX").
3. Run "AML: Open an example...", or open any file in the repository's `examples` folder.

## Develop

Starter examples are listed in `package.json` under `amlWorkbench.examples`, each with its `source` folder in the repository. `vscode:prepublish` (and the Theia app's `npm run plugins`) copies them into `examples/` inside the extension with `tools/bundle-examples.cjs`; run from the repository, the source folders are used directly.

`npm test` runs the scanner, AMLT, canvas model, ID, calculation flow, diagram and starter example tests (the last two drive the real `amlbridge` CLI, so install it first). `node tools/canvas-preview/build.js` builds a self-contained AML Canvas page from an `.aml` file, for showing the diagrams without an editor.

The AML Diagram webview is a React Flow app in `webview/` (bundled with esbuild; the bundle in `media/diagram` is committed, so packaging the extension needs no build step). After changing it: `npm run build:webviews`. `node tools/diagram-preview/serve.js FILE.amlt` serves the view in a plain browser next to the AMLT text, with amlbridge as the backend (edits stay in memory unless `--write` is given).

## Branding note

The icon and colours are placeholders, deliberately not the AutomationML logo. Using the AutomationML name or logo in the product name needs permission from AutomationML e.V.
