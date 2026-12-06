# Unreleased
Files from other tools: `.amlx` containers open in a container view (root document, libraries, attachments) instead of the "binary file" notice. "Edit the root document" opens its XML inside the container; saving writes only that part back and keeps every other part as it was. "Open in AML Diagram" and "Open as text (AMLT)" work on a container's root document, and "Write CAEX XML" writes into `model.amlx` when there is no `model.aml`. Writing CAEX XML into an existing file keeps that file's layout (encoding, BOM, line endings, indentation): only the changed lines change. Needs amlbridge with the `amlx` command.

`.aml` files can be edited as AMLT text and in the AML Diagram without a second file. "Open as text (AMLT)" on an `.aml` file shows its text (`station.aml.amlt` in the tab, nothing on disk); all AMLT features work in it, and saving writes `station.aml`. Everything that did not change keeps its bytes (layout, line ends, character references of the tool that wrote the file); changed elements are written in the file's own indentation. The text opens read only if it cannot hold everything in the file, a text with errors is not saved, and a file changed on disk meanwhile is not overwritten. "Open in AML Diagram" on an `.aml` file now edits it (it was read only). "Show the CAEX XML" goes back to the XML. The old behaviour (write a `.amlt` file next to it) is "Convert to an .amlt file". Double-clicking an `.aml` file opens its text; setting `amlbridge.openAmlAs: "xml"` opens the XML instead. Positions dragged in the AML Diagram of an `.aml` file are saved in it as `DiagramPosition` attributes (X, Y) typed by a small interim attribute type library (`AMLWorkbenchAttributeTypeLib`), until an AutomationML library for diagram layout exists. Needs amlbridge with `text --verify --positions` and `xml --stdin --positions`.

# 0.0.11
From the usability walkthrough of 2026-12-04. Writing a model from scratch: Ctrl+Space in AMLT lists the classes you can use (after `from`, after `import`, after `supports` and at the start of a statement), from the installed libraries, the `libs` folder and the file's own libraries; picking a class that is not imported yet adds its import line. An unknown type now says which import line to add, with a quick fix (and "Did you mean ..." for typos). "AML: New AML model" (also in File > New File... and on the welcome page) opens a typed starter model; the `caex` snippet writes the same instead of an AR APC file. `.amlt` files indent by 2 and no longer offer word-based suggestions (UUIDs from the ids table). AML Diagram: dragged positions are saved in the text, in a `layout { }` block at the end of the .amlt (after the ids table, keyed by path; not written to CAEX XML), so they travel with the model; undo moves them back, "Arrange" removes the block; an empty file explains classes and instances with buttons to start, a small model is no longer zoomed past 100 %, and narrow editors give the canvas more room. Imported class names are coloured wherever they are used as types (system unit classes, roles and interface classes each in their own colour). Needs amlbridge with `libs --json`.

# 0.0.10
Starter examples: "AML: Open an example..." (also on the welcome page and in the empty Explorer) copies an example that ships with the editor to `~/AML Examples` (setting `amlbridge.examplesFolder`) and opens it. An existing copy is opened as it is, never overwritten. Shipped: a packaging cell (opens in the AML Diagram), a gearbox assembly (product, process, resource), calculations and typed AML. Domain packs list their own examples in their package.json (`amlWorkbench.examples`). A walkthrough "Get started with AML Workbench" (open an example, text and diagram, check). AML Diagram no longer fails on files with formulas.

amlbridge is found without PATH setup: the desktop app ships its own Python with amlbridge in it and the extension uses it (`AMLBRIDGE_PYTHON`); outside the app the extension tries `amlbridge` on PATH and then `python -m amlbridge` (`py -3` on Windows). `amlbridge.path` is only needed for another amlbridge and wins when set.

# 0.0.9
AML Diagram: a general visual modeling view for `.amlt` files ("Open in AML Diagram"), built with React Flow, next to the domain views (AML Canvas for control, the PPR Behaviour view). Two tabs: **Classes** (create a system unit class by dragging a role from a library, add interfaces by dragging an interface class onto it, add attributes, derive from another class) and **Instances** (drag a class into the canvas or into an element, connect two ports to link them, set attribute values, rename, delete). Role classes, interface classes and attribute types are only picked from libraries, never created. Every change is a small edit of the AMLT text (needed imports are added), so undo, save and diffs work as usual. `.aml` files open read only. Needs amlbridge with the `diagram` command.

# 0.0.8
Calculations in AMLT: the result of each formula is shown next to it while you type, each instance shows the results of its class's formulas on its line, requirements (`require ...`) show whether they hold, and formula errors (unit mismatch, unknown name, circular formulas) go to Problems. Highlighting for `require`, operators and functions; snippets `calc` and `require`. Setting `amlbridge.amlt.showResults`. Needs amlbridge with the `calc` command.

# 0.0.7
Models in several files: `element X from "x.amlt"` takes the body of X from a part file that starts with `part of "..."`. Validation, Write CAEX XML, Sync element IDs and rename (F2) work from any file of the project (the IDs stay in the entry file's ids table, so edits there are applied alongside); errors in other files of the project show up in those files; `from "x.amlt"` and `part of "..."` are links; go to definition finds link ends in other files; the outline shows typed elements (`Motor M1`) and where a body lives. Refactorings (light bulb on an element line): "Move the body to a file of its own" and "Write the body back into this file". Needs amlbridge with the `split`, `join`, `files` and `locate` commands.

# 0.0.6
Element IDs survive renames and moves in AMLT: rename (F2) on an element or interface name keeps its ID and the IDs below it and updates link ends; saving re-attaches the IDs of elements renamed or moved by hand and pins the IDs of new elements (`amlbridge.amlt.keepIdsOnSave`); quick fixes on ID errors; command "AMLT: Sync element IDs". Names changed by typing are flagged on the spot; two names swapped by typing (which would swap IDs) are caught on save, with a one-click fix, and the XML twin waits until it is resolved. Needs amlbridge with the `ids` command.

# 0.0.5
Split into core and domain packs: the control features (AR APC validation, build plan, generators, FORTE test, New AR APC baseline, Structured Text, walkthrough) moved to the AML Control extension (`editors/aml-control`). Validation runs the checks that installed packs register; `activate()` returns the pack API (`apiVersion: 1`).

# 0.0.4
Merged AML Canvas 0.0.1: "Open in AML Canvas" shows .aml files as signal wiring, hardware and sequence diagrams that write back to the file.

# 0.0.3
AMLT text notation (.amlt): highlighting (with Structured Text inside text blocks), outline, go to definition and hover on link ends, snippets, syntax errors and amlbridge diagnostics on the right line, "Open as text (AMLT)" and "Write CAEX XML (.aml) from text" commands, and an optional lossless XML twin written on save. Validate, plan and generate accept .amlt files. Needs amlbridge with the `text` and `xml` commands.

# 0.0.2
Self-contained AutomationML grammar (no dependency on a built-in XML grammar), so it works in Theia without extra extensions.

# 0.0.1
Prototype.
