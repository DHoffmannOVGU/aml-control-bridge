"""The controller side of the simulation: the generated project running on truST.

The project is generated from the AML file exactly as for hardware (PLCopen XML -> truST
import -> build), only with truST's ``simulated`` I/O driver. The simulator then talks to
the running runtime over its control endpoint (newline-delimited JSON, the protocol that
``trust-runtime ctl`` uses): ``io.write`` sets an input address, ``io.read`` returns the
process image.
"""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import time
from pathlib import Path


class TrustError(RuntimeError):
    pass


def find_trust(explicit: str | None = None) -> str | None:
    return explicit or os.environ.get("AMLBRIDGE_TRUST_RUNTIME") or shutil.which("trust-runtime")


def build_project(aml: Path, work: Path, trust: str, log=print) -> tuple[Path, list[dict], list[str]]:
    """AML -> build plan -> PLCopen XML + truST shell -> import -> build. Returns the project
    folder, the signal list and the variable paths of the sequences' active steps."""
    from ..gentrust import generate
    from ..reader import read
    from ..cli import profile

    plan, diags = read(aml)
    if diags.has_errors:
        raise TrustError("the AML file has errors:\n" + "\n".join(str(d) for d in diags if d.severity == "error"))
    res = generate(plan, profile("trust-sim", None), work)
    if res.diagnostics.has_errors:
        raise TrustError(str(res.diagnostics))

    def run(*args):
        p = subprocess.run([trust, *args], capture_output=True, text=True, timeout=900)
        if p.returncode:
            raise TrustError(f"trust-runtime {' '.join(args)} failed:\n{p.stdout[-2000:]}\n{p.stderr[-2000:]}")

    log(f"generated {res.plcopen.name}; importing into truST")
    run("plcopen", "import", "--input", str(res.plcopen), "--project", str(res.out_dir))
    log("building the truST program")
    run("build", "--project", str(res.out_dir), "--ci")
    types = {t["name"]: t for t in plan["componentTypes"]}
    steps = [f"{c['name']}.ActiveStep" for a in plan["applications"] for c in a["components"]
             if types.get(c["type"], {}).get("kind") == "sequence"]
    return res.out_dir, res.signals, steps


class TrustRuntime:
    """A running ``trust-runtime run`` process and one control connection to it."""

    def __init__(self, project: Path, trust: str):
        self.project, self.trust = Path(project), trust
        self.proc: subprocess.Popen | None = None
        self.sock: socket.socket | None = None
        self.buf = b""
        self.token: str | None = None
        self._id = 0

    # lifecycle
    def start(self, timeout: float = 30.0) -> None:
        self.proc = subprocess.Popen([self.trust, "run", "--project", str(self.project)], cwd=self.project,
                                     stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        end = time.monotonic() + timeout
        last = None
        while time.monotonic() < end:
            if self.proc.poll() is not None:
                raise TrustError("truST runtime exited:\n" + (self.proc.stdout.read() or "")[-3000:])
            try:
                self._connect()
                self.request("status")
                return
            except (OSError, TrustError, ValueError) as e:
                last = e
                self.close_socket()
                time.sleep(0.2)
        raise TrustError(f"truST runtime did not answer on its control endpoint: {last}")

    def stop(self) -> None:
        try:
            if self.sock:
                self.request("shutdown", {"exit": True})
        except Exception:
            pass
        self.close_socket()
        if self.proc:
            try:
                self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.proc.kill()

    def close_socket(self):
        if self.sock:
            try:
                self.sock.close()
            except OSError:
                pass
        self.sock, self.buf = None, b""

    def _endpoint(self) -> tuple[str, str | None]:
        f = self.project / ".trust-runtime" / "control.json"
        info = json.loads(f.read_text())
        ep = info.get("endpoint") or info.get("address")
        tok = info.get("auth_token") or info.get("token")
        return ep, tok

    def _connect(self):
        ep, self.token = self._endpoint()
        if ep.startswith("unix://"):
            s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            s.connect(ep[len("unix://"):])
        elif ep.startswith("tcp://"):
            host, port = ep[len("tcp://"):].rsplit(":", 1)
            s = socket.create_connection((host, int(port)), timeout=2)
        else:
            raise TrustError(f"unsupported control endpoint {ep!r}")
        s.settimeout(2.0)
        self.sock = s

    # protocol
    def request(self, kind: str, params: dict | None = None):
        if not self.sock:
            raise TrustError("not connected")
        self._id += 1
        msg = {"id": self._id, "type": kind}
        if self.token:
            msg["auth"] = self.token
        if params is not None:
            msg["params"] = params
        self.sock.sendall((json.dumps(msg) + "\n").encode())
        while b"\n" not in self.buf:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise TrustError("control connection closed")
            self.buf += chunk
        line, self.buf = self.buf.split(b"\n", 1)
        reply = json.loads(line)
        if not reply.get("ok", False):
            raise TrustError(f"{kind}: {reply.get('error') or reply}")
        return reply.get("result", {})

    def write_inputs(self, values: dict[str, bool]) -> None:
        for addr, v in values.items():
            self.request("io.write", {"address": addr, "value": "TRUE" if v else "FALSE"})

    def read_image(self) -> dict[str, bool]:
        snap = self.request("io.read")["snapshot"]
        out = {}
        for e in snap.get("inputs", []) + snap.get("outputs", []):
            out[e["address"] if "address" in e else e["name"]] = str(e["value"]).lower() in ("bool(true)", "true", "1")
        return out

    def read_variables(self, paths: list[str]) -> dict:
        try:
            return self.request("variables.read", {"paths": paths})
        except TrustError:
            return {}
