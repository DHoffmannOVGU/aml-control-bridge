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
   never means inventing UUIDs. Known trade-off: renaming an element in the text
   changes its path, so its ID entry no longer matches and it gets a new ID. A
   rename refactoring in the editor would update the table.
3. **Links by name.** `RefPartnerSideA="ed01...:Channel_DI_0"` becomes
   `"DI 16x24VDC_1".Channel_DI_0`, the shortest path that is unique in the file.
4. **Tables for repeated interfaces.** Three or more sibling interfaces of the
   same class with the same simple attributes print as a table, which is how
   engineers already think about IO lists and FB interfaces.
5. **Aliases for long library names**, chosen automatically (`apcIf`, `extRole`).
6. **The XML layout is fixed** (tabs, `<Tag />`), the one amlbridge writes. A
   file written by another tool comes back with the same content but possibly a
   different layout; `amlbridge roundtrip` reports which.

## Editor support

AML Workbench 0.0.3 adds the `amlt` language: highlighting (Structured Text
inside text blocks), outline, go to definition and hover on link ends,
snippets, syntax errors and amlbridge diagnostics on the right line, the
commands "Open as text (AMLT)" and "Write CAEX XML (.aml) from text", and an
optional XML twin written on every save (`amlbridge.amlt.syncXmlOnSave`).

## Where this could go

* **A Langium grammar** (MIT, TypeScript) for the same notation would give a
  real language server: completion of class paths from the libraries, rename
  that updates links and the ids table, and the whole thing running in the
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
