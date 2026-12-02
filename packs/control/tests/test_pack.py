"""The control pack plugs into the core through the amlbridge.packs entry point."""

from __future__ import annotations

from amlbridge import cli, packs
from amlbridge.amlt import installed


def test_registered():
    assert "control" in [p.name for p in packs.installed()]


def test_installs_the_extension_library():
    libs = installed()
    assert libs.libs["APCBridgeExtRoleClassLib"] == "pack control"


def test_commands_through_the_core_cli(example_path, tmp_path, capsys):
    assert cli.main(["validate", "-q", str(example_path)]) == 0
    assert cli.main(["plan", str(example_path), "-o", str(tmp_path / "plan.json")]) == 0
    assert cli.main(["generate", "--target", "4diac", str(tmp_path / "plan.json"), "-o", str(tmp_path / "4diac")]) == 0
    assert cli.main(["generate", "--target", "plcopen", str(example_path), "-o", str(tmp_path / "s.xml")]) == 0
    out = capsys.readouterr().out
    assert "4diac project written" in out and "PLCopen XML written" in out
