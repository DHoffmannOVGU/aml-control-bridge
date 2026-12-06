# AMLT: a text notation for AutomationML

AMLT is a readable text form of a CAEX (AutomationML) file. It converts to and
from CAEX XML without losing anything, so the `.aml` file stays the standard
exchange format and the `.amlt` file is what engineers read, write, diff and
review.

```
amlbridge text station.aml -o station.amlt     # XML -> text
amlbridge xml  station.amlt -o station.aml     # text -> XML
amlbridge roundtrip station.aml                # proves XML -> text -> XML loses nothing
amlbridge check station.amlt                   # strict type check; every command reads .aml and .amlt
```

You do not need an `.amlt` file to use AMLT. In the editor, an `.aml` file opens as AMLT text
(and in the AML Diagram) directly, and saving writes the `.aml` file, with everything you did
not change left byte for byte as it was. See [editing an .aml file as text](#editing-an-aml-file-as-text).

The sorting station example is in both forms:
[station.aml](../examples/sorting-station/station.aml) (1,504 lines) and
[station.amlt](../examples/sorting-station/station.amlt) (663 lines). Converting
the text back gives the original XML byte for byte.

AMLT is a prototype (notation version 0.1, `amlbridge.amlt.VERSION`); the notation can
still change.

Contents: [the notation in one screen](#the-notation-in-one-screen) ·
[typed AML](#typed-aml) · [element IDs](#element-ids-when-the-text-changes) ·
[editing an .aml file as text](#editing-an-aml-file-as-text) ·
[models in several files](#models-in-several-files) ·
[instances of a class](#instances-of-a-class) · [calculations](#calculations) ·
[commands](#commands) · [editor support](#editor-support) ·
[design decisions](#design-decisions) · [prior art](#prior-art-checked-2026-12-02) ·
[open points](#open-points-and-where-this-could-go)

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

## Typed AML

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

## Editing an .aml file as text

AMLT is a way to look at a CAEX file, not a second format you have to adopt. There are two ways
to work with it, and they can be mixed in one team:

| | The `.aml` file is the truth | `.amlt` files are the truth |
|---|---|---|
| Files | only `station.aml` | `station.amlt` (and part files); `station.aml` is written from it on save |
| How | open the `.aml` file (it opens as text) or "Open in AML Diagram", edit, save | "Convert to an .amlt file", then work in the `.amlt` files |
| What gets saved | `station.aml`, changed only where the model changed | `station.amlt`; the `.aml` twin follows |
| Best for | files exchanged with other tools (AutomationML Editor, EPLAN, TIA Portal), reviews of other people's files | models written by hand, split into files, kept in Git as text |

### What saving the text does to the .aml file

Saving the text of `station.aml` runs `amlbridge xml ... -o station.aml`: the text is turned
into CAEX and written into the existing file in that file's layout (see
[real-world-files.md](real-world-files.md)).

* An element whose content did not change is copied byte for byte: its indentation, line ends,
  attribute order, quotes and character references (`M&#xFC;ller`) stay as the other tool
  wrote them. Saving an unchanged text gives the same file, byte for byte.
* A changed value changes the line of that value. A renamed element changes its start tag
  (its ID stays). A new element is written in the indentation, indent step and line ends of
  its neighbours. A deleted element leaves no gap.
* The result is read back and compared with the text. If the layout of the file could not be
  kept (an unusual encoding, for example), the file is written in the amlbridge layout; the
  content is right either way.

Some guards, because the `.aml` file is the only copy:

* Before the text opens, `amlbridge text --verify` checks that the text holds everything in
  the file. If it does not, the text opens read only and names what it cannot hold.
* A text with errors is not saved; the save fails with the first error and the `.aml` file
  stays as it was.
* If the `.aml` file changed on disk since the text was opened (another program, a
  `git checkout`), the save is refused instead of overwriting that change. An open text
  without unsaved changes simply reloads.
* An `.aml` file is one file, so its text cannot be split into part files (`from "x.amlt"`).
  Convert it to an `.amlt` file for that.

An `.amlx` container works the same way: its text is the text of its root document, and saving
writes only that part back into the container; libraries and attachments in it stay as they are.

Imports work as in any AMLT text: `from AutomationMLCSRoleClassLib import Sensor` makes the
class a keyword. The `.aml` file then refers to the class by its path, as CAEX does; whether
the library itself is written into the file is the business of the libraries, not of the view.

Positions dragged in the AML Diagram are saved in the `.aml` file too: as an attribute
`DiagramPosition` with the sub-attributes `X` and `Y` on each placed element or system unit
class, typed by `AMLWorkbenchAttributeTypeLib/DiagramPosition` from a small attribute type
library that is added to the file with the first position (CAEX 2.15 has no attribute type
libraries, so there the attribute is untyped). In the text they show as the usual layout block,
not as attributes. This is an interim solution (David, 2026-12-06): an AutomationML library for
diagram layout is expected, and only the names in `src/amlbridge/amlt/positions.py` need to
change for it. "Arrange" (no positions) takes the attributes and the library out again.
(`amlbridge text --positions`, `amlbridge xml --positions`.)

An `.aml` file opens as its text right away, with "Show the CAEX XML" one click away (David's
call, 2026-12-04). The setting `amlbridge.openAmlAs: "xml"` opens the XML instead, with the text
one click away.

On the command line the same is:

```
amlbridge text station.aml --verify > station.txt   # exit code 3: the text cannot hold all of it
# ... edit ...
amlbridge xml station.aml.amlt --stdin -o station.aml < station.txt
```

(`station.aml.amlt` only names the text for messages and relative paths; with `--stdin` no
such file is read or written.)

## Models in several files

A model can be split into files the way code is split into modules. A container (an
instance hierarchy, an element, a class or a library) takes its body from a file of its
own, the way a Rust `mod` declaration takes its body from a file:

```
// station.amlt: the entry file (it has the caex header and the ids table)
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
// control/application.amlt: a part file
part of "../station.amlt"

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
  relative to the file that says it. Parts can include parts.
* A part file starts with `part of "<the file that includes it>"`, then its own `using`
  and `from` lines, then what would otherwise be written between the braces. No `caex`
  header, no `ids` table.
* A part file belongs to one place: a second `from "cell.amlt"` is an error. Splitting is
  for structure, such as a whole instance hierarchy (`instances Plant from
  "plant/hierarchy.amlt"`) or the inner structure of a resource (`element Robot from
  "robot.amlt"`). Anything used more than once is a SystemUnitClass (see below).
* Imports are per file, as in Python: a file imports what it uses, and nothing leaks into
  the files it includes. A library that lives in its own part file can be imported by
  name from every file of the project (`from DeviceLib import Motor`), like an installed
  one.
* The project is one model: element paths, link ends (`"IO tags".S1_Start`), the
  shortest unique path rule and the strict check work across all its files. Each file
  can hold one body, and a file cannot include itself.
* Every command accepts any file of the project and finds the entry by following the
  `part of` lines: `amlbridge xml control/application.amlt`, `check`, `ids sync`, ...
  Errors and findings name the file and line they are in.

### IDs

The entry file holds the only `ids` table, keyed by the full element path, and a new
element's derived ID comes from the entry's `file` name and its path. Neither knows about
files, so **moving an element into another file never changes its ID** and needs no ids
entry to change. Renames and moves inside part files work as described in [Element IDs
when the text changes](#element-ids-when-the-text-changes): F2 in a part file renames
there and updates the link ends and table keys in the other files, and `ids sync` (from
any file) re-attaches the IDs of elements renamed by hand. Inline IDs (`id "..."`, for
same-named siblings) stay with their element in its file.

### How it relates to CAEX XML

A multi-file AMLT project is **one CAEX document**: `amlbridge xml` writes one standard
`.aml` file, the same as for a single-file model, and that is what other tools read. The
files are an authoring structure, like source files that compile into one artefact.
`amlbridge text station.aml -o station.amlt`, when `station.amlt` is already the entry of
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

`split` moves the body of an element into a new part file (default name: the element name
in kebab case) with the `using` and `from` lines that body needs. `join` writes it back,
merging the imports. Both check that the CAEX XML, IDs included, stays byte for byte the
same before they write anything. In AML Workbench both are on the light bulb of an element
line ("Move the body to a file of its own", "Write the body back into this file").

### Part files and SystemUnitClasses

A part file is not a type. It is one piece of one model, written in its own file, and in
the XML its content sits exactly where it would sit in a single-file model. Anything meant
to be used more than once is a SystemUnitClass: write it in a unit class library (which can
live in its own part file), import it, and write instances of it. See
[Instances of a class](#instances-of-a-class).

### Choices that could reasonably go the other way

1. **Split points are containers, not arbitrary blocks.** A file holds the body of one
   named container, so every file has an obvious place in the tree and the outline of the
   including file still shows every element. The alternative is a textual
   `include "x.amlt"` that splices any statements in place (C style); it would allow two
   libraries in one file or half the links of an element in another, at the price of files
   whose meaning depends on where they are included.
2. **`part of` is required.** It repeats what the including file says, but makes every
   file readable on its own and lets any tool find the project (and its ids table) from
   any file. Dart's `part` and `part of` make the same trade. Because a part file belongs
   to one place, `part of` never has more than one answer.
3. **Imports per file.** A part does not see the imports of the file that includes it.
   SysML v2 lets nested namespaces see the names of enclosing ones; that saves repeated
   import lines but makes a file's types depend on its includer.
4. **One ids table in the entry.** One lock file per project, like `Cargo.lock`, keeps IDs
   independent of the file layout. The cost is that all ID lines (and their merge
   conflicts) live in one file. Per-file tables keyed by file-relative paths would spread
   them out, but then moving an element between files would move its ID lines too.
5. **One CAEX file out.** Splitting is not mirrored as CAEX files linked by
   `ExternalReference` (see above). That could be an export option later if a tool needs it.

Known limits: rename and ID sync read the other files of the project from disk, so unsaved
changes in another open file are not seen; libraries written inline in a file (not in their
own part file) are imported with the explicit form `from Lib import units X`, as before.

## Instances of a class

An element whose class is a SystemUnitClass of the same model gets the class's content when
the XML is written, the way instantiating a class works in an AML editor. Its body lists only
what differs. There is no constructor: the class's values are the defaults.

```
instances Plant {
  Cell Cell1 { CycleTime = 12 }      // sets a value the class declares
  Cell Cell2 {
    CycleTime = 9
    element Robot { Payload = 5 }    // changes something inside a copied element
    element Camera                   // adds what the class does not have
  }
  link Cell1/Belt.Out -> Cell2/Belt.In "hand over"
}
unitclasslib CellLib {
  unitclass Cell {
    CycleTime: double unit "s"       // no value: every instance has to set it
    element Robot { Payload: double = 6 unit "kg"; interface Out }
    element Belt { interface In; interface Out }
    link Robot.Out -> Belt.In "feed"
  }
}
```

* `Name = value` sets the value of an attribute the class declares; the type and unit stay the
  class's. An attribute written with a type, unit, default or block replaces the class's one.
* `element Robot { ... }` (or the typed keyword) inside an instance changes the copied element
  of that name; anything with a name the class does not use is added, in CAEX order.
* Every copy has its own path (`Plant/Cell1/Robot`) and so its own ID in the ids table. Links
  inside the class are pointed at the copy's elements. A link end is looked up inside the
  element the link is written in first, so `Robot.Out` in the class means the class's robot.
* An attribute the class declares without a value must be set by each instance: `amlbridge
  check` reports `missing-value` on the instance.
* A change to the class reaches every instance on the next conversion. Renaming an element of
  the class renames it in every instance (ids entries and written overrides follow); renaming
  it on an instance is refused.
* `Cell Cell1 exact { ... }` turns copying off for one instance: the body is its whole content.
  `amlbridge text` writes `exact` for instances in existing CAEX files that do not follow from
  their class (an element of the class missing, another order), so those files still come back
  byte for byte. The sorting station's control components are like that: their instances do
  not repeat the ST code of their classes.

Only classes of the model itself are copied (also those in a library part file). Classes of
installed libraries are referenced, as before. Inheritance between classes (a class whose
RefBaseClassPath names another class) does not copy the parent's content yet.

## Calculations

An attribute's value can be a formula over other attributes, and a model can state
requirements that the check verifies. Examples: [examples/calc](../examples/calc).

```
BeltConveyor Belt1 {
  Length: double = 1200 unit "mm"
  Speed: double = 0.3 unit "m/s"
  TransitTime: double = Length / Speed unit "s"        // 4 s
}
Cell Cell1 {
  Supply: double = 2 unit "kW"
  TotalPower: double = sum(children.RatedPower) unit "kW"
  require TotalPower <= Supply "power budget"
}
```

### How it is stored in CAEX

* The attribute keeps a plain `Value` with the result, so every AutomationML tool reads a
  number. The formula is a **nested attribute of the attribute it computes**, named `Formula`
  (`xs:string`), after the value. Tools that do not know it show an ordinary nested attribute.
* A requirement is a CAEX `Constraint` of the attribute it is about, of the standard type
  `UnknownType`, with the expression as its `Requirements` text and the name (or the
  expression) as its `Name`. This is how the AutomationML best practice recommendation
  "Constraints with regular expressions" (BPR 001, constraint `aml-RegExp`) stores its
  patterns; `aml-RegExp` constraints are left alone.
* CAEX's own constraints are checked too: `OrdinalScaledType` (RequiredMinValue,
  RequiredMaxValue, RequiredValue) and `NominalScaledType` (allowed values).

We found nothing in CAEX 3.0, the AutomationML base libraries or the application
recommendations for formulas, so the name `Formula` is our proposal. `RefSemantic` or an
attribute type from a small library would be alternatives if a standard place appears.

### Round trip

`amlbridge text` writes `Name = <formula>` when the stored value is exactly what the formula
gives. When it is not (another tool changed an input and did not recalculate), the text keeps
the stored value and shows the formula as a nested attribute
(`TransitTime: double = 4 unit "s" { Formula = "Length / Speed" }`), and `amlbridge check`
warns `stale-value`. Converting never changes a value by itself, so existing files still come
back byte for byte. A nested attribute called `Formula` whose text is not an expression is
an ordinary nested attribute.

### Expressions

Python-like: `+ - * / % ^` (also `**`), brackets, comparisons (chained: `0 <= x < 5`),
`and`, `or`, `not`, `a if condition else b`, strings, `true`/`false`, and numbers with a unit
(`300 "mm"`). A formula ends at the end of the line unless a bracket is open or the line ends
with an operator.

* **Names**: an attribute or child element of the element the formula is in, then of the
  elements around it, inner to outer (like nested scopes in Python). `Motor.RatedPower`,
  `"Station controller".Power` and `Belt1.Length` follow a path; nested attributes are
  reached the same way (`Frame.x`).
* `self`, `parent`, `children` (the elements directly inside), `descendants` (all of them).
  A dotted name on a list gives the values of the elements that have it:
  `children.RatedPower`.
* Functions: `sum`, `count`, `min`, `max`, `avg`, `abs`, `sqrt`, `round(x[, decimals])`,
  `floor`, `ceil`.

### Units and types

A value is worked out in SI units and written in the attribute's unit (`mm / (m/s)` gives
seconds). Adding or comparing different kinds (a length and a speed), or a result that does
not fit the attribute's unit, is an error. Prefixes (`mm`, `kW`, `µs`), derived units (`N`,
`W`, `J`, `Pa`, `V`, `Hz`), `min`, `h`, `rpm`, `%`, `1/min`, `m/s2` and `kg*m^2` are
understood; a symbol that is not known (`pcs`, `EUR`) is a unit of its own, so `pcs/h` works
and adding pcs to seconds is still an error. `°C` is not converted to `K` (offset units are
refused rather than guessed). An attribute written without type and unit (`V = L / T`) gets
`xs:double` (or `xs:boolean`) and the unit of the result. An `int` attribute needs a whole
number (`round(...)`).

### Classes and instances

A formula in a SystemUnitClass of the model is worked out for each instance with that
instance's values, and the instance body does not repeat the results. Setting a calculated
value on an instance (`TransitTime = 9`) is an error; an instance can give its own formula
(`TransitTime = Length / Speed * 2`). In the class itself a formula has a value only if all
inputs have one there; names outside the class are only known per instance. An instance can
`require` something of a class attribute.

### Requirements

`require <condition> ["name"]` at element level is stored with the attribute the condition
starts with (`require TotalPower <= Supply` goes to `TotalPower`); inside an attribute's
block it is stored with that attribute. A requirement that does not hold is an error of
`amlbridge check` with the values it compared; it does not stop `amlbridge xml`.

### Diagram layout

Where the AML Diagram shows an element or class is saved in the text, in a `layout` block at the end of the entry file (after the `ids` table when there is one), keyed by path like the ids table:

```
// Diagram positions (AML Diagram), keyed by path. Not part of the CAEX XML.
layout {
  "PackagingLine/Cell1/Inspection" = 420, 310
  class "PackagingCellClasses/Conveyor" = 40, 60
}
```

Positions are relative to the containing element, in diagram pixels. The block is written by the diagram when you drag something (and removed by "Arrange"); it travels with the model through git, but it is not part of the model: `amlbridge xml` leaves it out and `amlbridge text` from CAEX XML does not write one. An entry whose path no longer exists is ignored and dropped on the next write, so an element renamed in the text goes back to automatic placement.

## Commands and editor

* `amlbridge calc FILE` lists every formula with its result (per instance for class formulas)
  and every requirement with its outcome; `--json` is for editors.
* `amlbridge xml` stops at the first formula that cannot be worked out (unit mismatch,
  unknown name, circular formulas, syntax), with file, line and column. `amlbridge check`
  reports all of them (`unit-mismatch`, `unknown-name`, `circular`, `calculated-value`,
  `formula`, `requirement`, `constraint`, `stale-value`).
* AML Workbench 0.0.8 runs `calc` while you type (setting `amlbridge.amlt.showResults`):
  the result is shown after each formula, each instance shows the results of its class's
  formulas on its line, requirements show whether they hold, and errors go to Problems.

## Commands

All core commands accept any file of a multi-file project and take `--lib DIR_OR_FILE` for
extra libraries (the standard libraries, the libraries of installed packs and a `libs` folder
next to the model are always there). Errors are printed as `file:line:col: error: ...`; exit
code 0 means ok, 1 errors in the input, 2 a usage error. `amlbridge COMMAND --help` has the
details.

| Command | What it does |
|---|---|
| `text FILE.aml [-o FILE.amlt] [--flat] [--verify]` | CAEX XML (or an `.amlx` container's root document) to AMLT. Writing into the entry of a multi-file project keeps its split. `--verify`: exit code 3 if the text cannot hold everything in the file |
| `xml FILE.amlt [-o FILE.aml] [--check] [--no-pin] [--fresh-layout] [--stdin]` | AMLT to CAEX XML; pins the IDs of new elements in the ids table. Into an existing `.aml` it keeps that file's layout (only changed lines change); into an `.amlx` it replaces the root document and keeps the other parts |
| `roundtrip FILE` | proves XML -> text -> XML (or text -> XML -> text for a project) loses nothing, and says whether saving it back gives the same bytes |
| `amlx FILE.amlx [--json] [--extract DIR]` | the parts of an AutomationML container; see [real-world-files.md](real-world-files.md) |
| `check FILE` | strict type check, formulas, requirements and CAEX constraints |
| `calc FILE [--json]` | every formula with its result, every requirement with its outcome |
| `libs [NAME]` | the installed libraries, or the classes of one |
| `ids check\|sync\|rename FILE ...` | keeps element IDs through renames, moves and merges (`--since REV`, `--fix-swaps`, `--drop-deleted`) |
| `split FILE PATH [--to FILE]`, `join FILE PATH` | moves the body of an element into a part file and back |
| `files FILE`, `locate FILE PATH` | the files of a project; where an element is written |
| `packs` | the installed domain packs, which add their own commands |

The editor uses the same commands with `--json` and `--stdin` (and `ids at`, `ids names`).

## Editor support

AML Workbench (`editors/aml-workbench`) is the editor for all of this, in VS Code and in the
Theia app. Each feature calls the commands above, so the editor and the command line always
agree.

| Since | What |
|---|---|
| 0.0.3 | the `amlt` language: highlighting (Structured Text inside text blocks), outline, go to definition and hover on link ends, snippets, errors on the right line; "Open as text (AMLT)", "Write CAEX XML (.aml) from text", optional XML twin on save (`amlbridge.amlt.syncXmlOnSave`) |
| 0.0.6 | element IDs: rename with F2, `ids sync` on save (`amlbridge.amlt.keepIdsOnSave`), quick fixes on ID errors, names typed over flagged while typing, "AMLT: Sync element IDs" |
| 0.0.7 | models in several files: links on `from "..."` and `part of "..."`, errors shown in the file they are in, outline of typed elements, refactorings on the light bulb ("Move the body to a file of its own", "Write the body back into this file") |
| 0.0.8 | calculations: the result after each formula while you type, class results on each instance line, requirements marked, formula errors in Problems (`amlbridge.amlt.showResults`) |
| next | `.aml` files open as AMLT text and in the AML Diagram without a second file; saving writes the `.aml` file and keeps the bytes of everything not changed (`amlbridge.openAmlAs`, "Show the CAEX XML", "Convert to an .amlt file") |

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
* Found later: the modelscript project (AGPL-3.0) contains an experimental AutomationML DSL
  grammar. Not evaluated in depth.

## Open points and where this could go

* **A Langium grammar** (MIT, TypeScript) for the same notation would give a
  real language server: completion of class paths from the libraries, rename
  of classes along with their references, and the whole thing running in the
  browser, which fits the Theia web version.
* **Domain profiles on top of the core notation**: sugar for AR APC hardware,
  for component types and sequences, or for references stored in attribute
  values (`AssignedController`), all still lossless.
* **Library-aware completion**: the strict check already knows the installed
  libraries; the editor could offer their classes and the attributes a class
  declares while typing.
* **Diagrams from the same model**: AML Canvas already shows `.aml` files as
  diagrams; the same views on `.amlt` would make text and diagram two views of
  one CAEX file.

Open points of the features above:

* Typed AML: an instance of a class from an installed library (or the `libs` folder)
  still repeats type and unit (`RatedPower: double = 0.75 unit "kW"`), and its
  interfaces are not copied onto the instance when writing XML (the standard expects
  that). Classes of the model itself are copied, see [Instances of a
  class](#instances-of-a-class). CAEX `ExternalReference` entries for imported library
  files are not written yet; AR APC libraries are not pre-installed.
* Instances: inheritance between classes (a class whose `RefBaseClassPath` names another
  class) does not copy the parent's content yet.
* Several files: rename and ID sync read the other files from disk, so unsaved changes in
  another open file are not seen; `ExternalReference` for libraries shared between
  projects is not written.
* Calculations: a formula in a class that names something outside the class is checked
  only per instance; offset units (°C) are refused, not converted.
