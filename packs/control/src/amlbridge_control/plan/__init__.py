"""Build plan: canonical serialisation and JSON Schema validation."""

from __future__ import annotations

import json
from importlib import resources
from pathlib import Path

SCHEMA_FILE = "build-plan-0.1.schema.json"


def schema() -> dict:
    return json.loads(resources.files(__package__).joinpath(SCHEMA_FILE).read_text(encoding="utf-8"))


def dumps(plan: dict) -> str:
    """Canonical JSON: sorted keys, two-space indent, LF, trailing newline.

    Sorted keys make the output independent of dict insertion order, so the
    same plan always serialises to the same bytes.
    """
    return json.dumps(plan, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def dump(plan: dict, path: str | Path) -> None:
    Path(path).write_text(dumps(plan), encoding="utf-8", newline="\n")


def load(path: str | Path) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def validate(plan: dict) -> list[str]:
    """Returns a list of schema violations (empty if valid)."""
    from jsonschema import Draft202012Validator

    v = Draft202012Validator(schema())
    return [f"{'/'.join(map(str, e.absolute_path)) or '<root>'}: {e.message}"
            for e in sorted(v.iter_errors(plan), key=lambda e: list(map(str, e.absolute_path)))]
