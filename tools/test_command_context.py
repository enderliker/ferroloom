#!/usr/bin/env python3
"""Bridge-level test: command player context, permissions and two players."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
from pathlib import Path

from build_bridge import build_bridge
from build_real_api_mod import build_real_api_mod, fabric_api_modules, minecraft_classpath
from common import ROOT, classpath, run, tool
from test_bridge import BridgeProcess

MOD_ID = "ferroloom-commandcontext"
ALICE_UUID = "069a79f4-44e9-4726-a5be-fca90e38aaf5"
BOB_UUID = "11111111-2222-3333-4444-555555555555"


def build_fixture(tmp: Path) -> Path:
    fixture = ROOT / "tests" / "fixtures" / "command-context"
    classes = tmp / "classes"
    classes.mkdir()
    cp_text = (
        os.pathsep.join(str(p) for p in [*minecraft_classpath(), *fabric_api_modules()])
        + os.pathsep
        + classpath()
    )
    sources = sorted(str(p) for p in (fixture / "src").rglob("*.java"))
    run([tool("javac"), "-cp", cp_text, "-d", str(classes), *sources])
    shutil.copy2(fixture / "fabric.mod.json", classes / "fabric.mod.json")
    jar_path = tmp / "command-context.jar"
    run([tool("jar"), "--create", "--file", str(jar_path), "-C", str(classes), "."])
    return jar_path


def send_command(
    process: BridgeProcess,
    request_id: int,
    command: str,
    *,
    args: list[str] | None = None,
    source_permission: int | None = None,
    player: dict | None = None,
) -> None:
    payload: dict = {
        "type": "command_request",
        "id": request_id,
        "command": command,
        "args": args or [],
    }
    if source_permission is not None:
        payload["sourcePermissionLevel"] = source_permission
    if player is not None:
        payload["player"] = player
    process.send(json.dumps(payload) + "\n")


def player_context(uuid: str, name: str, permission: int, ticks: int | None = None) -> dict:
    result = {"uuid": uuid, "name": name, "permissionLevel": permission}
    if ticks is not None:
        result["playTimeTicks"] = ticks
    return result


def response_for(process: BridgeProcess, request_id: int) -> dict:
    # wait_for consumes non-matching events into process.events; reuse them so
    # out-of-order responses from concurrent workers are not lost.
    for index, event in enumerate(process.events):
        if event.get("type") == "command_response" and event.get("id") == request_id:
            return process.events.pop(index)
    return process.wait_for(
        lambda event: event.get("type") == "command_response"
        and event.get("id") == request_id
    )


def expect_error(process: BridgeProcess, request_id: int, code: str) -> dict:
    response = response_for(process, request_id)
    assert response["status"] == "error", response
    assert response["code"] == code, response
    return response


def main() -> None:
    build_bridge()
    _, _, classpath_file = build_real_api_mod()
    game_classpath = classpath_file.read_text(encoding="utf-8").strip()
    assert game_classpath, game_classpath

    with tempfile.TemporaryDirectory(prefix="ferroloom-commandctx-") as tmp_name:
        tmp = Path(tmp_name)
        jar = build_fixture(tmp)
        mods_dir = tmp / "mods"
        mods_dir.mkdir()
        shutil.copy2(jar, mods_dir / jar.name)
        process = BridgeProcess(
            mods_dir,
            tmp / "game",
            env={"FERROLOOM_GAME_CLASSPATH": game_classpath},
        )
        try:
            commands_event = process.wait_for(
                lambda event: event.get("type") == "fabric_commands"
            )
            assert set(commands_event["commands"]) >= {
                "playtime",
                "restricted",
                "playerinfo",
                "levels",
                "otherstat",
                "unsupported",
                "playerid",
                "remember",
                "stale",
            }, commands_event
            process.wait_for(lambda event: event.get("type") == "ready")

            alice0 = player_context(ALICE_UUID, "Alice", 0, 1234)
            bob4 = player_context(BOB_UUID, "Bob", 4, 72000 + 3600 + 60)

            # Two players with levels 0 and 4 and distinct play_time values.
            send_command(process, 1, "playtime", source_permission=0, player=alice0)
            response = response_for(process, 1)
            assert response["status"] == "ok", response
            assert response["text"] == "Playtime: 00:01", response

            send_command(process, 2, "playtime", source_permission=4, player=bob4)
            response = response_for(process, 2)
            assert response["status"] == "ok", response
            assert response["text"] == "Playtime: 01:03", response

            # Concurrent requests must not share a player context between threads.
            send_command(process, 3, "playerinfo", source_permission=0, player=alice0)
            send_command(process, 4, "playerinfo", source_permission=4, player=bob4)
            response_a = response_for(process, 3)
            response_b = response_for(process, 4)
            assert response_a["status"] == "ok", response_a
            assert response_a["text"] == f"playerinfo:Alice:{ALICE_UUID}:1234", response_a
            assert response_b["status"] == "ok", response_b
            assert response_b["text"] == (
                f"playerinfo:Bob:{BOB_UUID}:{bob4['playTimeTicks']}"
            ), response_b

            # requires() follows the command source permission, not the player's own.
            # This mirrors /execute as an operator from a non-operator source.
            send_command(process, 5, "restricted", source_permission=0, player=bob4)
            expect_error(process, 5, "HANDLER_FAILED")
            send_command(process, 6, "restricted", source_permission=0, player=alice0)
            expect_error(process, 6, "HANDLER_FAILED")
            send_command(process, 7, "restricted", source_permission=4, player=bob4)
            response = response_for(process, 7)
            assert response["status"] == "ok", response
            assert response["text"] == "restricted-ok:Bob", response
            send_command(process, 8, "restricted", source_permission=4, player=alice0)
            response = response_for(process, 8)
            assert response["status"] == "ok", response
            assert response["text"] == "restricted-ok:Alice", response

            send_command(process, 9, "levels", source_permission=0, player=bob4)
            response = response_for(process, 9)
            assert response["status"] == "ok", response
            assert response["text"] == "levels:source=false,player=true", response
            send_command(process, 10, "levels", source_permission=4, player=alice0)
            response = response_for(process, 10)
            assert response["status"] == "ok", response
            assert response["text"] == "levels:source=true,player=false", response

            # Console/command block without player: no invented player context.
            send_command(process, 11, "playtime", source_permission=4)
            response = expect_error(process, 11, "HANDLER_FAILED")
            assert "player" in response["message"].lower(), response

            # Missing play_time or another statistic is unsupported, never invented 0.
            send_command(
                process, 12, "playtime", source_permission=0,
                player=player_context(ALICE_UUID, "Alice", 0),
            )
            response = expect_error(process, 12, "UNSUPPORTED_CONTEXT")
            assert "play_time" in response["message"], response
            send_command(process, 13, "otherstat", source_permission=0, player=alice0)
            expect_error(process, 13, "UNSUPPORTED_CONTEXT")
            send_command(process, 14, "unsupported", source_permission=0, player=alice0)
            response = expect_error(process, 14, "UNSUPPORTED_CONTEXT")
            assert "player.level()" in response["message"], response
            send_command(process, 20, "playerid", source_permission=0, player=alice0)
            response = expect_error(process, 20, "UNSUPPORTED_CONTEXT")
            assert "player.getId()" in response["message"], response

            # A retained handle is bound to its invocation and cannot be reused later.
            send_command(process, 21, "remember", source_permission=0, player=alice0)
            response = response_for(process, 21)
            assert response["status"] == "ok", response
            assert response["text"] == "remembered:Alice", response
            send_command(process, 22, "stale", source_permission=4, player=bob4)
            response = expect_error(process, 22, "UNSUPPORTED_CONTEXT")
            assert "not active" in response["message"], response

            # Invalid context is rejected without crashing the bridge.
            bad_player = player_context(ALICE_UUID, "Alice", 5, 10)
            send_command(process, 15, "playtime", source_permission=0, player=bad_player)
            expect_error(process, 15, "BAD_REQUEST")
            negative = player_context(ALICE_UUID, "Alice", 0, -1)
            send_command(process, 16, "playtime", source_permission=0, player=negative)
            expect_error(process, 16, "BAD_REQUEST")
            send_command(
                process, 17, "playtime", source_permission=5, player=alice0
            )
            expect_error(process, 17, "BAD_REQUEST")
            send_command(
                process, 18, "playtime", source_permission=0,
                player={"uuid": "not-a-uuid", "name": "Alice", "permissionLevel": 0},
            )
            expect_error(process, 18, "BAD_REQUEST")

            # Legacy request without context still works as a player-less call.
            send_command(process, 19, "restricted")
            expect_error(process, 19, "HANDLER_FAILED")

            process.send('{"type":"shutdown"}\n')
            code, stderr = process.finish(timeout=10.0)
        finally:
            process.abort()

        assert code == 0, f"expected exit 0, got {code}; stderr:\n{stderr}"
        assert "unsupported context" in stderr, stderr

    print("Command context bridge test passed.")


if __name__ == "__main__":
    main()
