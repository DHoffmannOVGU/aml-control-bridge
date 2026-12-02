"""Closed loop: plant simulator <-> controller, in real time.

Every tick the runner reads the controller outputs, moves the plant by the elapsed time,
and writes the sensor and button inputs back. Each tick is also a frame of the trace, so
the same run can be watched live, replayed, and checked by a test.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field

from .plant import Plant, PlantState


@dataclass
class Event:
    at: float                 # seconds from the start
    press: str | None = None  # button name
    release: str | None = None
    place: float | None = None  # put the box at this position (mm)

    @classmethod
    def from_dict(cls, d: dict) -> "Event":
        return cls(at=float(d["at"]), press=d.get("press"), release=d.get("release"), place=d.get("place"))


@dataclass
class Trace:
    plant: dict
    runtime: str
    frames: list[dict] = field(default_factory=list)
    events: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"format": "amlbridge-sim-trace/0.1", "runtime": self.runtime, "plant": self.plant,
                "events": self.events, "frames": self.frames}


class Simulation:
    def __init__(self, plant: Plant, controller, runtime_name: str = "truST", step_paths: list[str] | None = None,
                 signals: list[dict] | None = None):
        self.plant, self.ctl = plant, controller
        self.state = PlantState.start(plant)
        self.trace = Trace(plant.to_dict(), runtime_name)
        self.t0 = None
        self.last = None
        self.written: dict[str, bool] = {}
        self.step_paths = step_paths or []
        # every controller signal (also those not wired to the plant, such as a lamp)
        self.tag_by_addr = {s.address: s.tag for s in plant.signals()}
        self.tag_by_addr.update({s["address"]: s["name"] for s in signals or []})

    # commands (from a scenario or from the view)
    def apply(self, cmd: dict) -> None:
        t = self.now()
        if cmd.get("press"):
            self.state.pressed[cmd["press"]] = True
        if cmd.get("release"):
            self.state.pressed[cmd["release"]] = False
        if cmd.get("place") is not None:
            self.state.place(float(cmd["place"]))
        if cmd.get("reset"):
            self.state = PlantState.start(self.plant)
        self.trace.events.append({"t": round(t, 3), **{k: v for k, v in cmd.items() if k != "cmd"}})

    def now(self) -> float:
        return 0.0 if self.t0 is None else time.monotonic() - self.t0

    def tick(self) -> dict:
        m = time.monotonic()
        if self.t0 is None:
            self.t0 = self.last = m
        dt, self.last = m - self.last, m
        image = self.ctl.read_image()
        outputs = {a: v for a, v in image.items() if a.startswith("%Q")}
        self.state.step(dt, outputs)
        inputs = self.state.inputs()
        changed = {a: v for a, v in inputs.items() if self.written.get(a) != v}
        if changed:
            self.ctl.write_inputs(changed)
            self.written.update(changed)
        io = {self.tag_by_addr.get(a, a): v for a, v in {**image, **inputs}.items() if a in self.tag_by_addr}
        frame = {
            "t": round(m - self.t0, 3),
            "x": round(self.state.x, 2),
            "onBelt": self.state.on_belt,
            "dir": self.state.direction,
            "sensors": self.state.sensor_values(),
            "pressed": {b.name: self.state.pressed.get(b.name, False) for b in self.plant.buttons},
            "io": io,
            "reversals": self.state.reversals,
        }
        if self.state.fault:
            frame["fault"] = self.state.fault
        if self.step_paths:
            frame["step"] = self.read_step()
        self.trace.frames.append(frame)
        return frame

    def read_step(self) -> str | None:
        """Active step of the first sequence; truST reports it as '<Type>_<Step>'."""
        r = self.ctl.read_variables(self.step_paths)
        for v in r.get("values", []) if isinstance(r, dict) else []:
            val, typ = str(v.get("value") or ""), str(v.get("type") or "")
            prefix = typ[: -len("_Step")] + "_" if typ.endswith("_Step") else ""
            step = val[len(prefix):] if prefix and val.startswith(prefix) else val
            return None if step in ("", "NONE") else step
        return None

    def run(self, seconds: float, events: list[Event] = (), period: float = 0.02, on_frame=None) -> Trace:
        pending = sorted(events, key=lambda e: e.at)
        self.tick()
        while self.now() < seconds:
            while pending and pending[0].at <= self.now():
                e = pending.pop(0)
                self.apply({k: v for k, v in (("press", e.press), ("release", e.release), ("place", e.place)) if v is not None})
            frame = self.tick()
            if on_frame:
                on_frame(frame)
            time.sleep(max(0.0, period - (time.monotonic() - self.last)))
        return self.trace


def save_trace(trace: Trace, path) -> None:
    with open(path, "w", encoding="utf-8") as f:
        json.dump(trace.to_dict(), f, separators=(",", ":"))
