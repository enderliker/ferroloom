# Tarea 4 — Supervisor Rust del bridge JVM

Fecha: 2026-12-23

Objetivo: implementar el mod nativo Horizon `ferroloom` en Rust (a partir de
`horizon-mod-template`), supervisando la JVM del bridge de la Tarea 3, y verificar en
el juego que el mensaje de `onInitialize` del mod de ejemplo llega a `latest.log` al
abrir un mundo.

## 1. Estructura añadida

```text
horizon-mod.toml        # id = "ferroloom", side = "both", pins c666da0 / 26.3 / mixins
Cargo.toml / Cargo.lock # crate mod-ferroloom; solo horizon-mod-api del SDK fijado
src/
  lib.rs                # Hooks: register asíncrono + flush en hooks de servidor
  config.rs             # configuración, instance_dir, overrides y búsqueda de Java
  ipc.rs                # parser NDJSON del protocolo y de líneas @@FERROLOOM_LOG@@
  bridge.rs             # supervisor: proceso, pipes concurrentes, buffer, shutdown/timeout
  bridge_full_flow_tests.rs # prueba de integración con el bridge y mod de ejemplo reales
tools/install_dev.py    # copia bridge runtime + mod de ejemplo a un game-dir scratch
```

Los tests de integración viven bajo `src/` (no en `tests/*.rs`) porque
`cargo-horizon-mod` empaqueta el proyecto plano y rechaza ficheros `.rs` o `.toml`
fuera de `src/`, `Cargo.toml`, `Cargo.lock` y `build.rs`.

## 2. Comportamiento implementado

- **Arranque asíncrono**: `Hooks::register` resuelve la configuración y lanza un hilo
  `ferroloom-supervisor` con `BridgeRuntime` compartido; retorna inmediatamente sin
  esperar `ready`. Hay un test que comprueba que `start_with_result` vuelve en menos de
  500 ms mientras una JVM falsa sigue esperando stdin.
- **Configuración** (`config.rs`):
  - `instance_dir` desde `RegistrationContext::instance_dir()` (conversión sin pérdida
    de bytes en Unix / UTF-16 en Windows).
  - `<instancia>/fabric-mods` para mods Fabric.
  - `<instancia>/ferroloom/bridge` para `ferroloom-bridge.jar` y sus jars.
  - Overrides: `FERROLOOM_FABRIC_MODS`, `FERROLOOM_BRIDGE_DIR`, `FERROLOOM_JAVA`.
  - Java: `FERROLOOM_JAVA` (ruta ejecutable o nombre buscado en PATH), luego
    `$JAVA_HOME/bin/java`, luego `PATH`.
  - `ConfigError` se convierte en un log de error en el buffer y estado `Failed`; no
    se lanza ninguna JVM y el juego continúa.
- **Lanzamiento**: `java -cp <bridge.jar + jars> dev.ferroloom.bridge.Main --mods
  <fabric-mods> --game-dir <instancia> --side client`, con stdin/stdout/stderr por
  pipes. Si el ejecutable Java no existe, el bridge falta, el directorio/jar del
  bridge falta o `Command::spawn` falla, se registra un error claro y el supervisor
  termina sin afectar al juego.
- **Lectura concurrente**: dos hilos (`ferroloom-stdout`, `ferroloom-stderr`) leen
  con `read_until` y envían líneas por un canal; nunca se deja un pipe sin drenar.
- **Protocolo**: el hilo supervisor parsea eventos NDJSON (`hello`, `mod_discovered`,
  `entrypoint_begin`, `entrypoint_ok`, `ready`, `error`, futuros desconocidos) y los
  convierte en logs del juego:
  - `mod discovered: <id> <version> (<name>)`
  - `entrypoint begin/ok: <mod> stage=<stage> class=<class>`
  - `bridge ready (mods=N)`
  - `bridge error: code=... message=...` (nivel Error)
- **Logs de stderr**: líneas con prefijo `@@FERROLOOM_LOG@@` se parsean a
  nivel/logger/mensaje y se guardan como `<logger>: <mensaje>`; el resto se guarda
  como `bridge: <línea>` (diagnóstico).
- **Buffer acotado**: 1024 líneas / 256 KiB, líneas individuales truncadas a 4096
  bytes; al desbordar se descartan las más antiguas y al vaciar se antepone
  `log buffer overflow: N older line(s) dropped` como Warn.
- **Reenvío a `latest.log`**: `server_starting`, `server_started`, `server_tick` y
  `server_stopping` drenan el buffer y llaman a
  `host.messages().console_log("ferroloom", ConsoleLevel::..., &line)`.
- **Errores también a stderr**: todo `push_log(Error, ...)` imprime además
  `[ferroloom] ERROR ...` en stderr en el momento, para no perderlo si nunca se abre
  un mundo.
- **Apagado**:
  - `request_shutdown` escribe `{"type":"shutdown"}\n` en stdin y cierra el pipe.
  - Si la JVM no termina en `DEFAULT_SHUTDOWN_TIMEOUT` (5 s), el supervisor registra
    `bridge did not exit within ... ms after shutdown; killing process` y ejecuta
    `child.kill()` + `wait()`. El estado final es `Failed`.
  - Si el proceso muere de golpe, el pipe se cierra y la JVM ve EOF.
  - `Drop` de `FerroLoom` solicita el apagado y espera como máximo el timeout + 1 s.
  - Un evento `error` del protocolo se registra y dispara el apagado ordenado de la
    JVM (sin emitir `ready`).

## 3. Pruebas Rust

Ejecutadas con `cargo test --offline`:

- 17 tests en total (16 unitarios + 1 integración), todos pasan.
- Casos cubiertos:
  - Parser NDJSON y líneas de log (`ipc::tests`).
  - Configuración, overrides, `JAVA_HOME`/`PATH` y Java ausente (`config::tests`).
  - Buffer acotado y contador de descartes (`log_buffer_is_bounded_and_reports_dropped_lines`).
  - Java ausente (`missing_java_records_error_without_spawning`).
  - Bridge ausente (`missing_bridge_records_error_without_spawning`).
  - JVM que falla (`failed_jvm_is_reported_and_game_side_survives`: script falso que
    escribe en stderr y sale con código 7; se registra el error y no hay pánico).
  - JVM que ignora `shutdown` (`shutdown_timeout_kills_a_hung_jvm`: script `exec sleep
    30`; a los 250 ms se mata y se comprueba en `/proc/<pid>` que ya no existe).
  - Error de configuración sin pánico y registro asíncrono no bloqueante
    (`lib::tests`).
  - **Recorrido completo con el mod de ejemplo**
    (`bridge_full_flow_tests::full_flow_with_example_mod_logs_and_shuts_down_cleanly`):
    copia el bridge runtime real y `ferroloom-example.jar` a una instancia temporal,
    lanza la JVM real, espera `ready` y el mensaje
    `ferroloom-example: FerroLoom example mod initialized (onInitialize)`, solicita
    `shutdown`, comprueba salida limpia (`BridgeState::Stopped`) y ausencia de logs
    de error.

Lints:

```sh
cargo fmt -- --check
cargo clippy --offline --all-targets -- -D warnings
```

Ambos pasan sin avisos.

## 4. Compilación del mod nativo y verificación en el juego

En este workspace hay checkouts de referencia ignorados en la raíz (`horizon/`,
`horizon-mod-template/`, `fabric-loader/`, `fabric-api/`) con `.rs`/`.toml`.
`cargo horizon-mod` empaqueta el proyecto plano y recorre todo el árbol, por lo que
falla si se ejecuta directamente en la raíz de este workspace
(`unexpected package path: horizon/.cargo/config.toml`). Para verificar el paquete se
copió solo el proyecto plano a `/tmp/ferroloom/ferroloom-t4/mod/`
(`horizon-mod.toml`, `Cargo.toml`, `Cargo.lock`, `src/`, `.horizon/`).

```sh
cargo horizon-mod check
# FerroLoom uses 132 items of the API ... Made for c666da0. Nightly compatibility: portable.

cargo horizon-mod build
# Built ./target/horizon-mod/ferroloom.hmod
# Built native library ./target/horizon-mod/native/c666da0ce8ba/libmod_ferroloom.so

cargo horizon-mod check target/horizon-mod/ferroloom.hmod
# ferroloom 0.1.0 (native-mod, format native-1/c666da0.../4b21053b..., for 26.3)
# 25716 bytes, SHA-256 0a5f3d4274ed33bf33c361c2ac8cec80a23a9c8828477bc667b0ef1550a25606, unsigned
```

Instalación en la instancia scratch de la Tarea 1
(`/tmp/ferroloom/ferroloom-t1/launcher-home`):

```sh
horizon-launcher native-build /tmp/ferroloom/ferroloom-t4/mod \
  --instance horizon --version nightly-2026-12-20-c666da0 \
  --trust-native-code --verbose
# native-c666da0-ef0da1562481 built and selected for its instance.
```

Nota: `horizon-launcher native-lock` devolvió `Cargo.lock already exists` (el lock
generado por Cargo ya estaba presente); no fue necesario regenerarlo.

Verificación en el juego (mundo nuevo `T4`, sin tocar `~/.local/share/horizon`):

```sh
python3 tools/install_dev.py --instance-dir /tmp/ferroloom/ferroloom-t4/run1/game
# instala ferroloom-bridge.jar + 10 jars en run1/game/ferroloom/bridge
# y ferroloom-example.jar en run1/game/fabric-mods

"$B/horizon-client" --resources /tmp/ferroloom/ferroloom-t1/resources \
  --home "$RUN/home" --game-dir "$RUN/game" --player-dir "$RUN/player" \
  --headless --world T4 --test-terrain --frames 900 --timeout-seconds 25
```

Fragmento de `/tmp/ferroloom/ferroloom-t4/run1/player/logs/latest.log`:

```text
[02:11:37] [Server thread/INFO]: Starting integrated minecraft server version 26.3
[02:11:38] [Server thread/INFO]: [ferroloom] bridge hello: protocol=1 bridge=0.1.0 java=25.0.5.1 fabricLoader=0.20.1
[02:11:38] [Server thread/INFO]: [ferroloom] FabricLoader: Loading 5 mods:
[02:11:38] [Server thread/INFO]: [ferroloom] bridge:  - fabricloader 0.20.1
[02:11:38] [Server thread/INFO]: [ferroloom] bridge:     \-- mixinextras 0.5.5
[02:11:38] [Server thread/INFO]: [ferroloom] bridge:  - ferroloom-example 1.0.0
[02:11:38] [Server thread/INFO]: [ferroloom] bridge:  - java 25
[02:11:38] [Server thread/INFO]: [ferroloom] bridge:  - minecraft 26.3
[02:11:38] [Server thread/INFO]: [ferroloom] mod discovered: ferroloom-example 1.0.0 (FerroLoom Example)
[02:11:38] [Server thread/INFO]: [ferroloom] entrypoint begin: ferroloom-example stage=main class=dev.ferroloom.example.FerroLoomExample
[02:11:38] [Server thread/INFO]: [ferroloom] ferroloom-example: FerroLoom example mod initialized (onInitialize)
[02:11:38] [Server thread/INFO]: [ferroloom] entrypoint ok: ferroloom-example stage=main class=dev.ferroloom.example.FerroLoomExample
[02:11:38] [Server thread/INFO]: [ferroloom] bridge ready (mods=1)
```

El crash report de la run lista `Native Mods: ferroloom 0.1.0, horizon_inventory 0.1.0`.
Tras el timeout del cliente headless no quedó ningún proceso
`dev.ferroloom.bridge.Main` vivo (`pgrep` vacío; la JVM recibió EOF al morir el
padre).

Limitaciones de esta verificación:

- El cliente headless con `--timeout-seconds` sigue sin cerrar limpiamente (genera
  crash report y exit 1, igual que en la Tarea 1). La apertura del mundo y el volcado
  de logs a `latest.log` sí quedaron verificados; el cierre ordenado del juego con
  `Drop`/`shutdown` no se ha observado en una salida limpia real, solo en los tests
  Rust.
- Los casos de Java/bridge ausentes y JVM que falla están probados en Rust; no se
  repitieron en el cliente headless.
- Un `error` de protocolo dispara el apagado ordenado de la JVM; el cliente no tiene
  un comando para cerrar tras `ready` distinto del timeout/EOF.
