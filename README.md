# FerroLoom

FerroLoom ejecuta mods Fabric dentro de [Horizon](https://github.com/horizon-rust/horizon)
mediante una **JVM separada** supervisada por un mod nativo en Rust. Un bridge Java
embebe Fabric Loader 0.20.1 **sin Knot y sin Mixin**: descubre los jars de una carpeta
de mods, valida su `fabric.mod.json`, ejecuta el entrypoint `main`
(`ModInitializer.onInitialize`) y reenvía los logs al `latest.log` de Horizon.

Este repositorio contiene el **primer hito**:

- Mod nativo Horizon `ferroloom` (`horizon-mod.toml`, `src/`), con `id = "ferroloom"` y
  `side = "both"`.
- Bridge Java (`bridge/`) con protocolo NDJSON v5 por stdout, logs por stderr y cierre
  por `shutdown`/EOF; API Java mínima `dev.ferroloom.api` para comandos y eventos de
  entrada/salida de jugadores. También ejecuta el `Item.use` real de ítems Fabric con
  un clic derecho interceptado por el mod nativo y aplica las acciones diferidas que
  propone (dar/quitar ítems, colocar bloques, cooldown) en el hilo del servidor.
  El bridge aplica los access wideners/class tweakers de acceso de Fabric API y de los
  mods con las APIs de Fabric Loader, sin Mixin (Tareas 13–15, secciones 19–22 de
  `PLAN.md`).
- Mod Fabric de ejemplo (`examples/fabric-mod/`) que registra el comando `/floom hello
  <nombre>` (`/floom hello Ender` → `Hello, Ender!`) y saluda en el chat al entrar al
  mundo (`Welcome, <jugador>!`).
- Scripts de descarga/compilación/pruebas/instalación en `tools/` y tests en Rust/Java.
- Sincronización de contenido en un solo comando antes de abrir el juego:
  `python3 tools/sync_content_mods.py --instance-dir <game-dir>` genera, valida,
  instala en `horizon-mods/` y activa en `horizon-mods.txt` el contenido de los jars de
  `fabric-mods/`, regenerando solo si cambia el jar o la versión y retirando solo lo
  generado por FerroLoom (sección 17 de `PLAN.md`).

Detalle de arquitectura, decisiones y verificaciones: [`PLAN.md`](PLAN.md) y
[`docs/`](docs/).

## Alcance y limitaciones actuales

- **Solo entrypoint `main`** (`net.fabricmc.api.ModInitializer`). Los entrypoints
  `client`/`server` y Mixin no se ejecutan.
- **Sin soporte general de clases de Minecraft, Fabric API real ni remapeo**: por
  defecto un mod que referencie clases de Minecraft o de Fabric API no cargará. Como
  prueba de viabilidad (Tarea 9, sección 15 de `PLAN.md`), el bridge puede cargar en
  solo lectura el jar local de Minecraft 26.3 y un adaptador mínimo de
  `CommandRegistrationCallback` si se define `FERROLOOM_GAME_CLASSPATH`; usa
  `tools/build_real_api_mod.py` y `tools/test_real_api.py`, y el ejemplo
  `examples/real-api-mod/`. La Tarea 10 (sección 16 de `PLAN.md`) añade Fabric API
  0.170.0+26.3 real al classpath de juego y un experimento de contenido:
  `tools/build_content_mod.py`, `tools/generate_content_mod.py` y
  `tools/test_content_generation.py` generan un `.hmod` de contenido desde un mod
  Fabric (`examples/content-mod/`, ítem `ferroloom_content:ruby` con modelo, textura,
  nombre, receta y pestaña); la Tarea 12 (sección 18) añade bloques simples:
  `ferroloom_content:ruby_ore` con BlockItem, blockstate, modelo, textura, nombre,
  dureza 3.0, pico de piedra o mejor y loot table que suelta el rubí. La Tarea 13
  (sección 19) añade `ferroloom_content:ruby_wand`: al hacer clic derecho, el hook
  nativo `right_click_item` encola una petición al bridge y el Java real ejecuta
  `Item.use` sobre un contexto mínimo de jugador/mundo; el mensaje capturado se entrega
  solo al jugador que hizo clic. La Tarea 14 (sección 20) amplía ese contexto para que
  el `Item.use` proponga acciones con APIs reales de Minecraft
  (`Inventory.placeItemBackInInventory`/`add`, `Inventory.removeItem`,
  `Level.setBlock`, `ItemCooldowns.addCooldown`): la varita da 1 rubí, coloca
  `ferroloom_content:ruby_ore` en el bloque encima del jugador (solo si es aire) y
  aplica un cooldown de 40 ticks. Horizon valida el lote completo y lo aplica en el
  hilo del servidor con transacción; si algo no cuadra no aplica nada y avisa al
  jugador. Las lecturas reales no modeladas (`level.getBlockState`,
  `player.getInventory().getItem`, `isOnCooldown`, etc.) siguen fallando con
  `UNSUPPORTED_CONTEXT` sin tumbar el bridge. La Tarea 15 (sección 22) añade en el
  classloader del bridge los access wideners y class tweakers de acceso de Fabric API y
  de los mods (leídos/aplicados con las clases de Fabric Loader, solo entradas de
  acceso; sin Mixin ni modificar el jar de Minecraft en disco). Los `.hmod` generados
  van a `build/generated-content/` y no se versionan. No es soporte completo: no hay
  Mixin, ni comportamiento arbitrario, ni contexto real de jugador/mundo/servidor, y
  las clases de bloque/estados no representables se avisan y se omiten.
- **Sin servidor dedicado**: el primer hito es lado cliente; el servidor integrado de un
  mundo es lo que dispara los hooks que vuelcan logs a `latest.log`.
- **Sin sandbox de seguridad**: la JVM es un proceso local normal con acceso a ficheros
  y red.
- **Logs**: el mod nativo no puede escribir en `latest.log` hasta que existe un
  `ServerHost` (apertura de mundo). Los logs se acumulan en un buffer acotado (1024
  líneas / 256 KiB; se descartan los más antiguos y se avisa al vaciar) y se vuelcan en
  `server_starting`, `server_started`, `server_tick` y `server_stopping`. Los errores
  se escriben también a stderr inmediatamente. Si nunca se abre un mundo, no aparecen
  en `latest.log`.
- **Prueba headless**: el cliente headless con `--timeout-seconds` no cierra
  limpiamente (genera crash report y sale con código 1); la apertura del mundo y el
  volcado de logs sí funcionan. El cierre ordenado real del juego no se ha observado en
  una salida limpia, solo en tests Rust. Tras el timeout no queda ninguna JVM viva
  (EOF en los pipes).
- Los casos de Java/bridge ausentes y JVM que falla están cubiertos por tests Rust; si
  la JVM ignora `shutdown`, se mata a los 5 s.
- El `.hmod` solo contiene el mod nativo Rust: el runtime Java y los mods Fabric se
  instalan aparte en el directorio de juego.

## Requisitos

Probado en Linux x86_64 con:

- **Rust/rustup** y el toolchain fijado por el SDK, `1.99.1`:
  ```sh
  rustup toolchain install 1.99.1 --profile minimal
  ```
- **`cargo-horizon-mod`** del commit de Horizon fijado en `horizon-mod.toml`
  (`c666da0ce8ba97d5542e9d321d40f9df10455e29`):
  ```sh
  cargo install --locked --git https://github.com/horizon-rust/horizon \
    --rev c666da0ce8ba97d5542e9d321d40f9df10455e29 cargo-horizon-mod
  ```
  (En el workspace de desarrollo ya estaba instalado.)
- **JDK 25**: `java`, `javac` y `jar` en `PATH` o `JAVA_HOME` (probado con Temurin
  25.0.5.1). Se puede forzar un ejecutable concreto con `FERROLOOM_JAVA=/ruta/a/java`.
- **Python 3.10+** (solo biblioteca estándar; en el entorno de prueba 3.14).
- **Git**.
- **Horizon launcher** (`horizon-launcher` en `PATH`) con una versión instalada que
  corresponda al pin (`nightly-2026-12-20-c666da0`, Minecraft 26.3) para la prueba en
  juego. Para la prueba headless opcional hacen falta los recursos preparados de
  Minecraft 26.3 (ver más abajo) o una instalación de Minecraft/PrismLauncher desde la
  que prepararlos con `horizon-prepare`.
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

# 2. Descargar los jars Java fijados (Fabric Loader, ASM, SLF4J, Log4j2) a runtime/.
python3 tools/fetch_jvm_libs.py

# 3. Compilar el bridge Java y el mod Fabric de ejemplo.
python3 tools/build_bridge.py
python3 tools/build_example_mod.py

# 4. Pruebas automáticas.
python3 tools/test_bridge.py
python3 tools/test_item_use.py
python3 tools/test_access_widener.py
python3 tools/test_omitted_references.py
python3 tools/test_registry_registration.py
cargo test
cargo fmt -- --check
cargo clippy --all-targets -- -D warnings

# 5. Construir y verificar el paquete nativo .hmod.
cargo horizon-mod build
cargo horizon-mod check target/horizon-mod/ferroloom.hmod
```

Resultados esperados:

- `tools/test_bridge.py`: `All 8 bridge tests passed.`
- `tools/test_item_use.py`: `Java item-use bridge test passed.` (requiere el jar local
  de Minecraft 26.3; ejecuta `Item.use` real, los ítems sin override no se anuncian y
  un acceso no soportado devuelve `UNSUPPORTED_CONTEXT` sin tumbar el bridge; también
  comprueba las acciones `give_item`/`remove_item`/`place_block`/`cooldown`).
- `tools/test_access_widener.py`: `Access widener/class tweaker bridge test passed.`
  (mod propio con `accessWidener` sobre un campo privado y uso de un constructor/clase
  ampliados por el class tweaker de Fabric API; requiere el jar local de Minecraft
  26.3; no modifica el jar en disco).
- `tools/test_omitted_references.py`: `Omitted reference validation test passed.`
  (fixture propio que referencia un bloque omitido en receta, tag, loot table y
  pestaña; comprueba el rechazo completo y que se conserva la versión anterior).
- `tools/test_registry_registration.py`: `Registry kind registration test passed.`
  (registra ítems, bloque, poción y menú propios; comprueba el registro sin
  `Missing intrusive holder` y el rechazo claro de la poción/menú no representables).
- `python3 tools/test_sync_content_mods.py`: prueba de la sincronización de contenido
  (requiere el jar local de Minecraft 26.3 y `cargo horizon-mod`).
- `cargo test`: 45 tests pasan. Los tests de integración
  `full_flow_with_example_mod_logs_and_shuts_down_cleanly`,
  `full_flow_command_round_trip_with_example_mod` y
  `full_flow_player_join_event_before_ready_with_example_mod` lanzan la JVM real y
  necesitan los artefactos de los pasos 2–3 (`runtime/`,
  `build/bridge/ferroloom-bridge.jar`, `examples/fabric-mod/build/ferroloom-example.jar`),
  por eso se ejecutan después de compilarlos.
- `cargo horizon-mod build`: `Built ./target/horizon-mod/ferroloom.hmod`.
- `cargo horizon-mod check target/horizon-mod/ferroloom.hmod`: reporta
  `ferroloom 0.1.0 (native-mod, format native-1/c666da0.../4b21053b..., for 26.3)`.

Si las dependencias de Cargo ya están en caché, se puede añadir `--offline` a los
comandos de Cargo.

## Instalar en Horizon

1. **Compilar e instalar el mod nativo** en la instancia. El comando compila el proyecto
   plano (sin copia de staging) contra la versión de Horizon y publica un paquete
   `native-c666da0-...` seleccionado para la instancia:

   ```sh
   horizon-launcher native-build . \
     --instance <instancia> \
     --version nightly-2026-12-20-c666da0 \
     --trust-native-code --verbose
   ```

   Si la instancia ya juega la versión fijada, se puede omitir `--version`. El
   `Cargo.lock` versionado ya existe; no hace falta `horizon-launcher native-lock` (si
   se añadieran dependencias de registro habría que regenerarlo con `--update-lock`).

   En un clon limpio o carpeta plana, `native-build .` funciona directamente. En el
   workspace de desarrollo, si están los checkouts de referencia ignorados en la raíz
   (`horizon/`, `horizon-mod-template/`, `fabric-loader/`, `fabric-api/`), el comando
   falla con `error: unexpected package path: horizon/.cargo/config.toml`: copia solo
   `horizon-mod.toml`, `Cargo.toml`, `Cargo.lock`, `src/` y `.horizon/` a una carpeta
   plana aparte y pasa esa carpeta a `native-build`:

   ```sh
   mkdir -p /ruta/ferroloom-native
   cp -a horizon-mod.toml Cargo.toml Cargo.lock src .horizon /ruta/ferroloom-native/
   horizon-launcher native-build /ruta/ferroloom-native --instance <instancia> \
     --version nightly-2026-12-20-c666da0 --trust-native-code --verbose
   ```

2. **Instalar el runtime Java y el mod Fabric de ejemplo** en el directorio de juego de
   la instancia. `horizon-launcher instance list` muestra el *game folder* de cada
   instancia; pásalo como `--instance-dir`:

   ```sh
   horizon-launcher instance list
   python3 tools/install_dev.py --instance-dir <game-dir>
   ```

   Esto copia `ferroloom-bridge.jar` y los jars de `runtime/` a
   `<game-dir>/ferroloom/bridge/` y `ferroloom-example.jar` a
   `<game-dir>/fabric-mods/`. El mod nativo busca esas rutas por defecto; los overrides
   de desarrollo son `FERROLOOM_BRIDGE_DIR`, `FERROLOOM_FABRIC_MODS` y
   `FERROLOOM_JAVA`.

3. **Jugar y abrir/crear un mundo**:

   ```sh
   horizon-launcher play --instance <instancia>
   ```

   Al abrir un mundo, el servidor integrado dispara los hooks de volcado. En el
   `latest.log` de la instancia (`horizon-launcher logs --lines 100` o el fichero
   `logs/latest.log` correspondiente) deben aparecer líneas como:

   ```text
   [Server thread/INFO]: [ferroloom] mod discovered: ferroloom-example 1.0.0 (FerroLoom Example)
   [Server thread/INFO]: [ferroloom] entrypoint begin: ferroloom-example stage=main class=dev.ferroloom.example.FerroLoomExample
   [Server thread/INFO]: [ferroloom] ferroloom-example: FerroLoom example mod initialized (onInitialize)
   [Server thread/INFO]: [ferroloom] entrypoint ok: ferroloom-example stage=main class=dev.ferroloom.example.FerroLoomExample
   [Server thread/INFO]: [ferroloom] bridge ready (mods=1)
   ```

   Para crear un mundo nuevo directamente: `horizon-launcher play --instance
   <instancia> --world <nombre-nuevo>`.

   En el mundo, `/give @s ferroloom_content:ruby_wand 1` y clic derecho ejecutan el
   `Item.use` Java de la varita: recibe un rubí, aparece `ferroloom_content:ruby_ore`
   en el bloque encima de sus pies (si era aire), se aplica un cooldown de 40 ticks y
   se muestra solo a ese jugador `La varita de rubí brilla para <jugador>`. El hook
   `right_click_item` cancela la acción nativa y encola la petición sin bloquear el
   hilo del servidor; `server_tick` valida la sesión del jugador, aplica el lote de
   acciones en el servidor y entrega los mensajes con `PlayerRef::tell`. El contexto
   Java mínimo soporta mensajes/identidad/posición de pies del jugador,
   `level.isClientSide()`/`dimension()` y las escrituras diferidas de inventario,
   bloque y cooldown; cualquier lectura real de jugador o mundo no modelada falla con
   un mensaje claro (`UNSUPPORTED_CONTEXT`) sin tumbar el bridge.

   En el mundo, `/floom hello Ender` llega al mod Java de ejemplo y su respuesta
   `Hello, Ender!` aparece en el chat. El registro de comandos es genérico
   (`floom <nombre> [argumentos]`); los handlers Java se registran desde
   `onInitialize()` con `FerroLoomCommands.register(...)`. Si Java aún no está listo o
   está caído, el comando responde `[FerroLoom] no disponible`; con el pool Java lleno
   responde `[FerroLoom] ocupado`.

   Al entrar al mundo, `ferroloom-example` recibe el evento `player_join` y su saludo
   `Welcome, <jugador>!` aparece en el chat. Los eventos de entrada/salida se registran
   con `FerroLoomEvents.onPlayerJoin(...)` / `onPlayerLeave(...)` desde `onInitialize()`;
   cada entrada tiene un `playerSessionId()` y las respuestas de una sesión anterior se
   descartan aunque el UUID vuelva a entrar. Los eventos anteriores a que Java esté listo
   se retienen en una cola acotada y se envían en orden al recibir `ready` (si la cola se
   llena se registra cuántos eventos se descartaron). Los handlers de eventos corren en
   un hilo daemon separado de los comandos, con cola acotada (`BUSY` si se llena), para
   que un handler colgado no bloquee el servidor ni los comandos.

## Verificación headless (opcional, para CI o pruebas sin ventana)

Necesita recursos de Minecraft 26.3 preparados. Se pueden preparar desde una
instalación de PrismLauncher/MultiMC o desde el launcher oficial con
`horizon-prepare`, por ejemplo:

```sh
"$HORIZON_LAUNCHER_HOME/versions/nightly-2026-12-20-c666da0/horizon-prepare" \
  --prepare --prism-dir <prism-dir> --output <resources>
```

Con el mod nativo ya instalado con `horizon-launcher native-build` (paso 1 de
"Instalar en Horizon") y el runtime Java instalado en un `game-dir` scratch:

```sh
RUN=/tmp/ferroloom-headless
mkdir -p "$RUN/home" "$RUN/game" "$RUN/player" \
  "$RUN/xdg-data" "$RUN/xdg-config" "$RUN/xdg-cache"
python3 tools/install_dev.py --instance-dir "$RUN/game"

# Directorio de la versión nativa instalada por el launcher. El nombre exacto
# (native-c666da0-...) lo imprime horizon-launcher native-build o se ve en
# "$HORIZON_LAUNCHER_HOME/versions/".
VERSION_DIR="$HORIZON_LAUNCHER_HOME/versions/<native-c666da0-...>"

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
- El crash report debe listar `Native Mods: ferroloom 0.1.0, horizon_inventory 0.1.0`.

## Estructura del repositorio

```text
horizon-mod.toml        # manifiesto Horizon: id ferroloom, side both, pin c666da0 / 26.3
Cargo.toml / Cargo.lock # mod nativo Rust mod-ferroloom
src/                    # lib.rs, config.rs, ipc.rs, bridge.rs y tests Rust
bridge/                 # bridge Java (protocolo NDJSON, launcher sin Knot/Mixin)
examples/fabric-mod/    # mod Fabric de ejemplo (ferroloom-example)
tools/                  # fetch_jvm_libs.py, build_*.py, test_bridge.py, install_dev.py
tests/fixtures/         # fixtures Java usados por test_bridge.py (commands, events, ...)
docs/                   # notas de verificación por tarea (task-1..task-4)
runtime/, build/, target/, .horizon/, examples/fabric-mod/build/  # generados/ignorados
```

Los checkouts de referencia del workspace de desarrollo (`horizon/`,
`horizon-mod-template/`, `fabric-loader/`, `fabric-api/`) están ignorados por git y no
forman parte del repo. En un clon limpio no existen; si se copian dentro de la raíz,
`cargo horizon-mod` y `horizon-launcher native-build .` fallan porque empaquetan el
árbol plano completo, así que conviene mantenerlos fuera o compilar el mod en una
carpeta plana aparte.
