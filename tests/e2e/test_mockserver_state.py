import asyncio
import http.client
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from textual.widgets import Static, TabbedContent, TextArea

from proxyscope.bootstrap.composition import create_runtime_object_graph


def test_mockserver_indicator_matches_live_responses(tmp_path: Path) -> None:
    hits: list[str] = []

    class Origin(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            hits.append(self.path)
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"real")

        def log_message(self, format: str, *args: object) -> None:
            pass

    origin = ThreadingHTTPServer(("127.0.0.1", 0), Origin)
    origin_thread = threading.Thread(target=origin.serve_forever, daemon=True)
    origin_thread.start()
    url = f"http://127.0.0.1:{origin.server_port}/items"
    path = tmp_path / "config.json"
    payload = {
        "schema_version": 2,
        "settings": {"mitm_enabled": False},
        "components": {
            "enabled": ["core", "tui"],
            "configurations": {
                "mockserver": {
                    "scenarios": [
                        {
                            "id": "offline",
                            "enabled": True,
                            "responses": [
                                {"id": "items", "method": "GET", "url": url, "status": 503, "body": "offline"}
                            ],
                        },
                        {
                            "id": "disabled",
                            "enabled": False,
                            "responses": [{"id": "unused", "method": "GET", "url": url + "/disabled", "status": 503}],
                        },
                    ]
                }
            },
        },
    }
    path.write_text(json.dumps(payload))
    graph = create_runtime_object_graph(
        host="127.0.0.1", port=0, config_path=path, mitm_enabled=False, certs_dir=None, edit_timeout_s=1
    )
    proxy_thread = threading.Thread(target=graph.server.serve_forever, daemon=True)
    proxy_thread.start()

    def response(expected_status: int, expected_body: bytes, expected_hits: int, *, suffix: str = "") -> None:
        connection = http.client.HTTPConnection(*graph.server.server_address, timeout=3)
        try:
            connection.request("GET", url + suffix)
            result = connection.getresponse()
            assert result.status == expected_status
            assert result.read() == expected_body
            assert len(hits) == expected_hits
        finally:
            connection.close()

    async def exercise() -> None:
        assert graph.tui is not None
        app = graph.tui.app
        async with app.run_test(size=(80, 24)) as pilot:
            tabs = app.query_one(TabbedContent)
            tabs.active = "mockserver-rules"
            await pilot.pause()
            content = app.query_one("#mockserver-rules-content", Static)
            assert "Mockserver: off" in str(content.render())
            assert "Add mockserver to components.enabled" in str(content.render())
            assert "enabled · not serving traffic" in str(content.render())
            assert "disabled · not serving traffic" in str(content.render())
            response(200, b"real", 1)

            tabs.active = "configuration"
            editor = app.query_one("#configuration-editor", TextArea)
            edited = json.loads(editor.text)
            edited["components"]["enabled"].append("mockserver")
            editor.load_text(json.dumps(edited))
            await pilot.press("ctrl+s")
            await pilot.pause()
            status = app.query_one("#configuration-status", Static)
            assert "Restart required for startup-only changes." in str(status.render())
            assert status.region.height >= 2
            assert status.region.bottom <= 24
            tabs.active = "mockserver-rules"
            await pilot.pause()
            assert "activation pending restart" in str(content.render())
            assert "Restart ProxyScope" in str(content.render())
            response(200, b"real", 2)

            graph.component_manager.activate("mockserver")
            await pilot.pause(0.3)
            assert "Mockserver: active" in str(content.render())
            assert "pending restart" not in str(content.render())
            assert "enabled · serving traffic" in str(content.render())
            assert "disabled · not serving traffic" in str(content.render())
            response(503, b"offline", 2)

            response(200, b"real", 3, suffix="/disabled")

            tabs.active = "configuration"
            edited = json.loads(editor.text)
            edited["components"]["enabled"].remove("mockserver")
            editor.load_text(json.dumps(edited))
            await pilot.press("ctrl+s")
            tabs.active = "mockserver-rules"
            await pilot.pause(0.3)
            assert "Mockserver: active · deactivation pending restart" in str(content.render())
            response(503, b"offline", 3)

            graph.component_manager.deactivate("mockserver")
            await pilot.pause(0.3)
            assert "Mockserver: off" in str(content.render())
            assert "pending restart" not in str(content.render())
            response(200, b"real", 4)

    try:
        asyncio.run(exercise())
    finally:
        graph.server.shutdown()
        graph.server.server_close()
        proxy_thread.join(timeout=2)
        graph.event_bus.shutdown()
        graph.event_store.close()
        origin.shutdown()
        origin.server_close()
        origin_thread.join(timeout=2)
