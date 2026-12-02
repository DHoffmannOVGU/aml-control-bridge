"""``amlbridge simulate``: closed-loop run of the generated control code on truST."""

from __future__ import annotations

import json
import sys
import tempfile
import threading
from pathlib import Path

from .plant import PlantError, read_plant
from .runner import Event, Simulation, save_trace
from .trust import TrustError, TrustRuntime, build_project, find_trust


def _say(stream: bool):
    def log(msg):
        if stream:
            print(json.dumps({"type": "log", "message": msg}), flush=True)
        else:
            print(msg, file=sys.stderr, flush=True)
    return log


def simulate(a) -> int:
    log = _say(a.stream)
    try:
        plant = read_plant(a.aml)
    except PlantError as e:
        log(f"plant: {e}")
        return 1
    if a.plant:
        print(json.dumps(plant.to_dict(), indent=1))
        return 0

    scenario = json.loads(a.scenario.read_text(encoding="utf-8")) if a.scenario else {}
    duration = a.duration or scenario.get("duration") or 20.0
    events = [Event.from_dict(e) for e in scenario.get("events", [])]

    trust = find_trust(a.trust)
    if not trust:
        log("trust-runtime not found; set AMLBRIDGE_TRUST_RUNTIME or put it on PATH")
        return 2
    tmp = None
    work = a.work
    if work is None:
        tmp = tempfile.TemporaryDirectory(prefix="amlbridge-sim-")
        work = Path(tmp.name)
    try:
        project, signals, steps = build_project(a.aml, work, trust, log)
        rt = TrustRuntime(project, trust)
        log("starting truST runtime")
        rt.start()
        try:
            sim = Simulation(plant, rt, "truST", step_paths=steps, signals=signals)
            if a.stream:
                print(json.dumps({"type": "plant", "plant": plant.to_dict(), "runtime": "truST"}), flush=True)
                _stream(sim)
            else:
                log(f"running {duration:g} s")
                sim.run(duration, events)
                last = sim.trace.frames[-1]
                log(f"done: {len(sim.trace.frames)} frames, box at {last['x']:.0f} mm, "
                    f"{last['reversals']} reversals, {'on the belt' if last['onBelt'] else 'FELL OFF'}")
            if a.record:
                save_trace(sim.trace, a.record)
                log(f"trace written to {a.record}")
        finally:
            rt.stop()
    except TrustError as e:
        log(str(e))
        return 1
    finally:
        if tmp:
            tmp.cleanup()
    return 0


def _stream(sim: Simulation, period: float = 0.04) -> None:
    import queue
    import time

    cmds: "queue.Queue[dict]" = queue.Queue()

    def reader():
        for line in sys.stdin:
            line = line.strip()
            if line:
                try:
                    cmds.put(json.loads(line))
                except ValueError:
                    pass
        cmds.put({"cmd": "stop"})

    threading.Thread(target=reader, daemon=True).start()
    while True:
        stop = False
        while not cmds.empty():
            c = cmds.get()
            if c.get("cmd") == "stop":
                stop = True
            else:
                sim.apply(c)
        if stop:
            break
        frame = sim.tick()
        print(json.dumps({"type": "frame", **frame}), flush=True)
        time.sleep(max(0.0, period - (time.monotonic() - sim.last)))
