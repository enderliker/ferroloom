#!/usr/bin/env python3
"""Run the Python test scripts that do not need a local Minecraft installation.

CI cannot download or use Minecraft. Every tools/test_*.py must be declared below as
either runnable without Minecraft or skipped with the exact reason, so a new test
cannot be silently left out or reported as passing without running.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / "tools"

RUNNABLE = {
    "test_bridge.py": (
        "usa el bridge Java, Fabric Loader y los jars de runtime/; no carga clases de Minecraft"
    ),
    "test_fetch_jvm_libs.py": (
        "prueba reintentos y backoff del descargador con un servidor HTTP local; no usa red externa"
    ),
    "test_install_linux.py": (
        "prueba el classpath propio de la instancia y el instalador con comandos simulados; no usa Minecraft"
    ),
    "test_loot_tables.py": (
        "prueba la normalización de loot tables legacy y el rechazo de condiciones/funciones no soportadas; no usa Minecraft"
    ),
    "test_sync_content_failures.py": (
        "prueba fallos de preparación, desactivación de paquetes obsoletos y --fail-on-error sin Minecraft"
    ),
}

SKIPPED = {
    "test_access_widener.py": (
        "compila y ejecuta el adaptador de access wideners contra clases locales de Minecraft 26.4.1"
    ),
    "test_block_variants.py": (
        "compila y ejecuta el fixture de variantes contra clases locales de Minecraft 26.4.1"
    ),
    "test_content_generation.py": (
        "compila el mod de contenido contra clases locales de Minecraft 26.4.1 y Fabric API real"
    ),
    "test_command_context.py": (
        "compila el fixture de contexto de comandos y ejecuta el bridge con clases locales de Minecraft 26.4.1"
    ),
    "test_item_use.py": (
        "compila el fixture de Item.use y ejecuta el bridge con clases locales de Minecraft 26.4.1"
    ),
    "test_mod_analysis.py": (
        "compila fixtures de análisis contra clases locales de Minecraft 26.4.1 y Fabric API"
    ),
    "test_omitted_references.py": (
        "llama a prepare_generator()/build_real_api_mod, que requieren Minecraft 26.4.1 local"
    ),
    "test_real_api.py": (
        "compila y ejecuta el adaptador de APIs reales contra clases locales de Minecraft 26.4.1"
    ),
    "test_registry_registration.py": (
        "compila y ejecuta el fixture contra clases locales de Minecraft 26.4.1 vía prepare_generator()"
    ),
    "test_resource_loader.py": (
        "usa prepare_generator() y ejecuta el bridge con clases locales de Minecraft 26.4.1"
    ),
    "test_sounds_custom_tab.py": (
        "compila y ejecuta el fixture contra clases locales de Minecraft 26.4.1"
    ),
    "test_sync_content_mods.py": (
        "usa build_content_mod(), que compila contra clases locales de Minecraft 26.4.1"
    ),
    "test_vanilla_block_item.py": (
        "compila y ejecuta el fixture contra clases locales de Minecraft 26.4.1"
    ),
}


def _summary(lines: list[str]) -> None:
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a", encoding="utf-8") as handle:
            handle.write("\n".join(lines) + "\n")


def main() -> int:
    discovered = sorted(path.name for path in TOOLS.glob("test_*.py"))
    declared = set(RUNNABLE) | set(SKIPPED)
    unknown = sorted(set(discovered) - declared)
    stale = sorted(declared - set(discovered))
    if unknown or stale:
        if unknown:
            print(
                "error: clasifica estos tests nuevos en tools/ci_python_tests.py: "
                + ", ".join(unknown),
                file=sys.stderr,
            )
        if stale:
            print(
                "error: entradas obsoletas en tools/ci_python_tests.py: "
                + ", ".join(stale),
                file=sys.stderr,
            )
        return 1

    skipped_lines = [
        f"- `tools/{name}`: {SKIPPED[name]}" for name in sorted(SKIPPED)
    ]
    print("Tests Python que SÍ se ejecutan en CI (no necesitan Minecraft):")
    for name in sorted(RUNNABLE):
        print(f"  - tools/{name}: {RUNNABLE[name]}")
    print()
    print("Tests Python OMITIDOS en CI (requieren Minecraft 26.4.1 local):")
    print("No se ejecutan ni se marcan como aprobados.")
    print("\n".join(skipped_lines))
    print()

    failed: list[str] = []
    for name in sorted(RUNNABLE):
        script = TOOLS / name
        print(f"=== python3 tools/{name}", flush=True)
        result = subprocess.run([sys.executable, str(script)], cwd=ROOT)
        if result.returncode != 0:
            failed.append(name)
            print(f"FAIL tools/{name} (código {result.returncode})", flush=True)
        else:
            print(f"PASS tools/{name}", flush=True)

    lines = [
        "## Pruebas Python en CI",
        "",
        "Ejecutadas sin Minecraft:",
        *[f"- `tools/{name}`" for name in sorted(RUNNABLE)],
        "",
        "Omitidas porque requieren Minecraft 26.4.1 local (no se ejecutan ni se marcan como aprobadas):",
        *skipped_lines,
        "",
        f"Resultado: {'fallo' if failed else 'correcto'}",
    ]
    _summary(lines)

    if failed:
        print("Tests Python fallidos: " + ", ".join(failed), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
