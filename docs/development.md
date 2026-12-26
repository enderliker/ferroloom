# Desarrollo de FerroLoom

Guía para compilar, probar e instalar FerroLoom desde el código fuente. Para usar
FerroLoom con mods Fabric, consulta el [`README.md`](../README.md).

## Requisitos de desarrollo

Probado en Linux x86_64 con:

- **Rust/rustup** y el toolchain fijado por el SDK, `1.99.1`:
  ```sh
  rustup toolchain install 1.99.1 --profile minimal
  ```
- **`cargo-horizon-mod`** del commit de Horizon fijado en `horizon-mod.toml`
  (`0342a42bd8279d6d5ba4b06ef6f3271b797f5667`):
  ```sh
  cargo install --locked --git https://github.com/horizon-rust/horizon \
    --rev 0342a42bd8279d6d5ba4b06ef6f3271b797f5667 cargo-horizon-mod
  ```
- **JDK 25**: `java`, `javac` y `jar` en `PATH` o `JAVA_HOME` (probado con Temurin
  25.0.5.1). Se puede forzar un ejecutable concreto con `FERROLOOM_JAVA=/ruta/a/java`.
- **Python 3.10+** (solo biblioteca estándar).
- **Git**.
- **Horizon launcher** (`horizon-launcher` en `PATH`) con la versión
  `nightly-2026-12-25-0342a42` (Minecraft 26.4.1) instalada para la prueba en juego.
- **Minecraft 26.4.1 local** para compilar el adaptador de APIs reales: por defecto se
  busca la instalación de PrismLauncher (`~/.local/share/PrismLauncher`); se puede
  indicar otra con `FERROLOOM_MINECRAFT_VERSION_JSON`,
  `FERROLOOM_MINECRAFT_LIBRARIES`, `FERROLOOM_MINECRAFT_JAR` o
  `FERROLOOM_MINECRAFT_CLASSPATH` (ver `tools/build_real_api_mod.py`).
- **Red** la primera vez: `cargo horizon-mod check` descarga y verifica el SDK en
  `.horizon/sdk/` (ignorado por git), `tools/fetch_jvm_libs.py` descarga los jars Java
  con SHA-256 fijado en `runtime/` (ignorado por git) y Cargo descarga las dependencias
  del SDK.

## Compilar y probar sin abrir el juego

Desde la raíz de un clon limpio:

```sh
git clone <url-del-repo> ferroloom
cd ferroloom

# 1. Descargar/verificar el SDK fijado y comprobar el manifiesto y el uso de la API.
#    Esto crea .horizon/sdk/ (ignorado por git).
cargo horizon-mod check

# 2. Descargar los jars Java fijados (Fabric Loader, Fabric API, ASM, SLF4J, Gson,
#    Log4j2) a runtime/.
python3 tools/fetch_jvm_libs.py

# 3. Compilar el bridge Java, el adaptador de APIs reales y el mod Fabric de ejemplo.
python3 tools/build_bridge.py
python3 tools/build_example_mod.py
python3 tools/build_real_api_mod.py

# 4. Pruebas automáticas.
python3 tools/test_bridge.py
python3 tools/test_block_variants.py
python3 tools/test_loot_tables.py
python3 tools/test_real_api.py
python3 tools/test_command_context.py
python3 tools/test_item_use.py
python3 tools/test_access_widener.py
python3 tools/test_content_generation.py
python3 tools/test_sync_content_mods.py
python3 tools/test_sync_content_failures.py
python3 tools/test_install_linux.py
python3 tools/test_fetch_jvm_libs.py
python3 tools/test_omitted_references.py
python3 tools/test_registry_registration.py
python3 tools/test_mod_analysis.py
python3 tools/test_resource_loader.py
python3 tools/test_vanilla_block_item.py
python3 tools/test_sounds_custom_tab.py
cargo test
cargo fmt -- --check
cargo clippy --all-targets -- -D warnings

# 5. Construir y verificar el paquete nativo .hmod.
cargo horizon-mod build
cargo horizon-mod check target/horizon-mod/ferroloom.hmod
```

Resultados esperados:

- `tools/test_bridge.py`: `All 8 bridge tests passed.`
- `tools/test_block_variants.py`: `Block variants content test passed.`
- `tools/test_loot_tables.py`: `Loot table compatibility test passed.`
- `tools/test_real_api.py`: `Real API command bridge test passed.`
- `tools/test_command_context.py`: `Command context bridge test passed.` (contexto de
  jugador, `minecraft:play_time`, niveles 0/4, comando restringido con `requires()`,
  dos jugadores, `player.getId()` no soportado y handle retenido rechazado tras
  terminar su invocación; sin jugador el mod recibe el error estándar).
- `tools/test_item_use.py`: `Java item-use bridge test passed.` (ejecuta `Item.use` real,
  ítems sin override no anunciados, `UNSUPPORTED_CONTEXT` sin tumbar el bridge y acciones
  `give_item`/`remove_item`/`place_block`/`cooldown`).
- `tools/test_access_widener.py`: `Access widener/class tweaker bridge test passed.`
- `tools/test_content_generation.py`: `Content generation test passed.`
- `tools/test_sync_content_mods.py`: `Content sync test passed.`
- `tools/test_sync_content_failures.py`: `Sync failure-path tests passed.`
- `tools/test_install_linux.py`: `Installer snapshot and failure tests passed.`
- `tools/test_fetch_jvm_libs.py`: `All 6 JVM library downloader tests passed.`
- `tools/test_omitted_references.py`: `Omitted reference validation test passed.`
- `tools/test_registry_registration.py`: `Registry kind registration test passed.`
- `tools/test_mod_analysis.py`: `Mod analysis test passed.`
- `tools/test_resource_loader.py`: `Resource loader bridge test passed.`
- `tools/test_vanilla_block_item.py`: `Vanilla BlockItem generation test passed.`
- `tools/test_sounds_custom_tab.py`: `Block sounds and custom creative tab test passed.`
- `cargo test`: 47 tests pasan. Los tests de integración
  `full_flow_with_example_mod_logs_and_shuts_down_cleanly`,
  `full_flow_command_round_trip_with_example_mod` y
  `full_flow_player_join_event_before_ready_with_example_mod` lanzan la JVM real y
  necesitan los artefactos de los pasos 2–3 (`runtime/`,
  `build/bridge/ferroloom-bridge.jar`, `examples/fabric-mod/build/ferroloom-example.jar`).
- `cargo horizon-mod build`: `Built ./target/horizon-mod/ferroloom.hmod`.
- `cargo horizon-mod check target/horizon-mod/ferroloom.hmod`: reporta
  `ferroloom 0.2.0 (native-mod, format native-1/0342a42bd827.../4b21053b..., for 26.4.1)`.

Si las dependencias de Cargo ya están en caché, se puede añadir `--offline` a los
comandos de Cargo.

## Instalación manual en una instancia

El script `tools/install_linux.sh` automatiza estos pasos. Para hacerlo a mano:

1. **Crear una instancia nueva y fijarla a la versión del pin**:
   ```sh
   horizon-launcher instance create ferroloom
   horizon-launcher instance version ferroloom nightly-2026-12-25-0342a42
   horizon-launcher prepare --version nightly-2026-12-25-0342a42
   ```
2. **Empaquetar e instalar el mod nativo** desde una carpeta plana (en el workspace de
   desarrollo, los checkouts de referencia ignorados en la raíz hacen fallar el
   empaquetador si se apunta a la raíz; el script hace la copia plana por ti). El
   launcher solo elige la versión nativa si el `.hmod` está en
   `<game-dir>/horizon-native-mods/` y `mod.ferroloom:true` está en
   `<game-dir>/horizon-mods.txt`; si solo se pasa la carpeta a `native-build`, la
   compilación existe pero `play` vuelve a la versión base sin FerroLoom.
   (`horizon-launcher instance list --json` muestra el `home` de la instancia):
   ```sh
   cd <carpeta-plana>
   cargo horizon-mod check
   cargo horizon-mod build
   cargo horizon-mod check target/horizon-mod/ferroloom.hmod
   mkdir -p <game-dir>/horizon-native-mods
   cp target/horizon-mod/ferroloom.hmod <game-dir>/horizon-native-mods/ferroloom.hmod
   # añadir (o actualizar) la línea mod.ferroloom:true en <game-dir>/horizon-mods.txt
   cd <repo>
   horizon-launcher native-build \
     --instance ferroloom \
     --version nightly-2026-12-25-0342a42 \
     --trust-native-code --verbose
   ```
3. **Instalar el runtime Java y el mod de ejemplo** en el directorio de juego de la
   instancia:
   ```sh
   python3 tools/install_dev.py --instance-dir <game-dir>
   ```
   Copia `ferroloom-bridge.jar` y los jars de `runtime/` a
   `<game-dir>/ferroloom/bridge/`, y `ferroloom-example.jar` a
   `<game-dir>/fabric-mods/`. Overrides de desarrollo: `FERROLOOM_BRIDGE_DIR`,
   `FERROLOOM_FABRIC_MODS` y `FERROLOOM_JAVA`.
4. **Sincronizar contenido y exportar el classpath del juego**:
   ```sh
   python3 tools/sync_content_mods.py --instance-dir <game-dir>
   python3 tools/install_game_classpath.py --instance-dir <game-dir>
   export FERROLOOM_GAME_CLASSPATH="$(cat <game-dir>/ferroloom/game-classpath.txt)"
   ```
5. **Jugar**:
   ```sh
   horizon-launcher play --instance ferroloom
   ```
   Con el mundo abierto, `latest.log` debe mostrar el descubrimiento del mod de ejemplo,
   su `onInitialize` y `bridge ready (mods=1)`. En el chat, `/floom hello Ender` responde
   `Hello, Ender!` y al entrar al mundo aparece `Welcome, <jugador>!`.

## Verificación headless (opcional, para CI o pruebas sin ventana)

Necesita recursos de Minecraft 26.4.1 preparados. Se pueden preparar desde una
instalación de PrismLauncher/MultiMC o desde el launcher oficial con
`horizon-launcher prepare --version nightly-2026-12-25-0342a42`, o a mano con
`horizon-prepare`:

```sh
"$HORIZON_LAUNCHER_HOME/versions/nightly-2026-12-25-0342a42/horizon-prepare" \
  --prepare --prism-dir <prism-dir> --output <resources>
```

Con el mod nativo ya instalado en la instancia (`horizon-native-mods/ferroloom.hmod` y
`mod.ferroloom:true` en `horizon-mods.txt`) y compilado con `horizon-launcher
native-build`, y el runtime Java instalado en un `game-dir` scratch:

```sh
RUN=/tmp/ferroloom-headless
mkdir -p "$RUN/home" "$RUN/game" "$RUN/player" \
  "$RUN/xdg-data" "$RUN/xdg-config" "$RUN/xdg-cache"
python3 tools/install_dev.py --instance-dir "$RUN/game"
python3 tools/install_game_classpath.py --instance-dir "$RUN/game"
export FERROLOOM_GAME_CLASSPATH="$(cat "$RUN/game/ferroloom/game-classpath.txt")"

# Directorio de la versión nativa instalada por el launcher. El nombre exacto
# (native-0342a42-...) lo imprime horizon-launcher native-build o se ve en
# "$HORIZON_LAUNCHER_HOME/versions/".
VERSION_DIR="$HORIZON_LAUNCHER_HOME/versions/<native-0342a42-...>"

HORIZON_HOME="$RUN/home" HORIZON_NO_AUDIO=1 \
XDG_DATA_HOME="$RUN/xdg-data" XDG_CONFIG_HOME="$RUN/xdg-config" \
XDG_CACHE_HOME="$RUN/xdg-cache" \
"$VERSION_DIR/horizon-client" \
  --resources <resources> \
  --home "$RUN/home" --game-dir "$RUN/game" --player-dir "$RUN/player" \
  --headless --world FerroLoomTest --test-terrain --frames 900 --timeout-seconds 25

grep '\[ferroloom\]' "$RUN/player/logs/latest.log"
```

Notas:

- Usa un **nombre de mundo nuevo** en `--world` para la prueba headless; reutilizar un
  mundo interrumpido puede impedir que abra.
- El cliente headless con `--timeout-seconds` termina con código 1 y genera un crash
  report en `player/crash-reports/`; es la limitación conocida. Antes de terminar debe
  haber abierto el mundo y volcado las líneas de `[ferroloom]` en `latest.log`.
- El crash report debe listar `Native Mods: ferroloom 0.2.0, horizon_inventory 0.1.0`.

## Prueba con ventana en una instancia nueva

La ruta con ventana se verificó en la instancia nueva `ferroloom-264` (26.4.1) con el
puente, `/floom`, Craft Infested Blocks, New Slabs, Stairs & Walls y
`ferroloom_content` (rubí, mineral y varita). Usa un nombre de instancia que no exista
para repetirla (no reutilices instancias con mundos reales):

```sh
./tools/install_linux.sh --instance ferroloom-264 --world Mundo264 \
  --mods-dir /ruta/a/mods-26.4.1
```

El script avisa antes de `horizon-launcher prepare` si faltan los recursos de Minecraft
26.4.1 (puede leer la instalación local o descargar de Mojang), falla si
`sync_content_mods.py --fail-on-error` detecta algún mod con error, guarda el
classpath y los artefactos del adaptador/módulos de Fabric API dentro de la instancia
(`<game-dir>/ferroloom/`), compila la versión nativa `native-0342a42-...`, exporta
`FERROLOOM_GAME_CLASSPATH` desde ese archivo de la instancia y abre Horizon con
ventana. Con `--no-launch` termina sin abrir la ventana e imprime los dos comandos
necesarios (`export FERROLOOM_GAME_CLASSPATH=...` con la ruta de la instancia y
`horizon-launcher play ...`) para probarla después.

## Integración continua (GitHub Actions)

Los workflows están en `.github/workflows/`:

- **`ci.yml`** se ejecuta en cada push y pull request, con `contents: read`, en
  `ubuntu-24.04` (runner alojado por GitHub) y acciones fijadas por SHA. Configura
  JDK 25, Python 3.12 y Rust 1.99.1 (con `rustfmt`, `clippy` y el target
  `wasm32-unknown-unknown` que necesita `cargo check --target wasm32-unknown-unknown`),
  instala `cargo-horizon-mod` del commit
  `0342a42bd8279d6d5ba4b06ef6f3271b797f5667`, prepara el SDK fijado con
  `cargo horizon-mod check`, descarga los jars Java fijados por SHA-256 (con
  reintentos y backoff ante 429/5xx transitorios, respetando `Retry-After` con un tope
  de 60 s por espera) y ejecuta
  `cargo fmt -- --check`, `cargo clippy --locked --all-targets -- -D warnings`,
  `cargo test --locked`, las pruebas Python sin Minecraft
  (`tools/ci_python_tests.py`) y `bash -n` de todos los `.sh` versionados.
- **`release.yml`** se ejecuta **solo** al empujar una etiqueta `v*`, con
  `contents: write` (permiso mínimo necesario para crear el borrador) y las mismas
  acciones fijadas por SHA. Construye y valida `target/horizon-mod/ferroloom.hmod`,
  `build/bridge/ferroloom-bridge.jar` y `examples/fabric-mod/build/ferroloom-example.jar`
  sin Minecraft ni jars de terceros en la release, y crea una **release en borrador**
  (`gh release create --draft`) con los artefactos, `LICENSE`, `LICENSES/`,
  `THIRD_PARTY_NOTICES.md`, `README.md`, `SHA256SUMS` y un tarball conjunto. No
  publica la release ni sube nada al repositorio.

Ningún workflow descarga Minecraft ni usa claves o credenciales personales: solo usa
el `github.token` del runner para crear el borrador.

### Pruebas Python omitidas en CI

`tools/ci_python_tests.py` exige clasificar cada `tools/test_*.py` como ejecutable sin
Minecraft o como omitido con su motivo; si aparece un test nuevo sin clasificar,
falla. Además deja la lista en el log y en el resumen del job. En la actualidad:

- Se ejecutan `tools/test_bridge.py` (bridge Java, Fabric Loader y jars de
  `runtime/`, sin clases de Minecraft), `tools/test_fetch_jvm_libs.py` (reintentos,
  backoff y `Retry-After` con tope del descargador con un servidor HTTP local),
  `tools/test_loot_tables.py` (normalización de loot tables legacy y rechazo de
  condiciones/funciones no soportadas), `tools/test_sync_content_failures.py`
  (conversión de fallos de preparación, desactivación de paquetes obsoletos y
  `--fail-on-error`) y `tools/test_install_linux.py` (classpath propio de la instancia
  y aborto del instalador si falla la sincronización).
- Se omiten, sin ejecutarlas ni marcarlas como aprobadas, porque necesitan una
  instalación local de Minecraft 26.4.1 para compilar o ejecutar contra sus clases:
  `test_access_widener.py`, `test_block_variants.py`, `test_command_context.py`,
  `test_content_generation.py`, `test_item_use.py`, `test_mod_analysis.py`,
  `test_omitted_references.py`, `test_real_api.py`,
  `test_registry_registration.py`, `test_resource_loader.py`,
  `test_sounds_custom_tab.py`, `test_sync_content_mods.py` y
  `test_vanilla_block_item.py`.

Esas pruebas se siguen ejecutando localmente con la suite completa descrita arriba.

## Estructura del repositorio

```text
.github/workflows/      # ci.yml (push/PR) y release.yml (etiquetas v*, borrador)
horizon-mod.toml        # manifiesto Horizon: id ferroloom, side both, pin 0342a42 / 26.4.1
Cargo.toml / Cargo.lock # mod nativo Rust mod-ferroloom 0.2.0
src/                    # lib.rs, config.rs, ipc.rs, bridge.rs, actions.rs y tests Rust
bridge/                 # bridge Java (protocolo NDJSON, launcher sin Knot/Mixin)
examples/fabric-mod/    # mod Fabric de ejemplo (ferroloom-example)
tools/                  # fetch_jvm_libs.py, build_*.py, analyze_mod.py, sync_content_mods.py,
                        # install_dev.py, install_linux.sh, ci_python_tests.py y tests
tests/fixtures/         # fixtures Java usados por los tests
docs/                   # notas de verificación por tarea y esta guía
LICENSE / LICENSES/     # GPL-3.0-only y textos de licencias de terceros
THIRD_PARTY_NOTICES.md  # avisos y compatibilidad de dependencias
runtime/, build/, target/, .horizon/, examples/*/build/  # generados/ignorados
```

Los checkouts de referencia del workspace de desarrollo (`horizon/`,
`horizon-mod-template/`, `fabric-loader/`, `fabric-api/`) están ignorados por git y no
forman parte del repo. En un clon limpio no existen; si se copian dentro de la raíz,
`cargo horizon-mod` y `horizon-launcher native-build .` fallan porque empaquetan el
árbol plano completo, así que conviene mantenerlos fuera o compilar el mod en una
carpeta plana aparte.

## Detalle de arquitectura y verificaciones

Consultar [`PLAN.md`](../PLAN.md) y [`docs/task-*.md`](.).
