import asyncio
import json
import logging
import unittest
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import pytest
from textual.containers import VerticalScroll
from textual.widgets import Button, DataTable, Input, Static, TabbedContent, TextArea

from proxyscope.adapters.journal import JournalAdapter, TrafficInspectorAdapter
from proxyscope.adapters.sessions.json_export import export_entries, load_entries_from_json
from proxyscope.application.journal import RequestJournal
from proxyscope.application.requests.service import RequestApplicationService
from proxyscope.application.sessions import SessionApplicationService
from proxyscope.components.tui.app import (
    DETAIL_BODY_PREVIEW_BYTES,
    MAX_LOG_ENTRIES,
    MAX_VISIBLE_ITEMS,
    ProxyscopeTui,
    RuntimeEventBuffer,
    RuntimeLogBuffer,
    _render_configuration_summary,
    _render_detail,
    _render_mockserver_rules,
    _render_status,
    _visible_exchanges,
)
from proxyscope.components.tui.component import TuiComponent
from proxyscope.components.tui.widgets.reader import ReadingPane
from proxyscope.contracts.components import ComponentContext
from proxyscope.contracts.events import ExchangeCompleted, RuntimeStateSnapshot
from proxyscope.contracts.ports import CapturedExchange, CapturedResponse
from tests.support.exchanges import recorded_exchange


def test_traffic_filters_export_and_live_focus(tmp_path: Path) -> None:
    journal = RequestJournal()
    exchanges = (
        recorded_exchange(path="/items"),
        recorded_exchange(path="/items", host="other.test"),
        recorded_exchange(path="/items", method="POST"),
        recorded_exchange(path="/items", status=404),
        recorded_exchange(path="/other"),
    )
    journal.replace_entries([replace(entry, request_id=index) for index, entry in enumerate(exchanges, 1)])
    requests = RequestApplicationService(journal)
    sessions = SessionApplicationService(journal, export_entries=export_entries, load_entries=load_entries_from_json)
    app = ProxyscopeTui(JournalAdapter(journal), traffic_inspector=TrafficInspectorAdapter(requests, sessions))

    async def exercise() -> None:
        async with app.run_test(size=(120, 36)) as pilot:
            for name, value in (("host", "API.TEST"), ("method", "get"), ("status", "200"), ("text", "/items")):
                app.query_one(f"#filter-{name}", Input).value = value
            await pilot.pause(0.3)
            table = app.query_one("#requests", DataTable)
            feedback = app.query_one("#traffic-feedback", Static)
            assert table.row_count == 1
            assert len(requests.list_entries()) == len(exchanges)

            destination = app.query_one("#export-path", Input)
            export_json = app.query_one("#export-json", Button)
            await pilot.click("#export-json")
            assert "Enter a file path" in str(feedback.render())
            destination.value = str(tmp_path / "filtered.json")
            export_json.press()
            await pilot.pause()
            payload = json.loads((tmp_path / "filtered.json").read_text())
            assert [entry["request_id"] for entry in payload["entries"]] == [1]
            assert "filtered.json" in str(feedback.render())

            destination.value = str(tmp_path / "filtered.har")
            await pilot.click("#export-har")
            payload = json.loads((tmp_path / "filtered.har").read_text())
            assert [entry["request"]["url"] for entry in payload["log"]["entries"]] == ["http://api.test/items"]

            status = app.query_one("#filter-status", Input)
            status.value = "bad"
            destination.value = str(tmp_path / "invalid.json")
            export_json.press()
            await pilot.pause()
            assert "three-digit HTTP status" in str(feedback.render())
            assert not (tmp_path / "invalid.json").exists()
            status.value = "200"
            await pilot.pause()
            destination.value = str(tmp_path)
            export_json.press()
            await pilot.pause()
            assert "Export failed:" in str(feedback.render())

            search = app.query_one("#filter-text", Input)
            search.focus()
            current = journal.list_entries()
            journal.replace_entries([*current, replace(exchanges[0], request_id=6)])
            app.handle_event(ExchangeCompleted(request_id=6, duration_ms=1))
            await pilot.pause(0.3)
            assert app.focused is search
            assert table.row_count == 2
            assert str(table.get_cell_at(table.cursor_coordinate)) == "1"
            assert "DETAIL #1" in str(app.query_one("#detail-title", Static).render())

    asyncio.run(exercise())


class StaticJournal:
    def get_entry(self, request_id: int) -> CapturedExchange | None:
        return next((entry for entry in self.list_entries() if entry.request_id == request_id), None)

    def list_entries(self) -> tuple[CapturedExchange, ...]:
        return (
            CapturedExchange(
                request_id=1,
                method="GET",
                url="https://api.test/items",
                response=CapturedResponse(200, "OK", (), None, 0),
                path="/items",
                start_line="GET /items HTTP/1.1",
                target_host="api.test",
            ),
        )


class MutableJournal:
    def __init__(self, entries: tuple[CapturedExchange, ...]) -> None:
        self.entries = entries

    def get_entry(self, request_id: int) -> CapturedExchange | None:
        return next((entry for entry in self.entries if entry.request_id == request_id), None)

    def list_entries(self) -> tuple[CapturedExchange, ...]:
        return self.entries


@pytest.mark.parametrize("size", [(80, 24), (120, 36)])
@pytest.mark.parametrize("has_response", [True, False])
def test_tab_labels_remain_visible_on_composed_screen(size: tuple[int, int], has_response: bool) -> None:
    entry = StaticJournal().list_entries()[0]
    app = ProxyscopeTui(MutableJournal((entry if has_response else replace(entry, response=None),)))
    app.animation_level = "none"

    async def exercise() -> None:
        async with app.run_test(size=size) as pilot:

            def screen_text() -> str:
                return "\n".join(strip.text for strip in app.screen._compositor.render_strips())

            navigation = app.query_one("ContentTabs")
            navigation.focus()
            for key, active, title in (
                ("right", "events-view", "Events"),
                ("right", "logs-view", "Logs"),
                ("right", "mockserver-rules", "Mockserver Rules"),
                ("right", "configuration", "Configuration"),
                ("left", "mockserver-rules", "Mockserver Rules"),
                ("left", "logs-view", "Logs"),
                ("left", "events-view", "Events"),
                ("left", "traffic", "Traffic"),
            ):
                await pilot.press(key)
                await pilot.pause()
                assert app.query_one(TabbedContent).active == active
                assert title in screen_text().splitlines()[2]
                assert "Traffic" in screen_text().splitlines()[2]

            app.query_one("#requests", DataTable).focus()
            await pilot.pause()
            for key, selected, body in (
                ("r", "[Request]", "GET /items HTTP/1.1"),
                ("s", "[Response]", "200 OK" if has_response else "No response captured."),
                ("r", "[Request]", "GET /items HTTP/1.1"),
            ):
                await pilot.press(key)
                await pilot.pause()
                visible = screen_text()
                assert selected in visible
                assert "Request" in visible and "Response" in visible
                assert ("(pending)" in visible) is (not has_response)
                assert body in visible
                assert app.focused is app.query_one("#detail-scroll" if size[0] < 110 else "#requests")
                assert "Traffic" in visible.splitlines()[2]

    asyncio.run(exercise())


class InMemoryConfigurationEditor:
    def __init__(self, content: str = '{"schema_version": 2}\n') -> None:
        self.content = content
        self.saved: list[str] = []

    def load_json(self) -> str:
        return self.content

    def save_json(self, content: str) -> str:
        self.saved.append(content)
        return "config.json"


class _RejectingConfigurationEditor(InMemoryConfigurationEditor):
    def save_json(self, content: str) -> str:
        raise ValueError("settings.log_level has unsupported value: INVALID")


def test_configuration_write_failure_preserves_edits_and_allows_retry() -> None:
    configuration_editor = InMemoryConfigurationEditor()
    saved_callbacks: list[None] = []
    app = ProxyscopeTui(
        StaticJournal(), configuration_editor, on_configuration_saved=lambda: saved_callbacks.append(None)
    )
    content = '{"schema_version": 2, "settings": {"log_level": "DEBUG"}}\n'

    async def exercise() -> None:
        async with app.run_test() as pilot:
            editor = app.query_one("#configuration-editor", TextArea)
            editor.load_text(content)
            with patch.object(
                configuration_editor, "save_json", side_effect=PermissionError("Permission denied: config.json")
            ):
                await pilot.press("ctrl+s")
                assert "Not saved: Permission denied: config.json" in str(
                    app.query_one("#configuration-status", Static).render()
                )
                assert editor.text == content
                assert configuration_editor.saved == []
                assert saved_callbacks == []

            await pilot.press("ctrl+s")
            assert configuration_editor.saved == [content]
            assert saved_callbacks == [None]
            assert "Saved config.json" in str(app.query_one("#configuration-status", Static).render())

    asyncio.run(exercise())


class TestTuiComponent(unittest.TestCase):
    def test_disables_textual_command_palette(self) -> None:
        self.assertFalse(ProxyscopeTui.ENABLE_COMMAND_PALETTE)

    def test_renders_journal_entries_and_runtime_events(self) -> None:
        asyncio.run(self._assert_rendered_content())

    async def _assert_rendered_content(self) -> None:
        component = TuiComponent(ComponentContext(event_bus=object(), journal=StaticJournal()))  # type: ignore[arg-type]
        app = component.app
        async with app.run_test() as pilot:
            await pilot.pause()
            component.handle_event(ExchangeCompleted(request_id=1, duration_ms=12.5))
            component.handle_event(
                RuntimeStateSnapshot(
                    correlation_id="snapshot",
                    settings={"log_level": "INFO"},
                    mockserver_configuration={
                        "scenarios": (
                            {
                                "id": "offline",
                                "name": "Offline API",
                                "enabled": True,
                                "responses": [
                                    {
                                        "id": "health",
                                        "method": "GET",
                                        "url": "https://api.test/health",
                                        "status": 503,
                                        "reason": "Unavailable",
                                        "body": "temporarily offline",
                                    }
                                ],
                            },
                        )
                    },
                )
            )
            app._refresh()

            requests = app.query_one("#requests")
            detail = str(app.query_one("#detail-body").render())
            events = str(app.query_one("#events").render())
            logs = str(app.query_one("#logs").render())
            mockserver_rules = str(app.query_one("#mockserver-rules-content").render())
            status = str(app.query_one("#status-line").render())
            configuration = str(app.query_one("#config-line").render())

        self.assertEqual(requests.row_count, 1)
        self.assertIn("GET /items", detail)
        self.assertIn("exchange.completed request=1", events)
        self.assertEqual(logs, "Logs\n\nNo log entries yet.")
        self.assertIn("Offline API (id=offline) · enabled", mockserver_rules)
        self.assertIn("GET https://api.test/health → 503 Unavailable (id=health)", mockserver_rules)
        self.assertEqual(status, "Showing 1 of 1 retained matches · Shown completed: 1 · Events (recent) 1")
        self.assertEqual(configuration, "LOG_LEVEL=INFO")

    def test_uses_the_legacy_operational_palette(self) -> None:
        stylesheet = (Path(__file__).parents[3] / "proxyscope" / "components" / "tui" / "app.tcss").read_text()

        self.assertEqual(ProxyscopeTui.CSS_PATH, "app.tcss")
        for color in ("#101315", "#171c20", "#465158", "#d9a94f"):
            self.assertIn(color, stylesheet)
        self.assertIn("#status-pane", stylesheet)

    def test_renders_compact_runtime_status_and_configuration(self) -> None:
        entry = StaticJournal().list_entries()[0]
        event = ExchangeCompleted(request_id=entry.request_id, duration_ms=1)

        self.assertEqual(
            _render_status((entry,), (event,)),
            "Showing 1 of 1 retained matches · Shown completed: 1 · Events (recent) 1",
        )
        self.assertEqual(_render_configuration_summary({}), "WAITING FOR RUNTIME SNAPSHOT")
        self.assertEqual(
            _render_configuration_summary({"mitm": True, "log_level": "INFO"}), "LOG_LEVEL=INFO  MITM=True"
        )

    def test_renders_mockserver_rules_with_a_truncated_body_preview(self) -> None:
        rules = _render_mockserver_rules(
            {
                "scenarios": [
                    {
                        "id": "demo",
                        "name": "Demo API",
                        "enabled": False,
                        "responses": [
                            {
                                "id": "items",
                                "method": "POST",
                                "url": "https://api.test/items",
                                "status": 201,
                                "reason": "Created",
                                "body": "x" * 100,
                            }
                        ],
                    }
                ]
            }
        )

        self.assertIn("Demo API (id=demo) · disabled", rules)
        self.assertIn("POST https://api.test/items → 201 Created (id=items)", rules)
        self.assertIn("body: " + "x" * 79 + "…", rules)
        self.assertNotIn("x" * 100, rules)

    def test_requires_component_ports(self) -> None:
        with self.assertRaisesRegex(ValueError, "event bus"):
            TuiComponent(ComponentContext(journal=StaticJournal()))
        with self.assertRaisesRegex(ValueError, "journal"):
            TuiComponent(ComponentContext(event_bus=object()))  # type: ignore[arg-type]

    def test_saves_configuration_from_the_editor(self) -> None:
        configuration_editor = InMemoryConfigurationEditor()
        app = ProxyscopeTui(StaticJournal(), configuration_editor)

        asyncio.run(self._assert_configuration_is_saved(app, configuration_editor))

    def test_displays_a_configuration_validation_error(self) -> None:
        app = ProxyscopeTui(StaticJournal(), _RejectingConfigurationEditor())

        asyncio.run(self._assert_configuration_error_is_displayed(app))

    async def _assert_configuration_is_saved(
        self,
        app: ProxyscopeTui,
        configuration_editor: InMemoryConfigurationEditor,
    ) -> None:
        async with app.run_test():
            editor = app.query_one("#configuration-editor")
            editor.load_text('{"schema_version": 2, "settings": {}}\n')
            app.action_save_configuration()
            status = str(app.query_one("#configuration-status").render())

        self.assertEqual(configuration_editor.saved, ['{"schema_version": 2, "settings": {}}\n'])
        self.assertEqual(
            status,
            "Restart required for startup-only changes.\nSaved config.json. Runtime settings reloaded.",
        )

    def test_configuration_save_requests_a_fresh_runtime_snapshot(self) -> None:
        requests: list[None] = []
        app = ProxyscopeTui(
            StaticJournal(),
            InMemoryConfigurationEditor(),
            on_configuration_saved=lambda: requests.append(None),
        )

        asyncio.run(self._assert_configuration_save_requests_snapshot(app))

        self.assertEqual(requests, [None])

    async def _assert_configuration_save_requests_snapshot(self, app: ProxyscopeTui) -> None:
        async with app.run_test():
            app.action_save_configuration()

    async def _assert_configuration_error_is_displayed(self, app: ProxyscopeTui) -> None:
        async with app.run_test():
            app.action_save_configuration()
            status = str(app.query_one("#configuration-status").render())

        self.assertEqual(status, "Not saved: settings.log_level has unsupported value: INVALID")

    def test_shows_the_newest_fifty_exchanges_first(self) -> None:
        entries = tuple(
            CapturedExchange(request_id=request_id, method="GET", url=None, response=None)
            for request_id in range(75, 0, -1)
        )

        visible = _visible_exchanges(entries)

        self.assertEqual(len(visible), MAX_VISIBLE_ITEMS)
        self.assertEqual(visible[0].request_id, 75)
        self.assertEqual(visible[-1].request_id, 26)

    def test_event_buffer_keeps_only_the_latest_fifty_events(self) -> None:
        buffer = RuntimeEventBuffer()
        started_at = datetime(2026, 1, 1, tzinfo=UTC)
        for index in range(75):
            buffer.append(ExchangeCompleted(duration_ms=1, occurred_at=started_at + timedelta(seconds=index)))

        events = buffer.entries()

        self.assertEqual(len(events), MAX_VISIBLE_ITEMS)
        self.assertEqual(events[0].occurred_at, started_at + timedelta(seconds=25))
        self.assertEqual(events[-1].occurred_at, started_at + timedelta(seconds=74))

    def test_event_buffer_rejects_non_positive_capacity(self) -> None:
        with self.assertRaisesRegex(ValueError, "positive"):
            RuntimeEventBuffer(capacity=0)

    def test_log_buffer_retains_the_latest_five_hundred_entries(self) -> None:
        buffer = RuntimeLogBuffer()
        for index in range(MAX_LOG_ENTRIES + 25):
            buffer.append(f"entry {index}")

        entries = buffer.entries()

        self.assertEqual(len(entries), MAX_LOG_ENTRIES)
        self.assertEqual(entries[0], "entry 25")
        self.assertEqual(entries[-1], f"entry {MAX_LOG_ENTRIES + 24}")

    def test_log_buffer_rejects_non_positive_capacity(self) -> None:
        with self.assertRaisesRegex(ValueError, "positive"):
            RuntimeLogBuffer(capacity=0)

    def test_logging_handler_renders_records_in_the_logs_tab(self) -> None:
        app = ProxyscopeTui(StaticJournal())

        asyncio.run(self._assert_log_record_is_rendered(app))

    async def _assert_log_record_is_rendered(self, app: ProxyscopeTui) -> None:
        async with app.run_test():
            record = logging.LogRecord("proxyscope.test", logging.INFO, __file__, 0, "captured log", (), None)
            app.logging_handler.handle(record)
            app._refresh_if_needed()
            logs = str(app.query_one("#logs").render())

        self.assertIn("captured log", logs)

    def test_renders_request_and_response_detail_from_journal_snapshot(self) -> None:
        entry = CapturedExchange(
            request_id=7,
            method="POST",
            url="https://api.test/items",
            response=CapturedResponse(201, "Created", (("X-Response", "yes"),), b"response", 8, "HTTP/1.1 201 Created"),
            path="/items",
            start_line="POST /items HTTP/1.1",
            headers=(("X-Request", "yes"),),
            body=b"request",
            client_ip="127.0.0.1",
            target_host="api.test",
            target_port=443,
            protocol="https",
            duration_ms=12.5,
        )

        self.assertIn("X-Request: yes", _render_detail(entry, "request"))
        response = _render_detail(entry, "response")
        self.assertIn("HTTP/1.1 201 Created", response)
        self.assertIn("X-Response: yes", response)
        self.assertIn("response", response)

    def test_omits_binary_response_bodies_and_truncates_text_bodies(self) -> None:
        binary_body = b"\x89PNG\r\n\x1a\n" + b"x" * 100
        binary_entry = CapturedExchange(
            request_id=8,
            method="GET",
            url="https://api.test/image.png",
            response=CapturedResponse(
                200,
                "OK",
                (("Content-Type", "image/png"),),
                binary_body,
                len(binary_body),
            ),
        )
        text_entry = CapturedExchange(
            request_id=9,
            method="GET",
            url="https://api.test/large-text",
            response=CapturedResponse(
                200,
                "OK",
                (("Content-Type", "text/plain; charset=utf-8"),),
                b"x" * (DETAIL_BODY_PREVIEW_BYTES + 1),
                DETAIL_BODY_PREVIEW_BYTES + 1,
            ),
        )

        binary_detail = _render_detail(binary_entry, "response")
        text_detail = _render_detail(text_entry, "response")

        self.assertIn(f"<binary body omitted: {len(binary_body)} bytes (image/png)>", binary_detail)
        self.assertIn(
            f"… truncated; showing first {DETAIL_BODY_PREVIEW_BYTES} of {DETAIL_BODY_PREVIEW_BYTES + 1} bytes",
            text_detail,
        )

    def test_displays_detail_bodies_as_literal_text(self) -> None:
        entry = CapturedExchange(
            request_id=10,
            method="GET",
            url="https://api.test/markup",
            response=CapturedResponse(
                200,
                "OK",
                (("Content-Type", "text/plain"),),
                b"[invalid markup",
                15,
            ),
        )
        app = ProxyscopeTui(MutableJournal((entry,)))

        asyncio.run(self._assert_literal_detail_body(app))

    async def _assert_literal_detail_body(self, app: ProxyscopeTui) -> None:
        async with app.run_test() as pilot:
            await pilot.press("s")
            self.assertIn("[invalid markup", str(app.query_one("#detail-body").render()))

    def test_selection_and_detail_follow_event_driven_journal_snapshots(self) -> None:
        asyncio.run(self._assert_selection_follows_live_journal())

    async def _assert_selection_follows_live_journal(self) -> None:
        first = CapturedExchange(1, "GET", "http://api.test/one", None, path="/one", start_line="GET /one HTTP/1.1")
        second = CapturedExchange(
            2,
            "POST",
            "http://api.test/two",
            CapturedResponse(202, "Accepted", (), b"two", 3),
            path="/two",
            start_line="POST /two HTTP/1.1",
        )
        journal = MutableJournal((first, second))
        app = ProxyscopeTui(journal)
        async with app.run_test() as pilot:
            table = app.query_one("#requests")
            table.focus()
            table.move_cursor(row=1, animate=False)
            await pilot.pause()
            self.assertEqual(app._selected_request_id, 1)

            table.move_cursor(row=0, animate=False)
            await pilot.pause()
            self.assertEqual(app._selected_request_id, 2)
            self.assertIn("POST /two HTTP/1.1", str(app.query_one("#detail-body").render()))

            await pilot.press("s")
            self.assertEqual(app._detail_tab, "response")
            self.assertIn("202 Accepted", str(app.query_one("#detail-body").render()))

            journal.entries = (first,)
            app.handle_event(ExchangeCompleted(request_id=1, duration_ms=1))
            app._refresh_if_needed()
            self.assertEqual(app._selected_request_id, 1)
            self.assertIn("No response captured.", str(app.query_one("#detail-body").render()))

            await pilot.press("r")
            self.assertIn("GET /one HTTP/1.1", str(app.query_one("#detail-body").render()))


def _reader_visible_text(app: ProxyscopeTui, reader: ReadingPane) -> str:
    region = reader.scrollable_content_region
    return "\n".join(
        strip.crop(region.x, region.right).text
        for strip in app.screen._compositor.render_strips()[region.y : region.bottom]
    )


@pytest.mark.parametrize(
    ("tab", "content"),
    [("events-view", "events"), ("logs-view", "logs"), ("mockserver-rules", "mockserver-rules-content")],
)
def test_keyboard_readers_reach_wrapped_entries_and_keep_position(tab: str, content: str) -> None:
    from textual.widgets import TabbedContent

    app = ProxyscopeTui(StaticJournal())
    app.animation_level = "none"
    for index in range(55):
        app.handle_event(ExchangeCompleted(request_id=index, duration_ms=1, component_id="wrapped-" * 15))
        app._log_buffer.append(f"log-{index:03d} " + "wrapped " * 20)
    app.update_runtime_snapshot(
        RuntimeStateSnapshot(
            correlation_id="keyboard",
            settings={},
            mockserver_configuration={
                "scenarios": [
                    {
                        "id": "scenario",
                        "enabled": True,
                        "responses": [
                            {
                                "id": f"rule-{index:03d}",
                                "url": "http://example.test/" + "wrapped/" * 12,
                                "body": f"body-{index:03d}",
                            }
                            for index in range(35)
                        ],
                    }
                ]
            },
        )
    )

    async def exercise() -> None:
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.pause(0.3)
            app.query_one(TabbedContent).active = tab
            await pilot.pause()
            navigation = app.query_one("ContentTabs")
            navigation.focus()
            await pilot.press("tab")
            reader = app.query_one(f"#{content}-scroll", ReadingPane)
            assert app.focused is reader
            assert reader.styles.border.top[1] != app.query_one("#main-pane").styles.border.top[1]

            def visible() -> str:
                return _reader_visible_text(app, reader)

            first = {"events": "request=54", "logs": "log-000", "mockserver-rules-content": "Mockserver Rules"}[content]
            last = {"events": "request=5", "logs": "log-054", "mockserver-rules-content": "body-034"}[content]
            await pilot.press("home")
            await pilot.pause()
            assert first in visible()
            await pilot.press("down")
            await pilot.pause()
            assert reader.scroll_y > 0
            await pilot.press("up", "pagedown")
            await pilot.pause()
            assert reader.scroll_y > 1
            await pilot.press("pageup", "end")
            await pilot.pause()
            assert reader.scroll_y == reader.max_scroll_y > 0
            assert last in visible()
            await pilot.press("home", "pagedown")
            await pilot.pause()
            before = visible()
            offset = reader.scroll_y
            app._refresh()
            await pilot.pause()
            assert reader.scroll_y == offset
            assert visible() == before
            app.handle_event(ExchangeCompleted(request_id=55, duration_ms=1, component_id="wrapped-" * 15))
            app._log_buffer.append("new log entry")
            app._refresh()
            await pilot.pause()
            assert visible() == before
            assert app.focused is reader
            await pilot.press("escape")
            assert app.focused is navigation
            await pilot.press("tab", "shift+tab")
            assert app.focused is navigation
            await pilot.press("tab", "tab")
            assert app.focused is navigation

    asyncio.run(exercise())


def test_reader_anchors_retained_wrapped_history_and_clamps_eviction() -> None:
    app = ProxyscopeTui(StaticJournal())
    app.animation_level = "none"

    async def exercise() -> None:
        async with app.run_test(size=(80, 24)) as pilot:
            from textual.widgets import TabbedContent

            await pilot.pause(0.3)
            app.query_one(TabbedContent).active = "logs-view"
            await pilot.pause(0.3)
            reader = app.query_one("#logs-scroll", ReadingPane)
            lines = [f"entry-{index:03d} " + "wrapped " * 20 for index in range(50)]
            reader.update_text("\n".join(lines))
            await pilot.pause()
            reader.focus()
            await pilot.press("pagedown")
            await pilot.pause()
            offset = reader.scroll_y
            before = _reader_visible_text(app, reader)
            reader.update_text("new entry\n" + "\n".join(lines))
            await pilot.pause()
            assert reader.scroll_y == offset + 1
            assert _reader_visible_text(app, reader) == before
            reader.update_text("\n".join(lines[2:]) + "\nappended")
            await pilot.pause()
            assert reader.scroll_y < offset
            assert _reader_visible_text(app, reader) == before
            reader.update_text("only retained entry")
            await pilot.pause()
            assert reader.scroll_y == reader.max_scroll_y == 0

    asyncio.run(exercise())


@pytest.mark.parametrize("size", [(64, 20), (80, 20), (80, 24), (100, 30)])
def test_compact_traffic_navigation_and_resize(size: tuple[int, int], tmp_path: Path) -> None:
    journal = RequestJournal()
    journal.replace_entries(
        [
            replace(recorded_exchange(path=f"http://api.test/items/{index}?page=1"), request_id=index + 1)
            for index in range(16)
        ]
    )
    requests = RequestApplicationService(journal)
    sessions = SessionApplicationService(journal, export_entries=export_entries, load_entries=load_entries_from_json)
    app = ProxyscopeTui(JournalAdapter(journal), traffic_inspector=TrafficInspectorAdapter(requests, sessions))
    app.animation_level = "none"

    async def exercise() -> None:
        async with app.run_test(size=size) as pilot:

            def visible() -> str:
                return "\n".join(strip.text for strip in app.screen._compositor.render_strips())

            table = app.query_one("#requests", DataTable)
            assert app.has_class("compact")
            assert all(text in visible() for text in ("200", "GET", "/items/15?page=1"))
            assert table.size.height >= 6
            await pilot.press("ctrl+f")
            assert app.focused is app.query_one("#filter-host", Input)
            await pilot.press(*"api.test")
            await pilot.pause(0.3)
            await pilot.press("escape")
            assert "host: api" in visible()
            table.move_cursor(row=3, animate=False)
            await pilot.pause()
            selected = app._selected_request_id
            await pilot.press("enter")
            assert app.focused is app.query_one("#detail-scroll", VerticalScroll)
            assert "http://api.test/items/12?page=1" in str(app.query_one("#detail-body", Static).render())
            await pilot.press("s", "end")
            await pilot.pause()
            assert "response-payload" in visible()
            assert app.query_one("#detail-scroll", VerticalScroll).max_scroll_x == 0
            await pilot.press("escape")
            assert app.focused is table
            assert app._selected_request_id == selected
            await pilot.resize_terminal(140, 40)
            await pilot.pause()
            assert not app.has_class("compact")
            assert app.query_one("#detail-pane").display
            await pilot.press("enter")
            await pilot.resize_terminal(*size)
            await pilot.pause()
            assert app._selected_request_id == selected
            assert table.cursor_row == 3
            assert app.focused is table
            assert app.query_one("#main-pane").display
            assert app.query_one("#filter-host", Input).value == "api.test"
            assert "host: api" in visible()
            await pilot.press("ctrl+e")
            assert app.focused is app.query_one("#export-path", Input)
            for format_name in ("json", "har"):
                destination = tmp_path / f"traffic.{format_name}"
                app.query_one("#export-path", Input).value = str(destination)
                app.query_one(f"#export-{format_name}", Button).press()
                await pilot.pause()
                payload = json.loads(destination.read_text())
                urls = (
                    [entry["request"]["path"] for entry in payload["entries"]]
                    if format_name == "json"
                    else [entry["request"]["url"] for entry in payload["log"]["entries"]]
                )
                assert "http://api.test/items/12?page=1" in urls

    asyncio.run(exercise())


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("http://api.test?x=1", "/?x=1"),
        ("/items?x=1", "/items?x=1"),
        ("/redirect?url=http://api.test", "/redirect?url=http://api.test"),
        ("http://[invalid", "http://[invalid"),
        ("*", "*"),
    ],
)
def test_request_table_formats_only_absolute_paths(path: str, expected: str) -> None:
    from proxyscope.components.tui.app import _request_row

    entry = replace(StaticJournal().list_entries()[0], path=path, start_line=f"GET {path} HTTP/1.1")
    assert _request_row(entry)[3] == expected
    assert path in _render_detail(entry, "request")


@pytest.mark.parametrize("count", [0, 50, 55])
def test_retained_matches_window_and_clear_filters(count: int) -> None:
    journal = RequestJournal()
    journal.replace_entries([replace(recorded_exchange(), request_id=index + 1) for index in range(count)])
    requests = RequestApplicationService(journal)
    sessions = SessionApplicationService(journal, export_entries=export_entries, load_entries=load_entries_from_json)
    app = ProxyscopeTui(JournalAdapter(journal), traffic_inspector=TrafficInspectorAdapter(requests, sessions))
    for index in range(55):
        app.handle_event(ExchangeCompleted(request_id=index, duration_ms=1))

    async def exercise() -> None:
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.pause()
            shown = min(count, 50)
            summary = f"Showing {shown} of {count} retained matches · Shown completed: {shown} · Events (recent) 50"
            assert str(app.query_one("#status-line", Static).render()) == summary
            assert summary in "\n".join(strip.text for strip in app.screen._compositor.render_strips())
            assert app.query_one("#requests", DataTable).row_count == shown
            await pilot.press("ctrl+f")
            app.query_one("#filter-status", Input).value = "404"
            await pilot.pause(0.3)
            message = "No matches. Ctrl+L clears filters." if count else "No requests captured yet."
            assert str(app.query_one("#main-title", Static).render()) == message
            assert str(app.query_one("#detail-body", Static).render()) == message
            await pilot.press("ctrl+l")
            await pilot.pause(0.3)
            assert app.query_one("#filter-status", Input).value == ""
            assert app.query_one("#requests", DataTable).row_count == shown
            await pilot.press("ctrl+e")
            assert "all retained matches" in str(app.query_one("#export-scope", Static).render())

    asyncio.run(exercise())


@pytest.mark.parametrize("format_name", ["json", "har"])
def test_export_count_uses_written_snapshot(format_name: str, tmp_path: Path) -> None:
    journal = RequestJournal()
    journal.replace_entries([replace(recorded_exchange(), request_id=index + 1) for index in range(55)])
    requests = RequestApplicationService(journal)

    def changing_export(entries, *, format_name, destination):
        journal.replace_entries([])
        return export_entries(entries, format_name=format_name, destination=destination)

    sessions = SessionApplicationService(journal, export_entries=changing_export, load_entries=load_entries_from_json)
    app = ProxyscopeTui(JournalAdapter(journal), traffic_inspector=TrafficInspectorAdapter(requests, sessions))

    async def exercise() -> None:
        async with app.run_test(size=(120, 36)) as pilot:
            destination = tmp_path / f"snapshot.{format_name}"
            app.query_one("#export-path", Input).value = str(destination)
            app.query_one(f"#export-{format_name}", Button).press()
            await pilot.pause()
            payload = json.loads(destination.read_text())
            entries = payload["entries"] if format_name == "json" else payload["log"]["entries"]
            assert len(entries) == 55
            assert not journal.list_entries()
            assert f"Exported 55 exchanges as {format_name.upper()}" in str(
                app.query_one("#traffic-feedback", Static).render()
            )

    asyncio.run(exercise())


def test_completed_count_is_scoped_to_visible_window() -> None:
    entry = StaticJournal().list_entries()[0]
    entries = tuple(
        replace(entry, request_id=index, response=None if index == 54 else entry.response) for index in range(55)
    )
    assert "Shown completed: 49" in _render_status(entries, ())
