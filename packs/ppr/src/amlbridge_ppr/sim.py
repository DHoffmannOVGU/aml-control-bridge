"""Discrete-event simulation of a flow net.

Semantics (a timed Petri net read from the PPR model, after VDI 3682):

* every product, energy or information element is a place holding units (tokens);
  a place with ``initial: null`` is unlimited,
* a process can start when each input holds a unit, each predecessor has finished once
  more than this process has started, each of its resources is free, and it is not
  already running (one run at a time per process; model parallel stations as two
  processes),
* starting takes one unit from each input and occupies the resources; after
  ``duration`` seconds the process puts one unit into each output, frees the resources
  and lets each successor start once more,
* processes are tried in the order of the flow net: closer to the end product first, then
  model order (see ``net._dispatch_order``), so a step that finishes work wins a shared
  resource over one that starts new work. Nothing is random: the same model gives the
  same trace.

The run ends when nothing runs and nothing can start, or at ``until`` seconds. The same
algorithm is in the Behaviour view (``editors/aml-ppr/media/flow/engine.js``); a test
keeps both traces identical.
"""

from __future__ import annotations

import heapq
import math

INF = math.inf


def simulate(net: dict, until: float = 3600.0, max_events: int = 100_000) -> dict:
    places = {p["id"]: p for p in net["places"]}
    procs = net["processes"]
    pid = {p["id"]: p for p in procs}
    tokens = {i: (INF if p["initial"] is None else p["initial"]) for i, p in places.items()}
    order_tok = {(a, p["id"]): 0 for p in procs for a in p["after"]}
    busy = {r["id"]: 0 for r in net["resources"]}
    cap = {r["id"]: r.get("capacity", 1) for r in net["resources"]}
    running: dict[str, bool] = {p["id"]: False for p in procs}
    runs = {p["id"]: 0 for p in procs}
    proc_busy = {p["id"]: 0.0 for p in procs}
    res_busy = {r: 0.0 for r in busy}
    heap: list = []
    events: list[dict] = []
    seq = 0
    t = 0.0
    outcome = "complete"

    def can_start(p) -> bool:
        if running[p["id"]]:
            return False
        if any(tokens[i] < 1 for i in p["inputs"]):
            return False
        if any(order_tok[(a, p["id"])] < 1 for a in p["after"]):
            return False
        return all(busy[r] < cap[r] for r in p["resources"])

    while True:
        started = True
        while started:
            started = False
            for p in procs:
                if can_start(p):
                    for i in p["inputs"]:
                        tokens[i] -= 1
                    for a in p["after"]:
                        order_tok[(a, p["id"])] -= 1
                    for r in p["resources"]:
                        busy[r] += 1
                    running[p["id"]] = True
                    end = t + p["duration"]
                    heapq.heappush(heap, (end, seq, p["id"]))
                    seq += 1
                    events.append({"t": t, "type": "start", "process": p["id"], "end": end})
                    started = True
        if not heap:
            break
        if len(events) >= max_events:
            outcome = "event-limit"
            break
        end, _, i = heapq.heappop(heap)
        if end > until:
            outcome = "time-limit"
            heapq.heappush(heap, (end, _, i))
            t = until
            break
        t = end
        p = pid[i]
        running[i] = False
        runs[i] += 1
        proc_busy[i] += p["duration"]
        for o in p["outputs"]:
            tokens[o] += 1
        for r in p["resources"]:
            busy[r] -= 1
            res_busy[r] += p["duration"]
        for q in procs:
            if i in q["after"]:
                order_tok[(i, q["id"])] += 1
        events.append({"t": t, "type": "finish", "process": i})

    # Work still in progress at a time limit counts up to the limit.
    for end, _, i in heap:
        d = pid[i]["duration"] - (end - t)
        proc_busy[i] += d
        for r in pid[i]["resources"]:
            res_busy[r] += d

    waiting = {}
    if outcome == "complete":
        for p in procs:
            missing = [i for i in p["inputs"] if tokens[i] < 1]
            have = [i for i in p["inputs"] if 1 <= tokens[i] < INF]
            # Stuck: units wait in some inputs for others that will never come.
            if have and missing:
                waiting[p["id"]] = missing
        if waiting:
            outcome = "stalled"

    span = t if t > 0 else 1.0
    return {
        "outcome": outcome,
        "time": t,
        "events": events,
        "runs": runs,
        "final": {i: (None if v == INF else v) for i, v in tokens.items()},
        "utilisation": {r: round(v / span, 4) for r, v in res_busy.items()},
        "processBusy": {i: round(v / span, 4) for i, v in proc_busy.items()},
        "waiting": waiting,
    }


def summary(net: dict, result: dict) -> str:
    names = {x["id"]: x["name"] for k in ("places", "processes", "resources") for x in net[k]}
    lines = [f"{net.get('model') or 'model'}: {result['outcome']} after {result['time']:g} s, "
             f"{sum(result['runs'].values())} process runs"]
    sinks = [p for p in net["places"] if not p["consumedBy"] and p["producedBy"]]
    for p in sinks:
        n = result["final"][p["id"]]
        rate = f" (one per {result['time'] / n:.3g} s on average)" if n else ""
        lines.append(f"  made {n} x {p['name']} in {result['time']:g} s{rate}")
    for r in net["resources"]:
        lines.append(f"  {r['name']:<20} busy {result['utilisation'][r['id']] * 100:5.1f} %")
    for i, missing in result["waiting"].items():
        lines.append(f"  {names[i]} waits for {', '.join(names[m] for m in missing)}")
    return "\n".join(lines)
