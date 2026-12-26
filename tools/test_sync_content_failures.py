#!/usr/bin/env python3
"""Tests for sync preparation failures and strict CLI failure reporting."""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

import generate_content_mod
import sync_content_mods as sync_mod
from sync_content_mods import GENERATION_VERSION, sync_content_mods

ROOT = Path(__file__).resolve().parent.parent
MOD_ID = "ferroloom_content"


def make_jar(path: Path, mod_id: str = MOD_ID, version: str = "1.0.0") -> None:
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(
            "fabric.mod.json",
            json.dumps(
                {
                    "schemaVersion": 1,
                    "id": mod_id,
                    "version": version,
                    "name": "Sync failure fixture",
                    "environment": "client",
                }
            ),
        )


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def test_prepare_generator_converts_system_exit() -> None:
    original = generate_content_mod.build_real_api_mod

    def missing_metadata() -> None:
        raise SystemExit("local Minecraft 26.4.1 metadata not found")

    generate_content_mod.build_real_api_mod = missing_metadata
    try:
        try:
            generate_content_mod.prepare_generator()
        except RuntimeError as exc:
            assert "local Minecraft 26.4.1 metadata not found" in str(exc), str(exc)
        else:
            raise AssertionError("SystemExit escaped prepare_generator()")
    finally:
        generate_content_mod.build_real_api_mod = original


def test_stale_artifact_disabled_on_prepare_failure() -> None:
    with tempfile.TemporaryDirectory(prefix="ferroloom-sync-failure-") as tmp_name:
        instance = Path(tmp_name) / "instance"
        mods_dir = instance / "fabric-mods"
        horizon_mods = instance / "horizon-mods"
        mods_dir.mkdir(parents=True)
        horizon_mods.mkdir()
        jar_path = mods_dir / "content.jar"
        make_jar(jar_path)

        old_hmod_bytes = b"stale-v3-hmod"
        hmod_path = horizon_mods / f"{MOD_ID}.hmod"
        hmod_path.write_bytes(old_hmod_bytes)
        enabled_path = instance / "horizon-mods.txt"
        enabled_path.write_text(
            "# keep this comment\nmod.manual:true\nmod.ferroloom_content:true\n",
            encoding="utf-8",
        )
        state_path = instance / "ferroloom" / "content-state.json"
        state_path.parent.mkdir(parents=True)
        state = {
            "schema": 1,
            "mods": {
                MOD_ID: {
                    "jar": jar_path.name,
                    "jar_sha256": sha256_bytes(jar_path.read_bytes()),
                    "version": "1.0.0",
                    "kind": "generated",
                    "generator_version": GENERATION_VERSION - 1,
                    "hmod": hmod_path.name,
                    "hmod_sha256": sha256_bytes(old_hmod_bytes),
                }
            },
        }
        state_path.write_text(
            json.dumps(state, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        old_state_bytes = state_path.read_bytes()

        original_prepare = sync_mod.prepare_generator
        original_generate = sync_mod.generate_content_mod

        def failing_prepare() -> str:
            raise RuntimeError("local Minecraft 26.4.1 metadata not found")

        sync_mod.prepare_generator = failing_prepare
        try:
            out = io.StringIO()
            err = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                report = sync_content_mods(instance)
            assert any(mod == MOD_ID for mod, _ in report.failed), report
            assert "local Minecraft 26.4.1 metadata not found" in err.getvalue(), err.getvalue()
            assert hmod_path.read_bytes() == old_hmod_bytes
            assert state_path.read_bytes() == old_state_bytes
            enabled_text = enabled_path.read_text(encoding="utf-8")
            assert "# keep this comment" in enabled_text
            assert "mod.manual:true" in enabled_text
            assert "mod.ferroloom_content" not in enabled_text
        finally:
            sync_mod.prepare_generator = original_prepare

        def working_prepare() -> str:
            return "dummy-game-classpath"

        def fake_generate(
            mod_jar: Path, out_dir: Path, *, game_classpath: str | None = None
        ) -> Path:
            assert mod_jar == jar_path.resolve(), mod_jar
            assert game_classpath == "dummy-game-classpath", game_classpath
            generated = out_dir / f"{MOD_ID}.hmod"
            generated.write_bytes(b"regenerated-v4-hmod")
            return generated

        sync_mod.prepare_generator = working_prepare
        sync_mod.generate_content_mod = fake_generate
        try:
            out = io.StringIO()
            err = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                report = sync_content_mods(instance)
            assert report.generated == [MOD_ID], (report, out.getvalue(), err.getvalue())
            assert hmod_path.read_bytes() == b"regenerated-v4-hmod"
            assert "mod.ferroloom_content:true" in enabled_path.read_text(encoding="utf-8")
            updated = json.loads(state_path.read_text(encoding="utf-8"))
            assert updated["mods"][MOD_ID]["generator_version"] == GENERATION_VERSION
            assert updated["mods"][MOD_ID]["hmod_sha256"] == sha256_bytes(
                b"regenerated-v4-hmod"
            )
        finally:
            sync_mod.prepare_generator = original_prepare
            sync_mod.generate_content_mod = original_generate


def test_cli_fail_on_error_keeps_per_mod_isolation() -> None:
    with tempfile.TemporaryDirectory(prefix="ferroloom-sync-cli-") as tmp_name:
        instance = Path(tmp_name) / "instance"
        mods_dir = instance / "fabric-mods"
        mods_dir.mkdir(parents=True)
        (mods_dir / "broken.jar").write_bytes(b"not a zip")

        simple_jar = mods_dir / "simple.jar"
        make_jar(simple_jar, mod_id="ferroloom_simple")
        state_file = instance / "ferroloom" / "content-state.json"
        state_file.parent.mkdir(parents=True)
        state = {
            "schema": 1,
            "mods": {
                "ferroloom_simple": {
                    "jar": simple_jar.name,
                    "jar_sha256": sha256_bytes(simple_jar.read_bytes()),
                    "version": "1.0.0",
                    "kind": "skipped",
                }
            },
        }
        state_file.write_text(
            json.dumps(state, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )

        script = ROOT / "tools" / "sync_content_mods.py"
        base = [sys.executable, str(script), "--instance-dir", str(instance)]
        default = subprocess.run(
            base, cwd=ROOT, text=True, capture_output=True
        )
        assert default.returncode == 0, (default.stdout, default.stderr)
        assert "1 skipped" in default.stdout and "1 failed" in default.stdout, default.stdout

        strict = subprocess.run(
            base + ["--fail-on-error"], cwd=ROOT, text=True, capture_output=True
        )
        assert strict.returncode == 1, (strict.stdout, strict.stderr)
        assert "1 skipped" in strict.stdout and "1 failed" in strict.stdout, strict.stdout
        assert "broken.jar" in strict.stderr, strict.stderr


def main() -> None:
    tests = [
        test_prepare_generator_converts_system_exit,
        test_stale_artifact_disabled_on_prepare_failure,
        test_cli_fail_on_error_keeps_per_mod_isolation,
    ]
    for test in tests:
        test()
        print(f"PASS {test.__name__}")
    print("Sync failure-path tests passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
