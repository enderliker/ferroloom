#!/usr/bin/env python3
"""Automatic integration tests for the FerroLoom JVM bridge (Task 3)."""

from __future__ import annotations

import json
import os
import queue
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import Callable

from build_bridge import build_bridge
from build_example_mod import build_example_mod
from common import BRIDGE_JAR, EXAMPLE_JAR, ROOT, classpath, run, tool

FIXTURES = ROOT / "tests" / "fixtures"


class BridgeProcess:
    def __init__(self, mods_dir: Path, game_dir: Path, env: dict[str, str] | None = None):
        cmd = [
            tool("java"),
            "-cp",
            classpath(BRIDGE_JAR),
            "dev.ferroloom.bridge.Main",
            "--mods",
            str(mods_dir),
            "--game-dir",
            str(game_dir),
            "--side",
            "client",
        ]
        self.stderr_file = tempfile.TemporaryFile(mode="w+b")
        process_env = os.environ.copy()
        if env:
            process_env.update(env)
        self.proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=self.stderr_file,
            text=True,
            encoding="utf-8",
            bufsize=1,
            env=process_env,
        )
        self.lines: list[str] = []
        self.events: list[dict] = []
        self.queue: queue.Queue[dict | None] = queue.Queue()
        self.eof = False
        self.reader = threading.Thread(target=self._read_stdout, daemon=True)
        self.reader.start()

    def _read_stdout(self) -> None:
        try:
            assert self.proc.stdout is not None
            for line in self.proc.stdout:
                raw = line.rstrip("\n")
                self.lines.append(raw)
                try:
                    event = json.loads(raw)
                    if not isinstance(event, dict):
                        event = {"__invalid__": True, "raw": raw}
                except json.JSONDecodeError:
                    event = {"__invalid__": True, "raw": raw}
                self.queue.put(event)
        finally:
            self.queue.put(None)

    def send(self, text: str) -> None:
        assert self.proc.stdin is not None
        self.proc.stdin.write(text)
        self.proc.stdin.flush()

    def close_stdin(self) -> None:
        if self.proc.stdin is not None and not self.proc.stdin.closed:
            self.proc.stdin.close()

    def wait_for(self, predicate: Callable[[dict], bool], timeout: float = 20.0) -> dict:
        deadline = time.monotonic() + timeout
        while True:
            if self.eof:
                raise AssertionError(
                    f"stdout closed before expected event; events={self.events!r}\n"
                    f"stderr:\n{self.stderr_text()}"
                )
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise AssertionError(
                    f"timed out waiting for event; events={self.events!r}\n"
                    f"stderr:\n{self.stderr_text()}"
                )
            try:
                item = self.queue.get(timeout=remaining)
            except queue.Empty:
                continue
            if item is None:
                self.eof = True
                continue
            if "__invalid__" in item:
                raise AssertionError(f"non-JSON line written to stdout: {item['raw']!r}")
            self.events.append(item)
            if predicate(item):
                return item

    def drain(self) -> None:
        while True:
            try:
                item = self.queue.get_nowait()
            except queue.Empty:
                return
            if item is None:
                self.eof = True
                continue
            if "__invalid__" in item:
                raise AssertionError(f"non-JSON line written to stdout: {item['raw']!r}")
            self.events.append(item)

    def finish(self, timeout: float = 10.0) -> tuple[int, str]:
        try:
            code = self.proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            raise AssertionError(
                f"bridge did not exit within {timeout}s; stderr:\n{self.stderr_text()}"
            ) from exc
        self.reader.join(timeout=3.0)
        if self.reader.is_alive():
            raise AssertionError("bridge stdout reader thread did not finish")
        self.drain()
        return code, self.stderr_text()

    def stderr_text(self) -> str:
        self.stderr_file.flush()
        self.stderr_file.seek(0)
        return self.stderr_file.read().decode("utf-8", errors="replace")

    def abort(self) -> None:
        if self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait(timeout=5.0)
        self.close_stdin()
        self.stderr_file.close()


def build_fixture(name: str, jar_dir: Path, work_dir: Path) -> Path:
    fixture_dir = FIXTURES / name
    classes = work_dir / f"classes-{name}"
    shutil.rmtree(classes, ignore_errors=True)
    classes.mkdir(parents=True)
    sources = sorted(str(path) for path in (fixture_dir / "src").rglob("*.java"))
    if not sources:
        raise SystemExit(f"no fixture sources under {fixture_dir}")
    run([tool("javac"), "-cp", classpath(BRIDGE_JAR), "-d", str(classes), *sources])
    shutil.copy2(fixture_dir / "fabric.mod.json", classes / "fabric.mod.json")
    jar_path = jar_dir / f"{name}.jar"
    run([tool("jar"), "--create", "--file", str(jar_path), "-C", str(classes), "."])
    return jar_path


def prepare_mods(tmp: Path, name: str, fixture_jars: dict[str, Path], *, example: bool = False,
                 fixtures: tuple[str, ...] = ()) -> Path:
    mods_dir = tmp / f"mods-{name}"
    mods_dir.mkdir(parents=True)
    if example:
        shutil.copy2(EXAMPLE_JAR, mods_dir / EXAMPLE_JAR.name)
    for fixture in fixtures:
        shutil.copy2(fixture_jars[fixture], mods_dir / f"{fixture}.jar")
    return mods_dir


def test_stdout_protocol_only(tmp: Path, fixture_jars: dict[str, Path]) -> None:
    mods_dir = prepare_mods(tmp, "stdout", fixture_jars, example=True, fixtures=("noisy",))
    process = BridgeProcess(mods_dir, tmp / "game-stdout")
    try:
        process.wait_for(lambda event: event.get("type") == "ready")
        process.send('{"type":"shutdown"}\n')
        code, stderr = process.finish()
    finally:
        process.abort()

    assert code == 0, f"expected exit 0, got {code}; stderr:\n{stderr}"
    assert process.lines, "no protocol lines received on stdout"
    for raw in process.lines:
        parsed = json.loads(raw)
        assert isinstance(parsed, dict), f"stdout line is not a JSON object: {raw!r}"
        assert isinstance(parsed.get("type"), str), f"stdout line has no type: {raw!r}"

    stdout_text = "\n".join(process.lines)
    assert "NOISY_STDOUT" not in stdout_text, "mod System.out leaked into the protocol stream"
    assert "NOISY_STDOUT_FROM_STATIC_INIT" in stderr
    assert "NOISY_STDOUT_FROM_ON_INITIALIZE" in stderr

    events = process.events
    assert events[0]["type"] == "hello"
    assert events[0]["protocol"] == 4
    assert events[0]["fabricLoader"] == "0.20.1"

    discovered = {event["id"]: event for event in events if event["type"] == "mod_discovered"}
    assert {"ferroloom-example", "ferroloom-noisy"} <= set(discovered)
    assert discovered["ferroloom-example"]["entrypoints"] == {
        "main": ["dev.ferroloom.example.FerroLoomExample"]
    }

    begins = {event["mod"] for event in events if event["type"] == "entrypoint_begin"}
    oks = {event["mod"] for event in events if event["type"] == "entrypoint_ok"}
    assert begins == {"ferroloom-example", "ferroloom-noisy"}
    assert oks == {"ferroloom-example", "ferroloom-noisy"}

    ready = next(event for event in events if event["type"] == "ready")
    assert ready["mods"] == 2

    expected_log = (
        "@@FERROLOOM_LOG@@ INFO  ferroloom-example - "
        "FerroLoom example mod initialized (onInitialize)"
    )
    assert expected_log in stderr, f"missing {expected_log!r} in stderr:\n{stderr}"


def test_shutdown_exits_with_lingering_thread(tmp: Path, fixture_jars: dict[str, Path]) -> None:
    mods_dir = prepare_mods(tmp, "shutdown", fixture_jars, fixtures=("lingering",))
    process = BridgeProcess(mods_dir, tmp / "game-shutdown")
    try:
        process.wait_for(lambda event: event.get("type") == "ready")
        process.send('{"type":"shutdown"}\n')
        code, stderr = process.finish(timeout=5.0)
    finally:
        process.abort()

    assert code == 0, f"expected exit 0 after shutdown, got {code}; stderr:\n{stderr}"
    assert any(event["type"] == "ready" for event in process.events)


def test_stdin_eof_exits_with_lingering_thread(tmp: Path, fixture_jars: dict[str, Path]) -> None:
    mods_dir = prepare_mods(tmp, "eof", fixture_jars, fixtures=("lingering",))
    process = BridgeProcess(mods_dir, tmp / "game-eof")
    try:
        process.wait_for(lambda event: event.get("type") == "ready")
        process.close_stdin()
        code, stderr = process.finish(timeout=5.0)
    finally:
        process.abort()

    assert code == 0, f"expected exit 0 after stdin EOF, got {code}; stderr:\n{stderr}"
    assert any(event["type"] == "ready" for event in process.events)


def test_entrypoint_exception_reports_error_without_ok(tmp: Path, fixture_jars: dict[str, Path]) -> None:
    mods_dir = prepare_mods(tmp, "throwing", fixture_jars, fixtures=("throwing",))
    process = BridgeProcess(mods_dir, tmp / "game-throwing")
    try:
        error = process.wait_for(lambda event: event.get("type") == "error")
        assert error["code"] == "ENTRYPOINT_FAILED"
        assert error["mod"] == "ferroloom-throwing"
        assert error["stage"] == "main"
        assert "ThrowingMod" in error["class"]
        assert "boom from throwing mod" in error["message"]

        process.send('{"type":"shutdown"}\n')
        code, stderr = process.finish()
    finally:
        process.abort()

    assert code == 0, f"expected exit 0 after shutdown, got {code}; stderr:\n{stderr}"
    assert not any(event["type"] == "ready" for event in process.events)
    assert not any(event["type"] == "entrypoint_ok" for event in process.events)
    begins = [event for event in process.events if event["type"] == "entrypoint_begin"]
    assert len(begins) == 1 and begins[0]["mod"] == "ferroloom-throwing"
    assert "boom from throwing mod" in stderr


def send_command(process: BridgeProcess, request_id: int, command: str, args: list[str]) -> None:
    process.send(json.dumps({"type": "command_request", "id": request_id, "command": command, "args": args}) + "\n")


PLAYER_UUID = "069a79f4-44e9-4726-a5be-fca90e38aaf5"


def send_event(process: BridgeProcess, request_id: int, event: str, session: int,
               name: str, uuid: str = PLAYER_UUID) -> None:
    process.send(json.dumps({
        "type": "event_request",
        "id": request_id,
        "event": event,
        "playerSession": session,
        "player": {"uuid": uuid, "name": name},
    }) + "\n")


def test_command_responses_and_handler_exception(tmp: Path, fixture_jars: dict[str, Path]) -> None:
    mods_dir = prepare_mods(tmp, "commands", fixture_jars, fixtures=("commands",))
    process = BridgeProcess(mods_dir, tmp / "game-commands")
    try:
        process.wait_for(lambda event: event.get("type") == "ready")
        send_command(process, 41, "floom hello", ["Ender"])
        response = process.wait_for(lambda event: event.get("type") == "command_response" and event.get("id") == 41)
        assert response["status"] == "ok", response
        assert response["text"] == "Hello, Ender!", response
        assert response["truncated"] is False, response

        send_command(process, 42, "floom missing", [])
        response = process.wait_for(lambda event: event.get("type") == "command_response" and event.get("id") == 42)
        assert response["status"] == "error", response
        assert response["code"] == "UNKNOWN_COMMAND", response

        send_command(process, 43, "floom fail", [])
        response = process.wait_for(lambda event: event.get("type") == "command_response" and event.get("id") == 43)
        assert response["status"] == "error", response
        assert response["code"] == "HANDLER_FAILED", response
        assert "boom from handler" in response["message"], response

        send_command(process, 44, "floom hello", ["Ada"])
        response = process.wait_for(lambda event: event.get("type") == "command_response" and event.get("id") == 44)
        assert response["status"] == "ok" and response["text"] == "Hello, Ada!", response
        assert not any(event.get("type") == "error" for event in process.events), process.events

        process.send('{"type":"shutdown"}\n')
        code, stderr = process.finish()
    finally:
        process.abort()

    assert code == 0, f"expected exit 0, got {code}; stderr:\n{stderr}"
    assert "boom from handler" in stderr


def test_command_limits_and_busy(tmp: Path, fixture_jars: dict[str, Path]) -> None:
    mods_dir = prepare_mods(tmp, "limits", fixture_jars, fixtures=("commands",))
    process = BridgeProcess(mods_dir, tmp / "game-limits")
    try:
        process.wait_for(lambda event: event.get("type") == "ready")

        send_command(process, 50, "floom hello", ["x" * 1025])
        response = process.wait_for(lambda event: event.get("type") == "command_response" and event.get("id") == 50)
        assert response["status"] == "error" and response["code"] == "BAD_REQUEST", response

        send_command(process, 51, "floom empty", [])
        response = process.wait_for(lambda event: event.get("type") == "command_response" and event.get("id") == 51)
        assert response["status"] == "error" and response["code"] == "EMPTY_REPLY", response

        send_command(process, 52, "floom long", [])
        response = process.wait_for(lambda event: event.get("type") == "command_response" and event.get("id") == 52)
        assert response["status"] == "ok", response
        assert response["truncated"] is True, response
        assert len(response["text"].encode("utf-8")) == 4096, len(response["text"].encode("utf-8"))
        assert response["text"].endswith("..."), response

        send_command(process, 53, "floom Hello", [])
        response = process.wait_for(lambda event: event.get("type") == "command_response" and event.get("id") == 53)
        assert response["status"] == "error" and response["code"] == "BAD_REQUEST", response

        # 2 pool threads + 16 queued requests are accepted; the rest must answer BUSY.
        for request_id in range(60, 80):
            send_command(process, request_id, "floom sleep", [])
        busy_ids = []
        deadline = time.monotonic() + 10.0
        while len(busy_ids) < 2 and time.monotonic() < deadline:
            event = process.wait_for(
                lambda item: item.get("type") == "command_response" and item.get("id") in range(60, 80),
                timeout=10.0,
            )
            if event.get("status") == "error" and event.get("code") == "BUSY":
                busy_ids.append(event["id"])
        assert busy_ids, "expected BUSY response when pool and queue are full"
        assert all(event.get("code") in ("BUSY", "HANDLER_FAILED") for event in process.events if event.get("type") == "command_response" and event.get("id") in range(60, 80))

        process.send('{"type":"shutdown"}\n')
        code, stderr = process.finish(timeout=5.0)
    finally:
        process.abort()

    assert code == 0, f"expected exit 0, got {code}; stderr:\n{stderr}"


def test_player_events_and_handler_exception(tmp: Path, fixture_jars: dict[str, Path]) -> None:
    mods_dir = prepare_mods(tmp, "events", fixture_jars, fixtures=("events",))
    process = BridgeProcess(mods_dir, tmp / "game-events")
    try:
        process.wait_for(lambda event: event.get("type") == "ready")

        send_event(process, 70, "player_join", 5, "Ender")
        response = process.wait_for(lambda event: event.get("type") == "event_response" and event.get("id") == 70)
        assert response["status"] == "ok", response
        assert response["messages"] == ["Welcome, Ender!", "Second line for Ender"], response

        send_event(process, 71, "player_leave", 5, "Ender")
        response = process.wait_for(lambda event: event.get("type") == "event_response" and event.get("id") == 71)
        assert response["status"] == "ok", response
        assert response["messages"] == ["Bye, Ender!"], response

        send_event(process, 72, "player_join", 6, "boom")
        response = process.wait_for(lambda event: event.get("type") == "event_response" and event.get("id") == 72)
        assert response["status"] == "ok", response
        assert response["messages"] == ["Second line for boom"], response

        send_event(process, 73, "player_join", 7, "Ender", uuid="not-a-uuid")
        response = process.wait_for(lambda event: event.get("type") == "event_response" and event.get("id") == 73)
        assert response["status"] == "error" and response["code"] == "BAD_REQUEST", response

        send_event(process, 74, "player_leave", 5, "Ender")
        response = process.wait_for(lambda event: event.get("type") == "event_response" and event.get("id") == 74)
        assert response["status"] == "ok", response

        # Commands still work after an event handler throws.
        send_command(process, 75, "floom ping", [])
        response = process.wait_for(lambda event: event.get("type") == "command_response" and event.get("id") == 75)
        assert response["status"] == "ok" and response["text"] == "pong", response

        process.send('{"type":"shutdown"}\n')
        code, stderr = process.finish()
    finally:
        process.abort()

    assert code == 0, f"expected exit 0, got {code}; stderr:\n{stderr}"
    assert "boom from event handler" in stderr
    assert "Handling player_join event 70 for Ender (session 5)" in stderr


def test_hung_event_handler_does_not_block_commands(tmp: Path, fixture_jars: dict[str, Path]) -> None:
    mods_dir = prepare_mods(tmp, "events-hung", fixture_jars, fixtures=("events",))
    process = BridgeProcess(mods_dir, tmp / "game-events-hung")
    try:
        process.wait_for(lambda event: event.get("type") == "ready")

        send_event(process, 80, "player_join", 8, "hang")
        # Fill the single event worker and its bounded queue: only the hung handler runs,
        # and requests beyond the queue capacity must be rejected with BUSY.
        for request_id in range(81, 121):
            send_event(process, request_id, "player_join", 100 + request_id, "Ada")

        busy = process.wait_for(
            lambda event: event.get("type") == "event_response"
            and event.get("status") == "error"
            and event.get("code") == "BUSY",
            timeout=10.0,
        )
        assert busy["id"] in range(81, 121), busy
        assert not any(
            event.get("type") == "event_response" and event.get("id") == 80
            for event in process.events
        ), "hung event handler must not have completed"

        started = time.monotonic()
        send_command(process, 90, "floom ping", [])
        response = process.wait_for(
            lambda event: event.get("type") == "command_response" and event.get("id") == 90,
            timeout=5.0,
        )
        assert response["status"] == "ok" and response["text"] == "pong", response
        assert time.monotonic() - started < 3.0, "command was blocked by the hung event handler"

        process.send('{"type":"shutdown"}\n')
        code, stderr = process.finish(timeout=5.0)
    finally:
        process.abort()

    assert code == 0, f"expected exit 0 after shutdown, got {code}; stderr:\n{stderr}"


TEST_FUNCTIONS = [
    test_stdout_protocol_only,
    test_shutdown_exits_with_lingering_thread,
    test_stdin_eof_exits_with_lingering_thread,
    test_entrypoint_exception_reports_error_without_ok,
    test_command_responses_and_handler_exception,
    test_command_limits_and_busy,
    test_player_events_and_handler_exception,
    test_hung_event_handler_does_not_block_commands,
]


def main() -> None:
    build_bridge()
    build_example_mod()
    with tempfile.TemporaryDirectory(prefix="ferroloom-t3-") as tmp_name:
        tmp = Path(tmp_name)
        jar_dir = tmp / "fixture-jars"
        jar_dir.mkdir()
        fixture_jars = {
            name: build_fixture(name, jar_dir, tmp)
            for name in ("noisy", "lingering", "throwing", "commands", "events")
        }
        for test in TEST_FUNCTIONS:
            print(f"=== {test.__name__}")
            test(tmp, fixture_jars)
            print(f"PASS {test.__name__}")
    print(f"All {len(TEST_FUNCTIONS)} bridge tests passed.")


if __name__ == "__main__":
    main()
