"""Headless runtime test on truST (spec 8 criterion 3, applied to the IEC 61131-3 side).

Generates the PLCopen XML and the truST project shell for the trust-sim target,
imports the XML with ``trust-runtime plcopen import``, builds and runs the
project with the simulated I/O driver, then replays
examples/sorting-station/runtime-test.json (the same scenario as the FORTE
test) through ``trust-runtime ctl io-write`` / ``io-read``.

Needs ``trust-runtime`` (truST 0.44.x) on PATH, or AMLBRIDGE_TRUST_RUNTIME
naming it, and an installed truST toolchain (or TRUST_TOOLCHAIN set).
"""

import json
import os
import shutil
import subprocess
import time

import pytest

from amlbridge_control.gentrust import generate
from conftest import ROOT, target

pytestmark = pytest.mark.trust
TRUST = os.environ.get("AMLBRIDGE_TRUST_RUNTIME") or shutil.which("trust-runtime")


def _run(*args, cwd=None, check=True):
    proc = subprocess.run([TRUST, *args], cwd=cwd, capture_output=True, text=True, timeout=600)
    if check:
        assert proc.returncode == 0, f"{' '.join(args)}\n{proc.stdout[-3000:]}\n{proc.stderr[-3000:]}"
    return proc


def _ctl(project, *args):
    out = _run("ctl", "--project", str(project), *args).stdout.strip().splitlines()[-1]
    reply = json.loads(out)
    assert reply.get("ok"), reply
    return reply.get("result", {})


@pytest.fixture(scope="module")
def trust_project(example_plan, tmp_path_factory):
    if not TRUST:
        pytest.skip("trust-runtime not found; set AMLBRIDGE_TRUST_RUNTIME or put it on PATH")
    work = tmp_path_factory.mktemp("trust")
    res = generate(example_plan, target("trust-sim"), work)
    assert not res.diagnostics.has_errors, res.diagnostics
    _run("plcopen", "import", "--input", str(res.plcopen), "--project", str(res.out_dir))
    _run("build", "--project", str(res.out_dir), "--ci")
    _run("validate", "--project", str(res.out_dir), "--ci")
    return res


def test_toggle_inputs_observe_outputs(trust_project):
    project = trust_project.out_dir
    scenario = json.loads((ROOT / "examples" / "sorting-station" / "runtime-test.json").read_text())
    addr = {s["name"]: s["address"] for s in trust_project.signals}
    settle = scenario.get("settleMs", 300) / 1000

    proc = subprocess.Popen([TRUST, "run", "--project", str(project)], cwd=project,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        for _ in range(60):
            if _run("ctl", "--project", str(project), "status", check=False).returncode == 0:
                break
            time.sleep(0.25)
        else:
            pytest.fail("truST runtime did not start:\n" + (proc.stdout.read() if proc.poll() is not None else ""))

        failures = []
        for step in scenario["steps"]:
            for name, value in step.get("set", {}).items():
                _ctl(project, "io-write", addr[name], "true" if value else "false")
            time.sleep(settle)
            snap = _ctl(project, "io-read")["snapshot"]
            values = {e["name"]: e["value"] == "Bool(true)" for e in snap["inputs"] + snap["outputs"]}
            for name, want in step["expect"].items():
                if values.get(name) != want:
                    failures.append(f"{step['name']}: {name} = {values.get(name)}, expected {want}")
        assert not failures, "\n".join(failures)
    finally:
        _run("ctl", "--project", str(project), "shutdown", "--exit", check=False)
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
