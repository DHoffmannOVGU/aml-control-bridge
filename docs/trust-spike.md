# Spike: the sorting station on truST via PLCopen XML

Done 2026-12-02 with truST 0.44.1 (commit `b8dd71d`, built from source) and
IronPLC 0.256.0 (commit `a8e777d`, built from source), on Linux x86-64.

## Result

The sorting station (`examples/sorting-station/station.aml`) goes from AML to a
running truST program with no manual step, and passes the same 9-step
input-toggle scenario as the FORTE test (`runtime-test.json`).

```
station.aml ──> build plan ──> genplcopen ──> SortingStation.plcopen.xml (TC6 V2.01, schema-valid)
                                  └─ gentrust ──> runtime.toml, io.toml, src/AmlIO.st, amlbridge-signals.json
trust-runtime plcopen import  ──> src/*.st
trust-runtime build / validate ──> program image, 0 warnings
trust-runtime run + ctl io-write / io-read ──> 9 of 9 steps pass
```

Commands:

```bash
amlbridge generate --target trust examples/sorting-station/station.aml -o out/
trust-runtime plcopen import --input out/SortingStation/interop/SortingStation.plcopen.xml --project out/SortingStation
trust-runtime build --project out/SortingStation
pytest -m trust            # needs trust-runtime on PATH (or AMLBRIDGE_TRUST_RUNTIME)
```

## What the PLCopen XML carries

| Baseline | PLCopen XML |
|---|---|
| Structures, enumerations | `types/dataTypes` |
| Component interface + ST body | `pou pouType="functionBlock"`: `interface` (input, output, local vars) and `body/ST` |
| Sequence | the same FB with an ST state machine; one enumeration `<Seq>_Step` per sequence; same semantics as the 4diac ECC (one transition per scan, listed priority, step action every scan) |
| Component instances and wiring | `pou pouType="program"`: instances as local vars, calls in data-flow order, outputs written last |
| Signals (AR APC tags) | `resource/globalVars` with `address="%IX0.0"` etc. |
| Cycle time (target option) | `resource/task interval` |
| AML source IDs | `addData/data name="urn:amlbridge:aml-source-id"` on POUs, data types, variables, configuration |

## Gaps found in the tools (and what amlbridge does about them)

1. **truST import drops the `address` of global variables.** Its importer
   builds globals from name, type and initial value only, and wraps every
   `globalVars` list in a `NAMESPACE`, so the program's `VAR_EXTERNAL` does not
   resolve. A CODESYS-style `interfaceasplaintext` text with `AT` is rejected as
   malformed (`PLCO604`). Workaround: `gentrust` writes the binding itself as
   `src/AmlIO.st` (`VAR_GLOBAL S1_Start AT %IX0.0 : BOOL; ...`) from the same
   signal list. The PLCopen file still carries the addresses for other tools.
   Worth reporting upstream.
2. **truST's PLCopen profile is TC6 V2.00** (`tc6_0200`); a V2.01 file imports
   with one warning ("unexpected namespace"), nothing else.
3. **truST rejects SFC, FBD and LD bodies** (`PLCO215` to `PLCO218`), so
   sequences stay ST state machines.
4. **`RETURN` and other IEC keywords** cannot be enumeration literals; step
   literals are now `<Sequence>_<Step>` (e.g. `SortSequence_Return`), unique on
   their own, so no `Type#Value` prefix is needed.
5. **IronPLC 0.256** (MIT) reads the body only from an `<xhtml:xhtml>` child of
   `<ST>` (not `<xhtml:p>`), does not parse `Type#Value` enum literals, and
   rejects a comment before the first or after the last statement of a body in
   XML. amlbridge now avoids all three. After that, IronPLC still stops with
   "Capability is not implemented" (`lowering/src/program.rs#L273`) on every
   function block when the XML also has the configuration and program. The
   **same logic passes `ironplcc check` as ST files** (the truST-imported sources
   plus a strict-IEC configuration with the globals inside the resource), so this
   is a gap in IronPLC's XML path, not in the generated logic. IronPLC is
   therefore not yet usable as a CI check of the XML itself.

## Not covered yet

- Real I/O: only the `simulated` (and `loopback`) driver is generated; Modbus
  TCP and EtherCAT need a channel-to-driver mapping per target and are reported
  as unsupported (`io-driver-unsupported`).
- Opening the XML in another tool (Beremiz, CODESYS 3, TwinCAT).
- truST's release archives could not be downloaded in this environment
  (github.com release assets were blocked), so the runtime and its toolchain
  were built from source (`cargo build --release -p trust-runtime`, then
  `scripts/native/build_toolchain_libraries.sh`, about 17 minutes on 4 cores).
- The TC6 V2.01 schema is not shipped (PLCopen/IEC copyright);
  `AMLBRIDGE_TC6_XSD=/path/to/tc6_xml_v201.xsd pytest` validates against a local copy.
