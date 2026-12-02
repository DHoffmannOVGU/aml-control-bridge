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
