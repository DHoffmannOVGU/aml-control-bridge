"""The core stays domain neutral: it never imports a pack and works without any."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from amlbridge import cli, packs
from amlbridge.amlt import libs as libsmod

CORE = Path(__file__).resolve().parents[1] / "src" / "amlbridge"
ROOT = CORE.parents[1]


def test_core_does_not_import_packs():
    offenders = [
        f"{p.relative_to(CORE)}: {m.group(0).strip()}"
        for p in CORE.rglob("*.py")
        for m in re.finditer(r"^\s*(from|import)\s+amlbridge_\w+.*$", p.read_text(encoding="utf-8"), re.M)
    ]
    assert not offenders, offenders


@pytest.fixture
def no_packs(monkeypatch):
    monkeypatch.setattr(packs, "installed", lambda: ())
    libsmod.pack_libraries.cache_clear()
    yield
    libsmod.pack_libraries.cache_clear()


def test_core_alone(no_packs, capsys):
    assert cli.main(["packs"]) == 0
    assert "no packs installed" in capsys.readouterr().out
    assert cli.main(["roundtrip", str(ROOT / "examples" / "sorting-station" / "station.aml")]) == 0
    assert cli.main(["check", str(ROOT / "examples" / "typed" / "01-typed-elements.amlt")]) == 0
    with pytest.raises(SystemExit):
        cli.main(["generate", "--target", "4diac", "x.aml", "-o", "out"])  # a control pack command
    assert all(lib.startswith("AutomationML") for lib in libsmod.installed().libs)


def test_pack_libraries_and_commands(monkeypatch, tmp_path, capsys):
    lib = tmp_path / "DemoLib.amlt"
    lib.write_text((ROOT / "examples" / "typed" / "libs" / "DeviceLib.amlt").read_text(encoding="utf-8"), encoding="utf-8")
    seen = []

    def add(sub):
        p = sub.add_parser("hello")
        p.set_defaults(func=lambda a: seen.append("hello") or 0)

    demo = packs.Pack(name="demo", title="Demo pack", version="9", add_commands=add, libraries=lambda: [lib])
    monkeypatch.setattr(packs, "installed", lambda: (demo,))
    libsmod.pack_libraries.cache_clear()
    try:
        assert cli.main(["hello"]) == 0 and seen == ["hello"]
        assert cli.main(["packs"]) == 0
        assert "demo 9  Demo pack" in capsys.readouterr().out
        origins = set(libsmod.installed().libs.values())
        assert "pack demo" in origins and "standard library" in origins
    finally:
        libsmod.pack_libraries.cache_clear()
