"""Headless runtime test on 4diac FORTE (spec 8, criteria 2, 3 and 6).

Generates the 4diac project for the forte-sim target, compiles FORTE with the
generated function block types (amlbridge.genforte), boots it with the
generated .fboot file, then toggles simulated inputs through the FORTE
management interface and checks the outputs (examples/.../runtime-test.json).

Needs a FORTE source tree:  AMLBRIDGE_FORTE_SRC=/path/to/4diac-forte (3.3.0)
Optional build cache:       AMLBRIDGE_FORTE_BUILD=/path/to/build-dir
Needs cmake >= 3.30, ninja and a C++20 compiler.
"""

import json
import os
import shutil
import socket
import subprocess
import time
from pathlib import Path

import pytest

from amlbridge_control.forte import ForteClient
from amlbridge_control.gen4diac import generate
from amlbridge_control.genforte import export
from conftest import PACK, ROOT, target

pytestmark = pytest.mark.forte
FORTE_SRC = os.environ.get("AMLBRIDGE_FORTE_SRC")


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def forte_binary(example_plan, tmp_path_factory):
    if not FORTE_SRC:
        pytest.skip("set AMLBRIDGE_FORTE_SRC to a 4diac FORTE source tree to run the runtime test")
    if not shutil.which("cmake") or not shutil.which("ninja"):
        pytest.skip("cmake and ninja are needed")
    work = tmp_path_factory.mktemp("forte")
    result = generate(example_plan, target("forte-sim"), work / "4diac")
    assert not result.diagnostics.has_errors
    export(result.types, work / "forte-cpp")
    build = Path(os.environ.get("AMLBRIDGE_FORTE_BUILD") or work / "build")
    subprocess.run(["cmake", "-S", str(PACK / "tools" / "forte-harness"), "-B", str(build), "-G", "Ninja",
                    "-DCMAKE_BUILD_TYPE=Release", f"-DFORTE_SOURCE_DIR={FORTE_SRC}",
                    f"-DAMLBRIDGE_GENERATED_DIR={work / 'forte-cpp'}"], check=True, capture_output=True)
    proc = subprocess.run(["cmake", "--build", str(build)], capture_output=True, text=True)
    assert proc.returncode == 0, proc.stdout[-4000:] + proc.stderr[-4000:]
    return build / "forte" / "forte", result


def test_toggle_inputs_observe_outputs(forte_binary, example_plan):
    binary, result = forte_binary
    scenario = json.loads((ROOT / "examples" / "sorting-station" / "runtime-test.json").read_text())
    (system,) = result.systems.values()
    by_source = {fb.source_id: fb for fb in system["network"].fbs if fb.source_id}
    io = {s["name"]: by_source[s["sourceId"]] for s in example_plan["signals"] if s["sourceId"] in by_source}

    port = _free_port()
    boot = result.out_dir / "forte" / f"{system['device']}.fboot"
    proc = subprocess.Popen([str(binary), "-f", str(boot), "-c", f"localhost:{port}"],
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    try:
        client = ForteClient(port=port)
        client.wait_until_up()
        time.sleep(0.3)
        res = scenario["resource"]
        failures = []
        for step in scenario["steps"]:
            for sig, value in step.get("set", {}).items():
                client.write(res, f"{io[sig].name}.SIM", "TRUE" if value else "FALSE")
            time.sleep(scenario["settleMs"] / 1000)
            for sig, value in step.get("expect", {}).items():
                got = client.read(res, f"{io[sig].name}.ECHO")
                if got != ("TRUE" if value else "FALSE"):
                    failures.append(f"{step['name']}: {sig} = {got}, expected {value}")
        assert not failures, "\n".join(failures)
    finally:
        proc.terminate()
        proc.wait(timeout=5)
