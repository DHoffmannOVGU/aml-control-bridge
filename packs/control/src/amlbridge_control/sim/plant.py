"""The virtual plant: read from the same AML file as the control code.

The plant is found by role, not by name. An element is

* the **belt** when its class supports ``.../BeltConveyor`` (attributes Length, Speed),
* a **light barrier** when it supports ``.../Sensor`` and has a ``Position``,
* a **push button** when it supports ``.../Sensor`` and has a ``Contact`` (NO or NC),
* the **motor** when it supports ``.../Actuator`` (two signal interfaces Forward, Reverse),
* the **product** when it supports ``.../Product`` (Length, Position).

Which controller address a device signal is wired to comes from the links in the file:
device interface -> I/O channel -> AR APC tag -> logical address. Nothing is configured
twice.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path


class PlantError(ValueError):
    pass


@dataclass
class Signal:
    """A device signal and the controller I/O it is wired to (through channel and tag)."""

    device: str
    interface: str
    tag: str | None = None
    address: str | None = None      # trust-style %IX0.2 / %QX0.0
    direction: str | None = None    # input / output, seen from the controller


@dataclass
class LightBarrier:
    name: str
    position: float
    signal: Signal


@dataclass
class PushButton:
    name: str
    normally_closed: bool
    signal: Signal


@dataclass
class Plant:
    name: str
    belt: str
    length: float
    speed: float
    width: float
    motor: str
    forward: Signal
    reverse: Signal
    sensors: list[LightBarrier]
    buttons: list[PushButton]
    product: str
    product_length: float
    product_start: float

    def signals(self) -> list[Signal]:
        return [self.forward, self.reverse, *(s.signal for s in self.sensors), *(b.signal for b in self.buttons)]

    def to_dict(self) -> dict:
        def sig(s: Signal):
            return {"device": s.device, "interface": s.interface, "tag": s.tag, "address": s.address}
        return {
            "name": self.name,
            "belt": {"name": self.belt, "length": self.length, "speed": self.speed, "width": self.width},
            "motor": {"name": self.motor, "forward": sig(self.forward), "reverse": sig(self.reverse)},
            "sensors": [{"name": s.name, "position": s.position, "signal": sig(s.signal)} for s in self.sensors],
            "buttons": [{"name": b.name, "normallyClosed": b.normally_closed, "signal": sig(b.signal)} for b in self.buttons],
            "product": {"name": self.product, "length": self.product_length, "start": self.product_start},
        }


# ------------------------------------------------------------------ reading

def _xml_text(path: Path) -> str:
    text = path.read_text(encoding="utf-8-sig")
    if path.suffix.lower() == ".amlt":
        from amlbridge.amlt import installed, to_xml

        text = to_xml(text, installed(path)).decode("utf-8")
    return text


def _attr(el: ET.Element, name: str) -> str | None:
    for a in el.findall("Attribute"):
        if a.get("Name") == name:
            v = a.find("Value")
            return v.text if v is not None else None
    return None


def _num(el: ET.Element, name: str, what: str) -> float:
    v = _attr(el, name)
    try:
        return float(v)
    except (TypeError, ValueError):
        raise PlantError(f"{what} '{el.get('Name')}' needs a numeric attribute {name} (has {v!r})") from None


def read_plant(path: str | Path) -> Plant:
    path = Path(path)
    root = ET.fromstring(_xml_text(path))

    units: dict[str, ET.Element] = {}
    for lib in root.findall("SystemUnitClassLib"):
        def walk(n, prefix):
            for c in n.findall("SystemUnitClass"):
                p = f"{prefix}/{c.get('Name')}"
                units[p] = c
                walk(c, p)
        walk(lib, lib.get("Name"))

    def roles(el: ET.Element) -> list[str]:
        out = [r.get("RefBaseRoleClassPath", "") for r in el.findall("RoleRequirements")]
        out += [r.get("RefRoleClassPath", "") for r in el.findall("SupportedRoleClass")]
        cls, seen = el.get("RefBaseSystemUnitPath"), set()
        while cls and cls in units and cls not in seen:
            seen.add(cls)
            u = units[cls]
            out += [r.get("RefRoleClassPath", "") for r in u.findall("SupportedRoleClass")]
            cls = u.get("RefBaseClassPath")
        return out

    def is_a(el, role):
        return any(r == role or r.endswith("/" + role) for r in roles(el))

    elements: list[ET.Element] = []
    iface_owner: dict[str, tuple[ET.Element, ET.Element]] = {}
    links: list[tuple[str, str]] = []
    for ih in root.findall("InstanceHierarchy"):
        for el in ih.iter("InternalElement"):
            elements.append(el)
            for x in el.findall("ExternalInterface"):
                iface_owner[f"{el.get('ID')}:{x.get('Name')}"] = (el, x)
                if x.get("ID"):
                    iface_owner[x.get("ID")] = (el, x)
            for ln in el.findall("InternalLink"):
                links.append((ln.get("RefPartnerSideA", ""), ln.get("RefPartnerSideB", "")))

    neighbours: dict[str, set[str]] = {}

    def key(ref):
        if ref in iface_owner:
            el, x = iface_owner[ref]
            return f"{el.get('ID')}:{x.get('Name')}"
        return ref

    for a, b in links:
        a, b = key(a), key(b)
        neighbours.setdefault(a, set()).add(b)
        neighbours.setdefault(b, set()).add(a)

    def cls_of(x: ET.Element) -> str:
        return x.get("RefBaseClassPath", "")

    def resolve(el: ET.Element, iface: str) -> Signal:
        sig = Signal(device=el.get("Name"), interface=iface)
        start = f"{el.get('ID')}:{iface}"
        if start not in iface_owner:
            raise PlantError(f"'{el.get('Name')}' has no interface '{iface}' to wire")
        # device -> channel -> tag, by links
        for ch in neighbours.get(start, ()):
            chel, chx = iface_owner.get(ch, (None, None))
            if chx is None or not cls_of(chx).endswith("/Channel"):
                continue
            for t in neighbours.get(ch, ()):
                _, tx = iface_owner.get(t, (None, None))
                if tx is None or not cls_of(tx).endswith("/Tag"):
                    continue
                io = (_attr(tx, "IoType") or "").lower()
                addr = _attr(tx, "LogicalAddress") or ""
                sig.tag, sig.direction = tx.get("Name"), io
                sig.address = ("%IX" if io == "input" else "%QX") + addr
        return sig

    belts = [e for e in elements if is_a(e, "BeltConveyor")]
    if len(belts) != 1:
        raise PlantError(f"expected one element with role BeltConveyor, found {len(belts)}")
    belt = belts[0]
    motors = [e for e in elements if is_a(e, "Actuator")]
    if len(motors) != 1:
        raise PlantError(f"expected one Actuator (the belt motor), found {len(motors)}")
    motor = motors[0]
    products = [e for e in elements if is_a(e, "Product")]
    if len(products) != 1:
        raise PlantError(f"expected one Product (the box), found {len(products)}")
    product = products[0]

    sensors, buttons = [], []
    for e in elements:
        if not is_a(e, "Sensor"):
            continue
        if _attr(e, "Position") is not None:
            sensors.append(LightBarrier(e.get("Name"), _num(e, "Position", "Sensor"), resolve(e, "Detected")))
        elif _attr(e, "Contact") is not None:
            buttons.append(PushButton(e.get("Name"), (_attr(e, "Contact") or "").upper() == "NC", resolve(e, "Pressed")))
    sensors.sort(key=lambda s: s.position)

    plant = Plant(
        name=path.stem,
        belt=belt.get("Name"),
        length=_num(belt, "Length", "Belt"),
        speed=_num(belt, "Speed", "Belt"),
        width=float(_attr(belt, "Width") or 80),
        motor=motor.get("Name"),
        forward=resolve(motor, "Forward"),
        reverse=resolve(motor, "Reverse"),
        sensors=sensors,
        buttons=buttons,
        product=product.get("Name"),
        product_length=_num(product, "Length", "Product"),
        product_start=_num(product, "Position", "Product"),
    )
    for s in plant.signals():
        if not s.address:
            raise PlantError(f"{s.device}.{s.interface} is not wired to a controller tag (device -> channel -> tag)")
    return plant


# ------------------------------------------------------------------ physics

@dataclass
class PlantState:
    """Box position along the belt; everything else follows from it."""

    plant: Plant
    x: float = 0.0                # box centre, mm from the left belt end
    on_belt: bool = True
    direction: int = 0            # +1 right, -1 left, 0 stopped (from the motor signals)
    fault: str | None = None      # e.g. both directions at once
    pressed: dict[str, bool] = field(default_factory=dict)
    reversals: int = 0
    _last_dir: int = 0

    @classmethod
    def start(cls, plant: Plant) -> "PlantState":
        return cls(plant=plant, x=plant.product_start)

    def place(self, x: float) -> None:
        self.x = max(0.0, min(self.plant.length, x))
        self.on_belt = True

    def step(self, dt: float, outputs: dict[str, bool]) -> None:
        """Advance by dt seconds with the controller outputs (address -> value)."""
        fwd = outputs.get(self.plant.forward.address, False)
        rev = outputs.get(self.plant.reverse.address, False)
        if fwd and rev:
            self.fault = "Motor told to run forward and reverse at once"
            d = 0
        else:
            d = 1 if fwd else -1 if rev else 0
        if d and self._last_dir and d != self._last_dir:
            self.reversals += 1
        if d:
            self._last_dir = d
        self.direction = d
        if self.on_belt and d:
            self.x += d * self.plant.speed * dt
            if self.x < 0 or self.x > self.plant.length:
                self.on_belt = False   # off the end: the box falls down
                self.x = max(-self.plant.product_length, min(self.plant.length + self.plant.product_length, self.x))

    def sensor_values(self) -> dict[str, bool]:
        half = self.plant.product_length / 2
        return {s.name: self.on_belt and abs(self.x - s.position) <= half for s in self.plant.sensors}

    def inputs(self) -> dict[str, bool]:
        """Controller inputs (address -> value) the plant produces now."""
        out = {}
        sv = self.sensor_values()
        for s in self.plant.sensors:
            out[s.signal.address] = sv[s.name]
        for b in self.plant.buttons:
            p = self.pressed.get(b.name, False)
            out[b.signal.address] = (not p) if b.normally_closed else p
        return out
