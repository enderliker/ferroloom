#!/usr/bin/env python3
"""Bridge-level test: Fabric Item.use runs from Java via a minimal fake player/world."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import zipfile
from pathlib import Path

from build_bridge import build_bridge
from build_real_api_mod import build_real_api_mod, fabric_api_modules, minecraft_classpath
from common import ROOT, classpath, run, tool
from generate_content_mod import generate_content_mod
from test_bridge import BridgeProcess, PLAYER_UUID

MOD_ID = "ferroloom_itemtest"


def build_fixture(tmp: Path) -> Path:
    fixture = ROOT / "tests" / "fixtures" / "item-behavior"
    classes = tmp / "classes"
    classes.mkdir()
    # Compile against the local Minecraft/Fabric API jars plus runtime jars.
    cp_text = (
        os.pathsep.join(str(p) for p in [*minecraft_classpath(), *fabric_api_modules()])
        + os.pathsep
        + classpath()
    )
    sources = sorted(str(p) for p in (fixture / "src").rglob("*.java"))
    run([tool("javac"), "-cp", cp_text, "-d", str(classes), *sources])
    shutil.copy2(fixture / "fabric.mod.json", classes / "fabric.mod.json")
    jar_path = tmp / "item-behavior.jar"
    run([tool("jar"), "--create", "--file", str(jar_path), "-C", str(classes), "."])
    return jar_path


def send_item_use(
    process: BridgeProcess,
    request_id: int,
    item: str,
    hand: str = "main",
    name: str = "Tester",
) -> None:
    process.send(
        json.dumps(
            {
                "type": "item_use_request",
                "id": request_id,
                "item": item,
                "hand": hand,
                "pos": [10, 64, 20],
                "player": {"uuid": PLAYER_UUID, "name": name},
            }
        )
        + "\n"
    )


def main() -> None:
    build_bridge()
    _, _, classpath_file = build_real_api_mod()
    game_classpath = classpath_file.read_text(encoding="utf-8").strip()
    assert game_classpath, game_classpath

    with tempfile.TemporaryDirectory(prefix="ferroloom-itemuse-") as tmp_name:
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
            behaviors = process.wait_for(
                lambda event: event.get("type") == "fabric_item_behaviors"
            )
            assert set(behaviors["items"]) == {
                f"{MOD_ID}:ruby_wand",
                f"{MOD_ID}:bad_world_wand",
                f"{MOD_ID}:bad_player_wand",
            }, behaviors
            assert f"{MOD_ID}:plain_ruby" not in behaviors["items"], behaviors
            process.wait_for(lambda event: event.get("type") == "ready")

            send_item_use(process, 1, f"{MOD_ID}:ruby_wand")
            response = process.wait_for(
                lambda event: event.get("type") == "item_use_response"
                and event.get("id") == 1
            )
            assert response["status"] == "ok", response
            assert response["result"] == "success", response
            assert response["messages"] == [
                f"Ruby wand (main) used by Tester {PLAYER_UUID}"
            ], response
            assert response["actions"] == [
                {
                    "kind": "give_item",
                    "item": f"{MOD_ID}:give_item",
                    "count": 2,
                },
                {
                    "kind": "remove_item",
                    "item": f"{MOD_ID}:consume_item",
                    "count": 1,
                },
                {
                    "kind": "place_block",
                    "state": "minecraft:gold_block",
                    "pos": [11, 64, 20],
                    "flags": 3,
                },
                {
                    "kind": "cooldown",
                    "item": f"{MOD_ID}:ruby_wand",
                    "ticks": 40,
                },
            ], response

            send_item_use(process, 2, f"{MOD_ID}:ruby_wand", hand="off", name="Ada")
            response = process.wait_for(
                lambda event: event.get("type") == "item_use_response"
                and event.get("id") == 2
            )
            assert response["status"] == "ok", response
            assert response["messages"] == [
                f"Ruby wand (off) used by Ada {PLAYER_UUID}"
            ], response
            assert len(response["actions"]) == 4, response

            send_item_use(process, 3, f"{MOD_ID}:bad_world_wand")
            response = process.wait_for(
                lambda event: event.get("type") == "item_use_response"
                and event.get("id") == 3
            )
            assert response["status"] == "error", response
            assert response["code"] == "UNSUPPORTED_CONTEXT", response
            assert "level.getBlockState" in response["message"], response
            assert "not supported" in response["message"], response

            send_item_use(process, 4, f"{MOD_ID}:bad_player_wand")
            response = process.wait_for(
                lambda event: event.get("type") == "item_use_response"
                and event.get("id") == 4
            )
            assert response["status"] == "error", response
            assert response["code"] == "UNSUPPORTED_CONTEXT", response
            assert "inventory.getItem" in response["message"], response
            assert "not supported" in response["message"], response

            send_item_use(process, 5, f"{MOD_ID}:missing_item")
            response = process.wait_for(
                lambda event: event.get("type") == "item_use_response"
                and event.get("id") == 5
            )
            assert response["status"] == "error", response
            assert response["code"] == "ITEM_USE_FAILED", response
            assert "not registered" in response["message"], response

            send_item_use(process, 6, f"{MOD_ID}:ruby_wand", hand="both")
            response = process.wait_for(
                lambda event: event.get("type") == "item_use_response"
                and event.get("id") == 6
            )
            assert response["status"] == "error", response
            assert response["code"] == "BAD_REQUEST", response

            # The bridge stays alive after unsupported context errors.
            send_item_use(process, 7, f"{MOD_ID}:ruby_wand")
            response = process.wait_for(
                lambda event: event.get("type") == "item_use_response"
                and event.get("id") == 7
            )
            assert response["status"] == "ok", response
            assert response["messages"] == [
                f"Ruby wand (main) used by Tester {PLAYER_UUID}"
            ], response
            assert response["actions"] == [
                {
                    "kind": "give_item",
                    "item": f"{MOD_ID}:give_item",
                    "count": 2,
                },
                {
                    "kind": "remove_item",
                    "item": f"{MOD_ID}:consume_item",
                    "count": 1,
                },
                {
                    "kind": "place_block",
                    "state": "minecraft:gold_block",
                    "pos": [11, 64, 20],
                    "flags": 3,
                },
                {
                    "kind": "cooldown",
                    "item": f"{MOD_ID}:ruby_wand",
                    "ticks": 40,
                },
            ], response

            process.send('{"type":"shutdown"}\n')
            code, stderr = process.finish(timeout=10.0)
        finally:
            process.abort()

        assert code == 0, f"expected exit 0, got {code}; stderr:\n{stderr}"
        assert "Fabric item behaviors collected: 3 item(s)" in stderr, stderr
        assert "unsupported context" in stderr, stderr
        assert "level.getBlockState" in stderr, stderr

        # A use override with private helper/lambda methods is still collected
        # by the content generator instead of being omitted as an override.
        hmod = generate_content_mod(
            jar, tmp / "generated", game_classpath=game_classpath
        )
        assert hmod is not None and hmod.is_file(), hmod
        with zipfile.ZipFile(hmod) as archive:
            assert (
                f"data/{MOD_ID}/horizon/item/ruby_wand.json" in archive.namelist()
            ), archive.namelist()

    print("Java item-use bridge test passed.")


if __name__ == "__main__":
    main()
