# Mapping table: baseline to IEC 61499 and IEC 61131-3

Maintained from day one (spec 7.1). The IEC 61499 column is implemented in
`amlbridge.gen4diac` (Eclipse 4diac 3.x). The IEC 61131-3 column is the design
for `gen-codesys4` (milestone M5) and is **not implemented yet**.

"Derived" means the element is not in the baseline; the generator creates it
from target options. No baseline concept exists for only one target.

| Baseline (AML) | Source in AML | IEC 61499 / 4diac (implemented) | IEC 61131-3 / CODESYS 4 (planned) |
|---|---|---|---|
| Project | IE with role `AutomationProjectConfigurationRoleClassLib/AutomationProject` (AR APC) | `System` (`<Project>.sys`), project folder with `.project` and `MANIFEST.MF` | Project folder, project information (JSON) |
| Controller | `DeviceItem` with `DeviceItemType = CPU` (AR APC) | `Device` (type from target profile, e.g. `FORTE_PC`) with one `Resource` (`EMB_RES`) | Device object (target-specific) with an application |
| Network node / subnet | `Node`, `Subnet` and their InternalLink (AR APC) | `MGR_ID` from node address (profile `mgrId: fromNode`); `Segment` + `Link` for Ethernet subnets | Device communication settings |
| Hardware module, channel | `DeviceItem` with `Channel` interfaces (AR APC) | Not modelled as a type. Used for I/O binding via the target's explicit module mapping | I/O configuration where CODESYS 4 supports it (Modbus in 1.0); otherwise I/O mapping list |
| Signal | AR APC `Tag` in a `TagTable`, linked to a `Channel` | One I/O FB per used signal: `IX`/`QX` (real I/O) or `SIM_IX`/`SIM_QX` (simulated), `PARAMS` names the channel | Global variable with `AT %I`/`%Q` address (from `LogicalAddress`) in a GVL |
| Signal data type | `Tag.DataType` (e.g. `Bool`) normalised to IEC elementary type | Elementary type; 0.1 binds BOOL signals only | Elementary type |
| Structure | IE with role `APCBridgeExtRoleClassLib/StructuredType` | `.dtp` with `StructuredType` | `TYPE ... STRUCT` (DUT) |
| Enumeration | IE with role `EnumeratedType` | Not supported by 4diac: generated as `DINT` with a warning | `TYPE ... : (A := 0, ...)` (DUT) |
| Component interface | SUC with role `ComponentType`; ports are `ComponentInput` / `ComponentOutput` interfaces | Basic FB type (`.fbt`); inputs/outputs become data inputs/outputs | `FUNCTION_BLOCK` with `VAR_INPUT` / `VAR_OUTPUT` |
| Internal variables | `InternalVars` attribute of the component type | `InternalVars` of the basic FB | `VAR` section |
| Body (ST) | `Body` attribute of the component type, opaque text | Algorithm `REQ` executed in ECC state `REQ` | FB implementation, copied unchanged |
| No body | – | Same FB with a comment-only algorithm (skeleton) | Empty implementation |
| Sequence | SUC with role `SequenceType`, children with roles `Step` and `Transition` | Basic FB whose ECC has one state per step; transitions `REQ[condition]` in listed priority, then a `REQ` self-loop | FB with a step variable and a `CASE` statement (same priority and "stay" semantics); SFC is an option later |
| Step action | `Step.Action` (ST, executed every cycle while active) | Algorithm of the step's ECC state, followed by `CNF` | Statements in the step's `CASE` branch |
| Initial step | `Step.Initial = true` | ECC `START` state, first `REQ` enters the initial step | Initial value of the step variable |
| Component instance | IE with role `ComponentInstance` and `RefBaseSystemUnitPath` | FB instance in the application, mapped to the controller's resource | FB instance in a program |
| Constant parameter | Attribute of the instance named after an input | `Parameter` of the FB instance | Input assignment in the FB call |
| Data connection | InternalLink between ports, or between a port and a Tag | Data connection (`IX.IN -> FB.port`, `FB.port -> QX.OUT`, `FB.port -> FB.port`) | Variable assignment in the program (in data flow order) |
| Execution order | – (derived) | Event chain `E_CYCLE.EO -> inputs -> components in data flow order -> outputs` | Call order in the cyclic program |
| Cycle time | – (target option `cycleTime`) | `E_CYCLE.DT` | Task interval |
| Events | – (derived) | `REQ`/`CNF` per component, `INIT` chain from resource `START` | Not applicable |
| Initialisation | – (derived) | `START.COLD/WARM -> I/O INIT chain -> E_CYCLE.START` | Not applicable (runtime start) |
| Traceability | AML `ID` (for CAEX attributes: owner ID + `#path`) | Attribute `amlbridge::AmlSourceId` (declared in `AmlSourceId.atp`) on FB types, variables, FB instances, data connections, devices, segments | Pragma attribute `{attribute 'aml_source_id' := '...'}` on POUs, variables and instances |
