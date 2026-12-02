"""Builds examples/sorting-station/station.aml.

The example is an AR APC V1.4.0 file (hardware, tags, channel links), written
as CAEX 2.15 like current ECAD/PLC exports, plus APC-Bridge-Ext 0.1.0 content
(component types, a sequence, a control application).

Device names and type identifiers are fictional and vendor-neutral.
IDs are UUIDv5 values derived from element paths, so re-running the script
gives a byte-identical file.

Run:  python examples/sorting-station/build_example.py
"""

from __future__ import annotations

import uuid
import xml.etree.ElementTree as ET
from pathlib import Path

HERE = Path(__file__).resolve().parent
EXT_LIB = HERE.parents[1] / "packs" / "control" / "src" / "amlbridge_control" / "baseline" / "APCBridgeExt_0.1.0.aml"
NS = uuid.UUID("6f1e0c52-6d7e-4b7a-9a43-6b1c2d0e9a10")

APC_ROLE = "AutomationProjectConfigurationRoleClassLib"
APC_ICL = "AutomationProjectConfigurationInterfaceClassLib"
EXT_ROLE = "APCBridgeExtRoleClassLib"
EXT_ICL = "APCBridgeExtInterfaceClassLib"
TYPE_LIB = "SortingStationComponents"


def uid(*parts: str) -> str:
    return str(uuid.uuid5(NS, "/".join(parts)))


def attr(parent: ET.Element, name: str, value: str | None, dtype: str = "xs:string") -> ET.Element:
    a = ET.SubElement(parent, "Attribute", Name=name, AttributeDataType=dtype)
    if value is not None:
        ET.SubElement(a, "Value").text = value
    return a


def ie(parent: ET.Element, name: str, path: str, role: str | None = None, suc: str | None = None) -> ET.Element:
    e = ET.SubElement(parent, "InternalElement", Name=name, ID=uid("ie", path))
    if suc:
        e.set("RefBaseSystemUnitPath", suc)
    e.set("_role", role or "")
    return e


ORDER_215 = ["Description", "Version", "Revision", "Copyright", "AdditionalInformation", "Attribute",
             "ExternalInterface", "InternalElement", "SupportedRoleClass", "InternalLink",
             "RoleRequirements", "MappingObject"]


def finish_roles(root: ET.Element) -> None:
    """Adds RoleRequirements and puts children in CAEX 2.15 schema order (stable)."""
    for e in root.iter("InternalElement"):
        role = e.attrib.pop("_role", "")
        roles = role.split("|") if role else []
        # CAEX 2.15 allows one RoleRequirements; further roles go to SupportedRoleClass.
        for r in roles[1:]:
            ET.SubElement(e, "SupportedRoleClass", RefRoleClassPath=r)
        if roles:
            ET.SubElement(e, "RoleRequirements", RefBaseRoleClassPath=roles[0])
    for e in list(root.iter("InternalElement")) + list(root.iter("SystemUnitClass")):
        kids = sorted(list(e), key=lambda c: ORDER_215.index(c.tag))
        for c in list(e):
            e.remove(c)
        e.extend(kids)


# --------------------------------------------------------------------------- signals
# (name, channel number, data type, comment)
DI = [
    ("S1_Start", 0, "Bool", "Start push button (NO)"),
    ("S2_Stop", 1, "Bool", "Stop push button (NC, TRUE = not pressed)"),
    ("B1_PartPresent", 2, "Bool", "Light barrier: part on conveyor infeed"),
    ("B2_PartAtSorter", 3, "Bool", "Light barrier: part in front of pusher"),
    ("B3_PartIsMetal", 4, "Bool", "Inductive sensor: part is metal"),
    ("B4_PusherRetracted", 5, "Bool", "Pusher end position retracted"),
    ("B5_PusherExtended", 6, "Bool", "Pusher end position extended"),
    ("F1_ConveyorFault", 7, "Bool", "Motor protection switch tripped"),
    ("S3_Reset", 8, "Bool", "Reset push button"),
    ("B6_BinFull", 9, "Bool", "Level sensor: metal bin full"),
    ("S4_ManualMode", 10, "Bool", "Key switch manual mode"),
    ("B7_AirPressureOk", 11, "Bool", "Pressure switch compressed air"),
]
DQ = [
    ("K1_Conveyor", 0, "Bool", "Conveyor motor contactor"),
    ("Y1_PusherExtend", 1, "Bool", "Solenoid valve pusher extend"),
    ("H1_Green", 2, "Bool", "Stack light green"),
    ("H2_Red", 3, "Bool", "Stack light red"),
    ("H3_Amber", 4, "Bool", "Stack light amber"),
    ("H4_StartLamp", 5, "Bool", "Start button lamp"),
    ("Y2_Blower", 6, "Bool", "Blow-off valve (spare)"),
    ("K2_Horn", 7, "Bool", "Horn (spare)"),
]

# --------------------------------------------------------------------------- component types
# name -> (comment, inputs, outputs, internals, body)
COMPONENT_TYPES = {
    "StartStop": (
        "Latching start/stop with NC stop button",
        [("Start", "BOOL"), ("Stop", "BOOL"), ("Fault", "BOOL")],
        [("Running", "BOOL"), ("Lamp", "BOOL")],
        [],
        "IF Start AND Stop AND NOT Fault THEN\n  Running := TRUE;\nEND_IF;\n"
        "IF NOT Stop OR Fault THEN\n  Running := FALSE;\nEND_IF;\nLamp := Running;\n",
    ),
    "ConveyorDrive": (
        "Conveyor motor with fault interlock",
        [("Run", "BOOL"), ("Fault", "BOOL")],
        [("MotorOn", "BOOL")],
        [],
        "MotorOn := Run AND NOT Fault;\n",
    ),
    "StackLight": (
        "Three-colour stack light",
        [("Running", "BOOL"), ("Fault", "BOOL"), ("Warning", "BOOL")],
        [("Green", "BOOL"), ("Red", "BOOL"), ("Amber", "BOOL")],
        [],
        "Green := Running AND NOT Fault;\nRed := Fault;\nAmber := Warning AND NOT Fault;\n",
    ),
    "Pusher": (
        "Single-acting pneumatic pusher with two end positions",
        [("Extend", "BOOL"), ("AtFront", "BOOL"), ("AtBack", "BOOL"), ("AirOk", "BOOL")],
        [("Valve", "BOOL"), ("Extended", "BOOL"), ("Retracted", "BOOL")],
        [],
        "Valve := Extend AND AirOk;\nExtended := AtFront AND NOT AtBack;\nRetracted := AtBack AND NOT AtFront;\n",
    ),
}

SEQUENCE = {
    "name": "SortSequence",
    "comment": "Transport a part to the sorter and push metal parts into the bin",
    "inputs": [("Enable", "BOOL"), ("PartPresent", "BOOL"), ("PartAtSorter", "BOOL"),
               ("PartIsMetal", "BOOL"), ("PusherExtended", "BOOL"), ("PusherRetracted", "BOOL")],
    "outputs": [("ConveyorRun", "BOOL"), ("PusherExtend", "BOOL"), ("Busy", "BOOL")],
    "internals": [("SortedCount", "UDINT")],
    "steps": [
        ("Idle", True, "ConveyorRun := FALSE;\nPusherExtend := FALSE;\nBusy := FALSE;\n"),
        ("Transport", False, "ConveyorRun := TRUE;\nBusy := TRUE;\n"),
        ("Push", False, "ConveyorRun := FALSE;\nPusherExtend := TRUE;\n"),
        ("Return", False, "PusherExtend := FALSE;\n"),
    ],
    "transitions": [
        ("Idle", "Transport", "Enable AND PartPresent"),
        ("Transport", "Push", "PartAtSorter AND PartIsMetal"),
        ("Transport", "Idle", "NOT Enable"),
        ("Push", "Return", "PusherExtended"),
        ("Return", "Idle", "PusherRetracted"),
    ],
}

# instance name -> type
INSTANCES = [
    ("Operation", "StartStop"),
    ("Sorter", "SortSequence"),
    ("Conveyor", "ConveyorDrive"),
    ("PusherCyl", "Pusher"),
    ("Lights", "StackLight"),
]

# (source, target): "Tag:<name>" or "<instance>.<port>"
LINKS = [
    ("Tag:S1_Start", "Operation.Start"),
    ("Tag:S2_Stop", "Operation.Stop"),
    ("Tag:F1_ConveyorFault", "Operation.Fault"),
    ("Operation.Lamp", "Tag:H4_StartLamp"),
    ("Operation.Running", "Sorter.Enable"),
    ("Tag:B1_PartPresent", "Sorter.PartPresent"),
    ("Tag:B2_PartAtSorter", "Sorter.PartAtSorter"),
    ("Tag:B3_PartIsMetal", "Sorter.PartIsMetal"),
    ("PusherCyl.Extended", "Sorter.PusherExtended"),
    ("PusherCyl.Retracted", "Sorter.PusherRetracted"),
    ("Sorter.ConveyorRun", "Conveyor.Run"),
    ("Tag:F1_ConveyorFault", "Conveyor.Fault"),
    ("Conveyor.MotorOn", "Tag:K1_Conveyor"),
    ("Sorter.PusherExtend", "PusherCyl.Extend"),
    ("Tag:B5_PusherExtended", "PusherCyl.AtFront"),
    ("Tag:B4_PusherRetracted", "PusherCyl.AtBack"),
    ("Tag:B7_AirPressureOk", "PusherCyl.AirOk"),
    ("PusherCyl.Valve", "Tag:Y1_PusherExtend"),
    ("Operation.Running", "Lights.Running"),
    ("Tag:F1_ConveyorFault", "Lights.Fault"),
    ("Tag:B6_BinFull", "Lights.Warning"),
    ("Lights.Green", "Tag:H1_Green"),
    ("Lights.Red", "Tag:H2_Red"),
    ("Lights.Amber", "Tag:H3_Amber"),
]


def build() -> ET.Element:
    root = ET.Element("CAEXFile", {
        "FileName": "station.aml",
        "SchemaVersion": "2.15",
        "xsi:noNamespaceSchemaLocation": "CAEX_ClassModel_V2.15.xsd",
        "xmlns:xsi": "http://www.w3.org/2001/XMLSchema-instance",
    })
    ET.SubElement(root, "AdditionalInformation", AutomationMLVersion="2.0")
    wh = ET.SubElement(ET.SubElement(root, "AdditionalInformation"), "WriterHeader")
    for k, v in [("WriterName", "amlbridge example builder"), ("WriterID", "amlbridge-example"),
                 ("WriterVendor", "AML Control Bridge project"), ("WriterVendorURL", "unspecified"),
                 ("WriterVersion", "0.1.0"), ("WriterRelease", "0.1.0"),
                 ("LastWritingDateTime", "2026-12-02T00:00:00Z"),
                 ("WriterProjectTitle", "Sorting station"), ("WriterProjectID", "sorting-station")]:
        ET.SubElement(wh, k).text = v
    dv = ET.SubElement(root, "AdditionalInformation", DocumentVersions="Recommendations")
    ET.SubElement(dv, "Document", DocumentIdentifier="AR APC", Version="1.4.0")
    ET.SubElement(dv, "Document", DocumentIdentifier="APC-Bridge-Ext", Version="0.1.0")

    ih = ET.SubElement(root, "InstanceHierarchy", Name="APC Instance Hierarchy")
    proj = ie(ih, "SortingStation", "proj", f"{APC_ROLE}/AutomationProject")

    subnet = ie(proj, "PN_1", "proj/subnet", f"{APC_ROLE}/Subnet")
    attr(subnet, "Type", "Ethernet")
    sub_ep = ET.SubElement(subnet, "ExternalInterface", Name="LogicalEndPoint_Subnet",
                           RefBaseClassPath="CommunicationInterfaceClassLib/LogicalEndPoint",
                           ID=uid("ei", "subnet"))

    dev = ie(proj, "Station controller", "proj/dev", f"{APC_ROLE}/Device")
    attr(dev, "TypeIdentifier", "System:Device.ExampleController")
    rack = ie(dev, "Rack_0", "proj/dev/rack", f"{APC_ROLE}/DeviceItem")
    attr(rack, "TypeName", "Rack")
    attr(rack, "PositionNumber", "0", "xs:int")
    attr(rack, "BuiltIn", "false", "xs:boolean")
    attr(rack, "TypeIdentifier", "OrderNumber:EX-RACK-0001")

    cpu = ie(rack, "PLC_1", "proj/dev/rack/cpu", f"{APC_ROLE}/DeviceItem")
    attr(cpu, "TypeName", "Example CPU")
    attr(cpu, "DeviceItemType", "CPU")
    attr(cpu, "PositionNumber", "1", "xs:int")
    attr(cpu, "BuiltIn", "false", "xs:boolean")
    attr(cpu, "TypeIdentifier", "OrderNumber:EX-CPU-0001")
    attr(cpu, "FirmwareVersion", "V1.0")
    tag_table = ie(cpu, "IO tags", "proj/dev/rack/cpu/tags", f"{APC_ROLE}/TagTable")
    pn = ie(cpu, "PROFINET interface_1", "proj/dev/rack/cpu/pn", f"{APC_ROLE}/CommunicationInterface")
    attr(pn, "Label", "X1")
    attr(pn, "PositionNumber", "32768", "xs:int")
    attr(pn, "BuiltIn", "true", "xs:boolean")
    node = ie(pn, "E1", "proj/dev/rack/cpu/pn/node",
              f"{APC_ROLE}/Node|AutomationProjectConfigurationEthernetRoleClassLib/NodeEthernet")
    attr(node, "SubnetMask", "255.255.255.0")
    attr(node, "Type", "Ethernet")
    attr(node, "NetworkAddress", "192.168.0.10")
    node_ep = ET.SubElement(node, "ExternalInterface", Name="LogicalEndPoint_Node",
                            RefBaseClassPath="CommunicationInterfaceClassLib/LogicalEndPoint",
                            ID=uid("ei", "node"))

    def module(name: str, pos: int, type_name: str, order: str, prefix: str, io: str, sigs):
        m = ie(rack, name, f"proj/dev/rack/{name}", f"{APC_ROLE}/DeviceItem")
        attr(m, "TypeName", type_name)
        attr(m, "PositionNumber", str(pos), "xs:int")
        attr(m, "BuiltIn", "false", "xs:boolean")
        attr(m, "TypeIdentifier", f"OrderNumber:{order}")
        sub = ie(m, name, f"proj/dev/rack/{name}/sub", f"{APC_ROLE}/DeviceItem")
        attr(sub, "PositionNumber", "1", "xs:int")
        attr(sub, "BuiltIn", "true", "xs:boolean")
        attr(sub, "Address", None)
        channels = {}
        for n in range(16):
            ch = ET.SubElement(sub, "ExternalInterface", Name=f"Channel_{prefix}_{n}",
                               RefBaseClassPath=f"{APC_ICL}/Channel", ID=uid("ch", name, str(n)))
            attr(ch, "Type", "Digital")
            attr(ch, "IoType", io)
            attr(ch, "Number", str(n), "xs:int")
            attr(ch, "Length", "1", "xs:int")
            channels[n] = (sub, ch)
        return channels

    di_ch = module("DI 16x24VDC_1", 2, "DI 16x24VDC", "EX-DI16-0001", "DI", "Input", DI)
    dq_ch = module("DQ 16x24VDC_1", 3, "DQ 16x24VDC/0.5A", "EX-DQ16-0001", "DO", "Output", DQ)

    tags = {}
    for (sigs, chans, io, byte) in ((DI, di_ch, "Input", 0), (DQ, dq_ch, "Output", 0)):
        for name, n, dtype, comment in sigs:
            t = ET.SubElement(tag_table, "ExternalInterface", Name=name,
                              RefBaseClassPath=f"{APC_ICL}/Tag", ID=uid("tag", name))
            attr(t, "DataType", dtype)
            attr(t, "IoType", io)
            attr(t, "LogicalAddress", f"{byte + n // 8}.{n % 8}")
            attr(t, "Comment", comment)
            tags[name] = t
            sub, ch = chans[n]
            # An InternalLink lives in the lowest common parent of its partners (here: the rack).
            ET.SubElement(rack, "InternalLink", Name=f"Link to {name}",
                          RefPartnerSideA=f"{sub.get('ID')}:{ch.get('Name')}",
                          RefPartnerSideB=f"{tag_table.get('ID')}:{name}")
    ET.SubElement(proj, "InternalLink", Name="Link to PN_1",
                  RefPartnerSideA=f"{node.get('ID')}:LogicalEndPoint_Node",
                  RefPartnerSideB=f"{subnet.get('ID')}:LogicalEndPoint_Subnet")

    # ------------------------------------------------------------ control application
    app = ie(proj, "ControlApplication", "proj/app", f"{EXT_ROLE}/ControlApplication")
    attr(app, "AssignedController", cpu.get("ID"))
    all_types = dict(COMPONENT_TYPES)
    all_types[SEQUENCE["name"]] = (SEQUENCE["comment"], SEQUENCE["inputs"], SEQUENCE["outputs"],
                                   SEQUENCE["internals"], None)
    inst_el = {}
    for iname, tname in INSTANCES:
        _, ins, outs, _, _ = all_types[tname]
        role = f"{EXT_ROLE}/ComponentInstance"
        e = ie(app, iname, f"proj/app/{iname}", role, f"{TYPE_LIB}/{tname}")
        for pname, dtype in ins:
            p = ET.SubElement(e, "ExternalInterface", Name=pname,
                              RefBaseClassPath=f"{EXT_ICL}/ComponentInput", ID=uid("port", iname, pname))
            attr(p, "DataType", dtype)
        for pname, dtype in outs:
            p = ET.SubElement(e, "ExternalInterface", Name=pname,
                              RefBaseClassPath=f"{EXT_ICL}/ComponentOutput", ID=uid("port", iname, pname))
            attr(p, "DataType", dtype)
        inst_el[iname] = e

    def ref(end: str) -> str:
        if end.startswith("Tag:"):
            return f"{tag_table.get('ID')}:{end[4:]}"
        i, p = end.split(".")
        return f"{inst_el[i].get('ID')}:{p}"

    for k, (a, b) in enumerate(LINKS):
        owner = proj if (a.startswith("Tag:") or b.startswith("Tag:")) else app
        ET.SubElement(owner, "InternalLink", Name=f"Link {k + 1:02d} {a} -> {b}",
                      RefPartnerSideA=ref(a), RefPartnerSideB=ref(b))

    # ------------------------------------------------------------ libraries
    ext = ET.parse(EXT_LIB).getroot()
    for lib in ext:
        if lib.tag in ("InterfaceClassLib", "RoleClassLib"):
            root.append(lib)

    suc_lib = ET.SubElement(root, "SystemUnitClassLib", Name=TYPE_LIB)
    ET.SubElement(suc_lib, "Description").text = "Component types of the sorting station (project type library)."
    ET.SubElement(suc_lib, "Version").text = "0.1.0"

    def ports(el, ins, outs, tname):
        for pname, dtype in ins:
            p = ET.SubElement(el, "ExternalInterface", Name=pname,
                              RefBaseClassPath=f"{EXT_ICL}/ComponentInput", ID=uid("tport", tname, pname))
            attr(p, "DataType", dtype)
        for pname, dtype in outs:
            p = ET.SubElement(el, "ExternalInterface", Name=pname,
                              RefBaseClassPath=f"{EXT_ICL}/ComponentOutput", ID=uid("tport", tname, pname))
            attr(p, "DataType", dtype)

    def internals(el, ivars):
        if not ivars:
            return
        iv = ET.SubElement(el, "Attribute", Name="InternalVars")
        for vname, dtype in ivars:
            v = ET.SubElement(iv, "Attribute", Name=vname)
            attr(v, "DataType", dtype)

    for tname, (comment, ins, outs, ivars, body) in COMPONENT_TYPES.items():
        suc = ET.SubElement(suc_lib, "SystemUnitClass", Name=tname, ID=uid("suc", tname))
        attr(suc, "Comment", comment)
        b = attr(suc, "Body", body)
        attr(b, "Language", "ST")
        internals(suc, ivars)
        ports(suc, ins, outs, tname)
        ET.SubElement(suc, "SupportedRoleClass", RefRoleClassPath=f"{EXT_ROLE}/ComponentType")

    s = SEQUENCE
    suc = ET.SubElement(suc_lib, "SystemUnitClass", Name=s["name"], ID=uid("suc", s["name"]))
    attr(suc, "Comment", s["comment"])
    internals(suc, s["internals"])
    ports(suc, s["inputs"], s["outputs"], s["name"])
    for sname, initial, action in s["steps"]:
        st = ET.SubElement(suc, "InternalElement", Name=sname, ID=uid("step", s["name"], sname))
        attr(st, "Initial", "true" if initial else "false", "xs:boolean")
        attr(st, "Action", action)
        ET.SubElement(st, "RoleRequirements", RefBaseRoleClassPath=f"{EXT_ROLE}/Step")
    for k, (a, b, cond) in enumerate(s["transitions"]):
        tr = ET.SubElement(suc, "InternalElement", Name=f"T{k + 1}_{a}_{b}", ID=uid("tr", s["name"], str(k)))
        attr(tr, "From", a)
        attr(tr, "To", b)
        attr(tr, "Condition", cond)
        ET.SubElement(tr, "RoleRequirements", RefBaseRoleClassPath=f"{EXT_ROLE}/Transition")
    ET.SubElement(suc, "SupportedRoleClass", RefRoleClassPath=f"{EXT_ROLE}/SequenceType")

    finish_roles(root)
    return root


def main() -> None:
    root = build()
    ET.indent(root, space="\t")
    data = ET.tostring(root, encoding="unicode", xml_declaration=False)
    out = HERE / "station.aml"
    out.write_text('<?xml version="1.0" encoding="utf-8"?>\n' + data + "\n", encoding="utf-8", newline="\n")
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
