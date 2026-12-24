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
  `PLAN.md`). Expone además `fabric-resource-loader-v0`/`v1` como mods incorporados
  para que los assets/data de los mods se carguen desde el paquete de contenido
  generado.
- Mod Fabric de ejemplo (`examples/fabric-mod/`) que registra el comando `/floom hello
  <nombre>` (`/floom hello Ender` → `Hello, Ender!`) y saluda en el chat al entrar al
  mundo (`Welcome, <jugador>!`).
- Scripts de descarga/compilación/pruebas/instalación en `tools/` y tests en Rust/Java.
- Comando de análisis estático previo a la instalación:
  `python3 tools/analyze_mod.py <jar>` (veredicto `compatible`/`parcial`/`no compatible`
  con motivos, sin ejecutar código del mod).
- Sincronización de contenido en un solo comando antes de abrir el juego:
  `python3 tools/sync_content_mods.py --instance-dir <game-dir>` genera, valida,
  instala en `horizon-mods/` y activa en `horizon-mods.txt` el contenido de los jars de
  `fabric-mods/`, regenerando solo si cambia el jar o la versión y retirando solo lo
  generado por FerroLoom (sección 17 de `PLAN.md`).

Detalle de arquitectura, decisiones y verificaciones: [`PLAN.md`](PLAN.md) y
[`docs/`](docs/).

## Versión 0.1: alcance y límites

La versión 0.1 de FerroLoom es un puente de contenido deliberadamente acotado para
mods Fabric de Minecraft 26.3 dentro de Horizon (`c666da0`, Fabric Loader 0.20.1,
Fabric API 0.170.0+26.3). El scope público de 0.1 es:

### Incluido

- **Ítems**: ítems simples registrados en `BuiltInRegistries.ITEM` con la clase base
  `net.minecraft.world.item.Item` (sin subclase propia ni comportamiento Java
  arbitrario), con `max_stack_size` y `rarity` observados. Se copian sus recursos
  propios (`assets/<ns>/items`, modelos, texturas, `lang`) y su receta. Los
  `BlockItem` de bloques sencillos del propio mod se generan junto al bloque; los
  `BlockItem` sin subclase de bloques vanilla se declaran con su bloque (`block`) y lo
  colocan. Los eventos `CreativeModeTabEvents` se observan para validar referencias y
  los ítems se colocan en una pestaña creativa propia del mod; las pestañas creativas
  propias registradas en `BuiltInRegistries.CREATIVE_MODE_TAB` se capturan con título,
  icono y elementos. No se editan pestañas vanilla.
- **Bloques sencillos**: solo `net.minecraft.world.level.block.Block` directo, sin
  subclase, sin block entity, sin propiedades de estado y con `BlockItem` normal del
  mismo id. Se extraen dureza, resistencia a explosiones, herramienta requerida, luz,
  fricción, color de mapa, sonido (todos los `SoundType` vanilla de 26.3 mapeados a un
  bloque vanilla), reacción a pistones, oclusión, reemplazabilidad, ignición por lava y
  ticks aleatorios. Los recursos (`blockstates`, modelos, texturas, `lang`, loot table
  y tags) deben venir en el jar.
- **Recetas**: recetas de data pack vanilla (`minecraft:*`, por ejemplo
  `minecraft:crafting_shaped`/`shapeless`) en el namespace del mod. Se copian
  `assets/<ns>/**` y `data/<ns>/**` de los namespaces propios, y tags de
  `data/minecraft/tags/**` y `data/c/tags/**`. Se validan JSON y referencias a
  contenido omitido antes de empaquetar; una referencia rota rechaza el paquete.
- **Comandos**: callback `CommandRegistrationCallback` de Fabric API/Brigadier en el
  entrypoint `main`, y la API propia `FerroLoomCommands` (`/floom ...`). Las raíces
  registradas se anuncian a Horizon y se ejecutan desde el juego. El
  `CommandSourceStack` del puente es mínimo: mensajes/argumentos funcionan, pero no
  hay jugador, servidor ni mundo reales.
- **Comportamiento `Item.use` limitado (experimental dentro de 0.1)**: para ítems
  anunciados por el puente se ejecuta su `Item.use` Java real y se traducen solo las
  acciones diferidas ya descritas en las secciones 19–20 (dar/quitar ítems, colocar un
  bloque y cooldown) y los mensajes al jugador que hizo clic. Cualquier lectura real de
  jugador/mundo no modelada devuelve `UNSUPPORTED_CONTEXT`; no hay otros hooks de
  comportamiento.
- **Sincronización y análisis previo**: `tools/sync_content_mods.py` genera, valida e
  instala los `.hmod` de forma atómica conservando la versión anterior si un mod falla;
  normaliza la versión del manifiesto Horizon a semver (por ejemplo
  `26.09.15-26.3-fabric` → `26.9.15-26.3-fabric`).
  `python3 tools/analyze_mod.py <jar>` analiza un jar **sin ejecutar código del mod**
  (solo lee metadatos, recursos y bytecode/constantes de clases) y devuelve
  `compatible`, `parcial` o `no compatible` con motivos; `--json` emite el resultado
  estructurado. Códigos de salida: 0 compatible, 1 parcial, 2 no compatible, 3 error de
  lectura. `compatible` significa que todo lo inspeccionado está en el alcance 0.1 y no
  se detectó nada no verificado: es un veredicto estático, no una garantía de que
  `onInitialize` termine bien en tiempo de ejecución.

### Límites claros (fuera de 0.1)

- **Solo entrypoint `main`** (`net.fabricmc.api.ModInitializer`). No se ejecutan
  `client`/`server`/`preLaunch`, entrypoints con language adapters (Kotlin, etc.) ni
  Mod Menu/datagen. Un mod con `client`/`server` queda como `parcial` en el análisis;
  sin `main` o con `preLaunch` no es compatible.
- **Sin Mixin/MixinExtras y sin transformación general de clases**. Se aplican solo
  access wideners/class tweakers de *acceso* (`accessible`/`extendable`/transitivos) de
  Fabric API y de los mods usando Fabric Loader, sin modificar el jar de Minecraft en
  disco. Directivas como `inject-interface`, `extend-enum` o `mixin` no se aplican y el
  análisis las marca como bloqueo. Cualquier mod que dependa de Mixin no es compatible.
- **Fabric API parcial**: están modelados los eventos/APIs usados por el puente
  (`CommandRegistrationCallback`, `CreativeModeTabEvents`, registro de
  ítems/bloques/pestañas propias, `FerroLoomCommands`). El puente satisface
  `fabric-api` y expone `fabric-resource-loader-v0`/`v1` como ids incorporados: lo
  representable de resource loader es cargar los assets/data del jar como recursos del
  paquete Horizon. Los reload listeners y resource packs Java de esa API no se ejecutan
  fuera de Minecraft (el análisis lo marca como `parcial`). El resto de submódulos de
  Fabric API no se exponen: un `depends` de, por ejemplo,
  `fabric-networking-api-v1` falla en la resolución y el análisis lo marca como
  `no compatible`.
- **Sin clases propias de ítem/bloque ni contenido no representable**: subclases de
  `Item`/`Block`, `BlockItem` con subclase propia, bloques con estados o block entities,
  entidades, menús/pantallas, pociones/efectos, fluidos, tipos/serializers de receta
  propios, networking, generación de mundo/dimensiones y renderizado cliente no se
  portan. Las pestañas creativas propias sí se representan como pestañas generadas con
  título, icono y elementos. El generador rechaza cualquier registro no representable o
  contenido omitido en vez de instalar un paquete parcial. Las propiedades de
  `Item.Properties` distintas de `max_stack_size`/`rarity`/descripción de bloque
  (comida, componentes, durabilidad, herramientas, etc.) no se conservan.
- **Recursos limitados a namespaces propios**: se ignoran `assets/minecraft/**` y
  `data/minecraft/**` fuera de `tags/**` (Horizon rechaza ficheros de mod en el
  namespace `minecraft` fuera de los destinos permitidos); los namespaces e ids deben
  cumplir `[a-z0-9_]{1,64}`. Tampoco se cargan jars anidados ni librerías nativas.
- **Comandos sin contexto real**: un comando que llame a
  `CommandSourceStack.getPlayerOrException()`, `getServer()`, `getLevel()` u otra API
  de jugador/mundo/servidor fallará al ejecutarse desde Horizon con un error de handler
  (el juego y el bridge siguen vivos); el análisis lo marca como `parcial`. No hay
  comandos de consola con esa fuente.
- **Sin servidor dedicado ni sandbox de seguridad**: 0.1 es lado cliente sobre el
  servidor integrado; la JVM del bridge es un proceso local normal con acceso a
  ficheros y red. Los logs se acumulan en un buffer acotado (1024 líneas / 256 KiB) y
  se vuelcan a `latest.log` cuando existe un `ServerHost` (apertura de mundo).
- **Prueba headless**: el cliente headless con `--timeout-seconds` no cierra
  limpiamente (genera crash report y sale con código 1); la apertura del mundo y el
  volcado de logs sí funcionan. El `.hmod` solo contiene el mod nativo Rust: el runtime
  Java y los mods Fabric se instalan aparte en el directorio de juego. Los `.hmod` y
  árboles generados van a `build/generated-content/` o a la instancia y no se versionan.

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
- `tools/test_mod_analysis.py`: `Mod analysis test passed.` (jars de prueba
  `compatible`, `parcial` y `no compatible`; comprueba que el análisis y el CLI no
  ejecutan código del mod mediante un inicializador estático que escribiría un
  marcador, y cubre registros no representables, bloque custom, Mixin, dependencia
  expuesta de `fabric-resource-loader-v0` y bloqueo de otros submódulos de Fabric API).
- `tools/test_resource_loader.py`: `Resource loader bridge test passed.` (un mod solo
  de datos que depende de `fabric-resource-loader-v0` resuelve en Loader, se analiza
  como `compatible` y genera un `.hmod` con sus assets/data; el uso de APIs de reload
  listener se analiza como `parcial`).
- `tools/test_vanilla_block_item.py`: `Vanilla BlockItem generation test passed.` (un
  `BlockItem` de `minecraft:nether_portal` se declara con `"block"` y rareza; el
  analizador lo da por `compatible`).
- `tools/test_sounds_custom_tab.py`: `Block sounds and custom creative tab test
  passed.` (bloques con sonidos de cherry/bamboo/nether wood/netherite/resin se mapean
  a bloques vanilla correctos y una pestaña registrada en
  `BuiltInRegistries.CREATIVE_MODE_TAB` conserva título traducido, icono y elementos).
- `python3 tools/test_sync_content_mods.py`: `Content sync test passed.` (prueba de la
  sincronización de contenido y de la normalización de versiones Fabric para el
  manifiesto; requiere el jar local de Minecraft 26.3 y `cargo horizon-mod`).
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
tools/                  # fetch_jvm_libs.py, build_*.py, analyze_mod.py, test_bridge.py, install_dev.py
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
