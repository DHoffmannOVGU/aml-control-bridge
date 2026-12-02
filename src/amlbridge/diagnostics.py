"""Diagnostics shared by reader, validation and generators."""

from __future__ import annotations

from dataclasses import dataclass, asdict


@dataclass(frozen=True, order=True)
class Diagnostic:
    severity: str  # "error" | "warning" | "info"
    code: str
    message: str
    sourceId: str | None = None

    def to_dict(self) -> dict:
        d = asdict(self)
        if d["sourceId"] is None:
            del d["sourceId"]
        return d

    def __str__(self) -> str:
        where = f" [{self.sourceId}]" if self.sourceId else ""
        return f"{self.severity}: {self.code}: {self.message}{where}"


class Diagnostics(list):
    def error(self, code: str, message: str, source_id: str | None = None) -> None:
        self.append(Diagnostic("error", code, message, source_id))

    def warning(self, code: str, message: str, source_id: str | None = None) -> None:
        self.append(Diagnostic("warning", code, message, source_id))

    def info(self, code: str, message: str, source_id: str | None = None) -> None:
        self.append(Diagnostic("info", code, message, source_id))

    @property
    def has_errors(self) -> bool:
        return any(d.severity == "error" for d in self)
