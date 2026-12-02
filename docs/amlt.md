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
AML Workbench 0.0.6 keeps element IDs: rename with F2, `ids sync` on save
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
