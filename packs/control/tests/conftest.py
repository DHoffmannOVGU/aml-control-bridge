from __future__ import annotations

import json
from pathlib import Path

import pytest

PACK = Path(__file__).resolve().parents[1]
ROOT = PACK.parents[1]  # repository root (examples/ is shared by core and packs)
EXAMPLE = ROOT / "examples" / "sorting-station" / "station.aml"


@pytest.fixture(scope="session")
def example_path() -> Path:
    return EXAMPLE


@pytest.fixture(scope="session")
def example_plan() -> dict:
    from amlbridge_control.reader import read

    plan, _ = read(EXAMPLE)
    return plan


@pytest.fixture
def variant(tmp_path):
    """Write a modified copy of the example: variant([(old, new), ...]) -> path."""

    def make(replacements, name="variant.aml"):
        text = EXAMPLE.read_text(encoding="utf-8")
        for old, new in replacements:
            assert old in text, f"test setup: {old!r} not in example"
            text = text.replace(old, new, 1)
        p = tmp_path / name
        p.write_text(text, encoding="utf-8")
        return p

    return make


def target(name: str) -> dict:
    return json.loads((PACK / "src" / "amlbridge_control" / "targets" / f"{name}.json").read_text(encoding="utf-8"))


@pytest.fixture(autouse=True)
def _own_library_folder(tmp_path_factory, monkeypatch):
    """Tests never see the libraries a developer added or downloaded on this machine."""
    monkeypatch.setenv("AMLBRIDGE_LIBRARIES", str(tmp_path_factory.mktemp("user-libraries")))
