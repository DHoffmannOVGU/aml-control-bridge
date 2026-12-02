# AML baseline and APC-Bridge-Ext 0.1

The baseline is an ordinary **AR APC V1.4.0** file plus content from the
project extension library **APC-Bridge-Ext 0.1.0**
(`packs/control/src/amlbridge_control/baseline/APCBridgeExt_0.1.0.aml`). The extension is versioned on
its own and is not called "AR APC 1.5" (spec 7.1).

## What comes from AR APC 1.4.0 (unchanged)

| Content | AR APC element |
|---|---|
| Project | IE with role `AutomationProjectConfigurationRoleClassLib/AutomationProject` |
| Devices, racks, modules, CPU | `Device`, `DeviceItem` (CPU = `DeviceItemType` `CPU`) |
| Channels | `Channel` interfaces (`Type`, `IoType`, `Number`, `Length`) on a DeviceItem |
| Signals | `Tag` interfaces in a `TagTable` (`DataType`, `IoType`, `LogicalAddress`, `Comment`), each linked to its Channel by an InternalLink |
| Network | `CommunicationInterface`, `Node` (`NetworkAddress`), `Subnet`, Node-Subnet InternalLink |

Signals reuse the AR APC Tag instead of a new class. This is how current PLC
tools already export I/O in AR APC 1.4.0.

## What the extension adds

| Class | Kind | Purpose |
|---|---|---|
| `APCBridgeExtInterfaceClassLib/VariablePort` | InterfaceClass | Typed variable; same base class as the AR APC `Tag` (`PLCopenXMLInterface/VariableInterface`), so ports and Tags can be linked |
| `ComponentInput`, `ComponentOutput` | InterfaceClass | Inputs and outputs of a component interface |
| `APCBridgeExtRoleClassLib/ControlApplication` | RoleClass | Container for the control software of one controller (`AssignedController` = ID of the CPU DeviceItem) |
| `ComponentType` | RoleClass | Function block signature on a SystemUnitClass; attributes `Body` (opaque text, sub-attribute `Language`), `Comment`, `InternalVars` |
| `SequenceType` | RoleClass | Component whose behaviour is steps and transitions |
| `Step` | RoleClass | `Initial`, `Action` (ST executed every cycle while active) |
| `Transition` | RoleClass | `From`, `To`, `Condition` (ST boolean expression); listed order = priority |
| `ComponentInstance` | RoleClass | Use of a component type in a ControlApplication (`RefBaseSystemUnitPath`); attributes named after inputs are constants |
| `DataTypeDefinition`, `StructuredType`, `EnumeratedType` | RoleClass | User data types |

Classes are kept flat (no nesting) so that their CAEX paths stay short, for
example `APCBridgeExtRoleClassLib/SequenceType`.

## Rules the reader enforces

* InternalLinks sit in the lowest common parent of their partners (CAEX rule).
* A link goes from a source (component output or input Tag) to a sink
  (component input or output Tag); each sink has one driver.
* Data types match across a link; Tag and Channel `IoType` match.
* A sequence has exactly one initial step; transitions name existing steps;
  conditions and actions use only declared variables.
* Bodies are carried as opaque text. The reader parses them only to warn about
  undeclared identifiers; ST outside the checked subset is accepted as is.

## Layering

A tool that only knows AR APC 1.4.0 sees the hardware and Tags and ignores the
ControlApplication (unknown role) and the links to its ports. The test
`test_layering_apc_only_reader_view` strips all extension content from the
example and checks that the result still reads as a valid AR APC file.

## Sequences: open question 4

AutomationML Part 4 (logic) stores behaviour in external PLCopen XML files and
describes sequences with the Intermediate Modelling Layer (IML: states, state
transitions, activities). 0.1 keeps sequences inline, with class names and
semantics aligned to IML (`Step` = State with Activity, `Transition` =
StateTransition), so a later version can export them to PLCopen XML SFC
without changing the model. Whether to reference PLCopen XML instead is
David's decision.

## Not yet covered

Arrays, function calls in ST checks, adapters, multiple applications per
controller in one test, the ARE Drive extension, and non-BOOL I/O signals
(analog channels are read into the plan but the 4diac generator binds BOOL
only).
