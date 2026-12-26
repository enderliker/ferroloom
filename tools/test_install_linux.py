#!/usr/bin/env python3
"""Tests for instance-local game classpath snapshots and installer failure handling."""

from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
import tempfile
from pathlib import Path

from install_game_classpath import install_game_classpath

TOOLS = Path(__file__).resolve().parent


def write_executable(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def test_install_game_classpath_snapshot() -> None:
    with tempfile.TemporaryDirectory(prefix="ferroloom-classpath-") as tmp_name:
        tmp = Path(tmp_name)
        build_real_api = tmp / "build" / "real-api-mod"
        modules = build_real_api / "fabric-api-modules"
        modules.mkdir(parents=True)
        adapter = build_real_api / "fabric-adapter.jar"
        module = modules / "fabric-test-module.jar"
        external = tmp / "build" / "external-minecraft.jar"
        adapter.write_bytes(b"adapter-v1")
        module.write_bytes(b"module-v1")
        external.write_bytes(b"external-minecraft")
        source = build_real_api / "game-classpath.txt"
        source.write_text(
            os.pathsep.join([str(external), str(adapter), str(module)]) + "\n",
            encoding="utf-8",
        )
        instance = tmp / "instance"
        instance.mkdir()

        target = install_game_classpath(
            instance,
            source_file=source,
            build_real_api_dir=build_real_api,
        )
        assert target == instance / "ferroloom" / "game-classpath.txt"
        entries = target.read_text(encoding="utf-8").strip().split(os.pathsep)
        assert entries[0] == str(external.resolve()), entries
        runtime = instance / "ferroloom" / "game-runtime"
        assert entries[1] == str(runtime / "fabric-adapter.jar"), entries
        assert entries[2] == str(runtime / "fabric-api-modules" / module.name), entries
        assert Path(entries[1]).read_bytes() == b"adapter-v1"
        assert Path(entries[2]).read_bytes() == b"module-v1"

        # Rebuilding the shared checkout must not change the instance snapshot.
        snapshot_text = target.read_text(encoding="utf-8")
        adapter.write_bytes(b"adapter-v2")
        module.write_bytes(b"module-v2")
        source.write_text(str(adapter) + "\n", encoding="utf-8")
        assert target.read_text(encoding="utf-8") == snapshot_text
        assert Path(entries[1]).read_bytes() == b"adapter-v1"
        assert Path(entries[2]).read_bytes() == b"module-v1"


FAKE_BUILD_REAL_API_MOD = """\
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GAME_CLASSPATH_FILE = ROOT / "build" / "real-api-mod" / "game-classpath.txt"


def main() -> None:
    real_api = ROOT / "build" / "real-api-mod"
    modules = real_api / "fabric-api-modules"
    modules.mkdir(parents=True, exist_ok=True)
    adapter = real_api / "fabric-adapter.jar"
    adapter.write_bytes(b"adapter-build-v1")
    module = modules / "fabric-test-module.jar"
    module.write_bytes(b"module-build-v1")
    external = ROOT / "build" / "external-minecraft.jar"
    external.parent.mkdir(parents=True, exist_ok=True)
    external.write_bytes(b"external-minecraft")
    GAME_CLASSPATH_FILE.write_text(
        os.pathsep.join([str(external), str(adapter), str(module)]) + "\\n",
        encoding="utf-8",
    )
    print(f"game classpath -> {GAME_CLASSPATH_FILE}")


if __name__ == "__main__":
    main()
"""

FAKE_SYNC = """\
#!/usr/bin/env python3
import os
import sys
from pathlib import Path

args = sys.argv[1:]
log = Path(os.environ["FAKE_SYNC_LOG"])
with log.open("a", encoding="utf-8") as handle:
    handle.write(" ".join(args) + "\\n")
if "--fail-on-error" in args and os.environ.get("FAKE_SYNC_FAIL") == "1":
    print("[ferroloom] ERROR: synthetic content sync failure", file=sys.stderr)
    raise SystemExit(1)
raise SystemExit(0)
"""

FAKE_INSTALL_DEV = """\
#!/usr/bin/env python3
import sys
from pathlib import Path

instance = Path(sys.argv[sys.argv.index("--instance-dir") + 1])
(instance / "fabric-mods").mkdir(parents=True, exist_ok=True)
print(f"bridge runtime -> {instance / 'ferroloom' / 'bridge'}")
"""

FAKE_HORIZON_LAUNCHER = """\
#!/usr/bin/env python3
import json
import os
import sys
from pathlib import Path

state_dir = Path(os.environ["FAKE_HORIZON_STATE"])
instances_file = state_dir / "instances.json"
launcher_home = Path(os.environ["HORIZON_LAUNCHER_HOME"])
args = sys.argv[1:]


def load():
    if not instances_file.is_file():
        return []
    return json.loads(instances_file.read_text(encoding="utf-8"))


def save(items):
    state_dir.mkdir(parents=True, exist_ok=True)
    instances_file.write_text(json.dumps(items), encoding="utf-8")


def find(name):
    for item in load():
        if item.get("id") == name or item.get("name") == name:
            return item
    raise SystemExit(1)


if not args:
    raise SystemExit(1)
if args[0] == "instance":
    sub = args[1]
    if sub == "list":
        print(json.dumps(load()))
        raise SystemExit(0)
    if sub == "create":
        name = args[2]
        home = state_dir / "instances" / name
        home.mkdir(parents=True, exist_ok=True)
        items = load()
        items.append(
            {
                "id": name,
                "name": name,
                "home": str(home),
                "version": "nightly-2026-12-25-0342a42",
            }
        )
        save(items)
        raise SystemExit(0)
    if sub == "version":
        name, version = args[2], args[3]
        items = load()
        for item in items:
            if item.get("id") == name or item.get("name") == name:
                item["version"] = version
                break
        save(items)
        raise SystemExit(0)
if args[0] == "native-build":
    name = args[args.index("--instance") + 1]
    items = load()
    item = find(name)
    version = "native-0342a42-test"
    version_dir = launcher_home / "versions" / version
    version_dir.mkdir(parents=True, exist_ok=True)
    (version_dir / "libmod_ferroloom.so").write_bytes(b"native-lib")
    record = {
        "mods": [{"id": "ferroloom", "version": "0.2.0"}],
        "libraries": [{"mod": "ferroloom", "file": "libmod_ferroloom.so"}],
    }
    (version_dir / "native-mods.json").write_text(json.dumps(record), encoding="utf-8")
    for candidate in items:
        if candidate.get("id") == name or candidate.get("name") == name:
            candidate["version"] = version
    save(items)
    print(f"{version} built and selected")
    raise SystemExit(0)
if args[0] == "play":
    (state_dir / "play.json").write_text(
        json.dumps(
            {
                "args": args,
                "classpath": os.environ.get("FERROLOOM_GAME_CLASSPATH", ""),
            }
        ),
        encoding="utf-8",
    )
    raise SystemExit(0)
if args[0] in ("install", "prepare"):
    raise SystemExit(0)
print(f"unexpected horizon-launcher arguments: {args}", file=sys.stderr)
raise SystemExit(1)
"""

FAKE_CARGO = """\
#!/usr/bin/env bash
set -euo pipefail
if [[ "${1:-}" != "horizon-mod" ]]; then
  exit 1
fi
case "${2:-}" in
  --help)
    exit 0
    ;;
  check)
    if [[ -n "${3:-}" && ! -f "$3" ]]; then
      echo "missing package: $3" >&2
      exit 1
    fi
    exit 0
    ;;
  build)
    mkdir -p target/horizon-mod
    printf 'native-hmod' > target/horizon-mod/ferroloom.hmod
    exit 0
    ;;
  *)
    exit 1
    ;;
esac
"""


def test_installer_snapshot_and_sync_failure() -> None:
    with tempfile.TemporaryDirectory(prefix="ferroloom-installer-") as tmp_name:
        tmp = Path(tmp_name)
        repo = tmp / "repo"
        tools = repo / "tools"
        tools.mkdir(parents=True)
        shutil.copy2(TOOLS / "install_linux.sh", tools / "install_linux.sh")
        shutil.copy2(TOOLS / "install_game_classpath.py", tools / "install_game_classpath.py")
        (tools / "build_real_api_mod.py").write_text(FAKE_BUILD_REAL_API_MOD, encoding="utf-8")
        (tools / "sync_content_mods.py").write_text(FAKE_SYNC, encoding="utf-8")
        (tools / "install_dev.py").write_text(FAKE_INSTALL_DEV, encoding="utf-8")
        for name in ("fetch_jvm_libs.py", "build_bridge.py", "build_example_mod.py"):
            (tools / name).write_text(
                "#!/usr/bin/env python3\nprint('ok')\n", encoding="utf-8"
            )
        (repo / "src").mkdir()
        (repo / "src" / "lib.rs").write_text("// test\n", encoding="utf-8")
        (repo / "horizon-mod.toml").write_text(
            'id = "ferroloom"\nname = "FerroLoom"\nversion = "0.2.0"\n',
            encoding="utf-8",
        )
        (repo / "Cargo.toml").write_text("[package]\nname = \"ferroloom\"\n", encoding="utf-8")
        (repo / "Cargo.lock").write_text("", encoding="utf-8")

        fake_bin = tmp / "bin"
        write_executable(fake_bin / "horizon-launcher", FAKE_HORIZON_LAUNCHER)
        write_executable(fake_bin / "cargo", FAKE_CARGO)
        for name in ("java", "javac", "jar"):
            write_executable(fake_bin / name, "#!/usr/bin/env bash\nexit 0\n")

        launcher_home = tmp / "launcher"
        tag_dir = launcher_home / "versions" / "nightly-2026-12-25-0342a42"
        resources = tag_dir / ".local" / "horizon-client" / "26.4.1"
        resources.mkdir(parents=True)
        (tag_dir / ".installed").write_text("", encoding="utf-8")
        (resources / "horizon-resources.json").write_text("{}", encoding="utf-8")

        state_dir = tmp / "horizon-state"
        state_dir.mkdir()
        sync_log = tmp / "sync.log"
        env = os.environ.copy()
        env["PATH"] = f"{fake_bin}{os.pathsep}{env['PATH']}"
        env["HORIZON_LAUNCHER_HOME"] = str(launcher_home)
        env["FAKE_HORIZON_STATE"] = str(state_dir)
        env["FAKE_SYNC_LOG"] = str(sync_log)

        script = repo / "tools" / "install_linux.sh"
        success = subprocess.run(
            [
                "bash",
                str(script),
                "--instance",
                "test-inst",
                "--world",
                "TestWorld",
                "--no-launch",
            ],
            cwd=repo,
            env=env,
            text=True,
            capture_output=True,
        )
        assert success.returncode == 0, (success.stdout, success.stderr)
        assert "--fail-on-error" in sync_log.read_text(encoding="utf-8")
        assert "Instalación completada sin abrir la ventana" in success.stdout, success.stdout

        instances = json.loads((state_dir / "instances.json").read_text(encoding="utf-8"))
        instance_home = Path(
            next(item["home"] for item in instances if item["id"] == "test-inst")
        )
        instance_classpath = instance_home / "ferroloom" / "game-classpath.txt"
        export_lines = [
            line
            for line in success.stdout.splitlines()
            if "export FERROLOOM_GAME_CLASSPATH" in line
        ]
        assert len(export_lines) == 1, success.stdout
        assert str(instance_classpath) in export_lines[0], export_lines[0]
        entries = instance_classpath.read_text(encoding="utf-8").strip().split(os.pathsep)
        runtime = instance_home / "ferroloom" / "game-runtime"
        assert entries[1] == str(runtime / "fabric-adapter.jar"), entries
        assert entries[2] == str(runtime / "fabric-api-modules" / "fabric-test-module.jar"), entries
        assert Path(entries[1]).read_bytes() == b"adapter-build-v1"
        assert Path(entries[2]).read_bytes() == b"module-build-v1"

        # A later checkout rebuild replaces build/ files, not the instance snapshot.
        real_api = repo / "build" / "real-api-mod"
        (real_api / "fabric-adapter.jar").write_bytes(b"adapter-build-v2")
        (real_api / "fabric-api-modules" / "fabric-test-module.jar").write_bytes(
            b"module-build-v2"
        )
        (real_api / "game-classpath.txt").write_text(
            str(real_api / "fabric-adapter.jar") + "\n", encoding="utf-8"
        )
        assert Path(entries[1]).read_bytes() == b"adapter-build-v1"
        assert Path(entries[2]).read_bytes() == b"module-build-v1"

        # A failing sync aborts the installer instead of reporting success.
        sync_log.write_text("", encoding="utf-8")
        failing_env = env.copy()
        failing_env["FAKE_SYNC_FAIL"] = "1"
        failure = subprocess.run(
            [
                "bash",
                str(script),
                "--instance",
                "fail-inst",
                "--world",
                "FailWorld",
                "--no-launch",
            ],
            cwd=repo,
            env=failing_env,
            text=True,
            capture_output=True,
        )
        assert failure.returncode != 0, (failure.stdout, failure.stderr)
        assert "sincronización de contenido falló" in failure.stderr, failure.stderr
        assert "Instalación completada" not in failure.stdout, failure.stdout
        assert "--fail-on-error" in sync_log.read_text(encoding="utf-8")
        instances = json.loads((state_dir / "instances.json").read_text(encoding="utf-8"))
        failed = next(item for item in instances if item["id"] == "fail-inst")
        assert failed["version"] == "nightly-2026-12-25-0342a42", failed
        failed_home = Path(failed["home"])
        assert not (failed_home / "ferroloom" / "game-classpath.txt").exists()


def main() -> None:
    tests = [
        test_install_game_classpath_snapshot,
        test_installer_snapshot_and_sync_failure,
    ]
    for test in tests:
        test()
        print(f"PASS {test.__name__}")
    print("Installer snapshot and failure tests passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
