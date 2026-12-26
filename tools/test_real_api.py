#!/usr/bin/env python3
"""Bridge-level feasibility test for a mod using Fabric API/Brigadier/Component.

Requires a local read-only Minecraft 26.4.1 installation (see build_real_api_mod.py).
"""

from __future__ import annotations

import shutil
import tempfile
from pathlib import Path

from build_real_api_mod import GAME_CLASSPATH_FILE, build_real_api_mod
from test_bridge import BridgeProcess, send_command

EXPECTED_REPLY = "¡Hola desde Fabric real!"


def main() -> None:
    _, mod_jar, classpath_file = build_real_api_mod()
    game_classpath = classpath_file.read_text(encoding="utf-8").strip()
    if not game_classpath:
        raise SystemExit(f"empty game classpath file: {GAME_CLASSPATH_FILE}")

    with tempfile.TemporaryDirectory(prefix="ferroloom-realapi-") as tmp_name:
        tmp = Path(tmp_name)
        mods_dir = tmp / "mods"
        mods_dir.mkdir()
        shutil.copy2(mod_jar, mods_dir / mod_jar.name)
        process = BridgeProcess(
            mods_dir,
            tmp / "game",
            env={"FERROLOOM_GAME_CLASSPATH": game_classpath},
        )
        try:
            commands_event = process.wait_for(
                lambda event: event.get("type") == "fabric_commands"
            )
            assert "saludo" in commands_event["commands"], commands_event
            process.wait_for(lambda event: event.get("type") == "ready")

            send_command(process, 1, "saludo", [])
            response = process.wait_for(
                lambda event: event.get("type") == "command_response"
                and event.get("id") == 1
            )
            assert response["status"] == "ok", response
            assert response["text"] == EXPECTED_REPLY, response

            send_command(process, 2, "saludo", [])
            response = process.wait_for(
                lambda event: event.get("type") == "command_response"
                and event.get("id") == 2
            )
            assert response["status"] == "ok", response
            assert response["text"] == EXPECTED_REPLY, response

            process.send('{"type":"shutdown"}\n')
            code, stderr = process.finish(timeout=5.0)
        finally:
            process.abort()

        assert code == 0, f"expected exit 0, got {code}; stderr:\n{stderr}"
        assert "Real API example initialized (onInitialize)" in stderr, stderr
        assert "Fabric command registration callbacks registered 1 root command(s)" in stderr, stderr
        assert "Fabric command 'saludo' failed" not in stderr, stderr

    print("Real API command bridge test passed.")


if __name__ == "__main__":
    main()
