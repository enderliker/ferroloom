#!/usr/bin/env bash
# FerroLoom 0.2.0: install into a new Horizon instance on Linux and launch it.
#
# Crea una instancia NUEVA (no modifica instancias ni mundos existentes), compila el
# bridge y el mod nativo, instala el runtime Java y el mod de ejemplo, sincroniza el
# contenido de los mods Fabric opcionales y arranca Horizon.
#
# Uso: ./tools/install_linux.sh [--instance NOMBRE] [--world MUNDO]
#                               [--mods-dir CARPETA] [--headless]
set -euo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
HORIZON_TAG="nightly-2026-12-25-0342a42"
MINECRAFT_VERSION="26.4.1"
INSTANCE="ferroloom"
WORLD=""
MODS_DIR=""
HEADLESS=0
NO_LAUNCH=0

usage() {
  cat <<'EOF'
Uso: ./tools/install_linux.sh [opciones]

Instala FerroLoom 0.2.0 en una instancia nueva de Horizon y la arranca.

Opciones:
  --instance NOMBRE   Nombre de la instancia nueva (por defecto: ferroloom).
                      Se aborta si ya existe una instancia con ese nombre o id.
  --world MUNDO       Abre o crea este mundo al arrancar.
  --mods-dir CARPETA  Copia los .jar de esa carpeta a fabric-mods/ antes de
                      sincronizar su contenido a horizon-mods/.
  --headless          Prueba sin ventana: ejecuta horizon-client --headless con
                      el mundo indicado (o FerroLoomTest) y comprueba en
                      logs/latest.log que el bridge llegó a listo.
  --no-launch         Instala y verifica todo, pero no abre la ventana; imprime
                      el comando para arrancar la instancia después.
  -h, --help          Muestra esta ayuda.

Requisitos: Linux, horizon-launcher con la versión nightly-2026-12-25-0342a42
instalada, JDK 25, Python 3.10+, Rust/cargo con cargo-horizon-mod del pin y una
instalación local de Minecraft 26.4.1 (PrismLauncher por defecto, o las variables
FERROLOOM_MINECRAFT_* de tools/build_real_api_mod.py).

Recuerda: ni FerroLoom ni los mods corren en sandbox; se ejecutan con tus permisos.
EOF
}

die() {
  echo "error: $*" >&2
  exit 1
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --instance)
      [[ $# -ge 2 ]] || die "--instance necesita un valor"
      INSTANCE="$2"
      shift 2
      ;;
    --world)
      [[ $# -ge 2 ]] || die "--world necesita un valor"
      WORLD="$2"
      shift 2
      ;;
    --mods-dir)
      [[ $# -ge 2 ]] || die "--mods-dir necesita un valor"
      MODS_DIR="$2"
      shift 2
      ;;
    --headless)
      HEADLESS=1
      shift
      ;;
    --no-launch)
      NO_LAUNCH=1
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      die "opción desconocida: $1 (usa --help)"
      ;;
  esac
done

[[ -n "$INSTANCE" ]] || die "--instance no puede estar vacío"
if [[ -n "$MODS_DIR" && "$MODS_DIR" != /* ]]; then
  MODS_DIR="$PWD/$MODS_DIR"
fi

for tool in horizon-launcher python3 java javac jar cargo; do
  command -v "$tool" >/dev/null 2>&1 || die "falta la herramienta requerida: $tool"
done
cargo horizon-mod --help >/dev/null 2>&1 \
  || die "falta el subcomando cargo-horizon-mod del pin 0342a42 (ver README.md)"

cd "$ROOT"

instance_exists() {
  horizon-launcher instance list --json | python3 -c '
import json, sys
name = sys.argv[1]
items = json.load(sys.stdin)
sys.exit(0 if any(i.get("id") == name or i.get("name") == name for i in items) else 1)
' "$INSTANCE"
}

instance_home() {
  horizon-launcher instance list --json | python3 -c '
import json, sys
name = sys.argv[1]
items = json.load(sys.stdin)
for item in items:
    if item.get("id") == name or item.get("name") == name:
        print(item["home"])
        break
else:
    sys.exit(1)
' "$INSTANCE"
}

instance_version() {
  horizon-launcher instance list --json | python3 -c '
import json, sys
name = sys.argv[1]
items = json.load(sys.stdin)
for item in items:
    if item.get("id") == name or item.get("name") == name:
        print(item.get("version") or "")
        break
else:
    sys.exit(1)
' "$INSTANCE"
}

launcher_data_dir() {
  if [[ -n "${HORIZON_LAUNCHER_HOME:-}" ]]; then
    printf '%s\n' "$HORIZON_LAUNCHER_HOME"
    return
  fi
  local location="${XDG_CONFIG_HOME:-$HOME/.config}/horizon-launcher-location/location.json"
  if [[ -f "$location" ]]; then
    python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["roots"]["launcher"])' "$location"
    return
  fi
  printf '%s\n' "${XDG_DATA_HOME:-$HOME/.local/share}/horizon-launcher"
}

if instance_exists; then
  die "la instancia '$INSTANCE' ya existe; no se toca. Elige otro nombre con --instance."
fi

# No usar `horizon-launcher versions --installed`: ese comando ejecuta
# reuse_prepared_everywhere()/refill_own_store() y puede descargar de Mojang otra
# versión instalada (p. ej. 26.4.1); además, canalizarlo a `grep -q` cierra stdout
# antes de tiempo y el launcher entra en pánico con "Broken pipe". El launcher
# considera instalada una versión cuando existe versions/<tag>/.installed.
LAUNCHER_DATA="$(launcher_data_dir)"
if [[ -f "$LAUNCHER_DATA/versions/$HORIZON_TAG/.installed" ]]; then
  echo "==> Horizon $HORIZON_TAG ya está instalada"
else
  echo "==> Instalando Horizon $HORIZON_TAG"
  horizon-launcher install "$HORIZON_TAG" \
    || die "no se pudo instalar Horizon $HORIZON_TAG; instálala con 'horizon-launcher install $HORIZON_TAG'"
fi

RESOURCES_MANIFEST="$LAUNCHER_DATA/versions/$HORIZON_TAG/.local/horizon-client/$MINECRAFT_VERSION/horizon-resources.json"
if [[ -f "$RESOURCES_MANIFEST" ]]; then
  echo "==> Recursos de Horizon $HORIZON_TAG ya preparados"
else
  echo "==> Aviso: los recursos de Minecraft $MINECRAFT_VERSION para $HORIZON_TAG no están preparados."
  echo "    horizon-launcher prepare puede leer tu instalación local de Minecraft $MINECRAFT_VERSION"
  echo "    y, si no la encuentra o le faltan archivos, descargar de Mojang el jar de servidor"
  echo "    y/o archivos de Minecraft $MINECRAFT_VERSION. Se prepararán ahora los recursos:"
  if [[ -n "${FERROLOOM_MINECRAFT_DIR:-}" ]]; then
    horizon-launcher prepare --version "$HORIZON_TAG" --minecraft "$FERROLOOM_MINECRAFT_DIR"
  else
    horizon-launcher prepare --version "$HORIZON_TAG"
  fi
fi

echo "==> Creando instancia nueva '$INSTANCE' fijada a $HORIZON_TAG"
horizon-launcher instance create "$INSTANCE"
horizon-launcher instance version "$INSTANCE" "$HORIZON_TAG"
GAME_DIR="$(instance_home)" || die "no se encontró el directorio de juego de '$INSTANCE'"

echo "==> Descargando/verificando dependencias Java y compilando el bridge"
python3 "$ROOT/tools/fetch_jvm_libs.py"
python3 "$ROOT/tools/build_bridge.py"
python3 "$ROOT/tools/build_example_mod.py"
python3 "$ROOT/tools/build_real_api_mod.py"

GAME_CLASSPATH_FILE="$ROOT/build/real-api-mod/game-classpath.txt"
[[ -s "$GAME_CLASSPATH_FILE" ]] || die "no se generó $GAME_CLASSPATH_FILE"
export FERROLOOM_GAME_CLASSPATH="$(<"$GAME_CLASSPATH_FILE")"

echo "==> Instalando runtime Java y mod de ejemplo en $GAME_DIR"
python3 "$ROOT/tools/install_dev.py" --instance-dir "$GAME_DIR"

if [[ -n "$MODS_DIR" ]]; then
  [[ -d "$MODS_DIR" ]] || die "la carpeta de mods no existe: $MODS_DIR"
  shopt -s nullglob
  mod_jars=("$MODS_DIR"/*.jar)
  shopt -u nullglob
  if [[ ${#mod_jars[@]} -eq 0 ]]; then
    echo "aviso: no hay ningún .jar en $MODS_DIR" >&2
  else
    for jar_file in "${mod_jars[@]}"; do
      cp -f "$jar_file" "$GAME_DIR/fabric-mods/"
    done
  fi
fi

echo "==> Sincronizando contenido de mods Fabric a horizon-mods/"
if ! python3 "$ROOT/tools/sync_content_mods.py" --instance-dir "$GAME_DIR" --fail-on-error; then
  die "la sincronización de contenido falló; revisa los errores anteriores y corrige o retira el mod que falla antes de completar la instalación"
fi

echo "==> Guardando el classpath de juego propio de la instancia"
python3 "$ROOT/tools/install_game_classpath.py" \
  --instance-dir "$GAME_DIR" --source "$GAME_CLASSPATH_FILE"
INSTANCE_GAME_CLASSPATH_FILE="$GAME_DIR/ferroloom/game-classpath.txt"
[[ -s "$INSTANCE_GAME_CLASSPATH_FILE" ]] \
  || die "no se generó el classpath de juego de la instancia: $INSTANCE_GAME_CLASSPATH_FILE"
export FERROLOOM_GAME_CLASSPATH="$(<"$INSTANCE_GAME_CLASSPATH_FILE")"

echo "==> Empaquetando e instalando el mod nativo en la instancia"
STAGE="$ROOT/build/native-project"
rm -rf "$STAGE"
mkdir -p "$STAGE"
cp -a "$ROOT/horizon-mod.toml" "$ROOT/Cargo.toml" "$ROOT/Cargo.lock" "$ROOT/src" "$STAGE/"
if [[ -d "$ROOT/.horizon" ]]; then
  cp -a "$ROOT/.horizon" "$STAGE/"
fi
(cd "$STAGE" && cargo horizon-mod check)
(cd "$STAGE" && cargo horizon-mod build)
NATIVE_HMOD="$STAGE/target/horizon-mod/ferroloom.hmod"
[[ -f "$NATIVE_HMOD" ]] || die "no se generó el paquete del mod nativo: $NATIVE_HMOD"
(cd "$STAGE" && cargo horizon-mod check "$NATIVE_HMOD")

# El launcher solo elige la versión nativa si el mod está instalado en
# <instancia>/horizon-native-mods/ y activado en <instancia>/horizon-mods.txt.
# Si se pasa solo la carpeta a native-build, la compilación se crea pero la
# instancia queda sin mod nativo activo y "play" vuelve a la versión base.
mkdir -p "$GAME_DIR/horizon-native-mods"
cp -f "$NATIVE_HMOD" "$GAME_DIR/horizon-native-mods/ferroloom.hmod"
python3 - "$GAME_DIR/horizon-mods.txt" <<'PY_ENABLE'
import sys
from pathlib import Path

path = Path(sys.argv[1])
lines = path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
out = []
found = False
for line in lines:
    key, sep, value = line.partition(":")
    if sep and key.strip() == "mod.ferroloom":
        if not found:
            out.append("mod.ferroloom:true")
            found = True
        continue
    out.append(line)
if not found:
    out.append("mod.ferroloom:true")
path.parent.mkdir(parents=True, exist_ok=True)
path.write_text("\n".join(out) + "\n", encoding="utf-8")
PY_ENABLE

echo "==> Compilando el mod nativo instalado y seleccionando la versión nativa"
BUILD_LOG="$ROOT/build/native-build.log"
horizon-launcher native-build \
  --instance "$INSTANCE" \
  --version "$HORIZON_TAG" \
  --trust-native-code --verbose 2>&1 | tee "$BUILD_LOG"

check_native_active() {
  local launcher_home error
  launcher_home="$(launcher_data_dir)"
  if ! error="$(python3 - "$INSTANCE" "$GAME_DIR" "$launcher_home" "$ROOT/horizon-mod.toml" <<'PY_ACTIVE'
import json
import re
import subprocess
import sys
from pathlib import Path

instance, game_dir, launcher_home, manifest_path = sys.argv[1:5]
home = Path(game_dir)
hmod = home / "horizon-native-mods" / "ferroloom.hmod"
if not hmod.is_file():
    print(f"falta el paquete {hmod}")
    raise SystemExit(1)

mods_txt = home / "horizon-mods.txt"
if not mods_txt.is_file():
    print(f"falta {mods_txt}")
    raise SystemExit(1)
enabled = any(
    key.strip() == "mod.ferroloom" and value.strip() == "true"
    for line in mods_txt.read_text(encoding="utf-8").splitlines()
    for key, sep, value in [line.partition(":")]
    if sep
)
if not enabled:
    print(f"mod.ferroloom no está activado en {mods_txt}")
    raise SystemExit(1)

manifest = Path(manifest_path).read_text(encoding="utf-8")
match = re.search(r'^version\s*=\s*"([^"]+)"', manifest, re.MULTILINE)
expected_version = match.group(1) if match else None

try:
    instances = json.loads(
        subprocess.check_output(["horizon-launcher", "instance", "list", "--json"], text=True)
    )
except Exception as exc:
    print(f"no se pudo leer la lista de instancias: {exc}")
    raise SystemExit(1)
version = next(
    (
        item.get("version") or ""
        for item in instances
        if item.get("id") == instance or item.get("name") == instance
    ),
    "",
)
if not version.startswith("native-"):
    print(f"la instancia '{instance}' usa la versión '{version}', no una compilación nativa")
    raise SystemExit(1)

version_dir = Path(launcher_home) / "versions" / version
record_path = version_dir / "native-mods.json"
if not record_path.is_file():
    print(f"falta {record_path}")
    raise SystemExit(1)
try:
    record = json.loads(record_path.read_text(encoding="utf-8"))
except Exception as exc:
    print(f"native-mods.json inválido en {version_dir}: {exc}")
    raise SystemExit(1)
entries = [m for m in record.get("mods", []) if m.get("id") == "ferroloom"]
if not entries:
    print(f"la compilación {version} no incluye el mod ferroloom")
    raise SystemExit(1)
if expected_version and entries[0].get("version") != expected_version:
    print(
        f"la compilación {version} tiene ferroloom {entries[0].get('version')!r}, "
        f"se esperaba {expected_version!r}"
    )
    raise SystemExit(1)
libraries = [
    lib for lib in record.get("libraries", []) if lib.get("mod") == "ferroloom"
]
if not libraries or not any(
    (version_dir / str(lib.get("file", ""))).is_file() for lib in libraries
):
    print(f"la compilación {version} no contiene la librería nativa de ferroloom")
    raise SystemExit(1)
PY_ACTIVE
  )"; then
    die "el mod nativo ferroloom no ha quedado activo en la instancia '$INSTANCE': $error"
  fi
}

check_native_active
NATIVE_TAG="$(instance_version)"
[[ -n "$NATIVE_TAG" ]] || die "no se encontró la versión activa de la instancia '$INSTANCE'"

if (( HEADLESS )); then
  [[ "$NATIVE_TAG" == native-0342a42-* ]] || die "la instancia no usa una versión nativa: $NATIVE_TAG"
  CLIENT="$(launcher_data_dir)/versions/$NATIVE_TAG/horizon-client"
  [[ -x "$CLIENT" ]] || die "no se encontró el cliente nativo: $CLIENT"

  RESOURCES="$(launcher_data_dir)/versions/$HORIZON_TAG/.local/horizon-client/$MINECRAFT_VERSION"
  if [[ ! -d "$RESOURCES" ]]; then
    RESOURCES="$(find "$(launcher_data_dir)/versions/$HORIZON_TAG/.local/horizon-client" \
      -mindepth 1 -maxdepth 1 -type d 2>/dev/null | head -n 1 || true)"
  fi
  [[ -d "$RESOURCES" ]] || die "no se encontraron los recursos preparados de $HORIZON_TAG"

  # horizon-client standalone rechaza rutas --resources dentro del directorio del
  # launcher si no tienen lease de ejecución. En la prueba headless usamos una copia
  # externa (hardlinks si el sistema de archivos lo permite) para no tocar run-leases.
  LAUNCHER_DATA="$(launcher_data_dir)"
  case "$RESOURCES" in
    "$LAUNCHER_DATA"/*)
      HEADLESS_RESOURCES="$ROOT/build/headless-resources"
      rm -rf "$HEADLESS_RESOURCES"
      cp -al "$RESOURCES" "$HEADLESS_RESOURCES" 2>/dev/null \
        || cp -a "$RESOURCES" "$HEADLESS_RESOURCES"
      RESOURCES="$HEADLESS_RESOURCES"
      ;;
  esac

  WORLD="${WORLD:-FerroLoomTest}"
  echo "==> Arrancando prueba headless (mundo nuevo '$WORLD')"
  set +e
  HORIZON_NO_AUDIO=1 "$CLIENT" \
    --resources "$RESOURCES" \
    --home "$GAME_DIR" --game-dir "$GAME_DIR" \
    --headless --world "$WORLD" --test-terrain \
    --frames "${FERROLOOM_HEADLESS_FRAMES:-900}" \
    --timeout-seconds "${FERROLOOM_HEADLESS_TIMEOUT:-25}"
  status=$?
  set -e
  LOG_FILE="$GAME_DIR/logs/latest.log"
  if [[ -f "$LOG_FILE" ]] && grep -q '\[ferroloom\] bridge ready' "$LOG_FILE"; then
    echo "FerroLoom instalado y verificado en $GAME_DIR"
    echo "Log: $LOG_FILE"
    exit 0
  fi
  die "el arranque headless no llegó a 'bridge ready' (código $status); revisa $LOG_FILE"
fi

PLAY_ARGS=(play --instance "$INSTANCE")
if [[ -n "$WORLD" ]]; then
  PLAY_ARGS+=(--world "$WORLD")
fi
if (( NO_LAUNCH )); then
  echo "==> Instalación completada sin abrir la ventana: $GAME_DIR"
  echo "    Para probar con ventana (el classpath pertenece a esta instancia):"
  printf '      export FERROLOOM_GAME_CLASSPATH="$(cat %q)"\n' "$INSTANCE_GAME_CLASSPATH_FILE"
  printf '      horizon-launcher'
  printf ' %q' "${PLAY_ARGS[@]}"
  printf '\n'
  exit 0
fi

echo "==> Iniciando Horizon con la instancia '$INSTANCE'"
exec horizon-launcher "${PLAY_ARGS[@]}"
