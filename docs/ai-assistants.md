# AI assistants and agents

AML Workbench lets an AI assistant work on AML models the way VS Code lets one work on
code: the assistant reads a model, looks up library classes, edits the model and runs the
check, through the same operations the editor uses. There are two ways in, with the same
tools behind them:

| | How | For |
|---|---|---|
| **MCP** | `amlbridge mcp`: a [Model Context Protocol](https://modelcontextprotocol.io) server on stdin/stdout | assistants in an editor (VS Code agent mode, Theia AI), Claude Code, Claude Desktop, Cursor, any MCP client |
| **Command line** | `amlbridge tool NAME '{json}'`, `amlbridge check --json`, `amlbridge guide` | agents that work through a shell |

No model provider and no key ship with AML Workbench: the assistant is the user's own.

## The rule every assistant follows

Users model system unit classes and instances of them. Role classes, interface classes and
attribute types come from the AutomationML association and other library authors and are
outside the editing scope. The tools enforce it: `aml_write_model` refuses a text that would
create or change a role class, interface class or attribute type library (a file that already
carries such libraries, as CAEX files often do, can still be edited elsewhere), and the edit
operations only create system unit classes and instances. Assistants are pointed at
`aml_find_classes` and `aml_describe_class` instead.

## Tools

| Tool | What it does |
|---|---|
| `aml_guide` | the guide for assistants: AMLT in one screen, the rules, how to work ([guide.md](../src/amlbridge/agent/guide.md)) |
| `aml_list_models` | the `.amlt`, `.aml` and `.amlx` files of the workspace |
| `aml_list_libraries`, `aml_library_classes` | the installed libraries and their classes |
| `aml_find_classes` | search library classes by name or description ("motor", "conveyor") |
| `aml_describe_class` | attributes with type, unit and default (also inherited and from roles), interfaces, supported roles, base classes, how to import it |
| `aml_read_model` | a model as AMLT text (`.aml` is converted for reading), optionally with line numbers |
| `aml_outline` | the structure as JSON: hierarchies, elements with class, roles, interfaces, values; links; own classes |
| `aml_check` | the strict type check, also of a draft text that is not written yet |
| `aml_calc` | formula results and whether requirements hold |
| `aml_edit` | structured edits (the operations of the AML Diagram: add instance, hierarchy, class, interface, attribute; set value; link; delete; rename with IDs kept), all or nothing, minimal text change |
| `aml_write_model` | create a model or replace its text; parsed and checked first |
| `aml_convert` | AMLT to CAEX XML and back, lossless |

Every tool works inside one folder (the folder the server is started in, or `--root`) and
refuses paths outside it. Tools that change files take `dry_run`; every change is parsed
before it is written, and the result carries the unified diff and the check result, so an
assistant sees what it did and what is still wrong. The server also offers the guide as
its MCP instructions and as the resource `amlbridge://guide`, and two prompts,
`model_plant` and `review_model`.

## In the editor

The AML Workbench extension registers one MCP server per workspace folder with the editor
(`vscode.lm.registerMcpServerDefinitionProvider`; VS Code 1.101 or later, and Theia, whose
plugin API has the same call). In VS Code the AML tools then show up in the chat's tool list
in agent mode without any setup. Setting `amlbridge.ai.mcpServer` turns this off. The server
runs the same amlbridge the editor uses (in the desktop app: the bundled Python).

**AML: Connect an AI assistant...** sets up assistants that run next to the editor. For the
open folder it writes `.mcp.json` (Claude Code), `.cursor/mcp.json` (Cursor) or
`.vscode/mcp.json` (a VS Code without the extension), and `AGENTS.md` with the guide (Claude
Code gets a `CLAUDE.md` that includes it), or copies the configuration for Claude Desktop or
another client. Existing content of those files is kept; the guide in `AGENTS.md` sits
between markers and is updated in place. The configuration names this computer's amlbridge,
so keep it out of version control if others use other machines.

## By hand

Any MCP client:

```json
{ "mcpServers": { "aml": { "command": "amlbridge", "args": ["mcp", "--root", "/path/to/models"] } } }
```

Claude Code: `claude mcp add aml -- amlbridge mcp --root /path/to/models`.

From a shell, for example in a CI job or an agent without MCP:

```
amlbridge tool --list                                         # the tools and their input schemas
amlbridge tool aml_find_classes '{"query": "light barrier"}'
amlbridge tool aml_edit '{"file": "cell.amlt", "operations": [
  {"op": "addElement", "parent": "Plant/Sorting", "cls": "DeviceLib/Motor", "name": "M2"}]}'
amlbridge check cell.amlt --json
amlbridge guide > AGENTS.md
```

`amlbridge tool` prints the tool's JSON result (exit code 0) or `{"error": ...}` (exit code 1).

## Not yet

* An AI chat panel inside the desktop app (Theia AI): the extension already registers the
  AML tools, so the panel would find them; whether and how the app gets one is open.
* `.amlx` containers and editing `.aml` files directly: the tools read `.aml` and edit
  `.amlt`; `aml_convert` goes between them.
* Comparing versions (`amlbridge diff`) as a tool, once that command is on `main`.
