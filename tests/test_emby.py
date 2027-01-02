"""Tests for the Emby library scan, against a local HTTP server."""

import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from ripper.integrations.emby import refresh_library

API_KEY = "secret-key"


@pytest.fixture
def emby(settings):
    """A server that records requests and checks the key."""
    requests: list[tuple[str, str]] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            requests.append((self.command, self.path))
            authorized = self.headers.get("X-Emby-Token") == API_KEY
            self.send_response(204 if authorized else 401)
            self.end_headers()

        def log_message(self, format, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    settings.emby_url = f"http://127.0.0.1:{server.server_port}/"
    settings.emby_api_key = API_KEY
    yield requests
    server.shutdown()
    server.server_close()


def test_starts_a_scan(emby, settings):
    assert refresh_library(settings) is True
    assert emby == [("POST", "/emby/Library/Refresh")]


def test_rejected_key_is_a_warning_that_does_not_leak_it(emby, settings, caplog):
    settings.emby_api_key = "wrong"
    assert refresh_library(settings) is False
    assert "HTTP 401" in caplog.text
    assert "wrong" not in caplog.text


def test_unreachable_server_is_a_warning(settings, caplog):
    settings.emby_url = "http://127.0.0.1:1"
    settings.emby_api_key = API_KEY
    assert refresh_library(settings) is False
    assert "Could not reach Emby" in caplog.text


def test_nothing_happens_when_not_configured(emby, settings):
    settings.emby_api_key = ""
    assert refresh_library(settings) is False
    assert emby == []
