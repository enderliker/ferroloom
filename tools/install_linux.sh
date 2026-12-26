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
HORIZON_TAG="nightly-2026-12-20-c666da0"
INSTANCE="ferroloom"
WORLD=""
MODS_DIR=""
HEADLESS=0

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
  -h, --help          Muestra esta ayuda.

Requisitos: Linux, horizon-launcher con la versión nightly-2026-12-20-c666da0
instalada, JDK 25, Python 3.10+, Rust/cargo con cargo-horizon-mod del pin y una
instalación local de Minecraft 26.3 (PrismLauncher por defecto, o las variables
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
  || die "falta el subcomando cargo-horizon-mod del pin c666da0 (ver README.md)"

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

if ! horizon-launcher versions --installed | grep -Fq "$HORIZON_TAG"; then
  echo "==> Instalando Horizon $HORIZON_TAG"
  horizon-launcher install "$HORIZON_TAG" \
    || die "no se pudo instalar Horizon $HORIZON_TAG; instálala con 'horizon-launcher install $HORIZON_TAG'"
fi

RESOURCES_MANIFEST="$(launcher_data_dir)/versions/$HORIZON_TAG/.local/horizon-client/26.3/horizon-resources.json"
if [[ -f "$RESOURCES_MANIFEST" ]]; then
  echo "==> Recursos de Horizon $HORIZON_TAG ya preparados"
else
  echo "==> Preparando recursos de Horizon $HORIZON_TAG (Minecraft 26.3)"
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
python3 "$ROOT/tools/sync_content_mods.py" --instance-dir "$GAME_DIR"

echo "==> Validando y compilando el mod nativo (carpeta plana)"
STAGE="$ROOT/build/native-project"
rm -rf "$STAGE"
mkdir -p "$STAGE"
cp -a "$ROOT/horizon-mod.toml" "$ROOT/Cargo.toml" "$ROOT/Cargo.lock" "$ROOT/src" "$STAGE/"
if [[ -d "$ROOT/.horizon" ]]; then
  cp -a "$ROOT/.horizon" "$STAGE/"
fi
(cd "$STAGE" && cargo horizon-mod check)

BUILD_LOG="$ROOT/build/native-build.log"
horizon-launcher native-build "$STAGE" \
  --instance "$INSTANCE" \
  --version "$HORIZON_TAG" \
  --trust-native-code --verbose 2>&1 | tee "$BUILD_LOG"

NATIVE_TAG="$(sed -n 's/^\(native-[^ ]*\) built and selected.*/\1/p' "$BUILD_LOG" | tail -n 1)"
if [[ -z "$NATIVE_TAG" ]]; then
  NATIVE_TAG="$(find "$(launcher_data_dir)/versions" -maxdepth 1 -type d \
    -name 'native-c666da0-*' -printf '%f\n' 2>/dev/null | sort | tail -n 1 || true)"
fi

if (( HEADLESS )); then
  [[ -n "$NATIVE_TAG" ]] || die "no se encontró la versión nativa compilada en $(launcher_data_dir)/versions"
  CLIENT="$(launcher_data_dir)/versions/$NATIVE_TAG/horizon-client"
  [[ -x "$CLIENT" ]] || die "no se encontró el cliente nativo: $CLIENT"

  RESOURCES="$(launcher_data_dir)/versions/$HORIZON_TAG/.local/horizon-client/26.3"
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

echo "==> Iniciando Horizon con la instancia '$INSTANCE'"
PLAY_ARGS=(play --instance "$INSTANCE")
if [[ -n "$WORLD" ]]; then
  PLAY_ARGS+=(--world "$WORLD")
fi
exec horizon-launcher "${PLAY_ARGS[@]}"
