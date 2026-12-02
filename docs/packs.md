# Core and domain packs

AutomationML covers the whole engineering chain: plant topology, mechanics, electrical,
product / process / resource, control. The repository therefore has a domain-neutral **core**
and **packs** that each bring one discipline. Control with AR APC is the first pack.

| Layer | Python | Editor |
|---|---|---|
| Core | `amlbridge` (`src/amlbridge`): AMLT text notation, typed check, standard libraries, CAEX round trip, diagnostics, pack loading, `amlbridge` command | `editors/aml-workbench`: `.aml` and `.amlt` languages, outline, AMLT features, AML Canvas, validation pipeline, pack API |
| Control pack | `amlbridge-control` (`packs/control`): AR APC reader, build plan, 4diac, PLCopen XML and truST generators, FORTE client | `editors/aml-control`: AR APC check, build plan, generators, FORTE test, Structured Text |
| PPR pack | `amlbridge-ppr` (`packs/ppr`): OpenPPR library, flow net, flow simulation (`amlbridge flow`) | `editors/aml-ppr`: Behaviour view, PPR check |

Rule: **the core never imports a pack** (a test enforces it on the Python side). Packs import
the core. The core works with no pack installed; CI runs it that way first.

## Python: entry points

A pack is a normal Python distribution with an entry point in the `amlbridge.packs` group
that names a `amlbridge.packs.Pack` object:

```toml
# packs/control/pyproject.toml
[project.entry-points."amlbridge.packs"]
control = "amlbridge_control:PACK"
```

```python
# packs/control/src/amlbridge_control/__init__.py
PACK = Pack(
    name="control",
    title="Control (AR APC 1.4.0 -> 4diac FORTE, PLCopen XML / truST)",
    version=__version__,
    add_commands=_add_commands,   # adds validate, plan, generate to `amlbridge`
    libraries=_libraries,         # APC-Bridge-Ext becomes importable in every model
)
```

A pack contributes:

* **Commands.** `add_commands(subparsers)` adds sub-commands to `amlbridge`. Each sets
  `func`, which gets the parsed arguments and returns the exit code. A name that clashes
  with the core or another pack is an error.
* **Libraries.** `.aml` or `.amlt` files that are installed next to the AutomationML standard
  libraries, so models can `from APCBridgeExtRoleClassLib import ...` and typed keywords and
  the strict check know the classes. `amlbridge libs` shows where each library comes from.

The core API a pack uses today is small: `amlbridge.diagnostics` (the shared diagnostic
format, also what the editor parses), `amlbridge.amlt` (text, XML, libraries, check) and
`amlbridge.packs`.

`amlbridge packs` lists what is installed. Installing is `pip install`: in this repository
`pip install -e ".[dev]" -e packs/control -e packs/ppr`.

The PPR pack was built from this description with no change to the core or the pack API,
which is the test the split was meant to pass. Its pattern for a pack with a view: the
Python side turns the model into a small published JSON intermediate (the *flow net*, like
the control pack's build plan), and the editor side only reads that intermediate through
`run()` and draws it. Two packs share one command line and one model can use the libraries
of both.

## Editor: extension dependency and a small API

A pack is a separate VS Code / Theia extension that declares
`"extensionDependencies": ["amlbridge.aml-workbench"]` and uses the API the core returns
from `activate()`:

```js
const core = vscode.extensions.getExtension('amlbridge.aml-workbench').exports; // apiVersion 1
core.registerValidator({ name: 'control', args: (file) => ['validate', file] });
```

| API | Use |
|---|---|
| `registerValidator({ name, args(file), languages? })` | an `amlbridge` command the core runs on open and save of `.aml` / `.amlt`; findings in the diagnostic line format are placed on the element whose ID they name |
| `run(args, cwd)` | run `amlbridge` (respects the `amlbridge.path` setting) |
| `targetAml(uri)`, `output`, `cfg()`, `notFound(res)`, `validate(doc)` | helpers for commands |

Commands, menus, settings, snippets, languages (Structured Text) and walkthroughs are
contributed in the pack's own `package.json`, so a VS Code user sees exactly the packs they
installed. The Theia app bundles the core and both packs
(`editors/theia-app/scripts/copy-plugins.cjs`).

## Not split yet

* **AML Canvas views.** The canvas lives in the core. Its hardware, wiring and sequence views
  read AR APC structures, so they are control flavoured. Next step: a view registry in the
  canvas so packs add views and the core keeps the generic ones (hierarchy, links).
* **Structured Text inside AMLT.** The AMLT grammar embeds `iec-st` for ST blocks; the ST
  grammar itself comes from the control pack, so without it those blocks are plain text.
* **`validate` as a core command.** Today `amlbridge validate` is the control pack's AR APC
  check and `amlbridge flow check` the PPR pack's. With two packs now, `validate` could
  become a core command that runs the checks of every pack whose libraries a model uses,
  plus the typed check.
* **A broken pack's commands.** A pack that fails while adding its commands stops the
  `amlbridge` command line; loading is already guarded, adding commands is not yet.
* **Example station.** `examples/sorting-station` is an AR APC model but stays at the
  repository root because the core uses it to test the AMLT round trip.
