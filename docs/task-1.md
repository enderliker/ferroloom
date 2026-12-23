# Tarea 1 — Verificación de `horizon-mod-template` y logging nativo

Fecha: 2026-12-23

Objetivo: compilar `horizon-mod-template` **sin cambios**, cargarlo en Horizon usando
una instancia aislada y comprobar empíricamente cómo escribe un mod nativo en
`latest.log` con el SDK actual (`c666da0`, Minecraft 26.3).

No se tocó el código fuente del template ni se empezó el bridge Java.

## 1. Tooling: `cargo-horizon-mod`

El binario instalado en `~/.cargo/bin/cargo-horizon-mod` fallaba al verificar el SDK:

```text
error: sdk-c666da0ce8ba97d5542e9d321d40f9df10455e29: calls.json: unknown asset kind "calls"
```

Se reconstruyó desde el checkout de Horizon del workspace:

```sh
cargo install --path horizon/crates/cargo-horizon-mod --locked
```

Instalación correcta (`Replaced package ... <repo>/horizon/crates/cargo-horizon-mod`).
No fue necesario cambiar el template ni el SDK.

## 2. Template sin cambios

Ejecutado dentro de `horizon-mod-template/`:

| Comando | Resultado |
|---|---|
| `cargo horizon-mod check` | exit 0; `Veinminer uses 117 items of the API ... Made for c666da0.` |
| `cargo test` | exit 0; 3 tests |
| `cargo clippy --all-targets -- -D warnings` | exit 0 |
| `cargo horizon-mod build` | exit 0; genera `target/horizon-mod/veinminer.hmod` y `target/horizon-mod/native/c666da0ce8ba/libmod_veinminer.so` |
| `cargo horizon-mod check target/horizon-mod/veinminer.hmod` | exit 0; `veinminer 0.1.0 (native-mod, format native-1/c666da0ce8ba97d5542e9d321d40f9df10455e29/4b21053b491513f3991272cca1898e39889de06c, for 26.3)` |

SHA-256 del `.hmod` verificado:

```text
c2f96827f2ae183a04df67fe2d6edf317c5f26c2ea7e75502108520a464e2b9f  target/horizon-mod/veinminer.hmod
```

Nota: `cargo` generó un `Cargo.lock` no versionado en `horizon-mod-template/`; se
eliminó después de las pruebas para dejar el checkout limpio. `.horizon/` y
`target/` son ignorados por el `.gitignore` del template.

## 3. Instalación y carga en Horizon (instancia aislada)

Todo se hizo bajo `/tmp/ferroloom/ferroloom-t1/`, sin escribir en
`~/.local/share/horizon`.

1. Recursos reales de Minecraft 26.3 preparados con `horizon-prepare` a partir de
   la instalación de PrismLauncher del entorno:
   `/tmp/ferroloom/ferroloom-t1/resources` (318 MB).
2. Copia aislada del launcher home: `/tmp/ferroloom/ferroloom-t1/launcher-home`,
   con los recursos copiados en
   `versions/nightly-2026-12-20-c666da0/.local/horizon-client/26.3`.
3. `horizon-launcher native-lock horizon-mod-template` y
   `horizon-launcher native-build horizon-mod-template --instance horizon --version nightly-2026-12-20-c666da0 --trust-native-code --verbose`
   con `HORIZON_LAUNCHER_HOME`, `HORIZON_HOME`, `XDG_*` y `HORIZON_NO_AUDIO=1`
   apuntando a directorios scratch. Exit 0; instaló
   `native-c666da0-706c9e74fb57` con `libmod_veinminer.so` y `native-mods.json`.
4. Cliente headless (`horizon-client --resources ... --home ... --game-dir ...
   --player-dir ... --headless --timeout-seconds 20`).

Evidencia de carga en `run1/player/`:

`logs/latest.log`:

```text
[01:25:16] [Render thread/INFO]: Horizon 0.1.0
[01:25:16] [Render thread/INFO]: Horizon: content from 2 mod(s) in /tmp/ferroloom/ferroloom-t1/run1/game/.horizon-cache/mod-content/800efe788a257f46
...
```

`crash-reports/crash-2026-12-23_01.25.37-client.txt`:

```text
	Native Mods: veinminer 0.1.0, horizon_inventory 0.1.0
```

Limitación de la prueba: el template no emite ningún log propio y Horizon no
imprime los nombres de los mods nativos en `latest.log` al arrancar (solo el
recuento de mods de contenido); el listado nominal queda en el crash report y
`native-mods.json`. El cliente headless a pantalla de título no sale limpio:
`--timeout-seconds` registra `run timed out` y genera crash report (exit 1), lo
que se usó como evidencia. Con `--world` se comprobó que el servidor integrado
arranca y que los hooks de servidor se ejecutan (ver abajo); la generación del
mundo era lenta y no se esperó a una salida limpia.

Los hooks del template (`break_block`/`block_drops`) no se ejercitaron porque
requieren interacción de juego; la carga se verificó por el registro del mod en
Horizon.

## 4. ¿Cómo escribe un mod nativo en `latest.log`?

Se probó con un mod sonda **fuera del repo y fuera del template**, en
`/tmp/ferroloom/ferroloom-t1/probe-log/` (copia del template con
`id = "ferroloom_probe"`, `log = "0.4.35"` en `Cargo.toml`, y hooks
`register`, `server_starting`, `server_started` añadidos solo en la sonda).

Resultados observados:

### `log::info!` / `log::warn!` — NO llegan a `latest.log`

En `register`:

```text
FerroLoom probe: eprintln from register; max_level=Off logger_enabled=false
```

- El crate `log` del mod se enlaza estáticamente como una copia propia (hash de
  crate distinto del que usa el host), con `max_level = Off` y sin logger.
- Las llamadas `log::info!` / `log::warn!` se descartan silenciosamente: no
  aparecen ni en `latest.log` ni en stderr.
- `eprintln!` sí llega a **stderr** (`client.err`), pero **no** a `latest.log`.

### `host.messages().console_log(...)` — SÍ escribe en `latest.log`

En `server_starting` y `server_started`, con
`host.messages().console_log("ferroloom_probe", ConsoleLevel::Info/Warn, "...")`:

- La llamada devolvió `Ok(())`.
- stderr mostró también la línea ya formateada `[ferroloom_probe] ...`.
- `latest.log` (run8) contiene:

```text
[01:35:49] [Server thread/INFO]: Starting integrated minecraft server version 26.3
[01:35:50] [World initialization/INFO]: Horizon: worldgen data loaded in 277.360938ms
[01:35:50] [World initialization/INFO]: Horizon: live features ready in 321.376737ms
[01:35:50] [Server thread/INFO]: [ferroloom_probe] console_log from server_starting
[01:35:50] [Server thread/INFO]: Selecting global world spawn...
[01:35:50] [Server thread/WARN]: [ferroloom_probe] console_log from server_started
```

El host antepone `[mod_id] ` y escribe una línea de log normal (el nivel
`ConsoleLevel::Warn` produce `WARN`; `Info` produce `INFO`). El crash report de
esa ejecución lista `Native Mods: ferroloom_probe 0.1.0, horizon_inventory 0.1.0`.

### Consecuencias para FerroLoom

- Un mod nativo **no puede** usar `log::*` para escribir en `latest.log` con este
  SDK, y `stderr`/`eprintln!` tampoco llega a `latest.log`.
- `Hooks::register` no recibe host, así que no puede llamar a `console_log`.
- La vía verificada es `server_host.messages().console_log("ferroloom", level, line)`
  desde hooks de servidor (`server_starting`, `server_started`, y por tanto
  también después en ticks de servidor). Los logs del bridge deben **almacenarse
  en un buffer** en el supervisor y reenviarse desde un hook con `ServerHost`
  (los que lleguen antes de que exista servidor se vacían en `server_starting`).
- `console_log` está declarado `Side: server` y `WorldOnly` en el SDK, pero en la
  práctica funcionó en `server_starting` y `server_started` del servidor
  integrado; el mod nativo usa hooks de servidor. El template declara
  `side = "server"`; para FerroLoom habrá que decidir en la Tarea 4 si el
  manifiesto es `side = "server"` o `side = "both"` (no `client`, porque se
  necesita `ServerHost` para `console_log`). Queda anotado para revisión antes
  de implementar el supervisor.

## 5. Reproducción resumida

```sh
# 1. Tooling (una vez)
cargo install --path horizon/crates/cargo-horizon-mod --locked

# 2. Template sin cambios
cd horizon-mod-template
cargo horizon-mod check
cargo test
cargo clippy --all-targets -- -D warnings
cargo horizon-mod build
cargo horizon-mod check target/horizon-mod/veinminer.hmod

# 3. Recursos reales (con la instalación de PrismLauncher del entorno)
horizon-prepare --prepare --prism-dir <prism-dir> --output /tmp/ferroloom/ferroloom-t1/resources

# 4. Instancia aislada: copiar launcher home y recursos preparados, luego
export HORIZON_LAUNCHER_HOME=/tmp/ferroloom/ferroloom-t1/launcher-home
export HORIZON_HOME=/tmp/ferroloom/ferroloom-t1/home
export XDG_DATA_HOME=/tmp/ferroloom/ferroloom-t1/xdg-data
export XDG_CONFIG_HOME=/tmp/ferroloom/ferroloom-t1/xdg-config
export XDG_CACHE_HOME=/tmp/ferroloom/ferroloom-t1/xdg-cache
export HORIZON_NO_AUDIO=1
horizon-launcher native-lock horizon-mod-template
horizon-launcher native-build horizon-mod-template \
  --instance horizon --version nightly-2026-12-20-c666da0 \
  --trust-native-code --verbose

# 5. Ejecutar el cliente construido en un directorio limpio
B=/tmp/ferroloom/ferroloom-t1/launcher-home/versions/<native-c666da0-...>
mkdir -p run/{home,game,player,xdg-data,xdg-config,xdg-cache}
cd run
HORIZON_HOME=$PWD/home HORIZON_NO_AUDIO=1 \
XDG_DATA_HOME=$PWD/xdg-data XDG_CONFIG_HOME=$PWD/xdg-config XDG_CACHE_HOME=$PWD/xdg-cache \
"$B/horizon-client" --resources /tmp/ferroloom/ferroloom-t1/resources \
  --home $PWD/home --game-dir $PWD/game --player-dir $PWD/player \
  --headless --timeout-seconds 20
# Revisar player/logs/latest.log y player/crash-reports/*.txt (Native Mods)
```

Para el servidor integrado y `console_log`, usar `--world <nombre-nuevo>
--test-terrain --frames 900 --timeout-seconds 25` (un mundo existente copiado de
una ejecución interrumpida no se abrió en la prueba; un mundo nuevo sí).

## 6. Addendum (revisión): logging desde hooks de cliente con `side = "both"`

Pregunta de revisión: ¿algún hook de cliente (p. ej. `client_setup`) permite escribir en
`latest.log` con `Host::log` u otra vía del SDK?

Revisión del SDK fijado (`c666da0`):

- No existe `Host::log` ni método de logging en `Host` ni en `ClientHost`.
- `log_file()` y `messages()`/`console_log()` están declarados solo en los traits de
  servidor (`ConfigServerHost`, `ServicesServerHost`), no en los de cliente.
- El crate `log` del mod sigue siendo una copia estática sin logger (`max_level = Off`).

Verificación en el juego con una sonda nueva fuera del repo
(`/tmp/ferroloom/ferroloom-t1/probe-client/`, `id = "ferroloom_client_probe"`,
`side = "both"`, hooks `register`, `client_setup` y `server_starting`):

- Pantalla de título (run9, sin mundo abierto):
  - `client_setup` se ejecuta; `log::max_level()` sigue en `Off` y
    `logger_enabled = false`; `log::info!`/`log::warn!` se descartan.
  - `eprintln!` sale solo por stderr (`client.err`); `println!` sale solo por stdout
    (`client.out`). Ninguno aparece en `player/logs/latest.log`.
  - El crash report lista `Native Mods: ferroloom_client_probe 0.1.0, horizon_inventory 0.1.0`.
- Mundo nuevo headless (run10, `--world T3 --test-terrain --frames 900 --timeout-seconds 12`):
  - Además de lo anterior, `server_starting` se ejecuta con `ServerHost` y
    `host.messages().console_log("ferroloom_client_probe", ConsoleLevel::Info, ...)`
    devuelve `Ok(())`.
  - `latest.log` contiene:
    ```text
    [01:41:48] [Server thread/INFO]: [ferroloom_client_probe] console_log from server_starting (probe-client)
    ```
- `RegistrationContext::instance_dir()` devolvió el directorio de juego del run
  (`.../run9/game` y `.../run10/game` en las pruebas headless).

Conclusión: **no hay vía de cliente en el SDK para escribir en `latest.log`**. El mod
`ferroloom` usará `side = "both"` (aprobado), un **buffer acotado** para los logs del
bridge, y los vaciará con `console_log` desde hooks de servidor (`server_starting`,
`server_started`, ticks). Los errores se enviarán **también a stderr** en el momento para
no perderlos si nunca se abre un mundo. Si el buffer se llena, se descartan las líneas más
antiguas y se cuenta cuántas se descartaron para avisarlo al vaciar.
