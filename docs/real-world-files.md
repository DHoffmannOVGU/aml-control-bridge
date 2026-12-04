# Files from other tools

What happens when someone opens an AutomationML file that another tool wrote (the
AutomationML Editor, an engineering tool's export, the association's examples), and what
has been tested.

## What is supported

| | |
|---|---|
| CAEX versions | 2.15 and 3.0. Nothing in the notation depends on the version; elements amlbridge has no keyword for are kept as generic `<Tag>` blocks. |
| Encodings | Whatever the XML declaration says (UTF-8 with or without BOM, ISO-8859-1, ...). Files without an XML declaration. UTF-16 files are read, but saved in amlbridge's own layout (UTF-8). |
| `.amlx` containers | Every command reads an `.amlx` like an `.aml` file: it works on the root document (found through the `RootDocument` relationship, or the only `.aml` part). The other CAEX documents in the container count as libraries, also for `model.amlt` next to `model.amlx`. `amlbridge amlx FILE` lists the parts, `--extract DIR` unpacks them. ZIP64 containers (over 4 GB) are not supported in the editor. |
| Saving | Writing into an existing `.aml` (`amlbridge xml model.amlt -o model.aml`, the editor's "Write CAEX XML") keeps the file's layout: everything that did not change stays byte for byte as it was (BOM, XML declaration, line endings, indentation, quote style, attribute order, attributes spread over lines, character references), and what changed is written in the indentation of its neighbours. A save that changes nothing gives the same bytes. The result is always checked to have exactly the new content; if it ever does not, the file is written in amlbridge's own layout instead. `--fresh-layout` asks for that layout. |
| Saving into `.amlx` | Only the root document part changes (in its own layout, as above). Every other part keeps its content, name, date and compression. Writes go to a temporary file and replace the target in one step. |
| Large files | 47 to 58 MB CAEX files (the OPC UA nodesets) read, convert and save losslessly, but slowly: about a minute and 1.5 to 1.8 GB of memory per file for the whole text round trip. |

In the editor (AML Workbench):

- `.aml` files open as XML text, as before; edits are plain text edits.
- `.amlx` files open in a container view (root document, libraries, attachments, sizes)
  instead of the "binary file" notice. "Edit the root document" opens the XML of the root
  document inside the container (an `amlx:` document); saving it writes that one part back.
  "Open in AML Diagram" and "Open as text (AMLT)" work on the root document as on an `.aml`
  file; "Write CAEX XML" from `model.amlt` writes into `model.amlx` when there is no
  `model.aml` next to it.

## What was tested

`tools/realworld-corpus/run.py` fetches public files at fixed commits and checks each one:
read, CAEX -> AMLT -> CAEX lossless, saved back byte-identical, random edits written in the
file's layout keep exactly the edited content, strict check and diagram model run.

Result on 2026-12-04: 106 distinct files from 11 repositories (AutomationML e.V.'s
AML-UA-XSLT, AMLEditorPlugin, AMLEngine2.1, AMLToolkit, AutomationMLEditor and
automationml-python; hsu-aut's AMLMcp, AMLOpcUa and AMLPetriNet; the xPPU PPR model;
a plug-in playbook). 28 are CAEX 2.15, 75 CAEX 3.0, 7 are `.amlx` containers.

- 103 read; all 103 lossless through AMLT and saved back byte-identical; random edits stayed
  local in all of them.
- 6 containers hold 47 to 58 MB nodesets; with `--large` they are lossless and byte-identical
  too (about a minute each).
- 1 file is not well-formed XML (a broken copy of the AR APC class libraries); it is reported
  with line and column.
- 2 files have the same ID on two elements (they come from a validation suite and are
  invalid on purpose). They read and convert to AMLT, but AMLT refuses to write them back
  until the duplicate is resolved, with a message that names both elements.

Also covered by unit tests (`tests/test_realworld_files.py`, `editors/aml-workbench/test/amlx.test.js`):
a CAEX 2.15 file with BOM, CRLF, two-space indentation, no declaration, single quotes,
multi-line attributes and `&#xD;&#xA;` in text; an ISO-8859-1 file; containers with
relationships in subfolders, stored and deflated parts and data descriptors.

## What was not tested

- Files exported by EPLAN, TIA Portal (Openness / CAx export), COMOS, RobotStudio,
  Process Simulate or other commercial tools. None were available publicly; the closest are
  files written by the AutomationML Editor and the AML Engine.
- `.amlx` containers written by the AutomationML Editor with external references between
  documents inside the container (the tested containers come from the AML Engine and one
  hand-made example).
- Signed containers: a signature part is kept as it is, but changing the root document
  makes the signature invalid. Nothing warns about that yet.
- Large files in the editor itself: VS Code and Theia do not hand documents over 50 MB to
  extensions, so the AML Diagram and validation do not run on them; the XML opens as text.
- The editor's `amlx:` documents were tested in Theia's browser app; the desktop app and
  VS Code were not tried by hand.

## Known gaps found on the way

- The strict check does not yet understand CAEX 3.0 forms that real files use: an
  `InternalLink` partner given as the ID of an interface alone (`RefPartnerSideA="{guid}"`),
  and mirror objects (`RefBaseSystemUnitPath="{guid}"`). It reports them as errors.
- Duplicate IDs block writing XML from AMLT (see above).
- Processing instructions (`<?...?>` inside the document) and mixed content are refused
  with a clear error; none of the tested files has them.
