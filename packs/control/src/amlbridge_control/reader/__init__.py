"""AML reader: loads an AR APC 1.4.0 file with APC-Bridge-Ext content,
validates it and emits the target-neutral build plan."""

from __future__ import annotations

import hashlib
from pathlib import Path

from .. import PLAN_VERSION, __version__
from amlbridge.diagnostics import Diagnostics
from . import apc14, ext01
from .caex import build_index, load

# SDK validation codes about class references; filtered against known libraries.
_REFERENCE_CODES = {"unresolved-role-class-reference", "unresolved-interface-class-reference",
                    "unresolved-system-unit-class-reference", "unresolved-attribute-type-reference"}


def read(path: str | Path) -> tuple[dict, Diagnostics]:
    path = Path(path)
    diags = Diagnostics()
    loaded = load(path)
    doc = loaded.doc
    known_libs = set(apc14.KNOWN_EXTERNAL_LIBRARIES) | set(ext01.LIBRARIES) | _installed_library_names()
    embedded = {lib.name for lib in (doc.role_class_libs or [])} | {lib.name for lib in (doc.interface_class_libs or [])}

    with_sdk_checks(doc, known_libs, embedded, diags)
    apc_version = apc14.check_document_version(loaded.document_versions, diags)

    index = build_index(doc)
    hardware = apc14.read_hardware(index, diags)
    signals, signals_by_iid = apc14.read_tags(index, diags)
    data_types = ext01.read_data_types(index, diags)
    types = ext01.read_component_types(index, {t["name"] for t in data_types}, diags)
    controllers = {c["sourceId"] for c in hardware["controllers"]}
    apps, connections = ext01.read_applications(index, types, signals_by_iid, controllers, diags)
    _cross_checks(types, apps, connections, signals, diags)

    project = next((n for n in index.nodes if apc14.has_role(n, apc14.ROLE_PROJECT)), None)
    plan = {
        "planVersion": PLAN_VERSION,
        "generator": {"name": "amlbridge", "version": __version__},
        "source": {
            "file": path.name,
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "caexSchemaVersion": loaded.source_schema_version,
            "lastWritingDate": loaded.last_writing,
            "profiles": {
                "apc": {"identifier": apc14.DOCUMENT_IDENTIFIER, "declaredVersion": apc_version or "", "readerProfile": apc14.PROFILE},
                "extension": {"identifier": ext01.DOCUMENT_IDENTIFIER,
                              "declaredVersion": loaded.document_versions.get(ext01.DOCUMENT_IDENTIFIER, ""),
                              "readerProfile": ext01.PROFILE},
            },
        },
        "project": {"name": project.name if project else path.stem, "sourceId": project.id if project else ""},
        "hardware": hardware,
        "signals": signals,
        "dataTypes": data_types,
        "componentTypes": [{k: v for k, v in t.items() if k != "libraryPath"} for t in types],
        "applications": apps,
        "connections": connections,
        "diagnostics": [d.to_dict() for d in sorted(set(diags), key=_diag_key)],
    }
    return plan, diags


def _installed_library_names() -> set[str]:
    """The AutomationML standard libraries the core ships (Extended, CS, ...): a model may
    reference their classes by path without embedding them, like the AR APC libraries."""
    from amlbridge.amlt import stdlib

    return set(stdlib().libs)


def _diag_key(d):
    order = {"error": 0, "warning": 1, "info": 2}
    return (order.get(d.severity, 3), d.code, d.sourceId or "", d.message)


def with_sdk_checks(doc, known_libs: set[str], embedded: set[str], diags: Diagnostics) -> None:
    for issue in doc.caex_validation_issues():
        if issue.code in _REFERENCE_CODES:
            lib = (issue.target or "").split("/")[0]
            if lib in known_libs and lib not in embedded:
                continue  # standard / AR APC library referenced by path, not embedded
        if issue.code == "missing-class-attribute":
            continue  # instances need not repeat type attributes such as Body
        sev = diags.error if issue.severity == "error" else diags.warning
        sev(f"caex-{issue.code}", issue.message)


def _cross_checks(types, apps, connections, signals, diags: Diagnostics) -> None:
    type_by_name = {t["name"]: t for t in types}
    driven = {(c["to"].get("component"), c["to"].get("port")) for c in connections if "component" in c["to"]}
    used_signals = {c["from"].get("signal") for c in connections} | {c["to"].get("signal") for c in connections}
    for app in apps:
        for comp in app["components"]:
            t = type_by_name.get(comp["type"])
            params = {p["port"] for p in comp["parameters"]}
            for p in t["inputs"] if t else []:
                if (comp["name"], p["name"]) not in driven and p["name"] not in params:
                    diags.info("input-unconnected", f"Input '{comp['name']}.{p['name']}' is neither connected nor set; it keeps its initial value.", comp["sourceId"])
                if (comp["name"], p["name"]) in driven and p["name"] in params:
                    diags.warning("input-connected-and-set", f"Input '{comp['name']}.{p['name']}' is connected and also has a constant value; the connection wins.", comp["sourceId"])
    for s in signals:
        if s["direction"] in ("input", "output") and s["name"] not in used_signals:
            diags.info("signal-unused", f"Signal '{s['name']}' is not used by the control application.", s["sourceId"])
    names = [c["name"].lower() for a in apps for c in a["components"]]
    for n in sorted({n for n in names if names.count(n) > 1}):
        diags.error("duplicate-component", f"Component name '{n}' is used more than once.")
