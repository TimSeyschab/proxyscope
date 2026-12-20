from dataclasses import dataclass
from typing import Protocol

from proxyscope.contracts.ports import CapturedExchange


@dataclass(frozen=True)
class TrafficFilter:
    host: str = ""
    method: str = ""
    status_code: int | None = None
    text: str = ""


@dataclass(frozen=True)
class TrafficExportResult:
    path: str
    count: int


class TrafficInspector(Protocol):
    def list_entries(self, criteria: TrafficFilter) -> tuple[CapturedExchange, ...]: ...

    def export(self, criteria: TrafficFilter, *, format_name: str, destination: str) -> TrafficExportResult: ...
