# AMLT: a text notation for AutomationML (prototype 0.1)

AMLT is a readable text form of a CAEX (AutomationML) file. It converts to and
from CAEX XML without losing anything, so the `.aml` file stays the standard
exchange format and the `.amlt` file is what engineers read, write, diff and
review.

```
amlbridge text station.aml -o station.amlt     # XML -> text
amlbridge xml  station.amlt -o station.aml     # text -> XML
amlbridge roundtrip station.aml                # proves XML -> text -> XML loses nothing
amlbridge validate station.amlt                # every command that reads .aml also reads .amlt
```

The sorting station example is in both forms:
[station.aml](../examples/sorting-station/station.aml) (1,504 lines) and
[station.amlt](../examples/sorting-station/station.amlt) (678 lines). Converting
the text back gives the original XML byte for byte.

## Prior art (checked 2026-12-02)

We found no existing text notation for CAEX that converts both ways:

* The AutomationML e.V. tools (AutomationML Editor, AML.Engine) and the
  automationml-python SDK work on the XML or an object model.
* Research treats CAEX as a modelling language (Wimmer, Mayerhofer et al., "On
  the evolution of CAEX: a language engineering perspective"; multi-level
  modelling with AutomationML) and maps it to other models: OWL ontologies
  (for example "Automatic Mapping of AutomationML Files to Ontologies for Graph
  Queries and Validation", arXiv 2504.21694), OPC UA (OPC 30040), and the Asset
  Administration Shell. None of these is a notation people write by hand.
* The closest model is SysML v2, whose textual notation is standard and which
  tools such as Sensmetry's Syside build an editor experience on. AMLT tries the
  same idea for AutomationML.

## The notation in one screen

```
caex 2.15 file "station.aml"                      // CAEXFile header; other XML attributes go in (...)
using AutomationProjectConfigurationInterfaceClassLib as apcIf

instances "APC Instance Hierarchy" {              // InstanceHierarchy
  element "Station controller" {                  // InternalElement (names with spaces are quoted)
    PositionNumber: int = 0                       // Attribute; xs:string is the default type
    Length: double = 3.5 unit "mm"
    element "IO tags" {
      interfaces : apcIf/Tag [DataType, IoType, LogicalAddress, Comment] {   // a table of ExternalInterfaces
        S1_Start  "Bool"  "Input"  0.0  "Start push button (NO)"
      }
      role apcRole/TagTable                       // RoleRequirements
    }
  }
  element Operation : SortingStationComponents/StartStop {     // ": path" = RefBaseSystemUnitPath
    interface Running : extIf/ComponentOutput { DataType = "BOOL" }
  }
  link "IO tags".S1_Start -> Operation.Start "Link 01"         // InternalLink by path, not by ID
}

unitclasslib SortingStationComponents {
  unitclass StartStop {
    Body = """
      IF Start AND Stop THEN Running := TRUE; END_IF;
      """ { Language = "ST" }                     // text block; the editor highlights it as ST
    supports extRole/ComponentType                // SupportedRoleClass
  }
}

ids {                                             // IDs live here, keyed by path, like a lock file
  "APC Instance Hierarchy"/"Station controller" = "35632103-8403-5fff-9489-cf47a22297b5"
}
```

| CAEX | AMLT |
|---|---|
| InstanceHierarchy, SystemUnitClassLib, RoleClassLib, InterfaceClassLib, AttributeTypeLib | `instances`, `unitclasslib`, `roleclasslib`, `interfaceclasslib`, `attributetypelib` |
| InternalElement, SystemUnitClass, RoleClass, InterfaceClass | `element`, `unitclass`, `roleclass`, `interfaceclass`, with `: base path` |
| ExternalInterface | `interface Name : class path`, or a row of an `interfaces [...]` table |
| Attribute (Value, DefaultValue, Unit, Description, nested attributes) | `Name: type = value default value unit "u" { ... }` |
| RoleRequirements, SupportedRoleClass | `role path`, `supports path` |
| InternalLink | `link A.Port -> B.Port "name"` |
| Description, Version | `doc "..."`, `version "..."` |
| AdditionalInformation (AutomationMLVersion, WriterHeader, document versions) | `automationml`, `writer { ... }`, `recommendations { ... }` |
| XML comments | `// one line` or `/* exact text */` |
| anything else | `<Tag>(Key = "value") = "text" { ... }` |

## Design decisions

1. **Lossless first.** Every XML construct has a form, with the generic
   `<Tag>` form as the fallback, so any CAEX 2.15 or 3.0 file converts. The test
   suite checks the round trip on the station, the extension library and a CAEX
   3.0 file full of edge cases (nested interfaces, constraints, comments,
   duplicate names, keyword names, odd whitespace in values).
2. **IDs out of the way.** UUIDs make up much of the noise in CAEX. AMLT keeps
   them in an `ids` table at the end. An element whose path is not unique keeps
   its ID inline (`element Twin id "..."`). A new element written without an ID
   gets a deterministic UUID (version 5 of file name and path), so authoring
   never means inventing UUIDs. Renames, moves, reorders and merges keep IDs;
   see [Element IDs when the text changes](#element-ids-when-the-text-changes).
3. **Links by name.** `RefPartnerSideA="ed01...:Channel_DI_0"` becomes
   `"DI 16x24VDC_1".Channel_DI_0`, the shortest path that is unique in the file.
4. **Tables for repeated interfaces.** Three or more sibling interfaces of the
   same class with the same simple attributes print as a table, which is how
   engineers already think about IO lists and FB interfaces.
5. **Aliases for long library names**, chosen automatically (`apcIf`, `extRole`).
6. **The XML layout is fixed** (tabs, `<Tag />`), the one amlbridge writes. A
   file written by another tool comes back with the same content but possibly a
   different layout; `amlbridge roundtrip` reports which.

## Element IDs when the text changes

The ids table is keyed by path, and a rename or a move changes the path. The rule is
that an element keeps its ID through a rename, a move or a reorder, however the edit
is made, and that no element ever gets a new ID without anyone noticing.

| Edit | What happens |
|---|---|
| Reorder siblings | Nothing to do: the key is the path, not the position. Same-named siblings keep their IDs inline. |
| Rename with the editor (F2) or `amlbridge ids rename FILE PATH NEW` | The element is renamed, the keys of it and of everything below it follow, link ends that would point elsewhere or become ambiguous are rewritten, and links to a renamed interface follow it. The ID of every element is checked to be unchanged before anything is written. |
| Rename or move by hand (any text editor), then save in the editor or run `amlbridge ids sync FILE` | Entries whose path is gone are re-attached to the element they evidently belong to: under the same parent with a new name, or with the same name under a new parent. A renamed or moved container takes the entries of its children along. Several candidates are decided by where the former children reappear. |
| Rename by hand, then convert without syncing | `amlbridge xml` stops with an error that names the likely new path and the fix. It does not guess. |
| Two renames in one place, or a rename and a move at once | Reported as unclear, with the candidates. The person edits the key in the table (or uses F2 next time). |
| Delete an element | Its entry is reported. Delete the line, or `amlbridge ids sync --drop-deleted`. |
| New element | Its ID comes from the path until it is pinned: `amlbridge ids sync`, saving in the editor, or `amlbridge xml` writing XML adds it to the table (`--no-pin` turns that off). After that a rename cannot change it, and changing the `file` name in the header does not either. New same-named siblings get distinct IDs, written inline. |
| Copy and paste an element with an inline ID | Error: the ID is used twice. |
| Swap two names by typing | Warned while typing and on save in the editor; `ids check --since HEAD` in CI. The fix gives the IDs back to the elements (see below). |
| git merge | Conflicts inside the ids table are resolved by `ids sync` keeping the lines of both sides; an entry left stale by a rename on one side is dropped when its ID is attached elsewhere; one path with two different IDs is reported. Conflicts in the model above the table are left to the person. |

`amlbridge ids check FILE` reports all of this without changing the file (exit code 1
when something needs doing), for CI.

Names typed over by hand are the one case the table alone cannot see: if two elements
swap names by typing, the table says the element called A is now the one in the other
place, so the IDs would swap with the names. This is caught by comparing with an earlier
version of the file:

* In the editor, a name changed by typing gets a warning on the spot (compared with the
  last clean save), with a quick fix that keeps the IDs with the elements. Saving with
  swapped names warns again, offers the same fix, and does not write the XML twin until
  it is resolved. F2 renames are not flagged.
* On the command line, `amlbridge ids check FILE --since HEAD` (or `--previous OLD.amlt`)
  reports swaps against git or another version, and `amlbridge ids sync --since HEAD
  --fix-swaps` gives the IDs back. Elements are recognised by their content (type,
  attributes, children); two elements with identical content cannot be told apart, and
  then the warning while typing is the only guard. Classes and libraries cannot be renamed with F2 yet, because
other elements refer to them by path; a hand rename of a class is re-attached by
`ids sync` like any other.

## Editor support

AML Workbench 0.0.3 adds the `amlt` language: highlighting (Structured Text
inside text blocks), outline, go to definition and hover on link ends,
snippets, syntax errors and amlbridge diagnostics on the right line, the
commands "Open as text (AMLT)" and "Write CAEX XML (.aml) from text", and an
optional XML twin written on every save (`amlbridge.amlt.syncXmlOnSave`).
AML Workbench 0.0.7 handles models in several files (see [Models in several
files](#models-in-several-files-added-2026-12-02)). AML Workbench 0.0.6 keeps element IDs: rename with F2, `ids sync` on save
(`amlbridge.amlt.keepIdsOnSave`), quick fixes on ID errors and the command
"AMLT: Sync element IDs".

## Where this could go

* **A Langium grammar** (MIT, TypeScript) for the same notation would give a
  real language server: completion of class paths from the libraries, rename
  of classes along with their references, and the whole thing running in the
  browser, which fits the Theia web version.
* **Domain profiles on top of the core notation**: sugar for AR APC hardware,
  for component types and sequences, or for references stored in attribute
  values (`AssignedController`), all still lossless.
* **Library-aware checking**: knowing the AR APC and AutomationML base
  libraries would let the editor say which attributes a role expects.
* **Diagrams from the same model**: a visual editor and the text are two views
  of one CAEX file.

## Typed AML (added 2026-12-02)

A class imported from a library becomes a keyword, so a model says `Sensor B1`
or `Motor M1` instead of `element`:

```
from AutomationMLCSRoleClassLib import Sensor, Actuator    // role classes -> RoleRequirements
from DeviceLib import Motor, LightBarrier                  // unit classes -> RefBaseSystemUnitPath
from AutomationMLInterfaceClassLib import PPRConnector     // interface class of an ExternalInterface

Motor M1 { RatedPower: double = 0.75 unit "kW" }
```

**Installed libraries.** The AutomationML standard libraries ship inside
amlbridge as AMLT files (`src/amlbridge/amlt/stdlib`), like the standard library
of a programming language, so they can always be imported. Project libraries are
`.amlt` or `.aml` files in a `libs` folder next to the model, or given with
`--lib`. `amlbridge libs` lists what is installed and `amlbridge libs NAME`
lists the classes of one library. An import names the library and the class;
the tool finds the class inside the library, knows whether it is a role, unit or
interface class, and writes the full path into the XML. A unique ending of the
library name is enough (`from ExtendedRoleClassLib import Site`). For a library
that is not installed, the import can be spelled out:
`from Lib/Parent import roles Name`.

**Strict check.** `amlbridge check FILE` verifies that every element has a
type, every class exists in an installed library, elements only carry attributes
their classes declare (with the declared data type and a valid value), and links
connect existing, compatible interfaces. Examples: [examples/typed](../examples/typed).

Open points: instance attributes still repeat type and unit; interfaces that
come from the class are not yet copied onto the instance when writing XML (the
standard expects that); CAEX `ExternalReference` entries for imported library
files are not written yet; AR APC libraries are not pre-installed yet.

Prior art found later: the modelscript project (AGPL-3.0) contains an
experimental AutomationML DSL grammar. Not evaluated in depth.

## Models in several files (added 2026-12-02)

A model can be split into files the way code is split into modules. A container (an
instance hierarchy, an element, a class or a library) takes its body from a file of its
own, the way a Rust `mod` declaration takes its body from a file:

```
// station.amlt: the model file (it has the caex header and the ids table)
instances "APC Instance Hierarchy" {
  AutomationProject SortingStation {
    Subnet PN_1 { ... }
    Device "Station controller" from "hardware/controller.amlt"
    ControlApplication ControlApplication from "control/application.amlt"
    link "IO tags".S1_Start -> Operation.Start "Link 01"        // links reach into any file
  }
}
unitclasslib SortingStationComponents from "types/components.amlt"
```

```
// control/application.amlt: a fragment
fragment

using APCBridgeExtRoleClassLib as extRole
from extRole import roles ComponentInstance
from SortingStationComponents import units ConveyorDrive, Pusher, SortSequence, StackLight, StartStop

StartStop Operation { ... }
SortSequence Sorter { ... }
```

The whole sorting station split this way is in
[examples/split-station](../examples/split-station): six files, and `amlbridge xml` on
any of them gives the original `station.aml` byte for byte.

### The rules

* `<head> from "file.amlt"` replaces `{ ... }` after any instance hierarchy, element
  (typed or not), class or library head. Interfaces stay with their element. The path is
  relative to the file that says it. Fragments can use fragments.
* A fragment starts with the word `fragment`, then its own `using` and `from` lines, then
  what would otherwise be written between the braces. No `caex` header, no `ids` table.
  The word says that the file is a piece of structure, not a complete AML file; it does not
  say where the piece is used.
* A fragment can be used several times (`element Cell1 from "cell.amlt"`,
  `element Cell2 from "cell.amlt"`). Each use is a copy with its own path
  (`Plant/Cell1/Robot`, `Plant/Cell2/Robot`) and so its own IDs. A link end written inside
  the fragment (`link Robot.Out -> Belt.In`) is looked up inside the element that uses it
  first, so each copy links its own robot to its own belt.
* Imports are per file, as in Python: a file imports what it uses, and nothing leaks into
  the files it includes. A library that lives in its own fragment can be imported by
  name from every file of the project (`from DeviceLib import Motor`), like an installed
  one.
* The project is one model: element paths, link ends (`"IO tags".S1_Start`), the
  shortest unique path rule and the strict check work across all its files. Each file
  can hold one body, and a file cannot include itself.
* Every command accepts any file of the project: `amlbridge xml control/application.amlt`,
  `check`, `ids sync`, ... Started from a fragment, amlbridge looks in the folders above
  (up to four levels) for model files (`caex`) that use it. One model: that model is used.
  None: the fragment is checked on its own (syntax and imports). Several: the command asks
  to be run on one of them. Errors and findings name the file and line they are in.

### IDs

The model file holds the only `ids` table, keyed by the full element path, and a new
element's derived ID comes from the model's `file` name and its path. Neither knows about
files, so **moving an element into another file never changes its ID** and needs no ids
entry to change. A name inside a fragment that is used twice is written once, so renaming
it renames it in every use (and both ids entries follow). Renames and moves inside fragments work as described in [Element IDs
when the text changes](#element-ids-when-the-text-changes): F2 in a fragment renames
there and updates the link ends and table keys in the other files, and `ids sync` (from
any file) re-attaches the IDs of elements renamed by hand. Inline IDs (`id "..."`, for
same-named siblings) stay with their element in its file.

### How it relates to CAEX XML

A multi-file AMLT project is **one CAEX document**: `amlbridge xml` writes one standard
`.aml` file, the same as for a single-file model, and that is what other tools read. The
files are an authoring structure, like source files that compile into one artefact.
`amlbridge text station.aml -o station.amlt`, when `station.amlt` is already the model file of
a multi-file project, writes the XML back into the same files (same split, fresh content;
`--flat` gives one file). `amlbridge roundtrip station.amlt` checks that text, XML and text
again lose nothing.

CAEX has its own multi-file mechanism, `ExternalReference` with an alias, which points
from one CAEX file into another and is meant for shared libraries. Tool support for it is
uneven: many tools do not resolve it, and IDs and paths across files are easy to break.
AMLT does not map its files to CAEX files for that reason. The place where
`ExternalReference` belongs is libraries shared between projects (the `libs` folder and
installed libraries), and writing it for those is an open point, separate from splitting
one model.

### Refactorings

```
amlbridge split station.amlt SortingStation/ControlApplication --to control/application.amlt
amlbridge join  station.amlt SortingStation/ControlApplication
amlbridge files control/application.amlt          # the files of the project
```

`split` moves the body of an element into a new fragment (default name: the element name
in kebab case) with the `using` and `from` lines that body needs. `join` writes it back,
merging the imports; it refuses a fragment that is used more than once. Both check that the CAEX XML, IDs included, stays byte for byte the
same before they write anything. In AML Workbench both are on the light bulb of an element
line ("Move the body to a file of its own", "Write the body back into this file").

### Fragments and SystemUnitClasses

A fragment used twice is text reuse. In the XML each use is a plain copy, and nothing
says that `Cell1` and `Cell2` are the same kind of thing. AutomationML's own reuse is a
SystemUnitClass with instances of it (`RefBaseSystemUnitPath`). AMLT can write that today
(`Cell Cell1` with `Cell` imported from a unit class library), but only the reference: the
class's content is not copied into the instance.

The natural next step (proposed, not built) is that an instance written as `Cell Cell1`
gets the class content copied in when the XML is written, each copy with its own IDs and
the same scoped link lookup that fragments use. That is reuse with AML's concept and its
traceability (every copy points to its class), and fragments would stay what they are now:
a way to spread one model over files.

### Choices that could reasonably go the other way

1. **Split points are containers, not arbitrary blocks.** A file holds the body of one
   named container, so every file has an obvious place in the tree and the outline of the
   including file still shows every element. The alternative is a textual
   `include "x.amlt"` that splices any statements in place (C style); it would allow two
   libraries in one file or half the links of an element in another, at the price of files
   whose meaning depends on where they are included.
2. **A fragment does not name its model.** The first version had `part of "<includer>"`
   (as in Dart); it was dropped because it repeats what the model says and rules out using
   a fragment twice. The price is a search for the model when a tool starts from a
   fragment (see the rules).
3. **Imports per file.** A part does not see the imports of the file that includes it.
   SysML v2 lets nested namespaces see the names of enclosing ones; that saves repeated
   import lines but makes a file's types depend on its includer.
4. **One ids table in the model.** One lock file per project, like `Cargo.lock`, keeps IDs
   independent of the file layout. The cost is that all ID lines (and their merge
   conflicts) live in one file. Per-file tables keyed by file-relative paths would spread
   them out, but then moving an element between files would move its ID lines too.
5. **One CAEX file out.** Splitting is not mirrored as CAEX files linked by
   `ExternalReference` (see above). That could be an export option later if a tool needs it.

Known limits: rename and ID sync read the other files of the project from disk, so unsaved
changes in another open file are not seen; libraries written inline in a file (not in their
own fragment) are imported with the explicit form `from Lib import units X`, as before.
