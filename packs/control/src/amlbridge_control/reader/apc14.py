"""AR APC V1.4.0 reader profile.

All AR APC version-specific knowledge sits in this module (spec 7.1): class
paths, attribute names, data type names. A future official AR APC 2.0 becomes
a second module with the same functions.

Facts used here were checked against an AR APC 1.4.0 class library listing
and against AR APC 1.4.0 exports written by a current PLC engineering tool
(CAEX 2.15, tags in TagTables linked to module Channels by InternalLinks).
"""

from __future__ import annotations

from typing import Any

from amlbridge.diagnostics import Diagnostics
from .caex import Index, Node, attr_value, roles_of

PROFILE = "AR APC 1.4.0"
DOCUMENT_IDENTIFIER = "AR APC"
SUPPORTED_VERSIONS = {"1.4.0"}

R = "AutomationProjectConfigurationRoleClassLib/"
I = "AutomationProjectConfigurationInterfaceClassLib/"

ROLE_PROJECT = R + "AutomationProject"
ROLE_DEVICE = R + "Device"
ROLE_DEVICE_ITEM = R + "DeviceItem"
ROLE_COMM_INTERFACE = R + "CommunicationInterface"
ROLE_COMM_PORT = R + "CommunicationPort"
ROLE_TAG_TABLE = R + "TagTable"
ROLE_TAG_FOLDER = R + "TagUserFolder"
ROLE_NODE = R + "Node"
ROLE_SUBNET = R + "Subnet"
ICL_CHANNEL = I + "Channel"
ICL_TAG = I + "Tag"

DEVICE_ITEM_ROLES = {ROLE_DEVICE_ITEM, ROLE_COMM_INTERFACE, ROLE_COMM_PORT}

# Class libraries that a valid AR APC 1.4.0 file may reference without
# embedding them. References into these are not reported as unresolved.
KNOWN_EXTERNAL_LIBRARIES = (
    "AutomationMLBaseRoleClassLib",
    "AutomationMLInterfaceClassLib",
    "AutomationMLBaseAttributeTypeLib",
    "CommunicationRoleClassLib",
    "CommunicationInterfaceClassLib",
    "AutomationProjectConfigurationRoleClassLib",
    "AutomationProjectConfigurationInterfaceClassLib",
    "AutomationProjectConfigurationEthernetRoleClassLib",
    "AutomationProjectConfigurationIOLinkRoleClassLib",
    "AutomationProjectConfigurationProfiSafeRoleClassLib",
)

# Tag DataType values -> IEC 61131-3 elementary types. Matching is
# case-insensitive, so both "Bool" (common in exports) and "BOOL" work.
_ELEMENTARY = [
    "BOOL", "BYTE", "WORD", "DWORD", "LWORD",
    "SINT", "INT", "DINT", "LINT", "USINT", "UINT", "UDINT", "ULINT",
    "REAL", "LREAL", "TIME", "STRING", "WSTRING", "CHAR", "WCHAR",
]
DATA_TYPES = {t.lower(): t for t in _ELEMENTARY}


def normalize_data_type(value: str | None) -> str | None:
    if value is None:
        return None
    return DATA_TYPES.get(value.strip().lower())


def has_role(node: Node, role: str) -> bool:
    return role in roles_of(node.ie)


def check_document_version(versions: dict[str, str], diags: Diagnostics) -> str | None:
    v = versions.get(DOCUMENT_IDENTIFIER)
    if v is None:
        diags.warning("apc-version-missing",
                      "The file does not declare an AR APC version (AdditionalInformation DocumentVersions); "
                      "reading it with the AR APC 1.4.0 profile.")
    elif v not in SUPPORTED_VERSIONS:
        diags.warning("apc-version-unsupported",
                      f"The file declares AR APC {v}; this reader profile is for 1.4.0. Reading anyway.")
    return v


def _item(node: Node) -> dict:
    ie = node.ie
    d = {
        "sourceId": node.id,
        "name": node.name,
        "typeName": attr_value(ie, "TypeName"),
        "typeIdentifier": attr_value(ie, "TypeIdentifier"),
        "deviceItemType": attr_value(ie, "DeviceItemType"),
        "positionNumber": _int(attr_value(ie, "PositionNumber")),
        "builtIn": (attr_value(ie, "BuiltIn") or "").lower() == "true",
        "channels": [],
        "items": [],
    }
    if has_role(node, ROLE_COMM_INTERFACE):
        d["kind"] = "communicationInterface"
    elif has_role(node, ROLE_COMM_PORT):
        d["kind"] = "communicationPort"
    else:
        d["kind"] = "deviceItem"
    for x in ie.external_interfaces or []:
        if x.ref_base_class_path == ICL_CHANNEL:
            d["channels"].append({
                "sourceId": x.id,
                "name": x.name,
                "type": attr_value(x, "Type"),
                "ioType": attr_value(x, "IoType"),
                "number": _int(attr_value(x, "Number")),
                "length": _int(attr_value(x, "Length")),
            })
    for c in node.children:
        if any(has_role(c, r) for r in DEVICE_ITEM_ROLES):
            d["items"].append(_item(c))
    return {k: v for k, v in d.items() if v is not None}


def _int(v: str | None) -> int | None:
    try:
        return int(v) if v not in (None, "") else None
    except ValueError:
        return None


def read_hardware(index: Index, diags: Diagnostics) -> dict:
    """Hardware and topology, taken from AR APC unchanged (spec 7, item 1)."""
    devices, subnets, nodes, controllers = [], [], [], []
    for n in index.nodes:
        if has_role(n, ROLE_DEVICE):
            items = [_item(c) for c in n.children if any(has_role(c, r) for r in DEVICE_ITEM_ROLES)]
            devices.append({
                "sourceId": n.id,
                "name": n.name,
                "typeIdentifier": attr_value(n.ie, "TypeIdentifier"),
                "items": items,
            })
            devices[-1] = {k: v for k, v in devices[-1].items() if v is not None}
        if has_role(n, ROLE_SUBNET):
            subnets.append({"sourceId": n.id, "name": n.name, "type": attr_value(n.ie, "Type") or "", "nodes": []})
        if has_role(n, ROLE_NODE):
            nodes.append({
                "sourceId": n.id,
                "name": n.name,
                "type": attr_value(n.ie, "Type") or "",
                "networkAddress": attr_value(n.ie, "NetworkAddress") or "",
                "subnetMask": attr_value(n.ie, "SubnetMask") or "",
                "deviceItem": _owner_item(n),
            })
        if any(has_role(n, r) for r in DEVICE_ITEM_ROLES) and (attr_value(n.ie, "DeviceItemType") or "").upper() == "CPU":
            controllers.append({"sourceId": n.id, "name": n.name, "device": _owner_device(n)})

    # Node <-> Subnet links
    subnet_by_id = {s["sourceId"]: s for s in subnets}
    node_ids = {x["sourceId"] for x in nodes}
    for _, link in index.links:
        a = index.interfaces.get(link.ref_partner_side_a)
        b = index.interfaces.get(link.ref_partner_side_b)
        if not a or not b:
            continue
        for x, y in ((a, b), (b, a)):
            if x[0].id in node_ids and y[0].id in subnet_by_id:
                subnet_by_id[y[0].id]["nodes"].append(x[0].id)

    if not controllers:
        diags.error("no-controller", "No DeviceItem with DeviceItemType 'CPU' found; nothing to generate a control project for.")
    return {"devices": devices, "subnets": subnets, "nodes": nodes, "controllers": controllers}


def _owner_item(n: Node) -> str | None:
    for a in n.ancestors():
        if any(has_role(a, r) for r in DEVICE_ITEM_ROLES) and not has_role(a, ROLE_COMM_INTERFACE):
            return a.id
    return None


def _owner_device(n: Node) -> str | None:
    for a in n.ancestors():
        if has_role(a, ROLE_DEVICE):
            return a.id
    return None


def controller_of(n: Node) -> str | None:
    for a in [n, *n.ancestors()]:
        if any(has_role(a, r) for r in DEVICE_ITEM_ROLES) and (attr_value(a.ie, "DeviceItemType") or "").upper() == "CPU":
            return a.id
    return None


def read_tags(index: Index, diags: Diagnostics) -> tuple[list[dict], dict[str, dict]]:
    """Signals = AR APC Tags in TagTables, with their linked Channel.

    Returns (signals, signal_by_interface_id).
    """
    channels: dict[str, Any] = {}
    for iid, (owner, x) in index.interfaces.items():
        if x.ref_base_class_path == ICL_CHANNEL:
            channels[iid] = (owner, x)

    signals, by_iid = [], {}
    for n in index.nodes:
        if not (has_role(n, ROLE_TAG_TABLE) or has_role(n, ROLE_TAG_FOLDER)):
            continue
        for x in n.ie.external_interfaces or []:
            if x.ref_base_class_path != ICL_TAG:
                continue
            raw_type = attr_value(x, "DataType")
            dtype = normalize_data_type(raw_type)
            io = (attr_value(x, "IoType") or "").strip().lower()
            sig = {
                "sourceId": x.id,
                "name": x.name,
                "dataType": dtype or (raw_type or ""),
                "direction": {"input": "input", "output": "output"}.get(io, "internal"),
                "address": attr_value(x, "LogicalAddress") or "",
                "comment": attr_value(x, "Comment") or "",
                "controller": controller_of(n),
                "channel": None,
            }
            if dtype is None:
                diags.error("tag-data-type", f"Tag '{x.name}' has data type '{raw_type}', which is not an IEC 61131-3 elementary type known to the reader.", x.id)
            if sig["direction"] == "internal":
                diags.warning("tag-not-io", f"Tag '{x.name}' has IoType '{attr_value(x, 'IoType')}'; only Input and Output tags become I/O signals.", x.id)
            signals.append(sig)
            by_iid[x.id] = sig

    for _, link in index.links:
        a, b = link.ref_partner_side_a, link.ref_partner_side_b
        for t, c in ((a, b), (b, a)):
            if t in by_iid and c in channels:
                sig = by_iid[t]
                ch_owner, ch = channels[c]
                if sig["channel"] and sig["channel"] != ch.id:
                    diags.error("tag-multiple-channels", f"Tag '{sig['name']}' is linked to more than one channel.", sig["sourceId"])
                sig["channel"] = ch.id
                ch_io = (attr_value(ch, "IoType") or "").strip().lower()
                if ch_io and sig["direction"] in ("input", "output") and ch_io != sig["direction"]:
                    diags.error("tag-channel-direction", f"Tag '{sig['name']}' is an {sig['direction']} but its channel '{ch.name}' is an {ch_io}.", sig["sourceId"])
    for sig in signals:
        if sig["channel"] is None and sig["direction"] != "internal":
            diags.warning("tag-no-channel", f"Signal '{sig['name']}' is not linked to a hardware channel.", sig["sourceId"])
    return signals, by_iid
