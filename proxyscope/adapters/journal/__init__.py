from proxyscope.application.actions import entry_to_url
from proxyscope.application.journal import LoggedExchange, RequestJournal
from proxyscope.application.requests.filters import RequestFilter
from proxyscope.application.requests.service import RequestApplicationService
from proxyscope.application.sessions import SessionApplicationService
from proxyscope.contracts.ports import CapturedExchange, CapturedResponse
from proxyscope.contracts.ports.traffic import TrafficExportResult, TrafficFilter


class JournalAdapter:
    def __init__(self, journal: RequestJournal) -> None:
        self._journal = journal

    def get_entry(self, request_id: int) -> CapturedExchange | None:
        entry = self._journal.get_entry(request_id)
        return None if entry is None else _capture(entry)

    def list_entries(self) -> tuple[CapturedExchange, ...]:
        return tuple(_capture(entry) for entry in self._journal.list_entries())


class TrafficInspectorAdapter:
    def __init__(self, requests: RequestApplicationService, sessions: SessionApplicationService) -> None:
        self._requests = requests
        self._sessions = sessions

    def list_entries(self, criteria: TrafficFilter) -> tuple[CapturedExchange, ...]:
        return tuple(_capture(entry) for entry in self._select(criteria))

    def export(self, criteria: TrafficFilter, *, format_name: str, destination: str) -> TrafficExportResult:
        entries = self._select(criteria)
        path = self._sessions.export_snapshot(entries, format_name=format_name, destination=destination)
        return TrafficExportResult(path=str(path), count=len(entries))

    def _select(self, criteria: TrafficFilter) -> list[LoggedExchange]:
        return self._requests.list_entries(
            RequestFilter(
                host=criteria.host.strip().lower() or None,
                method=criteria.method.strip().upper() or None,
                status_code=criteria.status_code,
                text=criteria.text.strip().lower() or None,
            )
        )


def _capture(entry: LoggedExchange) -> CapturedExchange:
    response = entry.response
    return CapturedExchange(
        request_id=entry.request_id,
        method=entry.request.method,
        url=entry_to_url(entry),
        response=None
        if response is None
        else CapturedResponse(
            status_code=response.status_code,
            reason=response.reason,
            headers=response.headers,
            body=response.body,
            body_size=response.body_size,
            start_line=response.start_line,
        ),
        path=entry.request.path,
        start_line=entry.request.start_line,
        headers=entry.request.headers,
        body=entry.request.body,
        client_ip=entry.client_ip,
        target_host=entry.target_host,
        target_port=entry.target_port,
        protocol=entry.protocol,
        duration_ms=entry.duration_ms,
    )


__all__ = ["JournalAdapter", "TrafficInspectorAdapter"]
