#!/usr/bin/env python3
"""Tests for the retry/backoff handling of tools/fetch_jvm_libs.py (no external network)."""

from __future__ import annotations

import contextlib
import io
import tempfile
import threading
import urllib.error
from datetime import datetime, timedelta, timezone
from email.message import Message
from email.utils import format_datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import fetch_jvm_libs


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        server = self.server
        assert isinstance(server, _TestServer)
        server.requests += 1
        status, headers, body = server.responses.pop(0)
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        pass


class _TestServer(ThreadingHTTPServer):
    def __init__(self, responses: list[tuple[int, dict[str, str], bytes]]):
        super().__init__(("127.0.0.1", 0), _Handler)
        self.responses = list(responses)
        self.requests = 0


@contextlib.contextmanager
def _serve(responses: list[tuple[int, dict[str, str], bytes]]):
    server = _TestServer(responses)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server, f"http://127.0.0.1:{server.server_port}/artifact.jar"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def _download_without_sleep(url: str, destination: Path) -> tuple[list[float], str]:
    delays: list[float] = []
    stderr = io.StringIO()
    original_sleep = fetch_jvm_libs.time.sleep
    fetch_jvm_libs.time.sleep = delays.append
    try:
        with contextlib.redirect_stderr(stderr):
            fetch_jvm_libs.download(url, destination)
    finally:
        fetch_jvm_libs.time.sleep = original_sleep
    return delays, stderr.getvalue()


def test_retries_429_and_honors_retry_after() -> None:
    with tempfile.TemporaryDirectory() as temp:
        destination = Path(temp) / "artifact.jar.part"
        with _serve(
            [
                (429, {"Retry-After": "2"}, b""),
                (200, {}, b"expected-bytes"),
            ]
        ) as (server, url):
            delays, stderr = _download_without_sleep(url, destination)
            assert server.requests == 2
            assert delays == [2.0]
            assert "HTTP 429" in stderr
            assert destination.read_bytes() == b"expected-bytes"


def test_retries_transient_server_error_with_backoff() -> None:
    with tempfile.TemporaryDirectory() as temp:
        destination = Path(temp) / "artifact.jar.part"
        with _serve(
            [
                (503, {}, b"busy"),
                (502, {}, b"bad gateway"),
                (200, {}, b"ok"),
            ]
        ) as (server, url):
            delays, stderr = _download_without_sleep(url, destination)
            assert server.requests == 3
            assert delays == [1.0, 2.0]
            assert "HTTP 503" in stderr
            assert "HTTP 502" in stderr
            assert destination.read_bytes() == b"ok"


def test_does_not_retry_not_found() -> None:
    with tempfile.TemporaryDirectory() as temp:
        destination = Path(temp) / "artifact.jar.part"
        with _serve([(404, {}, b"")]) as (server, url):
            try:
                _download_without_sleep(url, destination)
            except urllib.error.HTTPError as error:
                assert error.code == 404
            else:
                raise AssertionError("expected HTTP 404 to fail")
            assert server.requests == 1
            assert not destination.exists()


def test_gives_up_after_max_attempts() -> None:
    with tempfile.TemporaryDirectory() as temp:
        destination = Path(temp) / "artifact.jar.part"
        responses = [(429, {}, b"") for _ in range(fetch_jvm_libs.MAX_ATTEMPTS)]
        with _serve(responses) as (server, url):
            try:
                _download_without_sleep(url, destination)
            except urllib.error.HTTPError as error:
                assert error.code == 429
            else:
                raise AssertionError("expected HTTP 429 to fail")
            assert server.requests == fetch_jvm_libs.MAX_ATTEMPTS
            assert not destination.exists()


def test_parses_retry_after_http_date() -> None:
    headers = Message()
    retry_at = datetime.now(timezone.utc) + timedelta(seconds=30)
    headers["Retry-After"] = format_datetime(retry_at, usegmt=True)
    error = urllib.error.HTTPError(
        "http://example.invalid/artifact.jar", 429, "Too Many Requests", headers, None
    )
    delay = fetch_jvm_libs._retry_delay(1, error)
    assert 25.0 <= delay <= 30.0, delay


def test_caps_retry_after_at_max_backoff() -> None:
    headers = Message()
    headers["Retry-After"] = "120"
    error = urllib.error.HTTPError(
        "http://example.invalid/artifact.jar", 429, "Too Many Requests", headers, None
    )
    delay = fetch_jvm_libs._retry_delay(1, error)
    assert delay == fetch_jvm_libs.MAX_BACKOFF_SECONDS == 60.0, delay


def main() -> int:
    tests = [
        test_retries_429_and_honors_retry_after,
        test_retries_transient_server_error_with_backoff,
        test_does_not_retry_not_found,
        test_gives_up_after_max_attempts,
        test_parses_retry_after_http_date,
        test_caps_retry_after_at_max_backoff,
    ]
    for test in tests:
        test()
        print(f"PASS {test.__name__}")
    print(f"All {len(tests)} JVM library downloader tests passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
