# What amlbridge checks and supports of the AutomationML standard

The short version:

* **Validation agrees with the AutomationML engine.** `amlbridge check` (and the editor,
  on open and save) reports what the official AutomationML engine reports: the engine's
  CAEX schema check and every rule of its `ValidatorService`, the code the AutomationML
  Editor is built on. On 59 files from the association's repositories and 10 reference
  files of our own, amlbridge misses nothing the engine finds and reports no error the
  engine does not, apart from the differences listed [below](#where-amlbridge-and-the-engine-differ).
* **Two profiles.** `standard` (default for `.aml`) holds only the standard's rules, so a
  valid file from any AutomationML tool shows no error. `strict` (default for `.amlt`) adds
  typed AML: every element typed, only declared attributes, compatible links.
* **Every CAEX construct survives** `.aml -> .amlt -> .aml`. The common ones have a short,
  readable text form; the rest are kept in a generic form (`<Tag> (Key = "value")`).

How it is verified: `tools/aml-reference` runs the engine (Aml.Engine 4.5.2 and
Aml.Engine.Services 4.3.1 from NuGet, MIT licensed) on Linux; `tools/aml-reference/compare.py`
matches its results with amlbridge's element by element. `tests/test_standard.py` does
this on recorded verdicts, and the CI job `automationml-engine` records them afresh on
every push. To check a file yourself:
`dotnet run --project tools/aml-reference -- FILE.aml > ref.jsonl && python tools/aml-reference/compare.py ref.jsonl --show`.

The AutomationML Editor itself (Windows only) was not run; its verdict is the engine's,
plus whatever the Editor adds on top, which we have not compared.

## The rules

`rule` is what the finding says it is (`--json`, and the source in the editor's Problems
panel). "Engine" says whether the AutomationML engine checks the same thing.

| Code | What it means | Severity | Rule | Engine |
|---|---|---|---|---|
| `schema` | The file breaks the CAEX schema (2.15 or 3.0; the same XSD files the engine ships) | error | schema | yes |
| `missing-id` | An InternalElement without ID / an ExternalInterface without ID | error / warning | aml | yes |
| `duplicate-id` | Two objects with the same ID | error | aml | yes |
| `ambiguous-path` | Two sibling classes or libraries with the same name: references to them are ambiguous | error | aml | yes |
| `duplicate-name` | Two interfaces of one element with the same name (error in CAEX 2.15, where links use names) | error / warning | aml | yes (2.15) |
| `link-end` | An InternalLink end that names nothing: no interface with that ID (3.0), no element or no interface of that name (2.15), or the 2.15 form `ID:Name` in a 3.0 file | error | aml | yes |
| `mirror-target` | A mirror object whose master ID does not exist | error | aml | yes |
| `unknown-class` | A class or attribute type path into a library that is in the file, but the class is not | error | aml | yes |
| `unknown-class` (warning) | The library is not in the file, only installed in amlbridge, and amlbridge's copy lacks the class (another version) | warning | aml | yes (as unresolved) |
| `wrong-kind` | A reference of the wrong kind (a system unit class where a role class belongs) | error | aml | yes |
| `library-not-in-file` | The file uses a library it neither contains nor references. amlbridge checks against its installed copy; other tools report every such reference as unresolved. Once per library | warning | aml | yes (per reference) |
| `library-not-loaded` | A library nobody has: the references into it cannot be checked. Once per library | warning | aml | yes (per reference) |
| `unknown-alias` | `alias@Lib/Class` with no ExternalReference for the alias | error | aml | yes |
| `external-file` | An ExternalReference or an external data connector's `refURI` (COLLADA, PLCopen XML, any ExternalDataReference) names a local file that is not there | warning | aml | yes |
| `mapping-attribute`, `mapping-interface` | A MappingObject names an attribute or interface the element or the role does not have | error | aml | yes |
| `metadata` | No AutomationML version / writer information (2.15: AdditionalInformation, WriterHeader; 3.0: SuperiorStandardVersion, SourceDocumentInformation) | warning | aml | yes |
| `cyclic-inheritance` | A class that derives from itself | error | aml | no |
| `link-direction`, `link-category`, `link-cardinality` | A link between two `In` (or two `Out`) ports, ports of different Category, more links than the port's Cardinality MaxOccur allows (the Port class of AutomationML Part 1) | warning | aml | no |
| `attribute-value` | A value that does not fit its own AttributeDataType (`Channel 1` as `xs:int`) | warning (error in strict) | data | no |
| `constraint` | A value outside a CAEX constraint (OrdinalScaledType min / max / value, NominalScaledType) | error | data | no |
| `requirement`, `formula`, `unit-mismatch`, `unknown-name`, `circular`, `stale-value` | Calculations in AMLT ([amlt.md](amlt.md#calculations)) | error / warning | calc | no |
| `untyped-element`, `untyped-interface` | An instance or interface without a class (strict only) | error | typed | no |
| `undeclared-attribute`, `attribute-type`, `attribute-unit` | An attribute the classes do not declare, or with another data type or unit (strict only) | error | typed | no |
| `link-incompatible` | A link between interface classes that share no base below the library root (strict only; AR APC links a Channel to a Tag, so this is not a standard rule) | error | typed | no |
| `missing-value` | An instance that does not set a value its class leaves open (strict only) | error | typed | no |

A file with a DOCTYPE (DTD) is refused when it is read, as the engine does: entities can
expand to huge or external content, and CAEX never needs them.

### What writing CAEX changes

Hand-written AMLT is written in the child order the CAEX schema requires, and CAEX 3.0
gets its namespace (`xmlns="http://www.dke.de/CAEX"`). Text made from an existing CAEX
file (its `caex` header lists the file's root attributes) is written back as that file
had it, even where the file breaks the schema, so saving unchanged text gives the same
file; `amlbridge check` reports what is wrong with it instead.

## The less common CAEX features

"Kept" means `.aml -> .amlt -> .aml` gives the same content (tested on
[features-caex3.aml](../tests/data/standard/features-caex3.aml) and
[features-caex215.aml](../tests/data/standard/features-caex215.aml) and on the 59 association
files). "Text form" is how the feature reads in AMLT. "Checked" is what the standard check verifies.

| Feature | Kept | Text form | Checked |
|---|---|---|---|
| Mirror objects (InternalElement or, in 3.0, ExternalInterface naming its master by ID) | yes | short: `element BeltMirror : belt` | master exists; typed rules skip mirrors (they are typed by their master) |
| Facets and groups (roles Facet and Group, AssociatedFacet) | yes | short (typed by the role) | schema, references. Not checked: that a facet only holds its parent's attributes and interfaces, that a group only holds mirrors |
| Role requirements with attributes, interfaces and MappingObject | yes | short `role X { ... }`; MappingObject in the generic form | every name and ID in the mapping exists, on the element and on the role (with inherited attributes) |
| Several supported roles on one class | yes | short: one `supports` line each | each resolves; strict: attributes of all roles count as declared |
| ExternalReference and `alias@Lib/Class` | yes | generic `<ExternalReference>`, alias references in quotes | alias defined, file present; amlbridge opens the referenced file and checks paths into it |
| RefSemantic | yes | generic | schema only (amlbridge has no ECLASS or IEC CDD dictionary) |
| Revision and ChangeMode | yes | generic | schema only; ChangeMode is not interpreted |
| Attribute constraints (Ordinal, Nominal, Unknown) | yes | generic; `require` for constraints written in AMLT | Ordinal and Nominal: the value is checked; UnknownType: kept only |
| Nested interfaces (CAEX 3.0; the 2.15 schema does not allow them) | yes | short (nested blocks) | IDs, link ends at any depth |
| External data connectors (COLLADA, PLCopen XML, ExternalDataReference) | yes | short (`COLLADAInterface Geometry { refURI = ... }`) | the local file of `refURI` exists. The documents themselves are not read |
| Attribute types (CAEX 3.0 AttributeTypeLib, RefAttributeType) | yes | `(RefAttributeType = "...")` | the path resolves |
| Links by interface ID (CAEX 3.0) | yes | `link "cell-out" -> "feeder-in"` (the IDs, not paths yet) | the IDs exist, Port direction and category |
| SourceObjectInformation, AdditionalInformation, WriterHeader, Copyright | yes | generic | metadata present |

## Where amlbridge and the engine differ

These are deliberate; `compare.py` knows each one.

* **The engine's validator does not open the files an ExternalReference names**, so it
  reports every `alias@...` reference as unresolved even when the file is there. amlbridge
  opens it and checks the paths into it (the AutomationML Editor also loads such files when
  it opens a document).
* **An ID written with braces** (`{a627...}:Port` in a 2.15 link): the engine does not
  resolve it; it is a valid ID and amlbridge resolves it.
* **A dot in an interface name** (`ID:Channel 3.Input`): the engine reads the dot as a path
  separator and reports the link; amlbridge finds the interface by its full name first.
* **One finding per library**: where the engine reports each reference into a missing
  library, amlbridge says it once per library (`library-not-in-file`, `library-not-loaded`).
* **More checks**: the rows with "no" in the engine column.

Two association files cannot be read by either: one has a DTD, one is not well-formed XML.

## Not supported yet, and known gaps

* **`.amlx` containers** are being added in the thread on real-world files (PR #17).
* **The `.aml` that `amlbridge xml` writes from AMLT is not self-contained yet**: it does not
  carry the libraries it uses, links name interfaces that only the class has, CAEX 3.0 files
  lack SourceDocumentInformation (required by the schema) and interfaces get no ID. The engine
  reports these on the written file; the check of an `.amlt` file does not (the text cannot fix
  them). This belongs to the AMLT-as-a-view work.
* **Built-in standard libraries are older copies** (see [stdlib/README.md](../src/amlbridge/amlt/stdlib/README.md)),
  so a class from a newer library version shows as `unknown-class` (warning) when the file does
  not carry the library. Shipping the association's libraries is its own piece of work.
* **Schema check speed**: about 1 s per MB of CAEX (pure Python `xmlschema`). A 5 MB file with
  20 000 elements takes 6 s.
* **Semantics beyond the engine** that are not checked: facet and group contents, the meaning of
  ChangeMode, RefSemantic targets, the contents of COLLADA and PLCopen XML documents, and the
  application recommendations' own rules (AR APC is checked by the control pack's `validate`).
