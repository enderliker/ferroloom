#!/usr/bin/env python3
"""Tests for the one-command content sync (generate, validate, install, enable)."""

from __future__ import annotations

import contextlib
import io
import json
import tempfile
import zipfile
from pathlib import Path

from build_content_mod import build_content_mod
from sync_content_mods import GENERATION_VERSION, sync_content_mods


def rewrite_jar(source: Path, target: Path, replace: dict[str, bytes]) -> None:
    with zipfile.ZipFile(source) as source_zip, zipfile.ZipFile(
        target, "w", compression=zipfile.ZIP_DEFLATED
    ) as target_zip:
        for name in source_zip.namelist():
            target_zip.writestr(name, replace.get(name, source_zip.read(name)))


def make_failing_mod(path: Path) -> None:
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(
            "fabric.mod.json",
            json.dumps(
                {
                    "schemaVersion": 1,
                    "id": "ferroloom_failing",
                    "version": "1.0.0",
                    "name": "Failing mod",
                    "environment": "client",
                    "entrypoints": {"main": ["missing.Entrypoint"]},
                    "depends": {"fabricloader": ">=0.20.1", "minecraft": "*"},
                }
            ),
        )


def make_failing_same_id(path: Path) -> None:
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(
            "fabric.mod.json",
            json.dumps(
                {
                    "schemaVersion": 1,
                    "id": "ferroloom_content",
                    "version": "1.0.1",
                    "name": "Failing replacement with same id",
                    "environment": "client",
                    "entrypoints": {"main": ["missing.Entrypoint"]},
                    "depends": {"fabricloader": ">=0.20.1", "minecraft": "*"},
                }
            ),
        )


def run_sync(instance: Path):
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        report = sync_content_mods(instance)
    return report, out.getvalue(), err.getvalue()


def main() -> None:
    content_jar = build_content_mod()
    with tempfile.TemporaryDirectory(prefix="ferroloom-sync-test-") as tmp_name:
        instance = Path(tmp_name) / "instance"
        mods_dir = instance / "fabric-mods"
        horizon_mods = instance / "horizon-mods"
        mods_dir.mkdir(parents=True)
        horizon_mods.mkdir()
        ruby_jar = mods_dir / content_jar.name
        ruby_jar.write_bytes(content_jar.read_bytes())

        # A broken jar and a pre-existing manual mod must not break or be touched.
        (mods_dir / "broken.jar").write_bytes(b"not a zip")
        manual_hmod = horizon_mods / "manual.hmod"
        manual_hmod.write_bytes(b"manual-mod")
        enabled = instance / "horizon-mods.txt"
        enabled.write_text("# keep this comment\nmod.manual:true\n", encoding="utf-8")

        report, out, err = run_sync(instance)
        assert report.generated == ["ferroloom_content"], (report, out, err)
        assert any(name == "broken.jar" for name, _ in report.failed), report.failed
        assert "WARNING" in err and "broken.jar" in err, err
        ruby_hmod = horizon_mods / "ferroloom_content.hmod"
        assert ruby_hmod.is_file()
        assert manual_hmod.read_bytes() == b"manual-mod"
        enabled_text = enabled.read_text(encoding="utf-8")
        assert "# keep this comment" in enabled_text
        assert "mod.manual:true" in enabled_text
        assert "mod.ferroloom_content:true" in enabled_text
        state_file = instance / "ferroloom" / "content-state.json"
        state = json.loads(state_file.read_text(encoding="utf-8"))
        assert state["mods"]["ferroloom_content"]["kind"] == "generated"
        first_hmod_sha = __import__("hashlib").sha256(ruby_hmod.read_bytes()).hexdigest()

        # Unchanged jar + version: no regeneration, same hmod and line.
        mtime = ruby_hmod.stat().st_mtime_ns
        report, out, err = run_sync(instance)
        assert report.generated == [] and report.unchanged == ["ferroloom_content"], (report, out, err)
        assert ruby_hmod.stat().st_mtime_ns == mtime
        assert enabled.read_text(encoding="utf-8") == enabled_text

        # A failing Fabric mod (valid metadata, bad entrypoint) warns and does not
        # affect the already-installed mod.
        failing_jar = mods_dir / "failing.jar"
        make_failing_mod(failing_jar)
        report, out, err = run_sync(instance)
        assert report.unchanged == ["ferroloom_content"], (report, out, err)
        assert any("ferroloom_failing" in item or "failing.jar" in item for item, _ in report.failed)
        assert "missing.Entrypoint" in err or "ENTRYPOINT_FAILED" in err, err
        assert ruby_hmod.is_file()
        failing_jar.unlink()

        # Same version, changed recipe: jar change triggers regeneration.
        recipe_name = "data/ferroloom_content/recipe/ruby.json"
        recipe = json.loads(zipfile.ZipFile(ruby_jar).read(recipe_name))
        recipe["category"] = "building"
        temp_jar = mods_dir / "ruby-new.tmp"
        rewrite_jar(ruby_jar, temp_jar, {recipe_name: json.dumps(recipe).encode()})
        ruby_jar.unlink()
        temp_jar.rename(ruby_jar)
        report, out, err = run_sync(instance)
        assert report.generated == ["ferroloom_content"], (report, out, err)
        second_hmod_sha = __import__("hashlib").sha256(ruby_hmod.read_bytes()).hexdigest()
        assert second_hmod_sha != first_hmod_sha

        # Version change triggers regeneration even if the content bytes are the same.
        meta_name = "fabric.mod.json"
        meta = json.loads(zipfile.ZipFile(ruby_jar).read(meta_name))
        meta["version"] = "1.1.0"
        temp_jar = mods_dir / "ruby-new.tmp"
        rewrite_jar(ruby_jar, temp_jar, {meta_name: json.dumps(meta).encode()})
        ruby_jar.unlink()
        temp_jar.rename(ruby_jar)
        report, out, err = run_sync(instance)
        assert report.generated == ["ferroloom_content"], (report, out, err)
        with zipfile.ZipFile(ruby_hmod) as archive:
            manifest = archive.read("horizon-mod.toml").decode()
        assert 'version = "1.1.0"' in manifest, manifest

        # A Fabric version with leading zeros is normalized for Horizon's manifest.
        meta["version"] = "26.09.15-26.3-fabric"
        temp_jar = mods_dir / "ruby-new.tmp"
        rewrite_jar(ruby_jar, temp_jar, {meta_name: json.dumps(meta).encode()})
        ruby_jar.unlink()
        temp_jar.rename(ruby_jar)
        report, out, err = run_sync(instance)
        assert report.generated == ["ferroloom_content"], (report, out, err)
        with zipfile.ZipFile(ruby_hmod) as archive:
            manifest = archive.read("horizon-mod.toml").decode()
        assert 'version = "26.9.15-26.3-fabric"' in manifest, manifest

        # An intact artifact from older generation rules is revalidated and
        # regenerated on upgrade, even when the jar hash and hmod hash match.
        state = json.loads(state_file.read_text(encoding="utf-8"))
        assert state["mods"]["ferroloom_content"]["generator_version"] == GENERATION_VERSION
        working_jar = ruby_jar.read_bytes()
        state["mods"]["ferroloom_content"]["generator_version"] = (
            GENERATION_VERSION - 1
        )
        state_file.write_text(
            json.dumps(state, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        report, out, err = run_sync(instance)
        assert report.generated == ["ferroloom_content"], (report, out, err)
        state = json.loads(state_file.read_text(encoding="utf-8"))
        assert state["mods"]["ferroloom_content"]["generator_version"] == GENERATION_VERSION
        assert "mod.ferroloom_content:true" in enabled.read_text(encoding="utf-8")

        # If the current rules reject that stale artifact, it must not remain
        # enabled; once the jar is fixed, sync regenerates and enables it.
        state = json.loads(state_file.read_text(encoding="utf-8"))
        del state["mods"]["ferroloom_content"]["generator_version"]
        state_file.write_text(
            json.dumps(state, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        with zipfile.ZipFile(ruby_jar) as archive:
            loot_name = next(
                name
                for name in archive.namelist()
                if "/loot_table/" in name and name.endswith(".json")
            )
        bad_loot = json.dumps(
            {
                "type": "minecraft:block",
                "pools": [
                    {
                        "conditions": [{"condition": "minecraft:unknown_condition"}],
                        "entries": [
                            {"type": "minecraft:item", "name": "ferroloom_content:ruby"}
                        ],
                        "rolls": 1,
                    }
                ],
            }
        ).encode("utf-8")
        temp_jar = mods_dir / "ruby-new.tmp"
        rewrite_jar(ruby_jar, temp_jar, {loot_name: bad_loot})
        ruby_jar.unlink()
        temp_jar.rename(ruby_jar)
        report, out, err = run_sync(instance)
        assert any(item == "ferroloom_content" for item, _ in report.failed), report
        assert "unknown_condition" in err, err
        assert ruby_hmod.is_file()
        assert "mod.ferroloom_content" not in enabled.read_text(encoding="utf-8")
        ruby_jar.write_bytes(working_jar)
        report, out, err = run_sync(instance)
        assert report.generated == ["ferroloom_content"], (report, out, err)
        state = json.loads(state_file.read_text(encoding="utf-8"))
        assert state["mods"]["ferroloom_content"]["generator_version"] == GENERATION_VERSION
        assert "mod.ferroloom_content:true" in enabled.read_text(encoding="utf-8")

        # A refused replacement with the same mod id and a new filename must
        # keep the previous package/state/enable line instead of treating the
        # present mod id as removed during cleanup.
        old_hmod_bytes = ruby_hmod.read_bytes()
        old_state_bytes = state_file.read_bytes()
        old_enabled_text = enabled.read_text(encoding="utf-8")
        replacement = mods_dir / "ruby-replacement.jar"
        make_failing_same_id(replacement)
        ruby_jar.unlink()
        report, out, err = run_sync(instance)
        assert any(item == "ferroloom_content" for item, _ in report.failed), report
        assert report.removed == [], (report, out, err)
        assert "ENTRYPOINT_FAILED" in err or "missing.Entrypoint" in err, err
        assert ruby_hmod.read_bytes() == old_hmod_bytes
        assert state_file.read_bytes() == old_state_bytes
        assert enabled.read_text(encoding="utf-8") == old_enabled_text
        replacement.unlink()
        ruby_jar.write_bytes(working_jar)
        report, out, err = run_sync(instance)
        assert report.unchanged == ["ferroloom_content"], (report, out, err)
        assert "mod.ferroloom_content:true" in enabled.read_text(encoding="utf-8")

        # Removing the jar removes only its generated hmod and enable line.
        ruby_jar.unlink()
        report, out, err = run_sync(instance)
        assert report.removed == ["ferroloom_content"], (report, out, err)
        assert not ruby_hmod.exists()
        assert manual_hmod.read_bytes() == b"manual-mod"
        enabled_text = enabled.read_text(encoding="utf-8")
        assert "# keep this comment" in enabled_text
        assert "mod.manual:true" in enabled_text
        assert "mod.ferroloom_content" not in enabled_text
        state = json.loads(state_file.read_text(encoding="utf-8"))
        assert "ferroloom_content" not in state["mods"]

    print("Content sync test passed.")


if __name__ == "__main__":
    main()
