# FerroLoom — plan de trabajo

> Estado: **Primer hito aprobado (Tareas 1–5 completadas).** Log Cleaner aprobado como siguiente objetivo; auditoría de su código, prueba sandbox de seguridad y **Tarea 6 completada**: el supervisor fija `current_dir` de la JVM al `instance_dir` y Log Cleaner se verificó dentro del juego en una instancia temporal (secciones 10–12). **Tarea 7 completada**: comando Horizon → mod Java → chat con protocolo v2, API Java mínima, pruebas y `/floom hello Ender` verificado en una instancia temporal (sección 13). **Tarea 8 completada**: eventos de entrada/salida de jugadores con protocolo v3, `playerSession`, API Java de eventos, saludo de `ferroloom-example` y verificación en juego (sección 14). **Tarea 9 completada (prueba de viabilidad)**: mod de ejemplo con APIs estándar de Fabric (`CommandRegistrationCallback`, Brigadier y `Component`, sin `dev.ferroloom.api`) ejecutando `/saludo` en el chat de Horizon mediante el jar local de Minecraft 26.3 en solo lectura + adaptadores mínimos; protocolo v4 (sección 15). **Tarea 10 completada (prueba de viabilidad de contenido)**: Fabric API 0.170.0+26.3 real en el classpath de juego, mod de ejemplo que registra un ítem y genera un `.hmod` de contenido con modelo, textura, nombre, receta y pestaña creativa; verificado en una instancia temporal (sección 16). **Tarea 11 completada**: comando único `tools/sync_content_mods.py` que genera, valida, instala y activa el contenido de `fabric-mods/` en `horizon-mods/`, sincroniza solo cambios y retira solo lo generado por FerroLoom; integrado en `run-test.sh` e instalado el mod del rubí en la instancia de prueba (sección 17). **Tarea 12 completada (bloques sencillos)**: el bridge observa `BuiltInRegistries.BLOCK`, el generador emite declaraciones `horizon/block/`, y `ferroloom_content:ruby_ore` (BlockItem, modelo, textura, nombre, dureza 3.0, pico de piedra o mejor y loot table que suelta el rubí) se verificó colocando, rompiendo y obteniendo el rubí en una instancia temporal (sección 18). **Tarea 13 completada (primer comportamiento desde Java)**: el hook nativo `right_click_item` encola peticiones al bridge (protocolo v5) y el Java real ejecuta `Item.use` de `ferroloom_content:ruby_wand` con un jugador/mundo falsos mínimos, entregando el mensaje solo al jugador que hizo clic; los accesos no soportados fallan con `UNSUPPORTED_CONTEXT` sin tumbar el bridge, verificado en instancia temporal (sección 19). Sigue sin integrarse Log Cleaner en el flujo normal de instalación ni existir soporte general para comportamiento/Mixin/renderizado. **Cierre de carencias de la 0.1 (Tarea 19, sección 26)**: se expuso `fabric-resource-loader-v0` cargando assets/data representables, los `BlockItem` de bloques vanilla colocan su bloque, se mapean todos los sonidos de bloque vanilla de 26.3 y se soportan pestañas creativas propias; se volvieron a probar los 5 mods en instancias temporales y el analizador coincide con los resultados reales.

## 1. Objetivo

Crear desde cero una capa que permita ejecutar mods Fabric dentro de Horizon:

- Un **mod nativo de Horizon en Rust**, basado en `horizon-mod-template`, que actúa como supervisor y puente.
- Una **JVM en un proceso separado** que aloja Fabric Loader y los mods Fabric.
- Un **mod Fabric propio de prueba** para validar el flujo de extremo a extremo.

### Primer hito (alcance cerrado)

1. Cargar el jar del mod Fabric de prueba desde una carpeta de mods.
2. Leer y validar su `fabric.mod.json` con Fabric Loader.
3. Ejecutar su entrypoint `main` (`ModInitializer.onInitialize`).
4. Hacer que el mensaje que emite el mod llegue al log del juego (`latest.log` de Horizon).

### Fuera de alcance en este hito

- Mixins (no se inicializan transformadores de Mixin; si un mod declara `mixins`, se avisa y no se aplican).
- Clases de Minecraft, Fabric API real, registros, eventos de juego, networking o renderizado.
- Soporte de servidor dedicado; el primer hito es lado cliente (incluye el servidor integrado de un mundo).
- Sandbox de seguridad: el proceso Java está aislado en cuanto a fallos y ciclo de vida, pero puede acceder al sistema de archivos y a la red como cualquier proceso local.

### Reglas de secuencia y cambios aprobados

1. **Tarea 1 primero, sin bridge Java**: compilar `horizon-mod-template` sin cambios, resolver el error de `cargo-horizon-mod` y comprobar que el template carga en el juego.
2. En esa misma prueba, verificar **cómo escribe un mod nativo en `latest.log`** con el SDK actual (`log` o `Host::log`).
3. **No bloquear `Hooks::register`** esperando `ready`; el arranque del bridge es asíncrono.
4. La **JVM se cierra sola si stdin llega a EOF**, para no quedar huérfana si el juego muere de golpe.
5. Rust debe **leer stdout y stderr a la vez** (lectores independientes), para que ningún pipe se llene y bloquee la JVM.
6. Antes de integrar Fabric Loader sin Knot, hacer una **prueba pequeña aislada fuera del juego**. Si las APIs internas no lo permiten, detenerse y explicar las alternativas.

## 2. Arquitectura aprobada

```text
┌──────────────────────────── Horizon (proceso del juego, Rust) ────────────────────────────┐
│                                                                                            │
│  mod nativo `ferroloom` (híbrido de horizon-mod-template)                                 │
│  ┌──────────────────────────────┐   buffer de logs + reenvío    ┌───────────────────────┐  │
│  │ Hooks::register              │ ─────────────────────────────▶│ host.messages()       │  │
│  │  - Config                    │   (server_starting / tick)    │ .console_log(...)     │  │
│  │  - BridgeSupervisor (hilo)   │                               │ → logs/latest.log     │  │
│  │  - IPC (NDJSON)              │                               └───────────────────────┘  │
│  └──────────────┬───────────────┘                                                           │
└─────────────────┼───────────────────────────────────────────────────────────────────────────┘
                  │ stdin (órdenes) / stdout (eventos NDJSON)
                  │ stderr (líneas de log etiquetadas)
                  ▼
┌──────────────────────────── JVM separada (`java`, Java 25) ──────────────────────────────┐
│  bridge (Java, sin dependencias de Horizon)                                                │
│  ┌────────────────────┐   ┌──────────────────────────────┐   ┌────────────────────────┐  │
│  │ Main / protocolo   │──▶│ FabricRuntime                │──▶│ Fabric Loader 0.20.1   │  │
│  │ sesión, eventos    │   │ launcher propio sin Knot     │   │ descubrimiento,        │  │
│  │ logs → stderr      │   │ GameProvider mínimo          │   │ fabric.mod.json,       │  │
│  │ EOF stdin → salir  │   │                              │   │ dependencias,          │  │
│  └────────────────────┘   └──────────────────────────────┘   │ entrypoints            │  │
│                                                               └───────────┬────────────┘  │
│                                                                           │               │
│  SLF4J + Log4j2 (stderr) ◀── logs ── mod Fabric de prueba ◀── onInitialize ┘               │
└───────────────────────────────────────────────────────────────────────────────────────────┘
```

### 2.1 Mod nativo Rust (`ferroloom`)

- Parte de `horizon-mod-template`: mismo manifiesto `horizon-mod.toml`, `Cargo.toml`, `src/`, `tools/` y flujo de empaquetado `.hmod`.
- `horizon-mod.toml`: `id = "ferroloom"`, `side = "both"` (aprobado). Se elimina Veinminer.
- Responsabilidades:
  - **Configuración**: localizar el directorio de instancia con `RegistrationContext::instance_dir()`.
    - Mods Fabric: `<instancia>/fabric-mods/*.jar`.
    - Runtime Java: `<instancia>/ferroloom/bridge/`.
    - Overrides de desarrollo por variables de entorno: `FERROLOOM_FABRIC_MODS`, `FERROLOOM_BRIDGE_DIR`, `FERROLOOM_JAVA`.
  - **Ciclo de vida**: `Hooks::register` solo configura y lanza un hilo supervisor; **retorna inmediatamente sin esperar `ready`**. El hilo supervisor arranca la JVM una sola vez y registra su progreso cuando llega.
  - **Lectura concurrente de pipes**: un hilo lee stdout (eventos NDJSON) y otro lee stderr (logs etiquetados). Ambos reenvían a un canal interno; el log del juego se escribe desde esos hilos o desde un consumidor dedicado, nunca dejando un pipe sin drenar.
  - **Supervisión**: detectar salida de la JVM, timeouts y errores; si Java o el bridge faltan, registrar un error claro y **no tumbar el juego**.
  - **Logs**: reenviar los logs del bridge a `latest.log` mediante `ServerHost::messages().console_log("ferroloom", ConsoleLevel::..., line)` desde hooks de servidor (`server_starting`, `server_started`, ticks), con el logger de origen en el texto. Verificado en la Tarea 1 que **ningún hook de cliente** (`client_setup` incluido) puede escribir en `latest.log`: no hay `Host::log`/método de logging en `Host`/`ClientHost`, el crate `log` del mod es una copia estática sin logger (`max_level = Off`), y `eprintln!`/`println!` solo van a stderr/stdout. Por tanto, los logs se acumulan en un **buffer acotado** (p. ej. 256 KiB / 1024 líneas, descartando las más antiguas y contando las descartadas, que se avisan al vaciar) y se vacían desde los hooks de servidor. Los **errores se envían también a stderr inmediatamente** para que no se pierdan si nunca se abre un mundo.
  - **Apagado**: enviar `shutdown` y cerrar stdin; si el juego muere de golpe, el cierre del pipe produce EOF en la JVM y esta se cierra sola. El `Drop`/fin normal no debe dejar JVMs huérfanas.
- Módulos Rust previstos: `lib.rs` (hook y orquestación), `config.rs`, `ipc.rs` (protocolo), `bridge.rs` (supervisor, hilos de lectura y parser de logs).

### 2.2 Proceso Java (bridge)

- **Proceso separado**, lanzado con `java` (se busca en `FERROLOOM_JAVA`, `JAVA_HOME`, `PATH`). Nunca se carga una JVM dentro de Horizon ni se usa JNI.
- **Fabric Loader oficial 0.20.1** como biblioteca:
  - Descubre jars en la carpeta de mods.
  - Parsea y valida `fabric.mod.json` (esquema, id, versión, dependencias, entorno, entrypoints).
  - Resuelve dependencias contra mods incorporados mínimos (`minecraft` = versión de Horizon, `java`, `fabricloader`).
  - Instancia y ejecuta el entrypoint `main` (`net.fabricmc.api.ModInitializer`).
- **Sin Knot y sin Mixin en este hito**: se usa un launcher propio sobre las APIs internas de Loader (`FabricLoaderImpl`, `FabricLauncherBase`) que no llama a `FabricMixinBootstrap`. Antes de integrarlo en el bridge se valida en una prueba aislada; si no es viable, se para y se presentan alternativas.
- **Aislamiento de classpath**: el bridge y Fabric Loader viven en el classloader padre; los jars de mods se añaden a un `URLClassLoader` hijo al hacer `freeze()`. Los mods ven `net.fabricmc.api.*`, SLF4J y el resto del runtime, pero no al revés.
- **Logging**: `org.slf4j.LoggerFactory` + Log4j2 configurado para escribir a **stderr** con un formato estable y parseable. Los logs de Loader y de los mods se convierten en líneas de log del juego a través del supervisor (buffer + `console_log`).
- **Protocolo**: JSON por líneas (NDJSON) sobre **stdout** exclusivamente para eventos; **stdin** para órdenes. `System.out` se redirige a stderr antes de cargar mods para que un `System.out.println` de un mod no corrompa el protocolo.
- **Cierre por EOF**: un hilo dedicado lee stdin; cuando `readLine()` devuelve `null` (el proceso padre cerró el pipe o murió), dispara el apagado y termina la JVM aunque queden hilos no daemon. Un `shutdown` explícito hace lo mismo.
- **Dependencias Java**: se descargan con un script a `runtime/` (ignorado por git) y se fijan por versión y SHA-256; no se versionan jars de terceros. Los jars se construyen con `javac`/`jar` del JDK 25, sin Gradle.

#### Protocolo inicial (v1)

Rust → Java:

```json
{"type":"shutdown"}
```

Java → Rust:

```json
{"type":"hello","protocol":1,"bridge":"0.1.0","java":"25.0.5","fabricLoader":"0.20.1"}
{"type":"mod_discovered","id":"ferroloom-example","version":"1.0.0","name":"FerroLoom Example","entrypoints":{"main":["dev.ferroloom.example.ExampleMod"]}}
{"type":"entrypoint_begin","mod":"ferroloom-example","stage":"main","class":"dev.ferroloom.example.ExampleMod"}
{"type":"entrypoint_ok","mod":"ferroloom-example","stage":"main","class":"dev.ferroloom.example.ExampleMod"}
{"type":"ready","mods":1}
{"type":"error","code":"MOD_RESOLUTION","message":"..."}
```

Logs (stderr, una línea por registro):

```text
@@FERROLOOM_LOG@@ INFO  ferroloom-example - FerroLoom example mod initialized
```

El Rust reconoce ese prefijo, extrae nivel/logger/mensaje y lo reenvía al log del juego; cualquier otra línea de stderr se reenvía como diagnóstico del bridge.

### 2.3 Mod Fabric de prueba (`ferroloom-example`)

- Fuente propia en `examples/fabric-mod/`, compilada con `javac` contra el jar de Fabric Loader (solo necesita `net.fabricmc.api.ModInitializer` y SLF4J) y empaquetada como jar con `fabric.mod.json` y `META-INF/MANIFEST.MF`.
- `fabric.mod.json` mínimo con `schemaVersion: 1`, `id`, `version`, `name`, `environment: "client"`, `entrypoints.main`.
- `onInitialize()` obtiene un `Logger` de SLF4J y emite un mensaje inequívoco, por ejemplo:
  `FerroLoom example mod initialized (onInitialize)`.
- El jar construido no se versiona; el script de build lo deja en `examples/fabric-mod/build/`.

### 2.4 Distribución y rutas

El `.hmod` de Horizon no puede llevar jars ejecutables dentro (el validador los rechaza). Por tanto:

- El `.hmod` contiene solo el mod nativo Rust.
- El runtime Java (`bridge.jar` + librerías) y los mods Fabric se instalan aparte en la instancia:
  - `<instancia>/ferroloom/bridge/` → runtime Java.
  - `<instancia>/fabric-mods/` → jars Fabric.
- Un script `tools/install_dev.py` preparará una instancia de desarrollo/scratch copiando esos artefactos. En el futuro, el bridge será un componente opcional descargable, tal como describe Horizon para el puente Java.

## 3. Estructura prevista del repositorio

```text
ferroloom/                         # raíz del proyecto (nuevo repo git)
├── PLAN.md                        # este documento
├── horizon-mod.toml               # manifiesto Horizon (base: template, sin Veinminer)
├── Cargo.toml / Cargo.lock
├── README.md
├── docs/                          # notas de verificación (Tarea 1, prueba de Loader)
├── src/                           # mod nativo Rust
│   ├── lib.rs
│   ├── config.rs
│   ├── ipc.rs
│   └── bridge.rs
├── bridge/                        # fuente Java del proceso bridge (Tarea 3)
│   └── src/main/java/dev/ferroloom/bridge/...
├── examples/
│   └── fabric-mod/                # mod Fabric propio de prueba
│       ├── src/main/java/...
│       └── src/main/resources/fabric.mod.json
├── tools/                         # scripts de fetch, build, tests e instalación dev
├── runtime/                       # jars de terceros descargados (gitignored)
├── build/                         # artefactos del bridge y del mod de ejemplo (gitignored)
└── tests/                         # fixtures Java de las pruebas del bridge
```

Referencias de solo lectura que ya están en el workspace y **no** forman parte del repo: `horizon/`, `horizon-mod-template/`, `fabric-loader/`, `fabric-api/`. Se ignorarán en git.

## 4. Flujo del primer hito

1. Horizon arranca el cliente con el mod nativo `ferroloom` instalado en una instancia aislada.
2. `Hooks::register` lee la configuración, crea el supervisor y lanza el hilo; **retorna sin esperar**.
3. El supervisor lanza `java -cp <runtime>/* dev.ferroloom.bridge.Main --mods <dir> --game-dir <instancia> --side client`.
4. El bridge abre el protocolo, redirige `System.out` a stderr, arranca el hilo lector de stdin y arranca Fabric Loader sin Mixin.
5. Loader descubre `ferroloom-example.jar`, parsea su `fabric.mod.json` y emite `mod_discovered`.
6. El bridge invoca `main` → `FerroLoomExample.onInitialize()`, que escribe con SLF4J.
7. Log4j2 escribe la línea etiquetada en stderr; el hilo lector de stderr en Rust la reenvía al log del juego.
8. El bridge emite `entrypoint_ok` y `ready`; el hilo lector de stdout lo registra. El supervisor queda vivo hasta el apagado.
9. En `latest.log` de Horizon aparecen el descubrimiento, la ejecución de `onInitialize` y el mensaje del mod.
10. Al cerrar el juego, Rust envía `shutdown` y cierra stdin; si muere de golpe, stdin llega a EOF y la JVM sale sola.

## 5. Estado

### Lo que ya funciona

- `horizon-mod-template` sin cambios compila, pasa tests/clippy, genera un `.hmod` válido y carga en Horizon en una instancia aislada (listado en `Native Mods:` del crash report y `content from 2 mod(s)` en `latest.log`).
- Verificado empíricamente cómo escribe un mod nativo en `latest.log`: `log::*` no llega (copia estática sin logger), `eprintln!` solo va a stderr, y `host.messages().console_log(...)` sí escribe con prefijo `[mod_id]` desde hooks de servidor (`server_starting`/`server_started`).
- Verificado en el juego con `side = "both"` que `client_setup` (y los hooks de cliente) **no** tienen vía para escribir en `latest.log`: ni `Host::log`, ni `messages()`, ni `log_file()`, ni el crate `log`; solo `ServerHost::messages().console_log`. Decisión: `side = "both"`, buffer acotado y vaciado desde hooks de servidor, errores también a stderr.

### Tarea 1 (completada)

- [x] Resolver el error de `cargo-horizon-mod` (`calls.json: unknown asset kind "calls"`) sin cambiar el template.
- [x] Compilar `horizon-mod-template` sin cambios (`cargo horizon-mod build` / `check`).
- [x] Comprobar que el `.hmod` del template carga en Horizon usando una instancia aislada.
- [x] Verificar en `latest.log` cómo escribe el mod nativo (crate `log` o `Host::log`) con el SDK actual.
- [x] Registrar comandos, resultados y limitaciones en `PLAN.md` y en `docs/task-1.md`.

Detalle completo, comandos y extractos de logs en [`docs/task-1.md`](docs/task-1.md) (incluye el addendum de logging desde hooks de cliente). Resultado de la prueba aislada de Fabric Loader en [`docs/task-2.md`](docs/task-2.md); detalle del bridge en [`docs/task-3.md`](docs/task-3.md); supervisor Rust y verificación en juego en [`docs/task-4.md`](docs/task-4.md).

### Tarea 2 (completada, gate superado)

- [x] Prueba aislada de Fabric Loader 0.20.1 sin Knot ni Mixin fuera del juego.
- [x] Descubrimiento y validación de `fabric.mod.json` con Fabric Loader.
- [x] Ejecución de `ModInitializer.onInitialize` mediante `invokeEntrypoints("main", ...)`.
- [x] Verificado que no se cargan clases de Knot ni de Mixin (`-verbose:class`: 0 clases de `launch.knot` y 0 de `org.spongepowered`).
- [x] Validación negativa: `fabric.mod.json` inválido y dependencia ausente rechazados por Loader con errores claros.
- [x] Documentado en [`docs/task-2.md`](docs/task-2.md).

Hallazgos clave para el bridge:

- Se puede usar un launcher propio (`extends FabricLauncherBase`) con un `GameProvider` mínimo y llamar a `FabricLoaderImpl.INSTANCE.load()`, `freeze()` e `invokeEntrypoints(...)` sin Knot ni Mixin. Solo requiere `fabric-loader-0.20.1.jar` + ASM 9.10.1 (el `sponge-mixin` del instalador no se usa).
- Loader escanea `<gameDir>/mods` por defecto; `-Dfabric.modsFolder=<ruta>` permite apuntar a `<instancia>/fabric-mods` sin tocar el classpath de la JVM.
- El classpath de mods se aísla con un `URLClassLoader` hijo que implementa `addToClassPath`/`loadIntoTarget` del launcher.
- Los fallos de validación/resolución lanzan `FormattedException` y se detallan por el `LogHandler`; el bridge los mapea a `error` con `code = "MOD_RESOLUTION"`.
- Alcance de la prueba: sin clases de Minecraft, sin remapeo y sin Mixin; los mods que referencien clases de Minecraft quedan fuera de este hito.

### Tarea 3 (completada)

- [x] Bridge Java en `bridge/src/main/java/dev/ferroloom/bridge/` con launcher propio sin Knot/Mixin, `GameProvider` mínimo y classpath aislado de mods.
- [x] Protocolo NDJSON v1 en stdout: `hello`, `mod_discovered`, `entrypoint_begin`, `entrypoint_ok`, `ready`, `error`; `System.out` se redirige a stderr **antes** de cargar ningún mod.
- [x] Logging de Fabric Loader y de mods (SLF4J + Log4j2) a stderr con prefijo `@@FERROLOOM_LOG@@`; el mod de ejemplo emite `FerroLoom example mod initialized (onInitialize)`.
- [x] Cierre de la JVM con `System.exit(0)` al recibir `{"type":"shutdown"}` o EOF en stdin, aunque queden hilos no daemon abiertos.
- [x] Si `onInitialize` lanza una excepción se emite `error` con `code = "ENTRYPOINT_FAILED"`, sin `entrypoint_ok` para ese entrypoint ni `ready`; el error va también a stderr con stack trace.
- [x] Mod Fabric de ejemplo en `examples/fabric-mod/` y build a `examples/fabric-mod/build/ferroloom-example.jar` (ignorado por git).
- [x] Dependencias Java fijadas por versión y SHA-256 descargadas a `runtime/` por `tools/fetch_jvm_libs.py` (Fabric Loader 0.20.1, ASM 9.10.1, SLF4J 2.0.16, Log4j2 2.24.3; sin Mixin).
- [x] Pruebas automáticas `tools/test_bridge.py` (4 pruebas): stdout solo protocolo, `shutdown` con hilo no daemon, EOF con hilo no daemon y excepción en `onInitialize`.
- [x] Documentado en [`docs/task-3.md`](docs/task-3.md).

Detalles de comportamiento fijados para la Tarea 4:

- Si `onInitialize` falla, el bridge no emite `ready` y permanece vivo esperando `shutdown`/EOF; el supervisor Rust deberá registrar el `error` y cerrar el proceso.
- Los fallos de Loader en `load()` se reportan como `error` con `code = "MOD_RESOLUTION"`; los fallos de arranque como `code = "BRIDGE_FAILURE"`.
- Salida de ejemplo del bridge: `hello`, `mod_discovered` de `ferroloom-example`, `entrypoint_begin`, `entrypoint_ok` y `ready` con `mods: 1`; en stderr, `@@FERROLOOM_LOG@@ INFO  ferroloom-example - FerroLoom example mod initialized (onInitialize)`.

### Tarea 4 (completada)

- [x] Mod nativo Rust `ferroloom` (`horizon-mod.toml` con `id = "ferroloom"`, `side = "both"`; `Cargo.toml`, `Cargo.lock`, `src/lib.rs`, `src/config.rs`, `src/ipc.rs`, `src/bridge.rs`).
- [x] Configuración desde `RegistrationContext::instance_dir()` con `fabric-mods`, `ferroloom/bridge` y overrides `FERROLOOM_FABRIC_MODS`, `FERROLOOM_BRIDGE_DIR`, `FERROLOOM_JAVA`; búsqueda de Java en override, `JAVA_HOME` y `PATH`.
- [x] `Hooks::register` asíncrono: lanza el hilo supervisor y retorna sin esperar `ready` (probado con JVM falsa que bloquea en stdin).
- [x] Lectores concurrentes de stdout/stderr, parser NDJSON y de líneas `@@FERROLOOM_LOG@@`, buffer acotado (1024 líneas / 256 KiB, descartes contados) y errores también a stderr inmediatamente.
- [x] Volcado del buffer a `latest.log` vía `host.messages().console_log("ferroloom", ...)` en `server_starting`, `server_started`, `server_tick` y `server_stopping`.
- [x] Java ausente, bridge ausente o JVM que falla: se registra error y el juego continúa (sin pánico).
- [x] `shutdown`/EOF y timeout de 5 s: si la JVM no responde, se mata el proceso (`child.kill()` + `wait()`) y se registra el error; `Drop` solicita apagado y espera acotadamente.
- [x] Pruebas Rust: 17 tests pasan (`cargo test --offline`), incluidos Java ausente, bridge ausente, JVM que sale con error, JVM que ignora `shutdown` y es matada (PID comprobado), register no bloqueante y recorrido completo con el bridge y `ferroloom-example` reales.
- [x] `cargo fmt -- --check` y `cargo clippy --offline --all-targets -- -D warnings` sin avisos.
- [x] `horizon-mod.toml`/`.hmod` compilado y verificado (`ferroloom 0.1.0`, SHA-256 `0a5f3d42...a25606`), instalado como `native-c666da0-ef0da1562481`.
- [x] Verificación en el juego con mundo nuevo `T4` headless: `latest.log` contiene descubrimiento, `entrypoint begin/ok` y el mensaje literal `[ferroloom] ferroloom-example: FerroLoom example mod initialized (onInitialize)`; crash report lista `Native Mods: ferroloom 0.1.0, horizon_inventory 0.1.0`.
- [x] Documentado en [`docs/task-4.md`](docs/task-4.md).

### Tarea 5 (completada — cierre del primer hito)

- [x] `README.md` con requisitos y pasos desde cero para compilar, probar, instalar y verificar en el juego (y variante headless), más alcance y limitaciones actuales.
- [x] Pasos del README seguidos en un clon limpio sin checkouts de referencia, `runtime/`, `build/`, `target/` ni `.horizon/` (`<clon-limpio>`).
- [x] Verificado que `cargo horizon-mod check`, `cargo horizon-mod build` y `cargo horizon-mod check target/horizon-mod/ferroloom.hmod` funcionan directamente en la raíz del clon limpio, sin copia de staging.
- [x] Corregido un fallo intermitente de tests en el clon limpio: `ETXTBSY` ("Text file busy") al escribir scripts ejecutables mientras otros tests lanzaban procesos; los helpers de test ahora escriben a un temporal y renombran atómicamente. Sin cambios de lógica de producción ni del pin.
- [x] Reejecutados en el clon limpio: `fetch_jvm_libs.py`, `build_bridge.py`, `build_example_mod.py`, `test_bridge.py` (4 tests), `cargo test` (17 tests), `cargo fmt -- --check`, `cargo clippy --all-targets -- -D warnings`, `horizon-mod build/check`, `horizon-launcher native-build .` (`native-c666da0-1958103b1dd3`) y prueba headless con mundo nuevo `T5Clean` (mensaje de `onInitialize` en `latest.log`).
- [x] Documentado en [`docs/task-5.md`](docs/task-5.md).

**Primer hito cerrado**: el mod nativo Rust supervisa el bridge Java, Fabric Loader valida y ejecuta `ferroloom-example`, y el mensaje de `onInitialize` aparece en `latest.log` al abrir un mundo, tanto desde el workspace como desde un clon limpio.

### Tarea 6 (completada — cwd de la JVM y Log Cleaner en juego)

- [x] `src/bridge.rs`: `Command::current_dir(&config.instance_dir)` al lanzar la JVM del bridge.
- [x] Test Rust `supervised_jvm_runs_with_instance_dir_as_cwd`: una JVM falsa escribe una ruta relativa `logs/captured-cwd`; se comprueba que resuelve dentro del `instance_dir` configurado. `fake_config` crea ahora el `instance_dir`.
- [x] `cargo test --offline` (18 tests), `cargo fmt -- --check` y `cargo clippy --offline --all-targets -- -D warnings` limpios.
- [x] Log Cleaner 1.0.0 ejecutado **dentro del cliente Horizon headless** (mod nativo + bridge reales) en una instancia temporal con logs falsos, `cwd` externo centinela, ficheros protegidos y centinelas fuera de la instancia; solo borró los 3 ficheros/symlink esperados dentro de `<instance>/logs` y reescribió `<instance>/config/logcleaner.json` (detalle en la sección 12).
- [x] `.hmod`/instalación nativa actualizada con el cambio (`native-c666da0-57ba90fd5611`), sin cambiar el pin de Horizon. El jar de Log Cleaner se copió a mano en la instancia temporal desde `build/mods/`; no se versiona ni se integró aún en `tools/install_dev.py`.

### Tarea 7 (completada — comando Horizon → mod Java → chat)

- [x] Comprobado en el SDK fijado y en `horizon/` cómo se registran/ejecutan comandos nativos (`register_commands`, `run_mod_command`, `detach_reply`/`reply_later`, `server_tick`) y cuándo se llama a `register_commands`: al construir el árbol de comandos del servidor (apertura de mundo, `/reload`, data packs o `refresh_commands`), **independientemente** de que el bridge Java esté listo. Por eso el comando registrado es genérico: `floom <name:word>` y `floom <name:word> <args:text>`.
- [x] Protocolo NDJSON v2: `hello.protocol = 2`, `command_request` (`id`, `command`, `args`) y `command_response` (`ok`/`error`, truncado, códigos `BAD_REQUEST`, `NOT_READY`, `UNKNOWN_COMMAND`, `BUSY`, `HANDLER_FAILED`, `EMPTY_REPLY`), con límites de 16 KiB por línea, 1024 bytes de argumentos, 4096 bytes de respuesta y 512 bytes de error.
- [x] Supervisor Rust no bloqueante: cola de salida acotada con hilo escritor, peticiones pendientes por id monotónico (nunca reutilizado entre mundos), timeout de 5 s, entrega acotada por tick con `reply_later`, descarte de respuestas tardías/después de cerrar el mundo, y fallo inmediato "no disponible" si Java no está listo o está caído. Un handler colgado puede ocupar un hilo del pool Java tras vencer el timeout; con pool/cola llenos responde "ocupado" sin bloquear.
- [x] API Java mínima `dev.ferroloom.api` (`FerroLoomCommands.register`, `CommandHandler`, `CommandRequest`) en el jar del bridge, pool de 2 hilos daemon con cola de 16, captura de `Throwable` como `HANDLER_FAILED` y apagado sin esperar handlers.
- [x] Mod de ejemplo registra `"floom hello"` y responde `Hello, <argumento>!`; fixture de pruebas `tests/fixtures/commands` cubre éxito, excepción, vacío, largo, desconocido y `sleep`.
- [x] Pruebas: `cargo test --offline` **28 tests pasan** (timeout, caída de JVM, excepción/errores, límites, cierre de mundo/ids, recorrido completo con el bridge y el mod de ejemplo reales); `python3 tools/test_bridge.py` **6 tests pasan** (incluye excepción, límites y `BUSY`); `cargo fmt -- --check` y `cargo clippy --offline --all-targets -- -D warnings` limpios. Se serializó en tests la creación de scripts/spawn para evitar el flake `ETXTBSY`.
- [x] Verificación en juego en instancia temporal (`/tmp/ferroloom/ferroloom-t7/run2`, `native-c666da0-ac96495c9808`, protocolo v2): `/floom hello Ender` ejecutado con el command harness de Horizon (`results: [[true,1]]`) y respuesta visible en `player/logs/latest.log`: `[CHAT] Hello, Ender!`; sin procesos Java vivos al terminar (detalle en §13.8).

Trabajo restante fuera del primer hito:

- Integrar Log Cleaner en el flujo normal de instalación y decidir si se acepta que reescriba `config/logcleaner.json` en cada arranque y que el jar 1.0.0 ignore `daysOld`/`silent`.
- Cierre limpio real del cliente (GUI/headless) y prueba en juego de Java/bridge ausentes y JVM que falla (hoy cubiertos por tests Rust).
- Entrypoints `client`/`server`, aviso explícito si un mod declara Mixin y soporte de más APIs de Fabric.
- Clases de Minecraft, Fabric API real y remapeo de mods; servidor dedicado; sandbox de seguridad.
- Distribución/instalación más cómoda del runtime Java y firma del `.hmod`.
- Decidir si se sacan los checkouts de referencia de la raíz del workspace de desarrollo para poder ejecutar `cargo horizon-mod` allí sin staging (en un clon limpio ya funciona directo).

## 6. Cómo compilar y probar

> Los comandos de las tareas 1–5 están verificados; detalle en `README.md` y en `docs/task-1.md` ... `docs/task-5.md`.

### Tarea 1: template base en Horizon (verificada)

```sh
cd horizon-mod-template
cargo horizon-mod check
cargo test
cargo clippy --all-targets -- -D warnings
cargo horizon-mod build
cargo horizon-mod check target/horizon-mod/veinminer.hmod
```

Carga y prueba de logging (detalle y salida exacta en `docs/task-1.md`):

```sh
cargo install --path horizon/crates/cargo-horizon-mod --locked
horizon-prepare --prepare --prism-dir <prism-dir> --output /tmp/ferroloom/ferroloom-t1/resources
# copiar launcher home aislado y resources a versions/nightly-2026-12-20-c666da0/.local/horizon-client/26.3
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
# ejecutar versions/native-c666da0-.../horizon-client --headless ... en un run limpio
# y revisar player/logs/latest.log y player/crash-reports/*.txt
```

Resultado: `Native Mods: veinminer 0.1.0, horizon_inventory 0.1.0` en el crash report y `Horizon: content from 2 mod(s)` en `latest.log` (run1). Sonda separada en `/tmp/ferroloom/ferroloom-t1/probe-log` (fuera del repo): `log::info!`/`warn!` descartados (`max_level=Off`), `eprintln!` solo en stderr, y `host.messages().console_log("ferroloom_probe", ...)` escribiendo `[Server thread/INFO]: [ferroloom_probe] ...` en `latest.log` durante `server_starting`/`server_started` en un mundo nuevo headless.

### Tarea 2: prueba aislada de Fabric Loader sin Knot (verificada)

Se ejecutó fuera del repo en `/tmp/ferroloom/ferroloom-t2` (detalle y salidas en
[`docs/task-2.md`](docs/task-2.md)):

```sh
ASM="libs/asm-9.10.1.jar:libs/asm-analysis-9.10.1.jar:libs/asm-commons-9.10.1.jar:libs/asm-tree-9.10.1.jar:libs/asm-util-9.10.1.jar"
java -cp "build/spike:fabric-loader-0.20.1.jar:$ASM" \
  dev.ferroloom.spike.SpikeMain run
```

Exit 0: Loader descubre `ferroloom-example 1.0.0` en `run/mods/`, valida su
`fabric.mod.json`, ejecuta `onInitialize` y emite
`FerroLoom example mod initialized (onInitialize)`. `sponge-mixin` no está en el
classpath y `-verbose:class` confirma 0 clases de `launch.knot` y 0 de
`org.spongepowered`. Un `fabric.mod.json` sin `id` y un mod con dependencia ausente
son rechazados con exit 1 y errores claros de Loader.

### Tarea 3: bridge Java y mod de ejemplo (verificada)

```sh
python3 tools/fetch_jvm_libs.py
python3 tools/build_bridge.py
python3 tools/build_example_mod.py
python3 tools/test_bridge.py
```

Resultado: `All 4 bridge tests passed.` (detalle en [`docs/task-3.md`](docs/task-3.md)).
Ejecución manual con el mod de ejemplo: stdout solo contiene eventos NDJSON
(`hello`, `mod_discovered`, `entrypoint_begin`, `entrypoint_ok`, `ready`) y stderr
contiene los logs de Loader, la línea
`@@FERROLOOM_LOG@@ INFO  ferroloom-example - FerroLoom example mod initialized (onInitialize)`
y el diagnóstico de apagado.

### Tarea 4: supervisor Rust y verificación en el juego (verificada)

Pruebas y lints en la raíz del repo:

```sh
cargo fmt -- --check
cargo clippy --offline --all-targets -- -D warnings
cargo test --offline
```

Resultado: 17 tests Rust pasan (incluido el recorrido completo con el bridge y el mod
de ejemplo reales).

Empaquetado nativo: en este workspace los checkouts de referencia ignorados en la
raíz (`horizon/`, `horizon-mod-template/`, `fabric-loader/`, `fabric-api/`) impiden
ejecutar `cargo horizon-mod` directamente porque el empaquetador recorre todo el árbol
plano. Se copió solo el proyecto plano (`horizon-mod.toml`, `Cargo.toml`, `Cargo.lock`,
`src/`, `.horizon/`) a `/tmp/ferroloom/ferroloom-t4/mod/` y allí se ejecutaron:

```sh
cargo horizon-mod check
cargo horizon-mod build
cargo horizon-mod check target/horizon-mod/ferroloom.hmod
```

Resultado: `ferroloom 0.1.0 (native-mod ... for 26.3)`, SHA-256
`0a5f3d4274ed33bf33c361c2ac8cec80a23a9c8828477bc667b0ef1550a25606`.
`horizon-launcher native-build` instaló `native-c666da0-ef0da1562481`.

Verificación en el juego (detalle en [`docs/task-4.md`](docs/task-4.md)):

```sh
python3 tools/install_dev.py --instance-dir /tmp/ferroloom/ferroloom-t4/run1/game
# horizon-client --headless --world T4 --test-terrain --frames 900 --timeout-seconds 25
```

`latest.log` contiene:

```text
[02:11:38] [Server thread/INFO]: [ferroloom] mod discovered: ferroloom-example 1.0.0 (FerroLoom Example)
[02:11:38] [Server thread/INFO]: [ferroloom] entrypoint begin: ferroloom-example stage=main class=dev.ferroloom.example.FerroLoomExample
[02:11:38] [Server thread/INFO]: [ferroloom] ferroloom-example: FerroLoom example mod initialized (onInitialize)
[02:11:38] [Server thread/INFO]: [ferroloom] entrypoint ok: ferroloom-example stage=main class=dev.ferroloom.example.FerroLoomExample
[02:11:38] [Server thread/INFO]: [ferroloom] bridge ready (mods=1)
```

Limitación conocida: el cliente headless con `--timeout-seconds` no cierra limpiamente
(genera crash report y exit 1); la apertura del mundo y el volcado a `latest.log` sí
quedaron verificados, y tras el timeout no quedó ninguna JVM del bridge viva.

### Tarea 5: README y verificación en clon limpio (verificada)

Pasos seguidos en `<clon-limpio>` (detalle e incidencias en
[`docs/task-5.md`](docs/task-5.md)):

```sh
cargo horizon-mod check
python3 tools/fetch_jvm_libs.py
python3 tools/build_bridge.py
python3 tools/build_example_mod.py
python3 tools/test_bridge.py
cargo test
cargo fmt -- --check
cargo clippy --all-targets -- -D warnings
cargo horizon-mod build
cargo horizon-mod check target/horizon-mod/ferroloom.hmod
horizon-launcher native-build . --instance horizon   --version nightly-2026-12-20-c666da0 --trust-native-code --verbose
python3 tools/install_dev.py --instance-dir <run>/game
# horizon-client ... --headless --world T5Clean --test-terrain --frames 900 --timeout-seconds 25
```

Resultados: `All 4 bridge tests passed.`, 17 tests Rust, lints limpios, `.hmod`
`ferroloom 0.1.0` (30497 bytes, SHA-256 `a3c4836849f23adbcb8821acde9101d0797c665a8a0bd79260797b35db7f903f`;
la diferencia con el SHA de la Tarea 4 es solo por los cambios en helpers de test),
instalación `native-c666da0-1958103b1dd3`, y en `player/logs/latest.log`:

```text
[02:30:24] [Server thread/INFO]: [ferroloom] mod discovered: ferroloom-example 1.0.0 (FerroLoom Example)
[02:30:24] [Server thread/INFO]: [ferroloom] entrypoint begin: ferroloom-example stage=main class=dev.ferroloom.example.FerroLoomExample
[02:30:24] [Server thread/INFO]: [ferroloom] ferroloom-example: FerroLoom example mod initialized (onInitialize)
[02:30:24] [Server thread/INFO]: [ferroloom] entrypoint ok: ferroloom-example stage=main class=dev.ferroloom.example.FerroLoomExample
[02:30:24] [Server thread/INFO]: [ferroloom] bridge ready (mods=1)
```

Criterio de aceptación del hito: en `latest.log` hay una línea de descubrimiento del mod de ejemplo, otra de ejecución de su entrypoint `main` y el mensaje literal emitido por `onInitialize`. Si Java, el bridge o el jar faltan, el juego sigue arrancando y el log muestra un error de FerroLoom comprensible. **Verificado en la Tarea 4 y de nuevo en el clon limpio de la Tarea 5 para el camino feliz; los caminos de error están verificados en Rust.**

## 7. Tareas y commits pequeños

Cada tarea termina actualizando este `PLAN.md` y con un commit propio:

1. `docs: approve architecture and scope task 1` — esta actualización del plan.
2. **Tarea 1 (completada)**: `chore: verify horizon-mod-template builds and loads in Horizon` — resolver tooling, compilar template sin cambios, cargar en juego, documentar logging nativo. Sin código del bridge.
3. **Tarea 2 (completada, gate superado)**: `spike: standalone Fabric Loader without Knot` — prueba aislada; las APIs internas permiten Loader sin Knot ni Mixin, sin necesidad de alternativas.
4. **Tarea 3 (completada)**: `feat(bridge): add JVM bridge and example Fabric mod` — bridge Java, mod de ejemplo y pruebas automáticas; sin supervisor Rust.
5. **Tarea 4 (completada)**: `feat: supervise JVM bridge asynchronously from native mod` — mod nativo Rust, hilos de lectura concurrentes, buffer y hooks `console_log`, apagado con timeout y pruebas; verificado en `latest.log`.
6. **Tarea 5 (completada)**: `docs: add README and close first milestone` — README desde cero, verificación en clon limpio, corrección del test `ETXTBSY` y limitaciones actualizadas.
7. **Tarea 6 (completada)**: `fix: pin bridge JVM cwd and verify Log Cleaner in game` — `current_dir` al `instance_dir`, test Rust y verificación de Log Cleaner dentro del juego en instancia temporal.
8. **Tarea 7 (completada)**: `feat: add Horizon command bridge and Java command API` — protocolo v2, API Java mínima, comando `/floom <nombre> [argumentos]`, pruebas y verificación de `/floom hello Ender` en instancia temporal (sección 13).
9. **Tarea 8 (completada)**: `feat: add player join/leave events for Java mods` — protocolo v3, `playerSession`, API Java `FerroLoomEvents`, cola pre-ready con conteo de descartes, handler de eventos colgado aislado de comandos, saludo de `ferroloom-example`, pruebas y verificación en juego (sección 14).
10. **Tarea 9 (completada, prueba de viabilidad)**: `spike: prove Fabric API command path with local Minecraft classes` — comparación de caminos (jar local + adaptadores frente a shims propios), protocolo v4 con `fabric_commands`, comando `/saludo` con `CommandRegistrationCallback`/Brigadier/`Component` sin `dev.ferroloom.api`, pruebas de bridge y verificación en juego temporal (sección 15).
11. **Tarea 10 (completada, prueba de viabilidad de contenido)**: `spike: generate Horizon content mod from Fabric item registration` — Fabric API 26.3 real, extracción de registros de `onInitialize` y recursos del jar, generación de `.hmod` de contenido, ítem con modelo/textura/nombre/receta/pestaña verificado en Horizon temporal y roadmap de bloques/comportamiento/módulos (sección 16).
12. **Tarea 11 (completada)**: `feat: add one-command content sync for fabric-mods` — sincronización antes de abrir el juego (generar, validar, instalar y activar en `horizon-mods.txt`), regeneración solo por cambio de jar/versión, retirada selectiva al quitar un jar, fallos aislados por mod, integración en `run-test.sh` y mod del rubí instalado en `ferroloom-test` (sección 17).

## 8. Riesgos, decisiones y limitaciones actuales

- **Toolchain de Horizon (resuelto en Tarea 1)**: `cargo-horizon-mod` se reconstruyó desde `horizon/crates/cargo-horizon-mod`; el template fija `c666da0` (Minecraft 26.3) y ya verifica/compila sin cambios.
- **Recursos de juego (resuelto en Tarea 1)**: se prepararon recursos reales de 26.3 con `horizon-prepare` en `/tmp/ferroloom/ferroloom-t1/resources`; no se tocó `~/.local/share/horizon`.
- **Logging nativo (verificado en Tarea 1 y addendum)**: `log::*` en un mod nativo no escribe en `latest.log` y stderr/stdout no se vuelcan a `latest.log`. Ningún hook de cliente tiene vía de logging en el SDK; la única vía verificada es `ServerHost::messages().console_log(...)` desde hooks de servidor. `side = "both"` aprobado; los logs del bridge se guardan en un buffer acotado hasta vaciarse desde hooks de servidor, y los errores se envían también a stderr de inmediato por si nunca se abre un mundo.
- **Fabric Loader sin Knot (resuelto en Tarea 2, usado en Tarea 3)**: viable con `FabricLauncherBase` propio + `GameProvider` mínimo + `FabricLoaderImpl.load()/freeze()/invokeEntrypoints`, usando solo Loader 0.20.1 y ASM 9.10.1; sin Knot ni Mixin. Limitación: no carga clases de Minecraft ni remapea mods; los mods que las referencien quedan fuera del primer hito.
- **Dependencias Java (Tarea 3)**: `tools/fetch_jvm_libs.py` fija versión y SHA-256 de Fabric Loader 0.20.1, ASM 9.10.1, SLF4J 2.0.16 y Log4j2 2.24.3; se descargan a `runtime/` (gitignored). No se usa `sponge-mixin`.
- **Protocolo y apagado (Tarea 3)**: stdout es solo NDJSON; `System.out` se redirige a stderr antes de cargar mods. `shutdown` o EOF en stdin ejecuta `System.exit(0)` aunque queden hilos no daemon. Una excepción en `onInitialize` emite `error` (`ENTRYPOINT_FAILED`) sin `entrypoint_ok` ni `ready`, deja el bridge vivo esperando cierre y se registra en stderr. Verificado con `tools/test_bridge.py` (4 pruebas).
- **Jars de terceros**: no se versionan; se descargan con versiones y SHA-256 fijados. Los mods Fabric y el bridge no viajan dentro del `.hmod`.
- **Supervisor Rust (Tarea 4)**: `Hooks::register` lanza el hilo supervisor y retorna de inmediato; stdout/stderr se leen en hilos separados; logs van a un buffer acotado y se vuelcan con `console_log` desde `server_starting`/`server_started`/`server_tick`/`server_stopping`; los errores van también a stderr al instante. Java o bridge ausentes y JVM que falla no tumban el juego; si la JVM ignora `shutdown` durante 5 s se mata con `child.kill()` + `wait()`. `Drop` pide apagado y espera acotadamente.
- **cwd de la JVM y Log Cleaner (Tarea 6)**: la JVM se lanza con `current_dir = instance_dir`, así que rutas relativas como `logs` de Log Cleaner apuntan a la instancia y no al cwd heredado de Horizon. Verificado con un test Rust y dentro del cliente headless con un `cwd` externo centinela; Log Cleaner borró solo los ficheros/symlink coincidentes y viejos de `<instance>/logs` y reescribió `<instance>/config/logcleaner.json`, sin tocar centinelas ni rutas externas.
- **Comandos hacia Java (Tarea 7)**: protocolo v2 y API `dev.ferroloom.api` en el jar del bridge; el hilo del servidor solo encola/entrega por lotes en `server_tick`, con timeout de 5 s, ids monotónicos no reutilizados entre mundos, límites de tamaño y cola acotada. Si Java no está `ready`/está caído el comando responde "no disponible"; si el pool/cola Java está lleno responde "ocupado"; una respuesta tardía o de un mundo cerrado se descarta. Un handler lento puede ocupar un hilo del pool Java aunque el timeout ya haya respondido al jugador; el shutdown no espera a los handlers (hilos daemon + `System.exit`).
- **Empaquetado nativo (resuelto en clon limpio)**: en un clon limpio `cargo horizon-mod check/build` y `horizon-launcher native-build .` funcionan directamente sobre la raíz (verificado en Tarea 5). En el workspace de desarrollo, los checkouts de referencia ignorados en la raíz (`horizon/`, `horizon-mod-template/`, `fabric-loader/`, `fabric-api/`) hacen fallar el empaquetador si se ejecuta allí; para ese caso hay que usar una copia plana de staging o sacar los checkouts de la raíz.
- **Limitaciones actuales del primer hito**:
  - Solo se invoca el entrypoint `main` (`ModInitializer`); no se ejecutan entrypoints `client`/`server` ni Mixin. Un mod que declare `mixins` no los verá aplicados y el bridge todavía no emite un aviso específico por ello.
  - Sin clases de Minecraft, Fabric API real ni remapeo: solo funcionan mods que usen APIs estables como `net.fabricmc.api.ModInitializer` y SLF4J.
  - Sin servidor dedicado; el primer hito es lado cliente/servidor integrado de un mundo.
  - Sin sandbox de seguridad: la JVM es un proceso local normal con acceso a ficheros y red.
  - Los logs del bridge se vuelcan a `latest.log` solo desde hooks de servidor (`server_starting`, `server_started`, `server_tick`, `server_stopping`); si nunca se abre un mundo no aparecen en `latest.log`. El buffer es acotado (1024 líneas / 256 KiB, se descartan las más antiguas y se avisa al vaciar); los errores se escriben también a stderr de inmediato.
  - Las ejecuciones headless con `--timeout-seconds` no cierran limpiamente (crash report y exit 1). La apertura del mundo y el mensaje de `onInitialize` en `latest.log` están verificados; el cierre ordenado real del cliente (GUI/headless) no se ha observado en una salida limpia. `Drop`/`shutdown` y el timeout de 5 s están cubiertos por tests Rust; tras el timeout headless no quedó ninguna JVM viva (EOF en los pipes).
  - Java/bridge ausentes y JVM que falla están cubiertos por tests Rust (el juego no se cae), pero no se repitieron dentro del cliente headless.
  - El `.hmod` no va firmado y el runtime Java/mods Fabric se instalan aparte; el launcher requiere `--trust-native-code` para el mod nativo.
  - Requisitos de entorno: JDK 25, Python 3.10+, Rust con toolchain `1.99.1`, `cargo-horizon-mod` del pin y red para las descargas iniciales. `cargo test` necesita los artefactos Java construidos antes (orden del README).
  - El empaquetado `.hmod` incluye el código fuente: cambios solo en tests cambian su SHA-256 aunque no cambie la lógica (Tarea 5: `a3c48368...` frente a `0a5f3d42...` de la Tarea 4). No se cambió el pin de Horizon en la Tarea 5.

## 9. Aprobación

Arquitectura aprobada con los cambios de la sección 1. Tareas 1–5 completadas: `side = "both"` aprobado, gate de Fabric Loader sin Knot superado, bridge Java con mod de ejemplo probado, mensaje de `onInitialize` verificado en `latest.log` al abrir un mundo y pasos desde cero verificados en un clon limpio. Primer hito cerrado; pendiente de revisión.

## 10. Investigación previa a la siguiente etapa: mods Fabric para 26.3

Fecha: 2026-12-23. No se implementó nada nuevo; solo se descargaron jars y se clonaron
repositorios en `/tmp/ferroloom/mods-research/` (fuera del repo) para inspeccionarlos.
No se ha añadido ningún jar de Minecraft ni de mods al repositorio.

Metodología de búsqueda y verificación:

- Búsqueda en la API de Modrinth con facetas `versions:26.3`, `project_type:mod`,
  `categories:fabric`.
- Se descargó el jar primario de la versión 26.3 y se inspeccionó su
  `fabric.mod.json`, la lista de clases, la ausencia de configuraciones `*.mixins.json`
  y de referencias a `org/spongepowered`, y la ausencia de clases de cliente/render
  (`net/minecraft/client/**`, `com/mojang/blaze3d/**`).
- Las clases de Minecraft y Fabric API usadas se extrajeron del **constant pool** de
  todos los `.class` del jar (no solo de los `import`), y se contrastaron con el código
  de las ramas 26.3 de sus repositorios cuando existen.

### 10.1 Resumen de los 3 candidatos

| Mod | Enlaces | Licencia | Versión/jar 26.3 | Tamaño y clases | Minecraft | Fabric API | Mixin / render |
|---|---|---|---|---|---|---|---|
| **Log Cleaner** | [Modrinth](https://modrinth.com/mod/log-cleaner) · [GitHub](https://github.com/altrisi/LogCleaner) | GPL-3.0-only | `1.0.0` · `logcleaner-1.0.0.jar` · SHA-256 `ddd524aa21ed0053f149f45b8cc6212c1be718c65aef96db88a4f0354c61e798` | 5.008 B, 2 clases | **0** | **0** | No / No |
| **WITS (What Is This Structure?)** | [Modrinth](https://modrinth.com/mod/wits) · [GitHub rama 26.3](https://github.com/TelepathicGrunt/WITS/tree/26.3) | MIT | `1.4.3+26.3-fabric` · `wits-1.4.3+26.3-fabric.jar` · SHA-256 `8465842932a4ffb63dc906460d8d28c2a2c7cc48b29130a1814923646e09b2b2` | 13.572 B, 4 clases | 30 clases (comandos/estructuras) | 2 clases (command/event) | No / No |
| **CIM (Custom Item Models)** | [Modrinth](https://modrinth.com/mod/cim) · [GitHub rama 26.3](https://github.com/JustS-js/CIM/tree/26.3) | MIT | `1.0.3+26.3` · `cim-1.0.3+26.3.jar` · SHA-256 `50458a95deca3c9f2856d556d8f89e77e98db60957711dac679cf9da452e5972` | 16.735 B, 6 clases | 33 clases (items/recetas/componentes) | 2 clases (recipe/ingredient) | No / No |

Los tres jars están publicados para Fabric en Modrinth con `26.3` en sus versiones; los
de WITS y CIM tienen además rama `26.3` en GitHub con `minecraft_version=26.3`.

### 10.2 Log Cleaner

- **Enlace**: https://modrinth.com/mod/log-cleaner · https://github.com/altrisi/LogCleaner
  (`master`, commit `79573a0`). Licencia **GPL-3.0-only** (Modrinth y `LICENSE`).
- **Compatibilidad**: `fabric.mod.json` solo declara `depends.fabricloader >= 0.9.0`
  (sin `minecraft` ni `fabric-api`); Modrinth lo lista para 26.3. Es un jar de 2022,
  pero al no usar clases de Minecraft es independiente de la versión siempre que
  exista la API de `FabricLoader` usada.
- **Entrada**: `main`: `altrisi.mods.logcleaner.LogCleaner::run` (método estático; no
  implementa `ModInitializer`; Fabric Loader lo adapta con `DefaultLanguageAdapter`).
- **Clases del jar**: `LogCleaner`, `LogCleaner$Config` (2).
- **Clases de Minecraft**: **ninguna** en el constant pool.
- **Clases de Fabric API**: **ninguna**.
- **Otras APIs usadas** (verificado en el jar): `net.fabricmc.loader.api.FabricLoader`
  (`getInstance()`, `getConfigDir()`), Gson (`Gson`, `GsonBuilder`) y Log4j2 API
  (`LogManager`, `Logger`), además de `java.nio.file`/`java.util.regex`.
- **Qué hace**: crea/lee `config/logcleaner.json` y borra `logs/yyyy-MM-dd-i.log.gz`
  antiguos (`daysOld` por defecto 14), usando rutas relativas `Paths.get("logs")`.
- **Qué habría que implementar en FerroLoom para ejecutarlo**:
  1. Añadir **Gson** al runtime Java del bridge (jar fijado con versión/SHA-256 o
     reutilizar la librería local de Minecraft; hoy no está en `runtime/`). Log4j2 ya
     está en el runtime y su salida va a stderr con el formato del bridge.
  2. Comprobar que el bridge acepta un entrypoint `Clase::metodo` estático: Fabric
     Loader ya lo resuelve vía `DefaultLanguageAdapter` al pedir
     `getEntrypointContainers("main", ModInitializer.class)`, pero conviene añadir un
     test que lo verifique con este jar.
  3. Lanzar la JVM con `current_dir = <instance_dir>` (o ajustar la ruta de logs) para
     que `Paths.get("logs")` apunte a los logs de la instancia y no al cwd heredado de
     Horizon. `FabricLoader.getConfigDir()` ya resuelve `<game_dir>/config`.
  4. No necesita Mixin, clases de Minecraft ni Fabric API. Su efecto real (limpieza de
     logs) sí puede ejecutarse completamente dentro de la JVM separada; si no hay
     `logs/*.log.gz` con ese patrón, no borra nada pero `onInitialize` termina bien.
- **Nota**: es el candidato con menos riesgo y el único que puede ejecutar su lógica
  completa hoy sin resolver clases de Minecraft.

### 10.3 WITS (What Is This Structure?)

- **Enlace**: https://modrinth.com/mod/wits · https://github.com/TelepathicGrunt/WITS
  (rama `26.3`, commit `abe5067`, `fabric.mod.json` con `license: MIT`).
- **Licencia**: **MIT** (`LICENSE.txt`).
- **Compatibilidad/versión**: `1.4.3+26.3-fabric`, publicado 2026-09-15;
  `depends`: `fabricloader >=0.19.5`, `minecraft >=26.3`, `java >=25`,
  `fabric-api: *`. Sin `mixins` ni configuraciones de Mixin.
- **Entrada**: `main`: `com.telepathicgrunt.wits.fabric.entrypoints.Main` (implementa
  `ModInitializer` y registra `CommandRegistrationCallback.EVENT`).
- **Clases del jar** (4): `WITS`, `WITSCommand`, `fabric.entrypoints.Main`,
  `utils.GeneralUtils`.
- **Clases de Minecraft usadas** (30, constant pool del jar):
  ```text
  net.minecraft.ChatFormatting
  net.minecraft.commands.CommandBuildContext
  net.minecraft.commands.CommandSourceStack
  net.minecraft.commands.Commands
  net.minecraft.commands.Commands$CommandSelection
  net.minecraft.commands.arguments.DimensionArgument
  net.minecraft.commands.arguments.coordinates.Coordinates
  net.minecraft.commands.arguments.coordinates.Vec3Argument
  net.minecraft.commands.arguments.coordinates.WorldCoordinates
  net.minecraft.core.BlockPos
  net.minecraft.core.Registry
  net.minecraft.core.RegistryAccess
  net.minecraft.core.Vec3i
  net.minecraft.core.registries.Registries
  net.minecraft.network.chat.Component
  net.minecraft.network.chat.ComponentContents
  net.minecraft.network.chat.ComponentUtils
  net.minecraft.network.chat.MutableComponent
  net.minecraft.network.chat.contents.PlainTextContents
  net.minecraft.resources.Identifier
  net.minecraft.resources.ResourceKey
  net.minecraft.server.level.ServerLevel
  net.minecraft.server.level.ServerPlayer
  net.minecraft.server.permissions.PermissionCheck
  net.minecraft.server.permissions.PermissionProviderCheck
  net.minecraft.world.level.ChunkPos
  net.minecraft.world.level.StructureManager
  net.minecraft.world.level.levelgen.structure.BoundingBox
  net.minecraft.world.level.levelgen.structure.Structure
  net.minecraft.world.level.levelgen.structure.StructureStart
  ```
- **Clases de Fabric API usadas** (2, constant pool del jar):
  `net.fabricmc.fabric.api.command.v2.CommandRegistrationCallback` y
  `net.fabricmc.fabric.api.event.Event` (módulos `fabric-command-api-v2` y
  `fabric-api-base`; la implementación de `CommandRegistrationCallback` usa además
  `EventFactory`). También usa Brigadier
  (`com.mojang.brigadier.*`: `CommandDispatcher`, `CommandContext`,
  `LiteralCommandNode`, builders, `CommandSyntaxException`, etc.).
- **Qué hace**: `onInitialize()` registra un callback que, cuando se dispara, construye
  los comandos `/wits` y `/witsop` para listar estructuras en una posición usando
  `ServerLevel#structureManager()`, `RegistryAccess` y componentes de chat.
- **Qué habría que implementar en FerroLoom para ejecutarlo**:
  1. Resolver las **clases de Minecraft 26.3** desde la instalación local del usuario
     (ver §10.5), incluidas las librerías de Minecraft (Brigadier, etc.).
  2. Poner en el classpath del juego una **Fabric API 26.3** suficiente:
     `fabric-api-base` + `fabric-command-api-v2` (o stubs mínimos compatibles para
     `Event`/`EventFactory`/`CommandRegistrationCallback`), y satisfacer la dependencia
     `fabric-api: *` en la resolución de Loader (mod incorporado o jar local de Fabric
     API; nunca versionado).
  3. Para que `onInitialize()` termine basta cargar esas clases y registrar el
     callback. Para que `/wits` funcione de verdad hace falta disparar
     `CommandRegistrationCallback` al construir el dispatcher de comandos y ejecutar
     los comandos en un servidor con mundo: Fabric API lo hace con Mixin
     (`CommandsMixin`), que FerroLoom no aplica; sin Mixin habría que añadir un shim
     de eventos o integrar el dispatcher de Horizon. El bridge JVM actual no tiene
     servidor/mundo, así que en el primer paso solo se podría validar carga +
     `onInitialize` + `entrypoint_ok`, no la ejecución real del comando.

### 10.4 CIM (Custom Item Models)

- **Enlace**: https://modrinth.com/mod/cim · https://github.com/JustS-js/CIM
  (rama `26.3`, commit `e8cd014`, `fabric.mod.json` con `license: MIT`).
- **Licencia**: **MIT** (`LICENSE`).
- **Compatibilidad/versión**: `1.0.3+26.3`, publicado 2026-09-24;
  `depends`: `minecraft >=26.3`, `java >=25`, `fabric-api: *`. Sin `mixins`.
- **Entrada**: `main`: `net.just_s.CIMMod` (implementa `ModInitializer`).
- **Clases del jar** (6): `CIMMod`, `CustomItemModelSmithingRecipe`, `ModRecipes`,
  `AnyItemIngredient`, `AnyItemIngredient$Serializer`, `ModIngredients`.
- **Clases de Minecraft usadas** (33, constant pool del jar):
  ```text
  net.minecraft.Optionull
  net.minecraft.core.DefaultedRegistry
  net.minecraft.core.Holder
  net.minecraft.core.Registry
  net.minecraft.core.component.DataComponentMap
  net.minecraft.core.component.DataComponentPatch
  net.minecraft.core.component.DataComponentPatch$Builder
  net.minecraft.core.component.DataComponentType
  net.minecraft.core.component.DataComponents
  net.minecraft.core.registries.BuiltInRegistries
  net.minecraft.network.RegistryFriendlyByteBuf
  net.minecraft.network.chat.Component
  net.minecraft.network.codec.StreamCodec
  net.minecraft.network.codec.StreamDecoder
  net.minecraft.network.codec.StreamMemberEncoder
  net.minecraft.resources.Identifier
  net.minecraft.resources.ResourceKey
  net.minecraft.tags.ItemTags
  net.minecraft.tags.TagKey
  net.minecraft.world.entity.EquipmentSlot
  net.minecraft.world.item.Item
  net.minecraft.world.item.ItemStack
  net.minecraft.world.item.Items
  net.minecraft.world.item.component.CustomModelData
  net.minecraft.world.item.crafting.Ingredient
  net.minecraft.world.item.crafting.PlacementInfo
  net.minecraft.world.item.crafting.RecipeInput
  net.minecraft.world.item.crafting.RecipeSerializer
  net.minecraft.world.item.crafting.SmithingRecipe
  net.minecraft.world.item.crafting.SmithingRecipeInput
  net.minecraft.world.item.equipment.EquipmentAssets
  net.minecraft.world.item.equipment.Equippable
  net.minecraft.world.level.Level
  ```
- **Clases de Fabric API usadas** (2, constant pool del jar):
  `net.fabricmc.fabric.api.recipe.v1.ingredient.CustomIngredient` y
  `net.fabricmc.fabric.api.recipe.v1.ingredient.CustomIngredientSerializer`
  (módulo `fabric-recipe-api-v1`; su registro delega en
  `net.fabricmc.fabric.impl.recipe.ingredient.CustomIngredientImpl`).
- **Otras APIs**: DataFixerUpper (`com.mojang.serialization.*`: `Codec`, `MapCodec`,
  `RecordCodecBuilder`), SLF4J (`Logger`, `LoggerFactory`) y
  `org.jetbrains.annotations.Nullable`.
- **Qué hace**: `onInitialize()` registra un `CustomIngredientSerializer` y un
  `RecipeSerializer` de smithing en `BuiltInRegistries.RECIPE_SERIALIZER` y escribe
  `Custom Item Models loaded!` por SLF4J. El modelo personalizado se aplica después
  mediante el sistema de modelos de Minecraft (data components/recetas); el mod no
  tiene código de renderizado propio, pero su efecto visual depende del cliente de
  Minecraft y no aparecería en el renderizador Rust de Horizon sin integración aparte.
- **Qué habría que implementar en FerroLoom para ejecutarlo**:
  1. Clases de Minecraft 26.3 + librerías locales (DFU, SLF4J, etc.) en el classloader
     del juego (ver §10.5).
  2. Fabric API: `fabric-recipe-api-v1` y sus módulos/dependencias declarados
     (`fabric-networking-api-v1`, `fabric-lifecycle-events-v1` según el metadata del
     módulo) o un shim mínimo de `CustomIngredient`/`CustomIngredientSerializer`;
     satisfacer la dependencia `fabric-api: *` en Loader. Su `onInitialize` llama
     directamente a `CustomIngredientSerializer.register` y
     `Registry.register(BuiltInRegistries.RECIPE_SERIALIZER, ...)`, así que requiere
     que la inicialización estática de `BuiltInRegistries`/`Ingredient`/etc. funcione
     fuera del cliente completo; hay que probarlo con el jar real + librerías. Los
     Mixins de `fabric-recipe-api-v1` no se aplican (no son necesarios para el
     registro directo, pero sí para hooks de carga de recetas).
  3. Es el candidato más "content mod" de los tres: superficie de 33 clases de
     Minecraft y registro en registries; útil como segundo/tercer objetivo, no como
     primera prueba mínima.

### 10.5 Cómo resolver clases de Minecraft en la JVM separada sin versionar jars

Reglas: **no** copiar jars/clases de Minecraft al repo, al `.hmod`, a `runtime/` ni a
`build/`; el usuario debe tener su propia copia legal de Minecraft 26.3. El repo solo
guarda rutas de configuración, documentación y código de descubrimiento/validación.

Comprobación hecha en este entorno con una instalación local de PrismLauncher:

- Existe `~/.local/share/PrismLauncher/libraries/com/mojang/minecraft/26.3/minecraft-26.3-client.jar`
  (40 MB) y el jar contiene directamente clases con nombres como
  `net/minecraft/core/BlockPos.class`, `net/minecraft/resources/Identifier.class`,
  `net/minecraft/client/Minecraft.class` (no `net/minecraft/class_...`).
- El jar de mappings `intermediary-26.3.jar` local contiene solo la cabecera de
  `mappings/mappings.tiny`; los jars de mods Fabric 26.3 inspeccionados
  (WITS/CIM/Trodden) referencian esos mismos nombres de clase. Es decir, en 26.3 no
  hace falta remapeo de nombres para estos mods si se usa el jar de Minecraft 26.3
  correspondiente y sus librerías.
- El metadata local `~/.local/share/PrismLauncher/meta/net.minecraft/26.3.json` lista
  las 51 librerías de Minecraft (Gson 2.14.0, Guava, Brigadier, DataFixerUpper,
  Log4j, SLF4J, etc.).

Estrategia propuesta para cuando se implemente:

1. **Descubrir la instalación local en runtime** (nunca en el repo):
   - Permitir una ruta explícita por configuración/variables de entorno, por ejemplo
     `FERROLOOM_MINECRAFT_JAR` + `FERROLOOM_MINECRAFT_LIBRARIES` o
     `FERROLOOM_MINECRAFT_VERSION_JSON`.
   - O bien autodescubrir desde metadatos de launchers locales (PrismLauncher/
     MultiMC, launcher oficial) buscando la version JSON de `26.3`, su jar cliente y
     sus `libraries`; validar `id`/versión y, si es posible, SHA-1 del jar y presencia
     de clases clave (`net/minecraft/core/BlockPos.class`, etc.). Si falta o no
     coincide, emitir error claro y seguir con el juego sin ejecutar mods de Minecraft.
   - No descargar ni copiar esos jars a `runtime/`; el script de instalación solo
     escribe la ruta/configuración local. Añadir tests que fallen claramente si falta
     el jar.
2. **Construir un classloader de juego separado** en el bridge:
   - `GameClassLoader` (URLClassLoader) con el jar de Minecraft + las librerías que
     lista su version JSON (respetando reglas de OS y excluyendo duplicados de
     Log4j/SLF4J: usar una sola versión, preferible las del runtime o las de
     Minecraft de forma coherente para no tener dos bindings).
   - `ModClassLoader` (el `target` de `FabricLauncher`) como hijo del classloader de
     juego, para que los mods vean `net.fabricmc.api.*`/Fabric Loader API del padre,
     Minecraft y las librerías, pero Minecraft no vea las clases de los mods.
   - El bridge no debe cargar clases de Minecraft por accidente; el launcher expone
     `getTargetClassLoader()` con esa jerarquía y `getClassPath` incluye las rutas de
     juego solo para Loader (sin tocar el classpath de la JVM del bridge).
3. **Remapping**: para 26.3 el jar local está desobfuscado y los mods de Modrinth
   inspeccionados usan esos nombres; no se necesita remapear. Si en el futuro se
   soporta una versión ofuscada, habría que usar el mecanismo de mappings de Fabric
   Loader (`MappingConfiguration` con el jar de mappings de esa versión y
   `RuntimeModRemapper`/`fabric.remapClasspathFile`), manteniendo igualmente mappings
   y jars fuera del repo.
4. **Fabric API**: para mods que la declaran (`fabric-api: *`), decidir entre incluir
   en runtime los módulos de Fabric API que el usuario instale (jars locales, nunca en
   el repo) o escribir shims mínimos de las APIs usadas. Sin Mixin, los hooks que
   Fabric API implementa con Mixin (por ejemplo `CommandRegistrationCallback`) no se
   disparan; CIM registra directamente en `onInitialize` y WITS solo registra el
   callback, así que el alcance real de cada mod en el bridge será distinto.

### 10.6 Recomendación

**Recomiendo Log Cleaner como primer mod real para la siguiente etapa.** Es el más
pequeño (2 clases, 5 KB), no usa Mixin ni renderizado, no necesita clases de Minecraft
ni Fabric API, y aun así ejercita un jar real de Modrinth, un entrypoint estático
`Clase::metodo` adaptado por Fabric Loader, la API `FabricLoader.getConfigDir()` y una
dependencia externa (Gson). Permite cerrar el circuito "jar real de mods →
descubrimiento → `onInitialize` → log en `latest.log`" con cambios pequeños y sin
mezclarlo con la resolución de clases de Minecraft. Si la siguiente etapa debe
ejercitar sí o sí clases de Minecraft, **WITS** es el siguiente objetivo mínimo
(4 clases, 2 clases de Fabric API) una vez resuelto el classpath local; **CIM** queda
para después por su mayor superficie de registries/componentes de Minecraft.

## 11. Auditoría de seguridad de Log Cleaner y prueba en instancia temporal

Fecha: 2026-12-23. Objetivo: revisar exactamente qué ficheros puede borrar o modificar
el jar aprobado antes de integrarlo, y probarlo aislado en una instancia temporal con
logs falsos, ficheros que no debe borrar y centinelas fuera de la instancia. No se ha
implementado la carga de clases de Minecraft.

### 11.1 Revisión del código y del bytecode

Se revisó `LogCleaner.java` del repositorio (`master`, commit `79573a0`) y el bytecode
del jar publicado `logcleaner-1.0.0.jar` (5.008 B, SHA-256
`ddd524aa21ed0053f149f45b8cc6212c1be718c65aef96db88a4f0354c61e798`, descargado de
Modrinth y verificado; **no** se copia código ni jar al repo).

Hallazgo importante: **el jar publicado 1.0.0 no coincide del todo con el código del
`master` del repositorio**:

- En el jar, el umbral es siempre `Instant.now().minus(14, ChronoUnit.DAYS)`
  (constante `14` en el bytecode). No lee `config.daysOld` para decidir el borrado,
  aunque el campo exista y se serialice en el JSON.
- En el jar, `config.silent` **no** se comprueba: si borra al menos un fichero, emite
  igualmente `Successfully deleted N old log files` por Log4j. El `master` sí usa
  `config.daysOld` y `!config.silent`.
- El jar solo escribe `config/logcleaner.json` con los campos `daysOld` y `silent`
  (Gson descarta campos desconocidos del JSON existente).

### 11.2 Qué ficheros puede borrar o modificar exactamente

Rutas y reglas verificadas en fuente y bytecode:

1. **Modifica/crea** `FabricLoader.getConfigDir().resolve("logcleaner.json")`; en el
   bridge esto es `<game-dir>/config/logcleaner.json` (el directorio `config` lo crea
   `FabricLoader.getConfigDir()` si falta).
   - Lo abre con `Files.newBufferedWriter` (CREATE + TRUNCATE_EXISTING + WRITE): si
     ya existe, lo **reescribe/trunca** con JSON formateado (`daysOld`, `silent`);
     pierde campos desconocidos.
   - Si no existe, usa los valores por defecto (`daysOld=14`, `silent=false`) y lo
     crea.
   - Si el JSON es sintácticamente inválido, `Gson.fromJson` lanza una excepción no
     capturada y el entrypoint falla (`ENTRYPOINT_FAILED`); si falla la escritura,
     lanza `IllegalStateException("Failed to save config file!")`.
2. **Puede borrar** entradas **inmediatas** de `logs` relativo al **directorio de
   trabajo de la JVM** (`Paths.get("logs")`, no `game-dir`):
   - Solo nombres que cumplen exactamente la expresión regular
     `^\d{4}-\d{2}-\d{2}-\d\.log\.gz$` (un dígito tras el último guion; p. ej.
     `2026-11-01-1.log.gz`; `-10.log.gz`, `.log.gz.bak`, `latest.log`, mayúsculas,
     extensión `.log`, meses de un dígito, etc. **no** coinciden).
   - Solo si el máximo de `lastAccessTime`, `lastModifiedTime` y `creationTime` es
     estrictamente anterior a `ahora - 14 días` (el reloj real de la JVM).
   - Usa `Files.delete(path)`: borra ficheros regulares coincidentes; para un
     **symlink** coincidente, `Files.readAttributes` sigue el enlace para leer los
     atributos del destino y `Files.delete` borra **solo el symlink** (no el destino);
     un **directorio vacío** coincidente y viejo también puede borrarse; uno no vacío
     provoca `DirectoryNotEmptyException`.
   - No es recursivo: ignora `logs/sub/...`. `latest.log` no coincide con el patrón y
     nunca se abre, lee ni borra.
   - La iteración es sobre `Files.newDirectoryStream(Paths.get("logs"))`; cualquier
     `IOException` dentro del bucle (p. ej. symlink roto, directorio no vacío,
     permiso denegado) se captura fuera del bucle, se registra
     `Exception while trying to clean log files` por Log4j y **se aborta el resto del
     escaneo**. Si `logs` no existe, captura la `IOException` y el entrypoint termina
     igualmente (con ese error en el log).
3. **No modifica ninguna otra ruta**: no escribe fuera de `config/logcleaner.json`,
   no toca ficheros que no coincidan, ni rutas fuera de `logs`, ni `latest.log`.
   Su único acceso a un posible destino externo es la lectura de atributos a través
   de un symlink coincidente dentro de `logs`; no borra ni modifica el destino
   externo.

**Riesgo operativo**: `logs` es una ruta **relativa al cwd de la JVM**. Si el
supervisor no fija `current_dir` al directorio de la instancia, Log Cleaner miraría
el `logs/` del cwd heredado del proceso Horizon, que podría estar fuera de la
instancia. Antes de integrarlo hay que fijar `Command::current_dir(&instance_dir)` en
el supervisor Rust (no se ha cambiado todavía en esta tarea).

### 11.3 Prueba en instancia temporal

Se usó el bridge real (`build/bridge/ferroloom-bridge.jar` + `runtime/*.jar` + Gson
2.14.0 verificado por SHA-256; Gson añadido ahora a `tools/fetch_jvm_libs.py` con
SHA-256 fijado) ejecutado manualmente con `cwd` = directorio de la instancia temporal,
`--game-dir` = instancia temporal y `--mods` = `fabric-mods` temporal que contenía el
jar de Log Cleaner descargado con SHA-256 verificado. El jar se descarga a
`build/mods/` (ignorado por git) mediante `tools/fetch_mods.py`; no se versiona.

Fixtures dentro de una raíz temporal fuera del repo (`/tmp/ferroloom/...`, borrada
después):

- `instance/logs/2026-11-01-1.log.gz` y `2025-12-31-0.log.gz`: coinciden con el patrón
  (borrables si son viejos).
- `instance/logs/2025-12-30-2.log.gz`: symlink coincidente a `outside/target.log.gz`.
- Deben permanecer en `logs/`: `latest.log`, `debug.log`,
  `2026-11-01-2.log.gz.bak`, `2026-11-01-10.log.gz`, `2026-11-01-1.log`,
  `2026-11-01-1.LOG.GZ`, `2026-1-01-1.log.gz`, `nested/2026-11-01-1.log.gz`,
  `notes.txt`.
- También deben permanecer: `instance/2026-11-01-1.log.gz` (en la raíz de la
  instancia, fuera de `logs/`), `instance/config/other-config.json`,
  `instance/saves/`.
- `instance/config/logcleaner.json` inicial:
  `{"daysOld": 7, "silent": true, "unknownField": "drop-me"}`.
- Fuera de la instancia: `outside/2026-11-01-1.log.gz`, `outside/latest.log`,
  `outside/logs/2026-11-01-1.log.gz` y `outside/target.log.gz` (destino del symlink),
  todos con contenido centinela.
- Se comparó un snapshot completo (tipo, contenido SHA-256, tamaño, mtime; symlinks)
  antes y después.

Se ejecutaron dos escenarios:

1. **Reloj normal**: el jar ve los ficheros recién creados con `creationTime` actual,
   por lo que no considera viejo ninguno y no borra nada.
2. **Reloj desplazado +40 días** (`LD_PRELOAD` mínima que suma 40 días solo a
   `CLOCK_REALTIME` del proceso Java; no se modificaron timestamps de ficheros): hace
   que los ficheros creados ahora superen el umbral fijo de 14 días del jar y ejercita
   la ruta de borrado.

Resultados (exit 0 en ambos, `entrypoint_ok` y `ready mods=1`; se vio
`mod_discovered logcleaner 1.0.0` y `entrypoint_begin/ok` con definición
`altrisi.mods.logcleaner.LogCleaner::run`):

- **Reloj normal**: `removed = []`; único fichero cambiado:
  `instance/config/logcleaner.json` reescrito como
  `{\n  "daysOld": 7,\n  "silent": true\n}` (desaparece `unknownField`); únicos
  añadidos: `instance/.fabric/processedMods/mixinextras-0.5.5-...jar` (caché del
  bridge/Fabric Loader, no de Log Cleaner). `latest.log` y todo `outside/` con
  snapshot idéntico.
- **Reloj desplazado**: `removed = ['instance/logs/2025-12-30-2.log.gz',
  'instance/logs/2025-12-31-0.log.gz', 'instance/logs/2026-11-01-1.log.gz']`
  (los dos logs viejos y el symlink; el destino `outside/target.log.gz` quedó
  intacto); `changed = ['instance/config/logcleaner.json']`; el resto de ficheros
  protegidos, `latest.log` y todo `outside/` con snapshot idéntico. Stderr:
  `@@FERROLOOM_LOG@@ INFO  Log Cleaner - Successfully deleted 3 old log files`
  (a pesar de `silent: true`, confirmando que el jar ignora `silent`).

Conclusión de seguridad: con `cwd` fijado a la instancia temporal, Log Cleaner solo
borra ficheros/symlinks/directorios vacíos coincidentes y viejos dentro de
`<cwd>/logs`, solo crea/reescribe `<game-dir>/config/logcleaner.json`, nunca toca
`latest.log` ni modifica nada fuera de la instancia. El symlink puede provocar
lectura de atributos metadata de un destino externo, pero no su borrado ni
modificación. No se ha cargado ninguna clase de Minecraft.

### 11.4 Cambios y pendientes tras la auditoría

- Hecho en esta tarea (sin cargar clases de Minecraft):
  - `tools/fetch_jvm_libs.py`: añadido Gson 2.14.0 con URL y SHA-256 fijados
    (`2cbd119bf1961c28788310963dc80ba65f58cdeec1dd139c8bdb1240faa2c36f`), necesario
    para ejecutar Log Cleaner.
  - `tools/fetch_mods.py`: descarga `logcleaner-1.0.0.jar` con URL y SHA-256 fijados
    en `build/mods/` (ignorado por git); no se versiona ni se copia su código.
- Resuelto en la Tarea 6:
  - `src/bridge.rs`: fijado `Command::current_dir(&config.instance_dir)` y añadido el test
    `supervised_jvm_runs_with_instance_dir_as_cwd` que comprueba que `logs` relativo se
    resuelve dentro de la instancia.
  - Log Cleaner verificado **dentro del juego** en una instancia temporal aislada
    (cliente Horizon headless, mod nativo y bridge reales), con resultado en la sección 12.
- Pendiente:
  - Integrar Log Cleaner en el flujo normal de instalación (hoy el jar se copia a mano en
    la instancia temporal desde `build/mods/`).
  - Decidir si se acepta que reescriba `config/logcleaner.json` en cada ejecución y que
    el jar publicado ignore `daysOld`/`silent`; documentarlo o fijar una versión distinta
    si se quiere ese comportamiento.

## 12. Tarea 6: cwd de la JVM y Log Cleaner dentro del juego

Fecha: 2026-12-23. Se fijó `current_dir` de la JVM supervisada al `instance_dir` y se
verificó Log Cleaner 1.0.0 dentro del cliente Horizon headless en una instancia
temporal con logs falsos. No se implementó la carga de clases de Minecraft, no se
cambió el pin de Horizon (`c666da0`) y no se versionó ningún jar de Minecraft ni de
mods de terceros.

### 12.1 Cambio y pruebas Rust

- `src/bridge.rs`: el `Command` de Java encadena `.current_dir(&config.instance_dir)`
  después de `--side client`.
- Test nuevo `bridge::tests::supervised_jvm_runs_with_instance_dir_as_cwd` (Unix): una
  JVM falsa ejecuta `mkdir -p logs; pwd > logs/captured-cwd`; el test lee
  `<instance_dir>/logs/captured-cwd` y comprueba que el cwd real es el `instance_dir`.
  `fake_config` crea ahora el directorio de instancia antes de lanzar el proceso.
- `cargo test --offline`: **18 tests pasan** (17 previos + el nuevo).
  `cargo fmt -- --check` y `cargo clippy --offline --all-targets -- -D warnings` sin
  avisos.

### 12.2 Verificación dentro del juego (instancia temporal)

Todo se ejecutó bajo `/tmp/ferroloom/ferroloom-t6/`, sin tocar las carpetas reales de
juego del usuario. El mod nativo se compiló en una copia plana (`mod/`) y se instaló
con `horizon-launcher native-build` en un launcher home aislado
(`native-c666da0-57ba90fd5611`). La instancia `run1/game` contiene:

- Bridge real instalado con `tools/install_dev.py --instance-dir ... --skip-example` y
  `build/mods/logcleaner-1.0.0.jar` copiado a `fabric-mods/` (SHA-256 verificado
  `ddd524aa...c61e798`); Gson 2.14.0 está en `runtime/`.
- Fixture de `game/logs/`: dos logs viejos coincidentes (`2026-11-01-1.log.gz`,
  `2025-12-31-0.log.gz`) y un symlink coincidente (`2025-12-30-2.log.gz` →
  `outside/target.log.gz`); protegidos `latest.log`, `debug.log`, `.bak`, `-10.log.gz`,
  `.log`, mayúsculas, mes de un dígito, `nested/...`, `notes.txt`, un log coincidente en
  la raíz de la instancia y `config/other-config.json`; `config/logcleaner.json` con
  `{"daysOld": 7, "silent": true, "unknownField": "drop-me"}`.
- Centinelas fuera de la instancia en `outside/` (`logs/...`, `latest.log`,
  `target.log.gz`) y en un `cwd` externo `run1/cwd/` con su propio
  `logs/2026-11-01-1.log.gz`.
- El cliente se lanzó con cwd = `run1/cwd` para detectar cualquier uso del cwd heredado.
  Para ejercitar el borrado real sin modificar timestamps se usó un wrapper como
  `FERROLOOM_JAVA` que aplica `LD_PRELOAD` de
  `/tmp/ferroloom/logcleaner-research/libfaketime_shift.so` con
  `FAKE_TIME_SHIFT_SECONDS=3456000` (+40 días) **solo al proceso Java**; Horizon no se
  desplazó.

Comando de cliente (desde `run1/cwd`, con `HORIZON_HOME`/`XDG_*` y
`--resources /tmp/ferroloom/ferroloom-t6/resources` apuntando a directorios temporales):

```sh
"$B/horizon-client" --resources /tmp/ferroloom/ferroloom-t6/resources \
  --home .../home --game-dir .../run1/game --player-dir .../run1/player \
  --headless --world LogCleanerT6 --test-terrain --frames 900 --timeout-seconds 25
```

Resultado observado (exit 1 por el timeout headless conocido, con crash report
`Native Mods: ferroloom 0.1.0, horizon_inventory 0.1.0`; tras terminar no quedó ninguna
JVM `dev.ferroloom.bridge.Main`):

- `player/logs/latest.log` contiene:
  ```text
  [ferroloom] mod discovered: logcleaner 1.0.0 (Log Cleaner)
  [ferroloom] entrypoint begin: logcleaner stage=main class=altrisi.mods.logcleaner.LogCleaner::run
  [ferroloom] Log Cleaner: Successfully deleted 3 old log files
  [ferroloom] entrypoint ok: logcleaner stage=main class=altrisi.mods.logcleaner.LogCleaner::run
  [ferroloom] bridge ready (mods=1)
  ```
- Snapshot antes/después: `removed` = exactamente los tres ficheros/symlink esperados en
  `game/logs`; `changed` = solo `game/config/logcleaner.json`
  (`{"daysOld": 7, "silent": true}`, sin `unknownField`); `added` = ninguno.
- El symlink se borró sin tocar `outside/target.log.gz`; `outside/`, `run1/cwd/logs/...`
  y todos los ficheros protegidos quedaron idénticos. No se creó `run1/cwd/config`,
  confirmando que la JVM usó `instance_dir` como cwd.

Limitaciones de esta verificación: Log Cleaner no está aún integrado en
`tools/install_dev.py` (se copió a mano en la instancia temporal) y el cliente headless
sigue saliendo con código 1 por el timeout conocido; la limpieza real de Log Cleaner,
la apertura del mundo y el volcado a `latest.log` sí quedaron verificados.

## 13. Tarea 7: comando Horizon → mod Java → chat (aprobada e implementada)

Fecha: 2026-12-23. Sección 13 aprobada con los ajustes de §13.0 e implementada. Objetivo
del primer corte: `/floom hello Ender` escrito en el chat del servidor integrado llega
a un mod Fabric propio en la JVM del bridge y su respuesta se muestra al jugador por
chat, sin Mixin, Fabric API ni clases de Minecraft. El mod de ejemplo de la Tarea 3
registra ahora el handler `floom hello`; no se añadió un jar de Minecraft ni de Fabric
API.

### 13.0 Ajustes aprobados e implementados

1. **Java no listo o caído**: si el bridge no está `Ready` (aún sin `ready`, `Failed` o
   `Stopped`), `run_mod_command` responde inmediatamente `failure("[FerroLoom] no
   disponible")` antes de hacer `detach_reply` o tocar Java. Si el `hello` declara un
   protocolo distinto de 2, también responde no disponible (bridge incompatible).
2. **Ids y respuestas tardías**: `BridgeRuntime` conserva `next_id` durante toda la vida
   del proceso de Horizon; `begin_server_session`/`end_server_session` limpian
   pendientes y entregas pero **no** reinician `next_id`. Una respuesta cuyo `id` ya no
   está pendiente (vencida, descartada o de otro mundo) se registra como log y se
   ignora.
3. **Handler colgado y pool lleno**: el timeout Rust de 5 s responde al jugador y retira
   el pendiente, pero el hilo Java que ejecuta un handler colgado puede seguir ocupado.
   El bridge usa 2 hilos daemon y cola de 16; con el pool y la cola llenos rechaza con
   `BUSY` sin bloquear, que Rust entrega como `[FerroLoom] ocupado: ...`. Rust también
   limita a 32 peticiones en vuelo y responde `[FerroLoom] ocupado: demasiadas
   peticiones en curso` antes de llamar a Java. El apagado de Java no espera handlers
   (`System.exit` con hilos daemon).
4. **`register_commands` y comando genérico**: comprobado en el SDK/Horizon que
   `register_commands` se ejecuta cuando el servidor construye su árbol de comandos
   (`build_native_commands`: apertura de mundo, `/reload`, data packs o
   `refresh_commands`), en un momento independiente del arranque asíncrono de la JVM y
   por tanto puede ocurrir antes de que Java envíe `hello`/`ready` o después de una
   caída. Por eso se registran usages genéricos `floom <name:word>` y
   `floom <name:word> <args:text>`; el handler Java se resuelve en tiempo de ejecución y
   la disponibilidad se comprueba en `run_mod_command`.

### 13.1 Lo que ofrece el SDK fijado (`c666da0`)

Comprobado en `.horizon/sdk/api/` y `horizon/` (sin ejecutar mods nuevos):

- **Registro de comandos**: hook de servidor
  `Hooks::register_commands(&self, host: &mut dyn ServerHost, event: &mut RegisterCommandsEvent<'_>)`;
  se empujan `Command::new("floom <name:word>")` y
  `Command::new("floom <name:word> <args:text>")` en `event.commands`. Se llama al
  construir el árbol del servidor (abrir mundo, `/reload`, cambio de data packs o
  `refresh_commands`), sin relación con el estado del bridge Java; hay que empujar los
  comandos en cada llamada. `word` es el nombre libre y `text` el resto de la línea
  (argumento voraz, último de la usage); `literals` es solo `["floom"]` y los valores
  llegan como argumentos `name` y opcional `args`.
- **Ejecución**: hook de servidor
  `Hooks::run_mod_command(&self, host: &mut dyn ServerHost, event: &mut RunModCommandEvent<'_>) -> Flow`.
  `event.command` es un `CommandInvocation` ya parseado (`literals`, `arguments`,
  `argument("text") -> CommandArgumentValue::String`); `event.source` es
  `CommandSource::Player { player: PlayerRef, permission }`, `Console`, `CommandBlock`,
  `CommandBlockMinecart` o `Function`. Devolver `Flow::Cancel` marca el comando como
  atendido y evita que siga a otros listeners.
- **Respuesta diferida sin bloquear**: dentro de `run_mod_command`,
  `host.commands().detach_reply() -> Option<CommandReplyHandle>` guarda la fuente del
  comando (el `PlayerRef`/UUID, consola, bloque o minecart; `None` fuera de
  `run_mod_command` y para un jugador sin jugador activo). `CommandReplyHandle` es
  `Copy`, se puede guardar y responder más tarde con
  `host.commands().reply_later(handle, Text::literal(...))` desde un tick/hook del
  servidor. El SDK entrega la respuesta como feedback: al jugador por chat (si
  `send_command_feedback` está activo), a consola/bloques según su semántica.
  `reply_later` devuelve `Result<(), CommandReplyRefusal>`:
  - `Unknown`: handle inventado, expulsado o de otra sesión/servidor;
  - `SourceGone`: el jugador ya no está en el servidor;
  - `BadText`: el componente supera 512 nodos (un `Text::literal` es 1 nodo).
- **Límite de handles**: el `ReplyBook` del servidor guarda solo los **64 handles más
  recientes por sesión de servidor**; los handles no se persisten y desaparecen con la
  sesión. Un `Text::literal` evita el límite de profundidad de componentes.
- **Ciclo de vida**: `server_started`/`server_tick` corren en el hilo del servidor;
  `server_stopping` corre al inicio del teardown con jugadores aún conectados y
  `server_stopped` al final, cuando ya no hay mundo ni acceso a red. Los hooks de
  comando y `reply_later` solo se pueden usar con servidor/mundo abierto. No hay
  `Host::log`/consola de cliente; el mod nativo ya usa el buffer y `console_log` para
  sus logs.
- **Texto**: `Text::literal(String)` tiene contenido literal sin interpretar códigos de
  formato; `TextStyle` permite color si se quiere resaltar errores. `Messages` no
  ofrece chat directo a un jugador fuera de `reply_later`/`failure`; `reply_later` es
  la vía correcta para respuestas que llegan después del comando.
- **Sin bloqueo**: el SDK no permite llamar a `reply_later` desde un hilo arbitrario;
  debe hacerse en un hook de servidor (`server_tick` es el sitio natural). Por tanto,
  el hilo servidor solo encola peticiones/entrega respuestas; la espera y la E/S con
  Java ocurren en hilos del supervisor Rust y del bridge.

### 13.2 Comando y flujo mínimo

Usos registrados en Rust (genéricos, independientes de Java):

```text
floom <name:word>
floom <name:word> <args:text>
```

- Nivel 0 (cualquier jugador), lado servidor. Solo se aceptan fuentes
  `CommandSource::Player` en este primer corte; consola, bloques, minecarts y
  funciones reciben un `failure` inmediato ("solo disponible para jugadores") sin
  llamar a Java.
- El path que se envía a Java es `floom <name>`; `args` contiene el texto de `args`
  (vacío si se usó el primer usage). Ejemplo: `/floom hello Ender` →
  `command:"floom hello"`, `args:["Ender"]`. Un `name` que no cumpla las reglas del
  path (minúsculas, sin caracteres de control) recibe error local.
- En `run_mod_command` se comprueba que el bridge esté `Ready`, que haya hueco y que la
  petición cumpla los límites; si no, se responde con `host.commands().failure(...)`
  inmediatamente (sin `detach_reply` ni petición) y se devuelve `Flow::Cancel`.
- Si se acepta: se llama a `detach_reply()` (si devuelve `None`, `failure` inmediato),
  se reserva un `id` monotónico `u64`, se guarda
  `id -> { handle, deadline, sesión }` en el estado compartido, se
  encola `{id, command:"floom hello", args:["Ender"]}` en la cola acotada de salida y
  se devuelve `Flow::Cancel` **inmediatamente**. No se escribe al pipe ni se espera a
  Java en el hilo del servidor. El writer envía los bytes desde un hilo
  `ferroloom-writer`; la respuesta se entrega en `server_tick` con `reply_later`.
- Un hilo escritor del supervisor (fuera del hilo del servidor) escribe la línea NDJSON
  a stdin de la JVM. El hilo lector de stdout sigue leyendo eventos; al recibir
  `command_response` busca el `id`, retira el pendiente y encola la entrega.
- `server_tick` (ya existente en el mod) drena como máximo un lote acotado (p. ej. 32
  entregas/timeouts por tick, sin esperas) y llama a
  `host.commands().reply_later(handle, Text::literal(texto))`. Si el puente Java no
  responde o el mundo se cierra, no hay bloqueo del tick: solo se vencen/descartan
  entradas y se responde con el error correspondiente.
- El `text` de la petición es el valor del argumento `text` ya parseado por el SDK
  (`CommandArgumentValue::String`); en el protocolo viaja como `args: ["Ender"]`. No se
  reenvía la línea cruda ni se ejecuta nada de Minecraft en Java.

### 13.3 Ampliación del protocolo NDJSON (v2)

Se sube `hello.protocol` de `1` a `2` (los eventos existentes no cambian). Rust solo
envía `command_request` si el `hello` recibido declara protocolo `2`; si el bridge es
antiguo (`protocol: 1`) el comando responde `failure` local ("bridge incompatible") y no
se manda nada que el bridge viejo pueda interpretar como `PROTOCOL` y tumbar. Java
rechaza peticiones antes de `ready` o con protocolo incorrecto con respuesta de error.

**Rust → Java** (stdin, una línea JSON por petición):

```json
{"type":"command_request","id":42,"command":"floom hello","args":["Ender"]}
```

- `type`: `"command_request"`.
- `id`: entero `u64` > 0, único y monotónico por proceso/sesión Rust; nunca se reutiliza
  al cerrar un mundo. Es la clave para relacionar respuesta y jugador.
- `command`: ruta literal canónica separada por espacios, sin `/` (`"floom hello"`).
- `args`: array de strings en orden de parseo; en este corte solo argumentos de texto
  (`word`/`text`) ya validados. El nombre del jugador no hace falta en la petición: Rust
  conserva la asociación `id -> handle` (y el jugador para diagnóstico).
- Límite de línea NDJSON: **16 KiB UTF-8** en ambos sentidos.

**Java → Rust** (stdout, una línea JSON por petición):

```json
{"type":"command_response","id":42,"status":"ok","text":"Hello, Ender!"}
{"type":"command_response","id":42,"status":"error","code":"HANDLER_FAILED","message":"IllegalStateException: boom"}
```

- `status`: `"ok"` (con `text` string; `truncated: true` opcional si se recortó) o
  `"error"` (con `code` corto en mayúsculas y `message` legible).
- Códigos de error previstos: `BAD_REQUEST` (JSON/campos/tipos/longitudes inválidos),
  `NOT_READY`, `UNKNOWN_COMMAND` (ningún handler registrado para `command`), `BUSY`
  (cola o pool de handlers lleno), `HANDLER_FAILED` (el handler lanzó `Throwable`),
  `EMPTY_REPLY` (reply nula o vacía tras normalizar).
- Una respuesta con `id` desconocido (tarde, ya vencida o de una sesión cerrada) se
  ignora y se registra como log de diagnóstico; nunca se entrega al jugador.
- Una línea de protocolo malformada o que supere 16 KiB sigue siendo un error de
  protocolo del bridge (se registra, se marcan fallidas las peticiones pendientes y se
  procede al apagado/estado `Failed` existente); un error de una petición concreta no
  debe tumbar el bridge ni cambiar `ready`.

### 13.4 API Java mínima (implementada)

Clases nuevas en el jar del bridge (`dev.ferroloom.api` y el registro interno
`dev.ferroloom.api.internal.Registry`, visibles para los mods porque el
`ModClassLoader` del bridge tiene como padre el classloader que carga el bridge; no se
añade otro jar ni dependencias). Solo JDK estándar y Gson ya presente en `runtime/`;
sin Minecraft, sin Fabric API, sin Mixin. `tools/build_example_mod.py` compila el mod de
ejemplo incluyendo el jar del bridge en el classpath.

```java
package dev.ferroloom.api;

@FunctionalInterface
public interface CommandHandler {
    /** Devuelve una línea de texto para el chat; puede lanzar una excepción. */
    String handle(CommandRequest request) throws Exception;
}

public final class CommandRequest {
    public long id();                 // id de correlación de la petición
    public String command();          // "floom hello"
    public java.util.List<String> arguments(); // inmutable; p. ej. ["Ender"]
}

public final class FerroLoomCommands {
    /** Se llama desde ModInitializer.onInitialize(), antes de ready. */
    public static void register(String command, CommandHandler handler);
}
```

- El mod Fabric de ejemplo implementa `ModInitializer.onInitialize()` y registra:
  `FerroLoomCommands.register("floom hello", req -> "Hello, " + req.arguments().get(0) + "!");`
  (con `"Hello!"` si no hay argumento). No necesita clases de Minecraft ni Fabric API.
- `register` valida la ruta (`palabras` literales en minúsculas, sin `/`, longitud
  acotada), rechaza duplicados y rechaza llamadas posteriores a `ready` con
  `IllegalStateException`/`IllegalArgumentException` claras. El registro se congela al
  emitir `ready`; un comando sin handler responde `UNKNOWN_COMMAND`.
- El bridge no invoca handlers en el hilo lector de stdin: tiene un pool fijo de
  **2 hilos daemon** y una cola acotada de **16 peticiones**. Lleno -> `BUSY`
  inmediato; el hilo de stdin sigue leyendo `shutdown`/EOF y otras peticiones. Un
  handler lento u colgado no bloquea la lectura de stdin ni el hilo servidor de
  Horizon; el timeout de Rust decide la respuesta al jugador y los hilos son daemon
  (el `System.exit` del apagado no espera por ellos).
- Un handler puede ser síncrono y devolver `String`; si lanza cualquier `Throwable`
  (`Exception` o `Error`), el bridge escribe el stack trace en stderr (que llega a
  `latest.log` por el pipeline de logs existente) y emite
  `command_response` con `status:"error", code:"HANDLER_FAILED"` y un mensaje corto;
  el bridge permanece `ready` y otros comandos siguen funcionando.
- La respuesta `String` se normaliza a una sola línea (CR/LF y controles -> espacio),
  se recorta a **4096 bytes UTF-8** en límite de carácter (añadiendo `...` y
  `truncated:true` si se recortó) y una cadena vacía es `EMPTY_REPLY`. Rust vuelve a
  aplicar el límite antes de `Text::literal`.

### 13.5 Límites concretos

| Elemento | Límite | Dónde se aplica y comportamiento |
|---|---|---|
| Argumentos (`args` concatenados) | **1024 bytes UTF-8** por petición; sin caracteres de control `< 0x20` ni `0x7F` | Rust rechaza el comando con `failure` antes de `detach_reply`/petición; Java revalida y responde `BAD_REQUEST` sin llamar al handler. |
| Ruta de comando | 128 bytes UTF-8 | Validación de `register` y de la petición (`BAD_REQUEST`). |
| Línea NDJSON de protocolo | **16384 bytes UTF-8** (sin contador de salto) | Lectores de ambos lados con lectura acotada; exceso = error de protocolo, no asignación sin límite. |
| Respuesta `text` | **4096 bytes UTF-8**, una línea | Java normaliza/recorta en límite de carácter; Rust valida/recorta de nuevo antes de `reply_later`; `Text::literal` (1 nodo). |
| Mensaje de error | 512 bytes UTF-8, una línea | Se muestra al jugador de forma concisa; stack completo solo en stderr/`latest.log`. |
| Peticiones en vuelo | **32** por sesión/supervisor | Al llegar al límite, `failure` inmediato ("demasiadas peticiones en curso") sin tocar Java. |
| Timeout por petición | **5 s** (`Instant`) | `server_tick` detecta el vencimiento, retira el pendiente y responde error al jugador si el handle sigue siendo válido; respuesta tardía se ignora. |
| Pool/cola Java | 2 hilos, 16 en cola | `BUSY` si no hay hueco; nunca se crean hilos por petición. |
| Handles del SDK | 64 más recientes por sesión | Los 32 en vuelo dejan margen, pero un handle muy antiguo puede ser expulsado si se crean >64 handles nuevos; `reply_later` devolverá `Unknown` y la respuesta se descarta con warning, nunca se pinta a otro jugador. |

### 13.6 Fallos, jugador ausente y cierre de mundo

- **Java no listo o caído antes del comando**: `run_mod_command` responde enseguida
  `failure("[FerroLoom] no disponible")` sin `detach_reply` ni petición.
- **Java no responde** (handler colgado, pipe vivo): a los 5 s `server_tick` retira el
  pendiente y envía al jugador `Text::literal("[FerroLoom] El mod Java no respondió a
  tiempo")` mediante `reply_later`. Si el jugador ya salió, `reply_later` devuelve
  `SourceGone` y solo se registra. La respuesta que llegue más tarde tiene un `id` ya
  retirado y se ignora. El hilo del handler puede seguir ocupado en Java; con el pool
  (2) y la cola (16) llenos, las peticiones siguientes reciben `BUSY` sin bloquear y el
  jugador ve `[FerroLoom] ocupado: ...`; 32 peticiones en vuelo en Rust se rechazan
  localmente con "ocupado".
- **Java se cae o se cierra**: el supervisor ya detecta salida/EOF, marca el bridge
  `Failed` y registra el error existente. Además marca fallidas todas las peticiones
  pendientes con un motivo de cierre; `server_tick` intenta avisar a cada jugador
  ("[FerroLoom] El bridge Java se cerró antes de responder") y luego las descarta. Los
  comandos nuevos reciben `failure` inmediato mientras el bridge no esté `Ready`; no se
  relanza la JVM automáticamente en este corte.
- **El mod Java lanza una excepción**: el bridge la captura (`Throwable`), escribe el
  stack trace a stderr/latest.log, responde `HANDLER_FAILED` y el jugador recibe un
  error conciso; el bridge sigue `Ready`.
- **El jugador ya salió**: al intentar `reply_later(handle, ...)`, `SourceGone` (o
  `Ok` si el gating de feedback del juego descarta el mensaje) se trata como respuesta
  no entregable: se retira el pendiente, se registra en el buffer de logs si procede y
  no se reintenta ni se envía a otro jugador. El `id`/handle no se reasigna.
- **El mundo se cerró**: al entrar en `server_stopping` se marca la sesión como
  cerrada, se vacían pendientes y cola de entregas (los handles de esa sesión ya no son
  válidos) y no se aceptan peticiones nuevas; `server_stopped` completa la limpieza.
  Cualquier `command_response` tardía de la sesión anterior tiene un `id` que ya no está
  en el mapa y se ignora; los ids no se reutilizan al abrir un mundo nuevo, así que una
  respuesta vieja no puede coincidir con un jugador nuevo. Si `reply_later` devolviera
  `Unknown` por handle expulsado/sesión cerrada, se registra y descarta.
- **Respuesta no entregable** (`reply_later` = `Unknown`/`SourceGone`/`BadText`): nunca
  se reintenta con otro handle ni se escribe en el chat de otro jugador; se registra y
  se continúa.

### 13.7 Piezas implementadas y pruebas

1. `src/ipc.rs`: `PROTOCOL_VERSION = 2`, `CommandResponse` (`ok`/`error`, `truncated`),
   `validate_command_request`, `encode_command_request`, `normalize_reply_text`, límites
   y tests de parseo/codificación/truncado.
2. `src/bridge.rs`: `OutboundState` + hilo `ferroloom-writer`, `CommandState` con
   `next_id` monotónico, sesión, pendientes y entregas; `submit_command` (sin E/S en el
   hilo llamante), `handle_command_response`, `drain_command_work` (timeouts + lote de
   entregas), `fail_pending_commands`; lector de líneas acotado a 16 KiB; tests de
   timeout/respuesta tardía, caída de JVM, mapeo de errores/truncado, cierre de mundo e
   ids no reutilizados, y línea de protocolo demasiado larga.
3. `src/lib.rs`: `register_commands` con `floom <name:word>` y
   `floom <name:word> <args:text>`; `run_mod_command` no bloqueante con comprobación de
   disponibilidad/validación y `detach_reply`; `server_tick` entrega hasta 32 respuestas
   por tick con `reply_later`; `server_starting`/`server_stopping`/`server_stopped`
   abren/cierran la sesión.
4. Bridge Java: `Bridge.PROTOCOL_VERSION = 2`, `Protocol.commandResponseOk/Error`,
   parser de stdin con Gson y límites, línea acotada, `Registry` congelado antes de
   `ready`, pool fijo de 2 hilos daemon + cola de 16, captura de `Throwable` con stack
   a stderr y `HANDLER_FAILED`; `System.exit` no espera handlers.
5. API `dev.ferroloom.api` (`FerroLoomCommands`, `CommandHandler`, `CommandRequest`) e
   implementación interna `Registry`; `examples/fabric-mod` registra `"floom hello"` y
   responde `Hello, <args[0]>!`; `tools/build_example_mod.py` y los fixtures compilan
   contra el jar del bridge.
6. Fixture `tests/fixtures/commands` y pruebas:
   - `python3 tools/test_bridge.py`: **6 tests pasan**; los dos nuevos cubren respuesta
     correcta, comando desconocido, excepción del handler (`HANDLER_FAILED` sin tumbar el
     bridge), argumentos >1024 bytes/`BAD_REQUEST`, respuesta vacía/`EMPTY_REPLY`,
     truncado a 4096 bytes, path inválido y `BUSY` con 20 peticiones `floom sleep`
     (2 en pool + 16 en cola, las demás `BUSY`; shutdown sale con handlers colgados).
   - `cargo test --offline`: **28 tests pasan**; nuevos: parseo de respuestas, límites y
     normalización (`ipc`), timeout + respuesta tardía ignorada, caída de JVM con aviso
     pendiente, mapeo de `HANDLER_FAILED`/`BUSY`/truncado, cierre de mundo + ids no
     reutilizados, línea de protocolo >límite, y recorrido completo con el bridge y el
     mod de ejemplo reales (`floom hello` → `Hello, Ender!`).
   - `cargo fmt -- --check` y `cargo clippy --offline --all-targets -- -D warnings`
     limpios. Los helpers de test toman un mutex común (`test_support`) al crear scripts
     ejecutables y lanzar procesos para evitar el flake `ETXTBSY`.

### 13.8 Verificación en juego (instancia temporal)

Ejecutada el 2026-12-23 en `/tmp/ferroloom/ferroloom-t7/run2`, con la JVM y directorios
`HORIZON_HOME`/`XDG_*` temporales, sin tocar las carpetas reales de juego. Se compiló
el mod nativo con la Tarea 7 (`horizon-launcher native-build` en el launcher home
temporal → `native-c666da0-ac96495c9808`), se instaló el bridge/ejemplo con
`tools/install_dev.py` y se ejecutó el cliente Horizon headless con el command harness
de Horizon:

```sh
# command-script.jsonl
{"op":"tick","n":20,"pace_ms":25,"record":false}
{"op":"cmd","cmd":"/floom hello Ender"}
{"op":"tick","n":40,"pace_ms":50,"record":true}
```

```sh
HORIZON_HOME=... HORIZON_NO_AUDIO=1 XDG_*=... \
HORIZON_COMMAND_SCRIPT=.../command-script.jsonl \
HORIZON_COMMAND_OUTPUT=.../command-output2.jsonl \
HORIZON_COMMAND_SIMULATION_DISTANCE=2 HORIZON_API_DISCOVERY=http://127.0.0.1:9/ \
  "$VERSION_DIR/horizon-client" --resources /tmp/ferroloom/ferroloom-t6/resources \
  --home ... --game-dir .../run2/game --player-dir .../run2/player \
  --headless --world T7Command --seed 1 --radius 2 --timeout-seconds 40
```

Resultado observado (exit 0):

- `command-output2.jsonl`:
  `{"cmd":"/floom hello Ender","messages":[],"results":[[true,1]]}` (el comando se
  ejecutó correctamente; el harness no capturó el mensaje diferido en su `messages`,
  pero el chat sí llegó al cliente).
- `player/logs/latest.log`:
  ```text
  [Server thread/INFO]: [ferroloom] bridge hello: protocol=2 bridge=0.1.0 java=25.0.5.1 fabricLoader=0.20.1
  ...
  [Server thread/INFO]: [ferroloom] bridge ready (mods=1)
  [Server thread/INFO]: [ferroloom] ferroloom-example: Handling floom hello request 1 for 'Ender'
  [Render thread/INFO]: [CHAT] Hello, Ender!
  ```
- El comando se ejecutó con el bridge ya `ready` en esta ejecución, pero
  `register_commands` se registra de forma independiente del estado de Java
  (`build_native_commands`); `run_mod_command` atendió `/floom hello Ender` y
  `server_tick` entregó la respuesta con `reply_later`.
- Sin `Mixin`/Fabric API/clases de Minecraft; no quedó ningún proceso
  `dev.ferroloom.bridge.Main` vivo al terminar.

Nota de la prueba: el primer intento con `--test-terrain` y el command harness quedó
esperando en `Selecting global world spawn...` más de dos minutos; se detuvo y la
verificación válida se hizo sin `--test-terrain` con `--seed 1 --radius 2` (mundo nuevo
`T7Command`). El cierre de esta ejecución fue limpio (exit 0).

## 14. Eventos de entrada/salida de jugadores hacia mods Java (Tarea 8, implementada)

Fecha: 2026-12-23. Sección 14 aprobada e implementada con tres ajustes obligatorios:
(1) cada entrada de jugador tiene un `playerSession` y las respuestas de una sesión
anterior se descartan aunque el UUID coincida; (2) si la cola previa a `ready` se llena
se registra cuántos eventos se descartaron; (3) un handler de eventos colgado no afecta a
los comandos ni bloquea el servidor. Sin cambios en el pin de Horizon (`c666da0`).
Verificado contra el SDK fijado en `.horizon/sdk/`.

### 14.1 Hooks y APIs disponibles en el SDK fijado

- **`player_logged_in`** (`Hooks`, lado servidor, contrato `listen`):
  `fn player_logged_in(&self, host: &mut dyn ServerHost, event: &mut PlayerLoggedInEvent<'_>)`,
  con `event.player: u128` (UUID) y `event.name: &str`. Se dispara una vez cuando el
  jugador ya entró al juego: está colocado en el mundo y listado en
  `host.players().server_players()`. En singleplayer el dueño del mundo también entra
  a su servidor integrado como un jugador más, así que el hook cubre el primer hito sin
  servidor dedicado. No hay estado de jugador intercambiado durante el hook.
- **`player_logged_out`** (`Hooks`, lado servidor, contrato `listen`, versión 2):
  `PlayerLoggedOutEvent { player: u128, name: &str }`. Se dispara por cualquier salida:
  desconexión, kick, parada o fallo del servidor. El SDK documenta que forma pareja con
  `player_logged_in` para jugadores de red; un `fake` expulsado puede tener logout sin
  login y `remove_fake` silencioso no dispara ninguno. El jugador ya salió de
  `server_players()` salvo al parar el servidor, donde todavía está listado y puede
  recibir un último mensaje.
- **`player_leaving`** (`Hooks`, lado servidor, contrato `listen`): se dispara justo
  antes de quitar al jugador, con `player`, `name` y `reason` (texto plano: razón de
  kick, `Disconnected`, `Timed out` o `Server closed`); el jugador sigue en
  `server_players()` y en su nivel, con su estado e inventario accesibles. No se dispara
  para fakes ni jugadores en transferencia. Es la opción si más adelante se quiere razón
  de salida o leer estado/inventario; para esta propuesta basta el par
  `player_logged_in`/`player_logged_out`.
- **`player_login`** (contrato `cancel`): ocurre antes de cargar el estado y de colocar
  al jugador en un nivel; el cliente aún no tiene mundo y el SDK indica que
  `PlayerRef::tell` no llega a nadie. No sirve para saludar; se deja fuera (podría ser
  una futura extensión de cancelación de entrada).
- **Envío de mensajes**:
  - `host.messages().broadcast(Text) -> Result<(), TextFormError>`: línea de sistema en
    el chat de todos los jugadores y en el log del servidor.
  - `host.players().player(uuid) -> Option<PlayerRef>` (resuelve un jugador real online
    por UUID, nunca un fake) y `PlayerRef::tell(host, Text) -> Result<bool, TextFormError>`
    (mensaje de sistema en el chat de ese jugador; `false` si ya no está). También existe
    `host.players().player_by_name(name)` y `server_players()`.
  - Ninguno de estos envíos es bloqueante; las respuestas que llegan de Java de forma
    asíncrona se entregarán desde `server_tick` en el hilo del servidor, igual que
    `reply_later` en la Tarea 7. No se guardan `PlayerRef` entre ticks: Rust guarda el
    UUID y vuelve a resolverlo al entregar.
- Orden documentado: `server_stopping` corre antes de la limpieza de jugadores y del
  guardado final, y `player_leaving` va antes de `player_logged_out`. Durante el
  teardown no se puede depender de otro `server_tick` para entregar respuestas.

### 14.2 Protocolo NDJSON v3 y API Java (implementada)

Se sube `hello.protocol` de `2` a `3`; los mensajes v2 (`command_request`/`command_response`)
siguen igual. Rust solo envía eventos si el `hello` declara protocolo `>= 3`; con un
bridge v2 los comandos siguen funcionando y los eventos se descartan con un aviso en el
log. Java rechaza eventos antes de `ready` con `NOT_READY` (aunque Rust ya los retiene
hasta `ready`, ver §14.4).

Rust -> Java (stdin, una línea NDJSON):

```json
{"type":"event_request","id":1001,"event":"player_join","playerSession":7,"player":{"uuid":"069a79f4-44e9-4726-a5be-fca90e38aaf5","name":"Ender"}}
{"type":"event_request","id":1002,"event":"player_leave","playerSession":7,"player":{"uuid":"069a79f4-44e9-4726-a5be-fca90e38aaf5","name":"Ender"}}
```

- `event`: `"player_join"` o `"player_leave"`; `playerSession` es un `u64 > 0` asignado
  por Rust en cada entrada y reutilizado en la salida correspondiente (nunca se reutiliza
  entre entradas ni mundos); `uuid` va como UUID canónico con guiones (el SDK lo da como
  `u128`; serializarlo como número perdería precisión en clientes JSON), `name` validado
  y acotado (64 bytes UTF-8). `id` es `u64 > 0`, monotónico y nunca reutilizado entre
  mundos (contador propio de eventos en esta implementación). Límite de línea:
  **16 KiB UTF-8**, igual que v2.

Java -> Rust (stdout):

```json
{"type":"event_response","id":1001,"status":"ok","messages":["Bienvenido, Ender!"]}
{"type":"event_response","id":1001,"status":"error","code":"BUSY","message":"..."}
```

- `status:"ok"` lleva `messages` (array de strings, en orden de registro de handlers;
  puede estar vacío si ningún mod respondió). Cada mensaje se normaliza a una línea y
  se recorta a **4096 bytes UTF-8** (misma regla que `command_response`); el total de la
  respuesta respeta los 16 KiB de la línea. `status:"error"` usa códigos cortos:
  `BAD_REQUEST`, `NOT_READY`, `BUSY`; un handler que lanza `Throwable` se registra en
  stderr/latest.log y se omite, sin impedir que respondan los demás handlers ni tumbar
  el bridge (un evento de jugador no es un comando del jugador: no hace falta convertir
  el fallo de un mod en error de chat).
- Si llega una respuesta con `id` desconocido, vencido o de una sesión cerrada, se
  ignora y se registra; nunca se entrega a otro jugador.

API Java propuesta en `dev.ferroloom.api` (misma línea que `FerroLoomCommands`, sin
Minecraft/Fabric API/Mixin):

```java
public final class PlayerEvent {
    public enum Kind { JOIN, LEAVE }
    public long id();
    public Kind kind();
    public long playerSessionId();
    public java.util.UUID playerUuid();
    public String playerName();
}

@FunctionalInterface
public interface PlayerEventHandler {
    /** Devuelve texto de una línea; null o vacío = sin mensaje. Puede lanzar. */
    String handle(PlayerEvent event) throws Exception;
}

public final class FerroLoomEvents {
    /** Se llaman desde ModInitializer.onInitialize(), antes de ready. */
    public static void onPlayerJoin(PlayerEventHandler handler);
    public static void onPlayerLeave(PlayerEventHandler handler);
}
```

- Se permiten varios handlers por tipo de evento; el registro se congela al emitir
  `ready` (igual que los comandos) y se rechazan llamadas posteriores o duplicados
  idénticos. Los eventos se ejecutan en **un único hilo daemon dedicado y en orden**
  (no en el pool de 2 hilos de comandos, que podría ejecutar una salida antes que una
  entrada) con cola acotada (p. ej. 32); si se llena, el bridge responde `BUSY` sin
  bloquear stdin ni los comandos. Un handler lento retrasa los eventos siguientes pero
  no la lectura de stdin ni el hilo del servidor de Horizon; al apagar no se espera a
  los handlers (`System.exit`).
- Cada entrada (`player_logged_in`) recibe un `playerSessionId` nuevo; su salida
  (`player_logged_out`) lleva el mismo id si el jugador seguía siendo el actual. Rust
  guarda `UUID -> {playerSession, activa}` y al recibir `event_response` comprueba que el
  `playerSession` del pendiente siga siendo el actual y que el estado coincida
  (`join` requiere activa; `leave` requiere inactiva). Una respuesta de una sesión
  anterior se descarta y se registra aunque el UUID haya vuelto a entrar.
- Entrega de mensajes (semántica fija y sencilla para este corte):
  - `player_join`: cada mensaje se envía al **jugador que entró** con
    `PlayerRef::tell(Text::literal(...))`, resolviendo su `PlayerRef` por UUID en el
    `server_tick` de entrega. Si ya salió, se descarta y se registra; nunca se pinta a
    otro.
  - `player_leave`: el jugador ya no está tras `player_logged_out`, así que cada
    mensaje se envía a **todos los jugadores restantes** con
    `host.messages().broadcast(Text::literal(...))` (también queda en el log del
    servidor). Si el servidor está cerrándose, no se entrega.
  - Si más adelante hace falta elegir destinatario (solo al jugador, broadcast, etc.),
    se puede añadir un `PlayerEventReply` con audiencia; no se mete en esta primera
    propuesta.

### 14.3 Flujo Rust (implementado, sin bloquear el hilo del servidor)

1. En `Hooks::register`, además de los hooks actuales, se implementan
   `player_logged_in` y `player_logged_out`. Cada hook solo construye el evento y lo
   encola en el supervisor; no hace E/S de pipes ni espera a Java.
2. Estado nuevo `EventState` (análogo a `CommandState`): sesión del mundo, cola de
   eventos pre-ready, pendientes por `id`, cola de entregas, mapa de sesiones de jugador
   y contador de descartes. Los pendientes guardan `{kind, player_session, uuid, deadline,
   world_session}`; los mensajes de entrega guardan `{kind, uuid, text}`. Límites: 32
   eventos en vuelo, cola de entregas 64, cola pre-ready 64 eventos, timeout 5 s, lote de
   32 entregas por `server_tick`.
3. `submit_player_event` solo acepta la sesión abierta y encola la línea en la cola de
   salida acotada del writer si el bridge está `Ready` y el protocolo es `>= 3`. Si la
   cola está llena, se descarta el evento y se registra un aviso (no bloquea el tick).
4. `handle_event_response` normaliza los mensajes igual que las respuestas de comando
   y los pasa a la cola de entregas; `drain_event_work` en `server_tick` vence timeouts
   y entrega con `tell`/`broadcast`. El timeout de un evento no muestra error de chat
   (solo log); el jugador no pidió nada.
5. `begin_server_session`/`end_server_session` limpian también el estado de eventos;
   los `id` siguen siendo monotónicos y no se reutilizan entre mundos. En
   `server_stopping` se cierra la sesión de eventos y no se reenvían los
   `player_logged_out` de la limpieza del servidor (no hay tick fiable para entregar
   sus respuestas); `server_stopped` termina la limpieza.

### 14.4 Eventos anteriores a que Java esté listo (implementado)

El arranque del bridge es asíncrono: `Hooks::register` solo lanza el hilo supervisor y
retorna, mientras que el mundo puede abrirse y el jugador local puede unirse antes de
que Java emita `hello`/`ready`. Además los handlers Java solo existen desde
`onInitialize`, que termina justo antes de `ready`. Por tanto no se pueden enviar
eventos en el momento en que ocurren si el bridge aún no está listo.

Implementación: **cola de espera pre-ready acotada con reproducción ordenada al recibir
`ready`**:

- Si `player_logged_in`/`player_logged_out` ocurre con el bridge `Starting` (o antes de
  `hello`), se guarda en una cola FIFO de la sesión (64 eventos; al desbordar se
  descartan los más antiguos y se cuenta un aviso). El evento incluye su `kind`, UUID,
  nombre, `playerSession` e `id` asignado en orden; no se pierde la pareja
  entrada/salida si ambos ocurren antes de `ready`. Cada descarte registra un warning
  con el contador acumulado: `"player event queue before ready full: N event(s) dropped"`.
- Al recibir `ready` con protocolo `>= 3`, Rust vuelca la cola en orden al writer; el
  hilo del servidor no espera. Si el bridge emite `error`/`Failed`/se cae o el protocolo
  es `< 3`, la cola se descarta y se registra un resumen (sin relanzar la JVM). Los
  eventos no se reenvían dos veces: el `ready` de un bridge solo se procesa una vez y la
  cola se vacía al volcarla.
- La reproducción es semánticamente "tarde": si un jugador entró y salió antes de
  `ready`, Java recibe `join` y luego `leave` en orden, pero cuando llegue la respuesta
  del `join` el jugador ya no estará y `host.players().player(uuid)` será `None`: el
  mensaje se descarta y se registra (no se manda a otro). El `leave` se difundirá a los
  jugadores presentes en ese momento si la sesión sigue abierta. Si el mundo ya se cerró
  antes del `ready`, la cola se descarta con `end_server_session`.
- Los eventos posteriores a `ready` siguen el camino directo (con la misma cola de
  salida acotada); `player_logged_in`/`out` nunca esperan al hilo de Java.

### 14.5 Ajustes aprobados e implementados

1. **`playerSession` por entrada**: `EventState.player_sessions` asigna un id nuevo en
   cada `join` y lo conserva para el `leave`; `event_request` lo incluye, `PlayerEvent`
   expone `playerSessionId()`, y `handle_event_response` valida id y estado activo/
   inactivo. Una respuesta de una sesión anterior se descarta aunque el UUID sea el
   mismo. Los ids de entrada son monotónicos y no se reutilizan entre mundos.
2. **Desbordamiento de la cola pre-ready**: al superar 64 eventos se descarta el más
   antiguo y se registra un warning con el número acumulado de eventos descartados
   (además de un resumen si el bridge falla o no soporta eventos). Probado en
   `pre_ready_event_queue_overflow_logs_dropped_count`.
3. **Handler colgado aislado**: Java usa un `ThreadPoolExecutor` de **1 hilo daemon y
   cola de 32** exclusivo para eventos (`ferroloom-event`), separado del pool de 2 hilos
   de comandos; si la cola de eventos se llena responde `BUSY` sin bloquear stdin ni los
   comandos. En Rust los hooks `player_logged_in`/`player_logged_out` solo encolan; la
   E/S ocurre en el hilo writer y las entregas salen de `server_tick` con el mismo
   patrón no bloqueante de la Tarea 7. Un handler de eventos colgado ocupa solo el hilo
   de eventos y el apagado no espera (`System.exit`/hilos daemon).

### 14.6 Implementación, pruebas y verificación (Tarea 8)

Implementado:

- `src/ipc.rs`: `PROTOCOL_VERSION = 3`, `COMMAND_PROTOCOL_VERSION = 2`,
  `EVENT_PROTOCOL_VERSION = 3`, `PlayerEventKind`, `EventResponse`, `format_uuid`,
  `encode_event_request` y parseo de `event_response` (`ok` con `messages`/`error`).
- `src/bridge.rs`: `EventState` con cola pre-ready de 64, `playerSession` por entrada,
  descarte de respuestas de sesión anterior, timeout de 5 s, entrega en lotes de 32 y
  limpieza al cerrar mundo/caer el bridge; protocolo v3 solo si el `hello` lo declara.
- `src/lib.rs`: hooks `player_logged_in` y `player_logged_out`; entrega en `server_tick`
  con `PlayerRef::tell` para `join` y `host.messages().broadcast` para `leave`; miembro
  ausente se descarta sin fuga a otro jugador.
- API Java `dev.ferroloom.api`: `FerroLoomEvents.onPlayerJoin`/`onPlayerLeave`,
  `PlayerEventHandler`, `PlayerEvent` (`id`, `kind`, `playerSessionId`, `playerUuid`,
  `playerName`); `Registry` congela el registro al emitir `ready` y rechaza handlers
  duplicados; el bridge emite `event_response` con los mensajes normalizados (4096
  bytes/mensaje, línea <= 16 KiB) y registra excepciones por handler sin impedir que
  respondan los demás.
- `examples/fabric-mod`: `ferroloom-example` registra un saludo `Welcome, <jugador>!`
  en `onPlayerJoin` además de `/floom hello`.
- Fixture nuevo `tests/fixtures/events` y dos pruebas Java en `tools/test_bridge.py`:
  respuesta con varios handlers, excepción en un handler, `BAD_REQUEST`, y handler
  colgado con `BUSY` mientras los comandos siguen respondiendo (`floom ping` → `pong`)
  y el apagado termina con el handler aún dormido.

Resultados ejecutados:

- `python3 tools/test_bridge.py`: **8 tests pasan** (`All 8 bridge tests passed.`).
- `cargo test --offline`: **36 tests pasan**; nuevos tests Rust cubren eventos antes de
  `ready` (retenidos, volcados una sola vez y en orden), desbordamiento de la cola con
  conteo de descartes, salida y reentrada rápida con el mismo UUID descartando respuestas
  de la sesión anterior, cierre de mundo y descarte de respuestas de la sesión/world
  anterior, timeout con respuesta tardía ignorada, y recorrido completo con el bridge y
  `ferroloom-example` reales enviando un `join` antes de `ready` (`Welcome, Ender!`).
- `cargo fmt -- --check` y `cargo clippy --offline --all-targets -- -D warnings`
  limpios.
- Verificación en juego temporal (`/tmp/ferroloom/ferroloom-t7/run2`, native
  `native-c666da0-b651f9914cc0`, protocolo 3): mundo nuevo `T8JoinFinal`; en
  `player/logs/latest.log` aparecen `bridge hello: protocol=3`,
  `ferroloom-example: Player Player39429 joined (session 1)` y
  `[CHAT] Welcome, Player39429!`. El cierre headless con `--timeout-seconds 25` termina
  con el timeout conocido (exit 1 y crash report) y sin JVM del bridge viva para esa
  ejecución; no se tocaron instancias reales ni mundos del usuario.
- Instancia de prueba permanente `<instancia-de-prueba>` actualizada para
  el próximo arranque: native `native-c666da0-b651f9914cc0` en su launcher home,
  `instances.json`, `run-test.sh` y README apuntando a esa versión; bridge y
  `ferroloom-example.jar` nuevos copiados a la instancia (sin Log Cleaner). El proceso
  de juego que estaba abierto con la versión anterior no se mató ni se tocó su mundo.


## 15. Tarea 9: prueba de viabilidad con APIs reales de Fabric

Fecha: 2026-12-23. Objetivo: un mod propio que use las APIs estándar de Fabric
(`CommandRegistrationCallback`, Brigadier y `Component`), **sin ningún import de
`dev.ferroloom.api`**, que registre `/saludo` y responda en el chat de Horizon. Es una
prueba de viabilidad, no la función definitiva. No se cambió el pin de Horizon
(`c666da0`); los jars de Minecraft solo se leyeron de la instalación local
(`~/.local/share/PrismLauncher/...`) en tiempo de compilación y ejecución, nunca se
copiaron al repo, al `.hmod`, a `runtime/` ni a `build/`.

### 15.1 Comparación de los dos caminos

| | Camino A: jar local de Minecraft + adaptadores | Camino B: implementaciones propias mínimas |
|---|---|---|
| Clases de Minecraft/Brigadier | Reales del jar cliente 26.3 y sus librerías locales (Brigadier 1.3.11, Gson, Guava, DFU, etc.), cargadas en un `URLClassLoader` hijo en solo lectura | Reescritura propia de cada clase/método necesario (`Component`, `Commands`, `CommandSourceStack`, `CommandDispatcher`, `LiteralArgumentBuilder`, `CommandContext`, etc.) |
| Fabric API | Adaptador propio mínimo de `net.fabricmc.fabric.api.event.Event`/`EventFactory` y `CommandRegistrationCallback` con las mismas firmas públicas; el evento se dispara desde el bridge (no hay Mixin) | Hay que reescribir también esas clases |
| Ventaja principal | Firmas y comportamiento de `Component`, Brigadier y `Commands` coinciden con los mods reales; no hay que mantener una copia de la API de Minecraft | No depende de tener Minecraft instalado; sin `Bootstrap`, sin warnings ni coste de arranque; control total del subconjunto |
| Coste observado/estimado | Para este caso: 3 clases adaptadoras de Fabric API + 1 interfaz de bridge + 1 adaptador de ejecución (`FabricCommandAdapter`). Cada clase de Minecraft adicional ya está en el jar; lo caro es dar contexto real (servidor/jugador/mundo/registros) o adaptar módulos de Fabric API | Para este caso harían falta del orden de 25–35 clases/interfaces mínimas solo para `literal().executes(...)`, `sendSuccess` y `Component.literal().getString()`. Cada argumento de Brigadier, método de `CommandSourceStack`, `Component` con estilos/traducciones o clase de Minecraft usada por un mod añade shims a mano y puede romper el binario si cambia una firma |
| Riesgos | `Bootstrap.bootStrap()` necesario antes de tocar `Commands` (~6–7 s observados); clases de Minecraft pueden pedir recursos/registros/contexto de servidor; objetos reales de jugador/mundo no existen dentro de la JVM | Los mods reales fallarán con `NoClassDefFoundError`/`NoSuchMethodError` en cuanto usen algo no reimplementado; el esfuerzo crece con cada mod/API |
| Veredicto | **Recomendado** para la capa Fabric de FerroLoom: cobertura de firmas casi completa con coste bajo por clase, y el adaptador se aísla en un classloader hijo | Útil solo como atajo para APIs muy concretas sin Minecraft local; no escala a mods reales |

### 15.2 Experimento implementado (camino A)

- `examples/real-api-mod/src/main/java/dev/ferroloom/realapi/RealApiMod.java`:
  mod estándar que declara `CommandRegistrationCallback.EVENT.register(...)`, registra
  `Commands.literal("saludo").executes(...)`, responde con
  `source.sendSuccess(() -> Component.literal("¡Hola desde Fabric real!"), false)` y
  devuelve `Command.SINGLE_SUCCESS`. Su `fabric.mod.json` declara `depends.fabric-api`.
  No importa nada de `dev.ferroloom.api`; además se compila **sin** el jar del bridge en
  el classpath del mod.
- `examples/real-api-mod/adapter/src/`: adaptadores propios mínimos de
  `Event`/`EventFactory`/`CommandRegistrationCallback` (mismo paquete y firma que
  Fabric API) y `FabricCommandAdapter`, que:
  - llama a `SharedConstants.tryDetectVersion()` + `Bootstrap.bootStrap()` (clases
    reales del jar local) antes de cargar mods;
  - crea un `CommandDispatcher<CommandSourceStack>` real, dispara
    `CommandRegistrationCallback.EVENT` con `Commands.CommandSelection.INTEGRATED` y
    devuelve los literales raíz registrados;
  - ejecuta la línea con el Brigadier real y captura mensajes con un `CommandSource`
    falso + `CommandSourceStack` real construido con nivel/mundo/servidor `null` y un
    `Component.literal("ferroloom")` como nombre.
- `tools/build_real_api_mod.py`: descubre/lee el `version JSON`, el jar cliente y las
  librerías de la instalación local (por defecto PrismLauncher 26.3; overrides
  `FERROLOOM_MINECRAFT_VERSION_JSON`, `FERROLOOM_MINECRAFT_LIBRARIES`,
  `FERROLOOM_MINECRAFT_JAR` o `FERROLOOM_MINECRAFT_CLASSPATH`). Compila solo código
  propio y escribe `build/real-api-mod/game-classpath.txt` (rutas absolutas a los jars
  locales + nuestro adaptador); no copia clases/jars de Minecraft.
- Bridge Java:
  - lee `FERROLOOM_GAME_CLASSPATH` y crea un `URLClassLoader` hijo para Minecraft +
    librerías + adaptador; el classloader de mods pasa a tenerlo como padre, así el
    bridge no carga clases de Minecraft en su propio classloader;
  - carga `FabricCommandAdapter` por reflexión, llama a `bootstrap()` antes de
    entrypoints y a `initializeCommands()` antes de `ready`;
  - solo cuando el adaptador está activo añade un mod incorporado `fabric-api`
    `0.0.0-ferroloom-adapter` para satisfacer `depends.fabric-api` (no implementa los
    módulos de Fabric API);
  - protocolo v4: nuevo evento `fabric_commands` con los literales raíz;
  - `command_request` busca primero en el dispatcher Fabric (por literal raíz) y
    responde con los mensajes capturados; el camino `dev.ferroloom.api` existente sigue
    intacto.
- Rust:
  - `ipc.rs`: `PROTOCOL_VERSION = 4`, `FABRIC_COMMAND_PROTOCOL_VERSION = 4`, parseo de
    `fabric_commands` y validación de nombres de comando raíz (minúsculas, `[a-z0-9_-]`,
    máx. 64 bytes, se rechaza `floom`).
  - `bridge.rs`: guarda los nombres anunciados y marca `refresh_pending` si el mundo ya
    está abierto; `take_fabric_commands_refresh()` solo los dispara cuando el bridge
    está `Ready` y hay sesión de servidor abierta.
  - `lib.rs`: `register_commands` añade un `Command::new(nombre)` por comando Fabric;
    `run_mod_command` reenvía esos literales por el mismo protocolo de comando; en
    `server_tick` llama a `host.commands().refresh_commands()` cuando llegan comandos
    nuevos con el mundo abierto, para reconstruir el árbol de Horizon y enviarlo a los
    jugadores.

### 15.3 Qué funcionó y qué no

Funcionó:

- Compilación del mod sin el jar del bridge (solo jar local de Minecraft + librerías +
  adaptador Fabric) y ejecución del mismo con Fabric Loader sin Knot/Mixin.
- `python3 tools/test_real_api.py`: el bridge emite `hello protocol=4`,
  `mod_discovered`, `entrypoint_ok`, `fabric_commands:["saludo"]`, `ready`; dos
  `command_request` de `saludo` responden `ok` con `¡Hola desde Fabric real!` y el
  proceso sale con código 0.
- Verificación en juego headless en `/tmp/ferroloom/ferroloom-t9/run2` (mundo nuevo
  `T9RealApi2`, native `native-c666da0-45d9c562bff8`, sin tocar instancias ni mundos
  reales):
  - `command-output2.jsonl`: `{"cmd":"/saludo","messages":[],"results":[[true,1]]}`.
  - `player/logs/latest.log`: `bridge hello: protocol=4`, `fabric commands registered:
    saludo (0 rejected)`, `bridge ready (mods=1)`, `requested command tree refresh for
    Fabric commands` y `[Render thread/INFO]: [CHAT] ¡Hola desde Fabric real!`.
  - Salida del cliente headless con código 0; no quedó ningún proceso
    `dev.ferroloom.bridge.Main` vivo.
- Pruebas: `python3 tools/test_bridge.py` (8 tests, protocolo 4),
  `python3 tools/test_real_api.py`, `cargo test --offline` (38 tests),
  `cargo fmt -- --check` y `cargo clippy --offline --all-targets -- -D warnings`
  limpios.

No funcionó / problemas observados:

- En el primer intento en juego (`run1`) el script de comandos terminó a los 6 s y el
  bridge aún no estaba listo: `Bootstrap.bootStrap()` tarda ~6,7 s y el arranque
  completo del adaptador ~7,3 s (medido fuera del juego). `/saludo` dio
  `Unknown or incomplete command` porque el comando aún no se había refrescado; no es
  un fallo de la ruta, sino de la ventana de arranque. Con 12 s de espera (`run2`)
  funcionó. Si se adopta, habrá que ocultar/avisar comandos hasta `fabric_commands` o
  asumir el retraso.
- Cargar `Commands` antes de `Bootstrap.bootStrap()` falla con
  `ExceptionInInitializerError: Not bootstrapped (called from registry
  minecraft:game_event)` y deja `BuiltInRegistries` inservible en ese proceso; hay que
  bootstrapear antes de que cualquier mod toque clases de comandos.
- El bootstrap de Minecraft imprime warnings de `sun.misc.Unsafe`/JOML a stderr, que el
  bridge reenvía como líneas `bridge: WARNING...` a `latest.log`; además cambia
  `System.err` de la JVM, de modo que el mensaje de apagado del bridge sale con el
  formato de `net.minecraft.server.LoggedPrintStream`. El protocolo stdout sigue limpio.
- El `CommandSourceStack` real se construye con jugador/mundo/servidor/permissions
  `null`. Solo funcionan mensajes capturados por `sendSuccess`/`sendFailure`/
  `sendSystemMessage`; cualquier handler que llame a `getPlayer()`, `getServer()`,
  `getLevel()`, registros, inventario, etc. fallará o necesitará un contexto real que
  no tenemos.
- Los callbacks se disparan una sola vez a mano (no hay Mixin en `Commands`) y la
  ejecución del comando corre en el pool de comandos del bridge (hilo distinto del
  servidor de Horizon). Solo es seguro para lógica pura de mensajes.
- No se cargó el jar real de Fabric API: `fabric-api` local de PrismLauncher es 26.4.1
  (no 26.3) y su implementación depende de Mixin. `CommandRegistrationCallback` es un
  adaptador nuestro con la firma pública real; `Component`, Brigadier, `Commands` y
  `CommandSourceStack` sí son clases reales del jar local 26.3.
- Solo se anuncian literales raíz: `/saludo` funciona, pero argumentos/subcomandos no
  se reflejan en el árbol de Horizon (el parseo de Horizon rechazaría argumentos antes
  de llegar al dispatcher); además no hay gestión de colisiones con comandos vanilla
  (solo se filtra `floom` y nombres inválidos).

### 15.4 Coste de cubrir más API y tipos de mods que no funcionarán

Coste previsible por camino:

- **Camino A (recomendado)**:
  - Otra clase/método de Minecraft o Brigadier que el mod use: normalmente ya está en
    el jar local; si el método solo consulta datos simples puede funcionar tal cual. Lo
    que hay que construir es el **contexto** que espera: `ServerPlayer`/`CommandSource`
    real con identidad, permisos, mundo, entidades, inventario, registros, chat,
    networking. Dar eso exige o bien reimplementar/adaptar objetos de juego en la JVM
    o bien enrutar operaciones a Horizon por protocolo; es mucho más que un stub de
    clase.
  - Otros callbacks/módulos de Fabric API: cada evento simple (p. ej. otro callback de
    registro) es un adaptador pequeño disparado desde el bridge; eventos que en Fabric
    API dependen de Mixin (la mayoría de hooks de juego, red, registros, contenido)
    requieren detectar el momento equivalente en Horizon y volver a emitirlos. Los
    módulos de Fabric API reales no cargan sin resolver antes su dependencia de Mixin y
    su versión de Minecraft.
  - Mixin/transformación de bytecode de mods o de clases de Minecraft: no está
    soportado y es un salto grande (haría falta un transformador tipo Knot/Mixin).
  - El coste fijo (~7 s de bootstrap y consumo de memoria de las librerías de
    Minecraft) se paga aunque el mod solo use comandos; habría que medir y optimizar
    (bootstrapear de forma perezosa, quizá cargando solo clases necesarias).
- **Camino B**: cada clase/método usado por un mod hay que implementarlo y mantenerlo;
  para un caso trivial son decenas de clases y para un mod real la superficie crece sin
  techo. No compensa salvo para APIs muy acotadas sin jar local.

Tipos de mods que no podrán funcionar con este enfoque tal como está:

- Mods con Mixin o transformadores de bytecode, o que dependan de módulos reales de
  Fabric API implementados con Mixin.
- Mods de contenido/juego que necesiten servidor, mundo, jugadores, entidades, bloques,
  items, recetas, registros, data packs, redes o tick real de Minecraft.
- Mods de cliente/renderizado/UI/input/sonido/recursos (no hay cliente Minecraft en la
  JVM y no se ejecutan entrypoints `client`).
- Mods que ejecuten lógica de juego en el hilo del servidor o que asuman las garantías
  de thread-safety de Minecraft (aquí los comandos corren en el pool del bridge).
- Mods con comandos con argumentos/subcomandos o permisos/selectores que dependan del
  árbol de Brigadier de Minecraft/Horizon más allá de un literal raíz.
- Mods que requieran remapeo de nombres (en 26.3 el jar local está desobfuscado y los
  mods 26.3 inspeccionados usan esos nombres; otras versiones sí necesitarían remapeo)
  o librerías nativas no presentes.
- Mods que necesiten el `fabric-api` real en tiempo de ejecución: hoy el id
  `fabric-api` es solo un mod incorporado de compatibilidad de dependencias; las clases
  de Fabric API que no sean las adaptadas no existen.


## 16. Tarea 10: mods Fabric de contenido → `.hmod` de Horizon (prueba de viabilidad)

Fecha: 2026-12-23. Objetivo: investigar los mods de contenido (`.hmod`) del SDK fijado
(`c666da0`) y demostrar con un mod propio, escrito con APIs reales de Fabric/Minecraft,
que se puede generar un `.hmod` de contenido a partir de lo que registra
`onInitialize` + los recursos de su jar, con un ítem que tenga modelo, textura, nombre,
receta y aparezca en Horizon. No se cambió el pin de Horizon; los jars de Minecraft
solo se leen de la instalación local; los `.hmod` y árboles generados no se suben al
repo (`build/` y `examples/*/build/` están ignorados).

### 16.1 Qué es un mod de contenido `.hmod` en el SDK fijado

Investigado en `horizon/docs/modpacks.md`, `horizon/docs/modding/src/how-to/content-mods.md`,
`horizon/crates/horizon-mod-package/src/` y `horizon/crates/horizon-client/src/`:

- Un `.hmod` es un **ZIP** con `horizon-mod.toml` en la raíz y, para contenido sin
  código, `assets/` y `data/`. No lleva `Cargo.toml`, `[native]`, `[wasm]` ni clases
  ejecutables (el validador rechaza `.class`, `.jar`, `.wasm`, etc.).
- Manifiesto de contenido: `id` (`[a-z0-9_]{1,64}`, también namespace), `name`,
  `version`, `description`, `authors`, `api = "0.2"`, `side = "both"`,
  `capabilities = ["registries"]` y `namespaces` opcional si el mod usa otros
  namespaces. `side = "both"` es obligatorio para contenido de registros.
- Declaraciones Horizon propias en `data/<id>/horizon/`:
  - `item/<path>.json`: `{ "template": "minecraft:<item vanilla>", ... }`; copia los
    componentes del template y permite `max_stack_size` (1–99), `rarity`,
    `components` (patch con `!minecraft:x: {}` para quitar), `crafting_remainder`,
    `block`, `arm_pose`, `shrink_after_ticks`. El template **debe** ser un ítem
    vanilla (`minecraft:...`).
  - `block/<path>.json`: `{ "template": "minecraft:<bloque vanilla>", "properties": {...},
    "item": true/false, "components": {...}, ... }`; el template define clase de
    comportamiento, estados y formas. `creative_tab/<name>.json` declara una pestaña
    nueva (`title`, `icon`, `items`); no edita pestañas vanilla por datos (para eso hay
    hooks de código).
  - `fluid/`, `entity_type/`, `mob_effect/`, `menu/`, `machine/`, etc. existen como
    otras declaraciones de contenido; tienen límites propios (p. ej. `machine/` para
    recetas de procesado de tipos propios, no comportamiento de máquina).
- Recursos estándar de Minecraft 26.3:
  - `assets/<ns>/items/<item>.json` (definición de modelo de ítem 1.21.4+/26.3, p. ej.
    `{"model":{"type":"minecraft:model","model":"<ns>:item/<item>"}}`),
  - `assets/<ns>/models/item/<item>.json` (p. ej. parent `minecraft:item/generated` y
    `textures.layer0`),
  - `assets/<ns>/textures/item/<item>.png`,
  - `assets/<ns>/lang/en_us.json` (`item.<ns>.<path>`),
  - `data/<ns>/recipe/<name>.json` (formato data pack 26.3, p. ej.
    `minecraft:crafting_shapeless` con `result: { id, count }`), `loot_table/`, `tags/`,
    `blockstates/`, `models/block/`, `textures/block/`, etc.
- Carga: el juego lee `horizon-mods/<id>.hmod` (o carpeta con `horizon-mod.toml`) al
  arrancar y solo lo activa si `horizon-mods.txt` tiene `mod.<id>:true`. La primera vez
  construye tablas/cachés (`game/.horizon-cache/mod-content/<hash>/...`) con un sello que
  hashea el ejecutable, tablas base y tamaño/mtime de cada mod; al cambiar un `.hmod` se
  regenera en el siguiente arranque. `cargo horizon-mod check <file.hmod>` valida
  manifiesto, tamaño, contenido y referencias locales (modelos/texturas/recetas/tags).
- El juego lee el contenido una vez al inicio: los mods de contenido con bloques/ítems/
  generación cargan solo al arrancar. Solo los cambios de assets de mods de contenido ya
  cargados pueden aplicarse en caliente desde pantallas; un `.hmod` nuevo o cambiado con
  registros requiere reiniciar. Un cliente y servidor deben llevar los mismos mods
  `side = "both"`.

### 16.2 Propuesta: generar el `.hmod` desde el jar y `onInitialize`

Flujo implementado en el experimento y propuesto como base para FerroLoom:

1. **Ejecutar el mod Fabric real** en la JVM del bridge con el jar local de Minecraft
   26.3 + librerías y los módulos reales de Fabric API 0.170.0+26.3 (descargados a
   `runtime/` con SHA-256 fijado por `tools/fetch_jvm_libs.py`; extraídos a
   `build/real-api-mod/fabric-api-modules/` ignorado). `BridgeGameProvider` sigue
   aportando el mod incorporado `fabric-api` para satisfacer `depends.fabric-api`.
2. **Registrar como Fabric real**: el adaptador (`FabricCommandAdapter`) reaprovecha
   `CommandRegistrationCallback` y `CreativeModeTabEvents` reales. Como no hay Mixin:
   - tras `Bootstrap.bootStrap()`, reabre los registros `MappedRegistry` con reflexión
     (`frozen = false`, `unregisteredIntrusiveHolders = new IdentityHashMap<>()`) para
     que `Registry.register(BuiltInRegistries.ITEM/BLOCK, ...)` funcione en
     `onInitialize`;
   - enlaza los componentes de datos solo de los ítems de los namespaces del mod
     filtrando las entradas de `DataComponentInitializers` y usando un
     `HolderLookup.Provider` que devuelve tags vacíos para registros dinámicos ausentes
     (necesario para que `new ItemStack(item)` y la salida de pestañas funcionen).
3. **Observar lo registrado**, no adivinar el código:
   - recorrer `BuiltInRegistries.ITEM` (y en el futuro `BLOCK` y otros registros) y
     quedarse con las entradas cuyo namespace pertenece al mod;
   - para cada ítem, capturar clase Java, `max_stack_size`, `rarity` y mapear la clase a
     un template vanilla (en este corte: `Item` → `minecraft:stick`; hay mapeos
     iniciales para espada/pico/hacha/pala/azada/tijeras/caña/arco y un fallback a
     `minecraft:stick` que se registrará en el informe);
   - disparar los callbacks reales de `CreativeModeTabEvents` para las pestañas vanilla
     estándar/registradas y capturar qué IDs añade cada callback (en 26.3 los campos de
     `CreativeModeTabs` son privados, así que el mod de ejemplo usa
     `ResourceKey.create(Registries.CREATIVE_MODE_TAB, minecraft:ingredients)`); el
     informe guarda la captura, y el generador crea una pestaña propia del mod con todos
     sus ítems porque un mod de contenido puro no puede editar pestañas vanilla.
4. **Informe de contenido**: si `FERROLOOM_CONTENT_REPORT=<ruta>` está definido, el
   bridge escribe un JSON antes de `ready` con, por mod: `id`, `version`, `name`,
   namespaces detectados en el jar (`assets/`/`data/`), lista de ítems registrados
   (`kind`, `id`, `javaClass`, `template`, `maxStackSize`, `rarity`) y
   `creativeTabItems` capturados.
5. **Generador** (`tools/generate_content_mod.py`):
   - lee `fabric.mod.json` del jar y el informe del bridge;
   - copia del jar únicamente `assets/<ns>/**` y `data/<ns>/**` de namespaces propios;
   - escribe `data/<ns>/horizon/item/<path>.json` con el template y overrides;
   - escribe una `data/<id>/horizon/creative_tab/items.json` con los ítems registrados;
   - escribe `horizon-mod.toml` con los metadatos del mod;
   - empaqueta un ZIP `.hmod` y lo valida con `cargo horizon-mod check`.
6. **Instalación**: copiar `<id>.hmod` a `<game-dir>/horizon-mods/` y poner
   `mod.<id>:true` en `horizon-mods.txt`. El generador escribe por defecto en
   `build/generated-content/<id>.hmod` y el árbol de inspección
   `build/generated-content/<id>/` (ambos ignorados por git). En una integración
   definitiva, el bridge/Rust deberían escribir el informe en un directorio de trabajo
   de la instancia y el generador ofrecer un comando/prelaunch o generar al primer
   arranque avisando de que hay que reiniciar; nunca subir el `.hmod` generado.

### 16.3 Cuándo se generan y si hace falta reiniciar

- **Generación antes de arrancar** (como en el experimento): no hace falta un reinicio
  adicional; el siguiente arranque de Horizon ya lee el `.hmod` y `horizon-mods.txt`.
- **Generación dentro del juego durante `onInitialize`**: el contenido lo lee Horizon
  al inicio, antes de que el bridge Java termine (y el bridge es asíncrono, ~7 s de
  bootstrap); un `.hmod` escrito en ese momento **no aparece en la partida actual**.
  Hace falta **reiniciar el juego** (y, si se edita un `.hmod` ya cargado, volver a
  arrancar para que el sello de caché lo regenere). En el experimento se generó antes
  de lanzar el cliente temporal.
- Añadir un mod de contenido a un mundo existente funciona al arrancar con el mod;
  quitar un mod que un mundo usaba no está resuelto por Horizon 0.2 (no hay borrado
  silencioso de contenido); para verificar se usó un mundo nuevo.
- El arranque paga la generación de tablas/caché de contenido: en la prueba `load items`
  subió de ~1,87 s a 2,70 s y el catálogo pasó de 1658 a 1659 ítems (el ítem nuevo).

### 16.4 Experimento mínimo implementado y verificado

Implementado en el repo:

- `examples/content-mod/`: mod Fabric real (`id = ferroloom_content`) con
  `fabric.mod.json`, `ContentMod` que hace `Registry.register(BuiltInRegistries.ITEM,
  ferroloom_content:ruby, new Item(new Item.Properties().setId(...)))` y
  `CreativeModeTabEvents.modifyOutputEvent(...).register(output -> output.accept(RUBY))`;
  recursos `items/ruby.json`, `models/item/ruby.json`, `lang/en_us.json`
  (`item.ferroloom_content.ruby = "Ruby"`), receta shapeless
  (`minecraft:diamond` + `minecraft:red_dye` → `ferroloom_content:ruby`) y textura
  16×16 generada por el script de build (no se versiona el PNG generado).
- `tools/fetch_jvm_libs.py`: añade Fabric API `0.170.0+26.3` con SHA-256
  `b09d2387498d66f1abaf68a88ad7d26e9f59d2a3eb75e6f7c4cd25b4972ce63b` (a `runtime/`,
  ignorado); `tools/build_real_api_mod.py` extrae los módulos internos a `build/`
  (ignorado) y compila el adaptador contra ellos; se eliminaron los adaptadores
  falsos de `Event`/`EventFactory`/`CommandRegistrationCallback` de la Tarea 9.
- `bridge/src/main/java/dev/ferroloom/bridge/ContentRegistration.java`,
  `ContentCollection.java`, `FabricContentBridge.java` y ampliación de `Bridge.java`
  para escribir el informe y de `FabricCommandAdapter.java` para registrar/observar
  contenido real.
- `tools/build_content_mod.py`, `tools/generate_content_mod.py`,
  `tools/test_content_generation.py`.

Resultados ejecutados:

- `python3 tools/test_content_generation.py`: pasa; genera un `.hmod` con exactamente
  8 entradas (`horizon-mod.toml`, `items/ruby.json`, `models/item/ruby.json`,
  `textures/item/ruby.png`, `lang/en_us.json`, `horizon/item/ruby.json`,
  `creative_tab/items.json`, `recipe/ruby.json`), sin `.class`/`.jar`.
- `cargo horizon-mod check build/generated-content/ferroloom_content.hmod`:
  `ferroloom_content 1.0.0 (mod, API 0.2, both)`, `2030 bytes`, `may add blocks, items,
  mob effects and entity types to your worlds`, `no code: content only, nothing to
  run`.
- Verificación en juego headless en `/tmp/ferroloom/ferroloom-t10/run1` (mundo nuevo
  `T10Content`, native `native-c666da0-45d9c562bff8`, sin tocar instancias ni mundos
  reales; `.hmod` generado copiado a `horizon-mods/` y `horizon-mods.txt` con
  `mod.ferroloom_content:true`):
  - `latest.log`: `Horizon: content from 3 mod(s)`, `load items: 2.70s`, sin avisos de
    modelo/textura faltantes; `player/logs/latest.log` sin errores de contenido.
  - `command-output.jsonl`:
    - `/give @s ferroloom_content:ruby 1` → `Gave 1 [Ruby] to Player87799`,
      `results:[[true,1]]`;
    - `/clear @s ferroloom_content:ruby` → `Removed 1 item(s) from player Player87799`;
    - `/recipe give @s ferroloom_content:ruby` → `Unlocked 1 recipe(s) for
      Player87799`.
  - Caché de contenido: `items.json` contiene `ferroloom_content:ruby` con
    `minecraft:item_model = ferroloom_content:ruby`, `minecraft:item_name = {
    translate: item.ferroloom_content.ruby }`, `max_stack_size 64`, `rarity common`;
    `creative-inventory.json` contiene una pestaña `CATEGORY` con id
    `ferroloom_content:items`, título `FerroLoom Content`, icono `ferroloom_content:ruby`
    y ese ítem; `horizon-mod-content-warnings.txt` está vacío; el `.hmod` se aceptó
    sin warnings.
  - El cliente headless terminó con código 0. No se observó visualmente el render del
    ítem (headless), pero el modelo/definición de ítem y la textura fueron aceptados
    por el cargador y las referencias pasaron `cargo horizon-mod check`.
- Pruebas existentes: `python3 tools/test_bridge.py` (8 tests),
  `python3 tools/test_real_api.py`, `cargo test --offline` (38 tests),
  `cargo fmt -- --check` y `cargo clippy --offline --all-targets -- -D warnings`
  limpios.

### 16.5 Qué funcionó, qué no y límites observados

Funcionó:

- Cargar Fabric API real 0.170.0+26.3 (sin Mixin) en el classloader de juego y
  ejecutar `CommandRegistrationCallback` y `CreativeModeTabEvents` reales desde el
  adaptador.
- Registrar un ítem real en `BuiltInRegistries.ITEM` en `onInitialize` y observarlo
  después en el registro; capturar la pestaña creativa y generar su declaración
  Horizon.
- Convertir automáticamente registro + recursos del jar en un `.hmod` de contenido
  válido, con modelo 26.3, textura PNG, lang, receta shapeless, declaración de ítem y
  pestaña; pasar `cargo horizon-mod check` y funcionar en Horizon (give/clear/recipe
  unlock y pestaña visible en el catálogo cacheado).

No funcionó / límites observados:

- `Bootstrap.bootStrap()` deja los registros congelados y sin `intrusive holders`;
  Fabric API lo evita con Mixin (registry-sync). Sin Mixin hubo que reabrir campos
  privados por reflexión (`frozen`, `unregisteredIntrusiveHolders`), un parche
  específico de 26.3 que puede romperse al actualizar Minecraft/Horizon.
- Los componentes de datos de los ítems no están enlazados tras el bootstrap; intentar
  construir un `ItemStack` de vanilla falla (`Components not bound yet`) y enlazar todos
  los inicializadores falla por tags/registros dinámicos ausentes (`is_fire`,
  `trim_material`). Se filtró el enlazado a los ítems del mod con un provider de tags
  vacío; un mod que inspeccione componentes de ítems vanilla durante `onInitialize`
  puede fallar.
- `CreativeModeTabs` de 26.3 tiene los campos de teclas privados; el ejemplo usa una
  `ResourceKey` explícita. Solo se disparan las pestañas estándar/registradas en el
  adaptador; un mod que edite una pestaña vanilla no se traduce a datos (se genera una
  pestaña propia del mod).
- El generador solo copia `assets/`/`data/` de los namespaces propios; tags en
  `data/minecraft/tags` o `data/c/tags`, `assets/minecraft/...` (atlases/items vanilla),
  compatibilidad de formatos antiguos de recetas/loot y recursos de otros namespaces
  requieren reglas adicionales (el SDK ya define qué se permite).
- El mapeo clase Java → template Horizon es heurístico para clases vanilla conocidas;
  componentes/overrides complejos (`FabricItem`/`FabricItemSettings` equivalentes,
  `BlockItem`, herramientas, armaduras, etc.) necesitan ampliar el mapeo o revisión
  manual. No se puede inferir comportamiento de métodos sobrescritos.
- Ids de Fabric con `-` no cumplen `[a-z0-9_]{1,64}` de Horizon; el generador se
  niega por ahora en vez de inventar un renombrado de namespace.
- La generación durante el juego no afecta a la partida actual: hay que reiniciar.

### 16.6 Roadmap: bloques, comportamiento y módulos de Fabric API

1. **Fase 1 (ítems; base ya probada)**:
   - Extraer más propiedades reales del ítem desde la JVM (max stack, rareza,
     crafting remainder, componentes/atributos, block item) y afinar el mapeo a
     templates vanilla; soportar `BlockItem`, herramientas/armaduras/armas y
     `FabricItem`/`Item.Properties` modificados.
   - Copiar/adaptar más recursos: tags del mod en `data/<id>/tags` y tags vanilla
     permitidos, loot tables, item model definitions con overrides/selectores,
     lang en varios idiomas; validar/actualizar recetas de formatos anteriores.
   - Generar pestaña creativa con orden/icono capturados; opción de editar pestañas
     vanilla mediante hook nativo/Wasm `edit_creative_mode_tab_contents` si se añade
     código generado.
   - Integrar el generador en el flujo normal (comando `ferroloom generate` o
     prelaunch; informe del bridge + escritura en `horizon-mods`; aviso de reinicio,
     sello/hash para no regenerar si el jar no cambió; nunca versionar el `.hmod`).
2. **Fase 2 (bloques)**:
   - Observar también `BuiltInRegistries.BLOCK` y `Item.BY_BLOCK`/`BlockItem`; mapear
     clases vanilla (`Block`, `StairBlock`, `SlabBlock`, `FenceBlock`, `FenceGateBlock`,
     `WallBlock`, `DoorBlock`, `TrapdoorBlock`, `SignBlock`, `CropBlock`, `LeavesBlock`,
     etc.) a templates `minecraft:*` y extraer propiedades (`hardness`,
     `explosion_resistance`, `sounds`, `light`, `friction`, `map_color`,
     `requires_tool`, `push_reaction`, `random_ticks`, `occludes`, etc.).
   - Copiar/adaptar `blockstates/`, `models/block/`, `textures/block/`,
     `loot_table/blocks/`, tags `mineable/*`/`needs_*`; generar
     `data/<ns>/horizon/block/<path>.json` con `item`/`block_item`, componentes y
     `shapes`/`default_state` cuando se puedan derivar; si falta loot table, generar
     una mínima con `survives_explosion`.
   - Bloques con clases propias, block entities, estados custom no derivables o
     máquinas: el contenido solo cubre plantillas vanilla; su lógica será un port
     nativo/Wasm o quedará bloqueada.
3. **Fase 3 (comportamiento)**:
   - Lo que se puede derivar de una instantánea de registro son datos estáticos:
     clase/template, propiedades/componentes, assets/data y recetas vanilla.
   - Métodos sobrescritos de `Item`/`Block` (`use`, `useOn`, `onPlace`, `randomTick`,
     `inventoryTick`, `hurtEnemy`, block entities, menús, etc.) **no** se pueden
     extraer del registro: requieren reescribir el comportamiento como mod nativo o
     Wasm de Horizon (hooks/parts/capabilities) o marcar el mod como no portado.
   - Eventos simples de Fabric API pueden emularse desde el puente (como
     `CommandRegistrationCallback`) si tienen un hook equivalente en Horizon y se
     invocan en el momento adecuado; eventos que dependen de Mixin en Java (ticks,
     entidades, red, registros, contenido) necesitan un hook nativo/Wasm o un adaptador
     específico por evento. El roadmap debe priorizar eventos con hook Horizon directo
     (`player_logged_in/out` ya está, `register_commands`, etc.) y dejar el resto como
     no soportado hasta portar.
   - Se puede plantear un `.hmod` mixto: contenido generado (items/blocks/assets/data)
     + código nativo/Wasm generado o escrito a mano solo para el comportamiento que
     Horizon expone; el generador debe declarar en el informe qué partes quedan sin
     portar.
4. **Fase 4 (módulos de Fabric API)**:
   - **Ya cargados y útiles sin Mixin**: `fabric-api-base` (Event/EventFactory),
     `fabric-command-api-v2` (callback disparado por el adaptador),
     `fabric-creative-tab-api-v1` (callback capturado; pestañas propias por datos).
   - **Parcialmente aprovechables como datos**: `fabric-item-api-v1`/equivalente
     `Item.Properties` (componentes, rareza, stack, crafting remainder), tags y
     convenciones, `fabric-recipe-api-v1` solo para tipos vanilla (los serializers
     custom no se pueden cargar sin código de juego); `fabric-object-builder-api-v1`
     y content registries: mapear a propiedades/tags/componentes cuando exista
     equivalente (fuel/compost, flammable, oxidizable, etc.) y dejar el resto.
   - **Requieren Mixin/hook o no aplican**: networking, lifecycle/entity events,
     transfer/fluid APIs con lógica de mundo, menus, screen/client/render/model
     loading/particle/key mapping, resource conditions/loader avanzado, registry sync
     y cualquier módulo que dependa de Mixin para disparar sus eventos. Los módulos
     están en el classpath para resolver clases, pero sus Mixins **no** se aplican;
     si un mod usa una de esas APIs en tiempo de ejecución fallará o no recibirá
     eventos hasta implementar hooks equivalentes en Rust/Wasm.
   - **Registro dinámico/serializers propios**: los registros de Horizon son un
     conjunto cerrado (bloques, ítems, efectos, tipos de entidad, menús, fluidos, etc.)
     y los tipos de receta propios se representan como `horizon/machine/` solo para
     recetas simples de procesado; no se puede ejecutar código Java de un
     `RecipeSerializer` o registro custom en Horizon.
5. **Lo que no será posible con este enfoque (sin reescribir el mod)**:
   - Mods con Mixin/transformadores de bytecode, o que dependan de Mixin para su
     comportamiento.
   - Mods de cliente/renderizado/UI/input/sonido/partículas/teclas, o cualquier cosa
     que necesite el cliente Minecraft real.
   - Mods de juego con lógica de servidor/mundo/entidades/bloques/menús/red/custom
     block entities/IA/redstone/ticks; solo sobrevivirá su parte declarativa si se
     puede mapear a contenido Horizon.
   - Mods con clases de ítem/bloque propias con comportamiento no cubierto por
     templates vanilla, o con registros dinámicos/tipos de receta propios que exijan
     código Java en tiempo de ejecución.
   - Mods que dependan de librerías nativas no soportadas por Horizon, de remapeo de
     versiones distintas de 26.3 o de hilos/estado global de Minecraft.
   - En resumen: se puede **carry** la capa de datos/contenido estática de mods Fabric
     (ítems/bloques con plantillas vanilla, assets, data, recetas/componentes) y
     algunos eventos simples mediante adaptadores; la capa de comportamiento Java
     arbitraria necesita port nativo/Wasm y no se ejecutará tal cual.


## 17. Tarea 11: sincronización en un solo comando de `fabric-mods/` a Horizon

Fecha: 2026-12-23. Objetivo: eliminar pasos manuales. Antes de abrir el juego, un solo
comando genera, valida, instala y activa en `horizon-mods.txt` el contenido de todos
los jars de `fabric-mods/`. No se abrió el juego en esta tarea.

### 17.1 Comando y funcionamiento

```sh
python3 tools/sync_content_mods.py --instance-dir <game-dir>
```

(`--mods-dir`, `--horizon-mods-dir`, `--enabled-file` y `--state-file` son opcionales
para pruebas o rutas no estándar; por defecto usa `<game-dir>/fabric-mods`,
`<game-dir>/horizon-mods`, `<game-dir>/horizon-mods.txt` y
`<game-dir>/ferroloom/content-state.json`.)

Para cada `*.jar` de `fabric-mods/`:

1. Lee `fabric.mod.json` (`id`, `version`) y calcula el SHA-256 del jar.
2. Compara con el estado guardado en `<game-dir>/ferroloom/content-state.json`
   (`jar_sha256` + `version`):
   - si no cambió ni el jar ni la versión, y el `.hmod` instalado sigue teniendo el
     SHA-256 registrado, **no regenera** (`unchanged`) y solo se asegura de que
     `mod.<id>:true` esté presente;
   - si cambió el jar o la versión (o falta/modificaron el `.hmod` gestionado),
     vuelve a generar en un directorio temporal;
   - si el jar no registra contenido ni tiene `assets/`/`data/` propios, se marca como
     `skipped` en el estado para no volver a inspeccionarlo mientras no cambie.
3. Generación: `tools/generate_content_mod.py` ejecuta el mod en el bridge con el jar
   local de Minecraft/Fabric API, obtiene el informe de `onInitialize`, copia sus
   recursos y crea el `.hmod`; **valida obligatoriamente** con
   `cargo horizon-mod check` (si falta `cargo` o falla, ese mod falla).
4. Instala el `.hmod` de forma atómica en `<game-dir>/horizon-mods/<id>.hmod`.
5. Activa la línea `mod.<id>:true` en `<game-dir>/horizon-mods.txt` conservando
   intactas las demás líneas, comentarios, orden y mods manuales. Solo reescribe el
   archivo si hay un cambio real.
6. Si el jar desaparece (o ese nombre de archivo pasa a pertenecer a otro id), retira
   **solo** el `.hmod` que FerroLoom generó para ese id (verificando su SHA-256), quita
   su línea de `horizon-mods.txt` y borra su entrada del estado; el resto de mods y
   archivos manuales no se tocan. Si alguien modificó el `.hmod` generado por fuera, no
   se borra: se avisa y se conserva.
7. Conflictos: si existe un `<id>.hmod` que no está gestionado por FerroLoom, no se
   sobrescribe; se avisa y se omite ese mod.
8. Fallos aislados: un jar ilegible, un `fabric.mod.json` inválido, un fallo de
   inicialización/generación/validación o un id Horizon inválido produce un aviso claro
   en stderr (`[ferroloom] ERROR: ...`) y ese mod se omite; los demás jars se siguen
   procesando y el comando termina con código 0 si el fallo es de un mod (los fallos
   globales de preparación/estado sí devuelven código distinto de 0). Si un jar ya
   instalado cambia y la nueva generación falla, se conserva la versión anterior
   instalada y su línea activa.

El estado guarda por mod id: nombre de jar, `jar_sha256`, `version`, `kind`
(`generated`/`skipped`), y para los generados `hmod` y `hmod_sha256`. Al finalizar
imprime un resumen `sync: N generated, N unchanged, N skipped, N removed, N failed`.
Si hay contenido generado y falta el manifiesto del classpath de juego del bridge
(`build/real-api-mod/game-classpath.txt`, p. ej. tras limpiar `build/`), lo reconstruye
para que el runtime pueda cargar los jars de API real.

### 17.2 Integración en `run-test.sh` y mod del rubí en la instancia de prueba

En `<instancia-de-prueba>`:

- Se actualizó `run-test.sh` para ejecutar **siempre antes de abrir el juego**:
  `python3 <repo>/tools/sync_content_mods.py --instance-dir
  <instancia-de-prueba>/game-home/instances/ferroloom-test`
  (la ruta del repo se puede cambiar con `FERROLOOM_REPO`). Después exporta
  `FERROLOOM_GAME_CLASSPATH` desde `build/real-api-mod/game-classpath.txt` para que el
  bridge runtime pueda cargar los jars de APIs reales (Fabric API/Minecraft) sin romper
  `ferroloom-example`.
- Se copió `examples/content-mod/build/ferroloom-content.jar` (generado en
  `examples/content-mod/build/`, ignorado por git) a
  `game-home/instances/ferroloom-test/fabric-mods/`.
- Se actualizó el runtime Java de la instancia (`install_dev.py --skip-example`) con el
  bridge actual y los jars de `runtime/`.
- Se ejecutó el comando de sincronización sobre la instancia:
  - `[ferroloom] generated and installed ferroloom_content 1.0.0 ->
    horizon-mods/ferroloom_content.hmod`
  - `[ferroloom] skipped ferroloom-example.jar: no Horizon content found`
  - `sync: 1 generated, 0 unchanged, 1 skipped, 0 removed, 0 failed`
  - Segunda ejecución: `sync: 0 generated, 1 unchanged, 1 skipped, 0 removed, 0 failed`.
  - Quedaron `fabric-mods/ferroloom-content.jar`, `fabric-mods/ferroloom-example.jar`,
    `horizon-mods/ferroloom_content.hmod`, `horizon-mods.txt` con
    `mod.ferroloom_content:true` y `ferroloom/content-state.json` con ambos mods.
- Se actualizó `README.txt` de la instancia con el mod del rubí y el comando. No se abrió
  el juego; `bash -n run-test.sh` pasó.

### 17.3 Pruebas

- `tools/test_sync_content_mods.py` (nuevo): usa una instancia temporal y verifica:
  - genera/valida/instala `ferroloom_content.hmod` y activa su línea, preservando un
    `manual.hmod` y las líneas/comentarios ajenos;
  - un `broken.jar` ilegible avisa y no impide instalar el mod bueno;
  - una segunda sincronización sin cambios no regenera (mismo mtime del `.hmod`);
  - un jar Fabric con entrypoint inexistente (`ENTRYPOINT_FAILED`) avisa claramente y
    no rompe el mod ya instalado;
  - cambiar el recetario del jar (misma versión) regenera;
  - cambiar la versión del jar regenera y actualiza el manifiesto;
  - quitar el jar retira solo su `.hmod` y su línea, conservando el mod manual.
- `tools/test_content_generation.py`, `tools/test_bridge.py`,
  `tools/test_real_api.py`, `cargo test --offline` (38 tests),
  `cargo fmt -- --check` y `cargo clippy --offline --all-targets -- -D warnings`
  siguen pasando.
- Los `.hmod`, árboles generados, `runtime/`, `build/` y los artefactos de la instancia
  de prueba no se versionan; en el repo solo entran los scripts, el mod de ejemplo y la
  documentación.

### 17.4 Límites actuales de la sincronización

- El generador todavía cubre solo la extracción de ítems (sin bloques/comportamiento);
  los mods sin contenido se marcan `skipped` y no se instalan.
- Un mismo `id` de Fabric solo puede aparecer en un jar; duplicados se avisan y se
  omiten.
- Un mod Fallido no se cachea como fallo: se vuelve a intentar en la siguiente
  sincronización (útil si se arregla el jar o el entorno, a costa de repetir el aviso).
- Para que el bridge runtime cargue jars de APIs reales, el proceso de juego necesita
  `FERROLOOM_GAME_CLASSPATH` (lo configura `run-test.sh`); en otras instancias/lanzadores
  habrá que pasarlo o integrarlo en el lanzamiento.
- La retirada de un `.hmod` gestionado se niega si su SHA-256 ya no coincide con el
  registrado (se asume modificado fuera de FerroLoom) y avisa.

## 18. Tarea 12: bloques sencillos en el contenido generado

Fecha: 2026-12-23. Objetivo: ampliar la prueba de contenido y la sincronización para
registrar un bloque de mineral de rubí con su BlockItem, modelo, textura, nombre y loot
table que suelte el rubí al picarlo, requerir la herramienta correcta y tener dureza
similar a un mineral. No se cambió el pin de Horizon (`c666da0`), no se tocó el mod
nativo Rust y no se versionaron jars, assets ni `.hmod` generados.

### 18.1 Observación de bloques en el bridge

- `bridge/.../BlockRegistration.java` (nuevo) y `ContentCollection`: lista `blocks` y
  lista `warnings`; `Bridge.writeContentReport` las serializa en el informe JSON y
  registra cada warning también en el log del bridge.
- `examples/real-api-mod/adapter/.../FabricCommandAdapter.collectContent` recorre
  `BuiltInRegistries.BLOCK` de los namespaces del mod. En este corte solo representa
  bloques cuya clase es exactamente `net.minecraft.world.level.block.Block`, sin
  `EntityBlock`/block entity y sin propiedades de estado. Cualquier otra clase, estado,
  block entity, sonido no mapeado o color de mapa fuera de rango añade un warning
  explícito (`block <id>: ...; block skipped`) y **no** se sustituye por otro bloque.
- Para un bloque simple se usa la plantilla `minecraft:stone` y se extraen y emiten
  propiedades reales: `hardness`, `explosion_resistance`, `requires_tool`, `light`
  (si no es 0), `friction`, `map_color`, `sounds` (mapeo explícito de `SoundType` a un
  bloque vanilla; `STONE` incluido), `push_reaction`, `occludes`, `replaceable`,
  `ignited_by_lava`, `random_ticks` (si aplica) y `render_shape` (si no es `MODEL`).
- Se observa el `BlockItem` asociado (`item instanceof BlockItem`): debe ser
  `net.minecraft.world.item.BlockItem` con el mismo id que el bloque. Se capturan
  `use_block_description_prefix` (según `getDescriptionId()`), `maxStackSize` y
  `rarity`. Los BlockItem de bloques del namespace no se emiten como ítems sueltos
  (la declaración de bloque genera su propio BlockItem); si el bloque se omitió por no
  ser representable, su BlockItem también se omite con el warning ya emitido, nunca se
  convierte en un ítem genérico.
- Fixture nuevo `tests/fixtures/unsupported-block/` con una subclase `CustomBlock`;
  `test_content_generation.py` comprueba que el generador imprime un warning claro con
  `CustomBlock`, `not representable` y `block skipped`, y no genera contenido para ese
  bloque.

### 18.2 Generador y mod de ejemplo

- `tools/generate_content_mod.py`:
  - emite `data/<ns>/horizon/block/<path>.json` para cada bloque observado; rechaza con
    error explícito cualquier propiedad Horizon desconocida o warning del bloque en vez
    de sustituirla en silencio;
  - copia del jar los recursos propios (`assets/<ns>/**`, `data/<ns>/**`) y también los
    tags compartidos permitidos (`data/minecraft/tags/**` y `data/c/tags/**`);
  - añade los bloques con BlockItem a la pestaña creativa generada y evita duplicar el
    BlockItem como `horizon/item/`.
- `examples/content-mod` (`dev.ferroloom.content.ContentMod`):
  - registra `ferroloom_content:ruby_ore` como `Block` con
    `Properties.setId(...).strength(3.0F, 3.0F).requiresCorrectToolForDrops().sound(SoundType.STONE)`
    y su `BlockItem` `ferroloom_content:ruby_ore` con `useBlockDescriptionPrefix()`;
  - añade recursos propios: `blockstates/ruby_ore.json`, `models/block/ruby_ore.json`,
    `items/ruby_ore.json`, `lang/en_us.json` (`block.ferroloom_content.ruby_ore =
    "Ruby Ore"`), `loot_table/blocks/ruby_ore.json` (suelta
    `ferroloom_content:ruby`), tags `data/minecraft/tags/block/mineable/pickaxe.json` y
    `needs_stone_tool.json`, y texturas PNG 16×16 propias generadas por
    `tools/build_content_mod.py` (ítem rubí y bloque de mineral; no versionadas).
- El `.hmod` generado contiene 16 entradas: manifiesto, blockstate, modelo de bloque,
  definición de ítem del bloque, modelos/texturas de ítem y bloque, lang, loot table,
  receta, declaraciones `horizon/block/ruby_ore.json` y `horizon/item/ruby.json`,
  pestaña creativa con ambos ids y los dos tags. `cargo horizon-mod check` lo acepta sin
  warnings.

### 18.3 Pruebas y verificación en instancia temporal

- `python3 tools/test_content_generation.py` (actualizado + fixture de bloque no
  soportado), `python3 tools/test_sync_content_mods.py`,
  `python3 tools/test_bridge.py` (8 tests), `python3 tools/test_real_api.py`,
  `cargo test --offline` (38 tests), `cargo fmt -- --check` y
  `cargo clippy --offline --all-targets -- -D warnings`: todo pasa.
- Verificación headless en `/tmp/ferroloom/ferroloom-t12/run2` (mundo nuevo `T12Block2`,
  `horizon-client --headless`, sin tocar instancias ni mundos reales del usuario; exit 0):
  - `/item replace entity @s hotbar.0 with ferroloom_content:ruby_ore 1` →
    `Replaced 1 slot(s) ... [Ruby Ore]`; `/execute if items ...` → `Test passed.
    Count: 1`.
  - `use_block` del BlockItem sobre `1 99 0` (paquete de colocación real del jugador) →
    `/execute if block 1 100 0 ferroloom_content:ruby_ore` → `Test passed`: el bloque se
    colocó desde el BlockItem.
  - Con la mano (`break` y tick) el bloque desaparece (`/execute unless block ...` →
    `Test passed`) y `/clear @s ferroloom_content:ruby` → `No items were found`: no
    suelta nada sin herramienta correcta.
  - Con pico de madera el bloque desaparece y `/clear ... ruby` → `No items were
    found`: el tag `needs_stone_tool` exige pico de piedra o mejor.
  - Con pico de diamante el bloque desaparece y `/clear @s ferroloom_content:ruby` →
    `Removed 1 item(s) from player ...`: rompe y suelta el rubí, que se recoge.
  - La caché de contenido muestra `ferroloom_content:ruby_ore` con
    `minecraft:item_model = ferroloom_content:ruby_ore`,
    `minecraft:item_name = { translate: block.ferroloom_content.ruby_ore }`, stack 64;
    las facts del bloque dan `hardness 3.0`, `requires_tool true`,
    `explosion_resistance 3.0`, sonido de piedra, `block_entity false`,
    `render_shape MODEL`; `horizon-mod-content-warnings.txt` vacío; catálogo con
    1660 ítems y 35724 estados (uno más de cada); el cliente salió con código 0 y sin
    JVM del bridge viva.
- `<instancia-de-prueba>` actualizado sin abrir el juego: runtime Java y
  bridge nuevos con `install_dev.py --skip-example`, `ferroloom-content.jar` nuevo en
  `fabric-mods/`, sincronización ejecutada (`generated ... 1 block(s)`), `horizon-mods.txt`
  con `mod.ferroloom_content:true` y `README.txt` con el bloque y las pruebas. La
  versión nativa y los mundos existentes no se tocaron.

### 18.4 Límites actuales de bloques

- Solo bloques simples con clase exactamente `Block` y sin estados propios ni block
  entity; clases vanilla más ricas (escaleras, losas, puertas, cultivos, etc.) y clases
  propias se avisan y se omiten por ahora.
- El template base es `minecraft:stone`; el comportamiento se deriva de propiedades
  observadas, no de métodos sobrescritos. No hay block entities, menús ni comportamiento
  propio.
- La loot table, modelos, blockstate, lang y tags deben venir en el jar del mod (no se
  inventan drops ni modelos que el mod no declare); el generador solo copia recursos
  propios y tags compartidos de `minecraft`/`c`.

## 19. Tarea 13: primer comportamiento desde Java (`Item.use` al clic derecho)

Fecha: 2026-12-23. Objetivo: que el mod propio registre `ferroloom_content:ruby_wand`
y que, al hacer clic derecho, se ejecute su `Item.use` Java real y se muestre un
mensaje solo a ese jugador. No se cambió el pin de Horizon (`c666da0`); los jars de
Minecraft/Fabric API solo se leyeron en solo lectura; los `.hmod` y artefactos
generados no se versionan.

### 19.1 Hooks del SDK fijado y resolución sin mundo/jugador reales

Antes de programar se revisó `.horizon/sdk` (`c666da0`) y la documentación de Horizon:

- **`Hooks::right_click_item(host, event) -> Flow`** (lado `both`, antes de `Item.use`):
  equivalente a `PlayerInteractEvent.RightClickItem`. `Flow::Cancel` omite la Parte y la
  acción vanilla, y usa `*event.cancellation_result` (por defecto `Pass`): `Success`
  consume y balancea en cliente, `SuccessServer` consume y balancea en servidor,
  `Consume` consume sin balanceo y `Fail` termina el clic. Es global (sirve para IDs
  que la JVM anuncia después), por eso se usó para este corte.
- **`Hooks::right_click_block(host, event)`** (lado `both`): equivalente a
  `RightClickBlock`; permite `use_block`/`use_item` (`TriState`) o cancelar con
  `cancellation_result`, sustituyendo/cortando la fase de bloque y de `Item.useOn`.
- **`Hooks::use_item_on_block(host, event)`**: fases `ItemBeforeBlock`, `Block` e
  `ItemAfterBlock`; `Flow::Cancel` sustituye la fase con `cancellation_result`.
- **`ItemPart::use_item(host, event) -> Option<InteractionResult>`** (y `use_on`): se
  adjunta por ítem en `Registrar::register` (admite IDs declarados después); `Some`
  reemplaza el resultado, `None` deja pasar y `Pass` continúa a la acción vanilla.
  `use_item` corre después del hook global y antes del `Item.use` del ítem.
- `use_duration`/`use_animation` y los hooks `living_entity_use_item_*`/`on_use_tick`/
  `release_using` cubren usos mantenidos, no el `Item.use` instantáneo de este corte.

Cómo se resolvió ejecutar el `Item.use` real **sin mundo ni jugador reales en Java**:
el ítem sigue registrado en `BuiltInRegistries.ITEM` dentro de la JVM del bridge. Para
invocar su método `use(Level, Player, InteractionHand)` se crean dos objetos de
contexto (`ContextLevel extends ServerLevel` y `ContextPlayer extends ServerPlayer`)
asignados con `sun.misc.Unsafe.allocateInstance` (sin ejecutar constructores) y
capturando el contexto por `ThreadLocal`. `ContextPlayer` implementa
`sendSystemMessage` (captura el texto), identidad (`getUUID`, `getGameProfile`,
`getName`, `getScoreboardName`) y `level()`; `ContextLevel` implementa
`isClientSide() == false` y `dimension() == OVERWORLD`. Los accesos no modelados
(`getBlockState`, `getBlockEntity`, `setBlock`, `getServer`, `getInventory`,
`getAbilities`, `getItemInHand`, `getCreative`, `isSpectator`, etc.) lanzan
`UnsupportedOperationException` con el nombre del método; cualquier otro fallo/NPE se
captura y se devuelve como error claro sin tumbar el bridge. El contexto es mínimo a
propósito: no pretende ser un jugador/mundo real, y cualquier mod que necesite estado
de juego real recibe `UNSUPPORTED_CONTEXT`.

### 19.2 Implementación

- **Bridge Java**:
  - `FabricContentBridge` añade `collectItemBehaviors` y `useItem`; el adaptador
    detecta ítems cuyo `getMethod("use", Level, Player, InteractionHand)` declara una
    clase distinta de `Item` (los ítems sin override no se anuncian).
  - `JavaItemContext` (nuevo) implementa el contexto anterior y mapea
    `InteractionResult` a `success`/`success_server`/`consume`/`fail`/`pass`/
    `try_with_empty_hand`; `ItemUseOutcome` e `ItemUseUnsupportedException` cruzan el
    classloader del bridge.
  - `Bridge` sube a protocolo 5: emite `fabric_item_behaviors` antes de `ready`,
    acepta `item_use_request` (item, `main`/`off`, UUID/nombre del jugador) y ejecuta
    el `Item.use` en un pool propio de 1 hilo con cola acotada de 16 (``BUSY`` si se
    llena), nunca en el hilo de lectura ni en el hilo del servidor de Horizon. Responde
    `item_use_response` (`ok` con `result` y `messages`, o `error` con
    `UNSUPPORTED_CONTEXT`/`ITEM_USE_FAILED`/`BAD_REQUEST`/`NOT_READY`/`BUSY`). Los
    mensajes se normalizan y acotan igual que los comandos/eventos.
- **Mod nativo Rust**:
  - `src/ipc.rs`: `ITEM_USE_PROTOCOL_VERSION = 5`, `PROTOCOL_VERSION = 5`, parsing de
    `fabric_item_behaviors` e `item_use_response`, `validate_item_id` y
    `encode_item_use_request`.
  - `src/bridge.rs`: `ItemUseState` con IDs monótonos, sesión de mundo, `pending` con
    timeout de 5 s y cola de entregas; `handle_fabric_item_behaviors`,
    `has_item_behavior`/`item_use_acceptance`/`submit_item_use` (solo encola en el
    writer, sin esperar a Java), `handle_item_use_response`,
    `drain_item_use_work`; limpia pendientes/entregas al cerrar mundo y al caer el
    bridge.
  - `src/lib.rs`: hook `right_click_item`. En cliente, si el ítem tiene
    comportamiento Java, cancela con `Consume` para no predecir la acción vanilla. En
    servidor, si el ítem está anunciado, encola `item_use_request` y cancela con
    `SuccessServer` (balanceo del servidor); en `server_tick` drena las respuestas y
    entrega cada mensaje con `PlayerRef::tell` al UUID que hizo clic, descartando si ya
    no está conectado. No hay espera bloqueante en el hook.
- **Mod de ejemplo** (`examples/content-mod`): `ContentMod.RubyWandItem` sobrescribe
  `use(Level, Player, InteractionHand)` (en servidor envía
  `La varita de rubí brilla para <jugador>` con `player.sendSystemMessage` y devuelve
  `InteractionResult.SUCCESS`; en cliente devuelve `SUCCESS` sin mensaje), y registra
  `ferroloom_content:ruby_wand` con `items/ruby_wand.json`,
  `models/item/ruby_wand.json`, textura PNG propia generada por
  `tools/build_content_mod.py`, lang `Ruby Wand` y pestaña creativa. El `.hmod` sigue
  siendo de contenido (`horizon/item/ruby_wand.json` con template `minecraft:stick`);
  el comportamiento se ejecuta desde Java, no se extrae al `.hmod` (limitación de
  fidelidad, ver 19.4).
- **Pruebas**: nuevo fixture `tests/fixtures/item-behavior` (varita válida, ítem sin
  override, acceso a `level.getBlockState` y a `player.getInventory`) y
  `tools/test_item_use.py`; `tools/test_content_generation.py` actualizado con la
  varita; tests Rust nuevos para IPC y estado/entrega/timeout/sesión de item use.

### 19.3 Pruebas ejecutadas y verificación en instancia temporal

- `python3 tools/test_item_use.py`: pasa (`Java item-use bridge test passed.`):
  `fabric_item_behaviors` anuncia solo los 3 ítems con override; `ruby_wand` en mano
  main/off devuelve `ok`, `result=success` y el mensaje exacto con nombre/UUID; los
  accesos a `level.getBlockState` y `player.getInventory` devuelven
  `UNSUPPORTED_CONTEXT` con el método en el mensaje; ítem inexistente devuelve
  `ITEM_USE_FAILED`; petición inválida `BAD_REQUEST`; tras los errores el bridge sigue
  respondiendo y cierra con código 0.
- `python3 tools/test_bridge.py`: 8 tests, `All 8 bridge tests passed.` (protocolo 5).
- `python3 tools/test_content_generation.py` y `tools/test_sync_content_mods.py`:
  pasan; el `.hmod` tiene 2 ítems (`ruby`, `ruby_wand`), 1 bloque y 19 ficheros de
  contenido, incluida la textura y modelo de la varita.
- `cargo test --offline`: 42 tests pasan; `cargo fmt -- --check` y
  `cargo clippy --offline --all-targets -- -D warnings` limpios.
- `horizon-launcher native-build` en un launcher home temporal (copia aislada, sin
  tocar `ferroloom-test` durante la prueba) instaló `native-c666da0-aa20e9736a38`.
- Verificación headless en `/tmp/ferroloom/ferroloom-t13/run1` (mundo nuevo
  `T13Wand`, `horizon-client --headless`, sin ventana, sin tocar instancias ni mundos
  reales; exit 0):
  - `/item replace entity @s hotbar.0 with ferroloom_content:ruby_wand 1` →
    `Replaced 1 slot(s) ... [Ruby Wand]`; `/execute if items ...` → `Test passed.
    Count: 1`.
  - `use_item` (paquete real `Serverbound::UseItem`) con la varita →
    `latest.log`: `fabric item behaviors registered: ferroloom_content:ruby_wand`,
    `item use ok: id=1 item=ferroloom_content:ruby_wand result=success messages=1` y
    `[Render thread/INFO]: [CHAT] La varita de rubí brilla para Player56787`.
  - Clic derecho con el ítem normal `ferroloom_content:ruby` no produjo petición ni
    mensaje (solo se interceptan ítems anunciados).
  - La caché de contenido incluye `ferroloom_content:ruby_wand` y la última línea del
    chat llegó solo al jugador conectado; no quedó JVM del bridge viva.
- `<instancia-de-prueba>` actualizado sin abrir el juego: nueva versión
  nativa `native-c666da0-aa20e9736a38` en su `launcher-home/versions`, `instances.json`
  y `run-test.sh` apuntando a ella; bridge y runtime nuevos con
  `install_dev.py --skip-example`; `ferroloom-content.jar` nuevo en `fabric-mods/`;
  sincronización ejecutada (`generated ... 2 item(s), 1 block(s)`); `horizon-mods.txt`
  con `mod.ferroloom_content:true` y `README.txt` con la varita y la prueba.

### 19.4 Límites actuales del comportamiento desde Java

- El hook nativo debe responder de forma síncrona: se cancela la acción normal con
  `SuccessServer` en servidor y `Consume` en cliente sin esperar a Java. El
  `InteractionResult` real que devuelve `Item.use` se registra en el log/respuesta,
  pero no se aplica retroactivamente al clic; para la varita (`SUCCESS`) coincide; un
  `Item.use` que devuelva `PASS`/`FAIL` u otro resultado no se reproduce fielmente.
- Solo se reenvían los mensajes de `player.sendSystemMessage` como chat dirigido al
  jugador que hizo clic. Efectos laterales del `Item.use` Java sobre mundo,
  inventario, sonido, partículas, entidades o menús no se ejecutan ni se traducen; si
  el código intenta tocar esos estados, el contexto lanza `UNSUPPORTED_CONTEXT` (o se
  convierte en error claro) y el bridge sigue vivo.
- `right_click_item` solo se dispara cuando el clic cae al uso del ítem: un clic sobre
  un bloque/entidad que consume la interacción (cofre, puerta, entidad) no ejecuta el
  `Item.use` Java. `Item.useOn`, `useOnRelease`, usos mantenidos (`use_duration`,
  `on_use_tick`, `release_using`, `finishUsingItem`), `inventoryTick`, daño,
  `BlockItem`/bloques con comportamiento e `ItemPart` no están cubiertos por este
  corte.
- El contexto de jugador/mundo es un sustituto mínimo asignado sin constructor
  (`Unsafe.allocateInstance`) y depende de que `ServerPlayer`/`ServerLevel` sigan
  siendo subclasables y no accedan a campos no modelados en los métodos soportados;
  puede romperse al actualizar Minecraft/Horizon. Los métodos de jugador/mundo no
  sobrescritos que accedan a campos nulos se reportan como contexto no soportado, no
  como estado real.
- La lista de ítems con comportamiento se fija al arrancar el bridge; añadir o cambiar
  un mod requiere reiniciar. No hay ejecución en cliente de Minecraft real ni
  predicción fiel del balanceo/resultado; el cliente solo cancela con `Consume`.

Nota: la Tarea 14 (sección 20) amplía esta lista con acciones diferidas de inventario,
bloque y cooldown; las lecturas reales no modeladas siguen fallando claro.

## 20. Tarea 14: acciones de vuelta desde `Item.use` (dar/quitar ítems, colocar bloque y cooldown)

Fecha: 2026-12-23. Objetivo: que el `Item.use` Java real pueda dar o quitar ítems al
jugador que hizo clic, colocar un bloque cerca de él y aplicar un cooldown usando APIs
reales de Minecraft/Fabric, sin añadir una API propia de FerroLoom en el mod de
contenido. Horizon valida y aplica el lote en el hilo del servidor. No se cambió el pin
de Horizon (`c666da0`); los jars de Minecraft/Fabric API solo se leyeron en solo
lectura; los `.hmod` y artefactos generados no se versionan.

### 20.1 Llamadas representables y límites propuestos antes de programar

Se decidió modelar únicamente **escrituras diferidas** que Java propone y que Horizon
puede validar contra el estado real del servidor:

- `player.blockPosition()`: posición del bloque de los pies, tomada del `event.click.pos`
  real del hook `right_click_item`.
- `player.getInventory().placeItemBackInInventory(ItemStack, Prediction)` y
  `player.getInventory().add(ItemStack)`: proponen `give_item` con id de ítem y
  cantidad. El `boolean` de `add` significa “encolado en el lote”, no confirmación del
  mundo.
- `player.getInventory().removeItem(ItemStack)`: propone `remove_item` con id y
  cantidad.
- `level.setBlock(BlockPos, BlockState, int flags)`: propone `place_block` con el
  block state serializado (`id` o `id[prop=valor,...]` ordenado), posición y flags. El
  `boolean` significa “encolado para validar en servidor”, no que el bloque ya cambió.
- `player.getCooldowns().addCooldown(ItemStack, int)` y
  `addCooldown(Identifier group, int)`: proponen `cooldown` con ítem o grupo y ticks.

Las **lecturas reales** de jugador, inventario o mundo que el contexto no conoce no se
inventan: `level.getBlockState`, `getBlockEntity`, `isLoaded`, `getFluidState`,
`getServer`, `getInventory().getItem`/`getContainerSize`/`contains`/`countItem`,
`getCooldowns().isOnCooldown`/`getCooldownPercent`/`getCooldownGroup`/`removeCooldown`,
`getItemInHand`, `isCreative`, `isSpectator`, etc. fallan con
`UNSUPPORTED_CONTEXT` y un mensaje explícito; un `Item.use` que necesite leer un
resultado no modelado no se ejecuta a medias. Los stacks con componentes parcheados
(daño/NBT) y los block states con propiedades no serializables se rechazan.

Límites fijados para el lote devuelto por una petición:

- máximo 16 acciones por petición; cada cantidad de ítems en `1..=64` y sin superar el
  tamaño máximo de stack del ítem; suma total de ítems (`give` + `remove`) <= 256;
- cooldown de `1..=72_000` ticks; exactamente uno de `item` o `group`; grupo válido con
  namespace; ticks de flags de bloque solo entre los bits conocidos de
  `BlockUpdateFlags`;
- bloque a colocar a distancia <= 8 en cada eje respecto al jugador, cargado y dentro de
  los límites del mundo, con estado no-aire y solo si el bloque actual es aire (nunca
  se sobrescribe un bloque no-aire); posiciones duplicadas rechazadas;
- el jugador debe estar vivo, con inventario y nivel disponibles, y seguir en la misma
  sesión de jugador; se valida todo el lote antes de aplicar nada y cualquier fallo
  rechaza el lote completo (sin acciones a medias ni mensaje de éxito);
- las respuestas tardías o de una sesión de jugador cerrada/antigua se descartan; el
  servidor nunca espera a Java.

### 20.2 Implementación

- **Java bridge** (`bridge/`):
  - `ItemAction` (nuevo) representa las cuatro acciones (`give_item`, `remove_item`,
    `place_block`, `cooldown`); `ItemUseOutcome` incluye `List<ItemAction> actions`.
  - `ItemUseRequest` incluye `pos:[x,y,z]` obligatorio y validado; `item_use_response`
    `ok` incluye `actions` (máximo 16) con los campos de cada acción. El presupuesto de
    mensajes reserva espacio para el sobre y hasta 512 bytes codificados por acción para
    no superar `MAX_PROTOCOL_LINE_BYTES` (16 KiB).
  - `JavaItemContext` amplía el contexto con `ContextInventory` (captura `add`,
    `placeItemBackInInventory` y `removeItem`; lecturas no soportadas fallan claro),
    `ContextCooldowns` (captura `addCooldown` por stack o grupo; lecturas/borrado no
    soportados fallan), `ContextLevel.setBlock` (serializa el estado por defecto y
    encola `place_block`), `ContextPlayer.blockPosition` real y `getInventory`/
    `getCooldowns`. Sigue rechazando cualquier lectura real no modelada.
  - `FabricCommandAdapter.collectItemBehaviors` y `useItem` enlazan los componentes por
    defecto de los namespaces de los mods antes de ejecutar `Item.use` (necesario en el
    harness sin mundo real para construir `ItemStack` de ítems del mod; en el juego real
    los componentes ya están enlazados). `FabricContentBridge.useItem` y
    `FabricCommandAdapter` reciben `playerPos`.
- **Mod nativo Rust**:
  - `src/ipc.rs`: `ItemAction`, parseo de `pos` en `item_use_request`, parseo de
    `actions` en `item_use_response`, `encode_item_use_request` con `player_pos` y tests
    de ida/vuelta y rechazo de acciones mal formadas. El protocolo sigue siendo v5 con
    ambos lados actualizados a la vez.
  - `src/actions.rs` (nuevo): validación estricta de todas las acciones y límites
    anteriores, resolución de `ItemKey`/`BlockState` con `Identifier`/`host.item_key`/
    `host.block_state_id`, comprobación de aire con `host.block_states().is_air`,
    aplicación en `host.transaction` (inventario y cooldowns con API de servidor),
    rollback explícito de bloques colocados y cooldowns si una acción posterior falla
    (la transacción revierte el inventario). `apply_remove` recorre slots y ajusta
    cantidades con `set_inventory_slot`; el inventario se valida antes del lote.
  - `src/bridge.rs`: `ItemUseDelivery` lleva `player_uuid`, `player_session`,
    `messages` y `actions`; `PendingItemUse` guarda la sesión de jugador y
    `submit_item_use` recibe posición y sesión. `current_player_session`/
    `is_player_session_active` usan `EventState::player_sessions`; se descartan
    respuestas de sesión cerrada o antigua, timeouts/errores generan solo mensaje y
    nunca acciones, y `drain_item_use_work` descarta entregas de sesiones viejas.
  - `src/lib.rs`: `right_click_item` obtiene la sesión activa del jugador, pasa
    `event.click.pos` y no despacha sin sesión; `drain_item_use_deliveries` comprueba
    sesión activa, aplica primero `actions::apply_actions` en el hilo del servidor y
    solo si todo el lote pasa entrega los mensajes con `player.tell`; si falla, muestra
    `[FerroLoom] acciones del ítem rechazadas: <motivo>` y no entrega los mensajes de
    éxito.
- **Mod de ejemplo** (`examples/content-mod`): `RubyWandItem.use` usa
  `player.getInventory().placeItemBackInInventory(new ItemStack(RUBY, 1),
  Prediction.SERVER_ONLY)`, `level.setBlock(player.blockPosition().above(),
  RUBY_ORE.defaultBlockState(), 3)`,
  `player.getCooldowns().addCooldown(new ItemStack(this), 40)` y el mensaje existente
  `La varita de rubí brilla para <jugador>`. El `.hmod` sigue siendo de contenido; no se
  añadió ninguna API propia de FerroLoom al mod.
- **Fixture de pruebas** (`tests/fixtures/item-behavior`): la varita propone
  `give_item` de `ferroloom_itemtest:give_item` x2, `remove_item` de
  `ferroloom_itemtest:consume_item` x1, `place_block` de `minecraft:gold_block` al este
  y `cooldown` de su propio ítem a 40 ticks; `bad_player_wand` usa
  `getInventory().getItem(0)` como lectura no soportada. `tools/test_item_use.py`
  comprueba `pos` y las acciones serializadas.

### 20.3 Pruebas ejecutadas y verificación en instancia temporal

- `cargo test --offline`: 45 tests pasan (incluidos 3 nuevos de `actions`: flags de
  bloque, distancia por eje y validación de grupos de cooldown).
  `cargo fmt -- --check` y `cargo clippy --offline --all-targets -- -D warnings`
  limpios.
- Scripts Python: `python3 tools/test_bridge.py` (8 tests), `test_real_api.py`,
  `test_content_generation.py`, `test_sync_content_mods.py` y `test_item_use.py`
  pasan. `test_item_use.py` verifica respuesta `ok` con mensaje y las cuatro acciones
  exactas (`give_item`, `remove_item`, `place_block` con `pos`/`flags`, `cooldown`),
  mano principal/alterna, errores `UNSUPPORTED_CONTEXT` de `level.getBlockState` y
  `inventory.getItem` y que el bridge sigue vivo tras los errores.
- `horizon-launcher native-build` en un launcher home aislado construyó
  `native-c666da0-4cf798318358` (3 s con herramientas ya en caché; perfil optimizado,
  Horizon `c666da0`).
- Verificación headless en un directorio temporal (mundo nuevo `T14WandFinal`,
  `horizon-client --headless`, sin ventana, con `HORIZON_COMMAND_SCRIPT` y
  `FERROLOOM_GAME_CLASSPATH` del repo; exit 0; sin tocar instancias ni mundos reales):
  - Colocado el jugador en `0.5 100 0.5` con bloque de suelo en `0 99 0` y aire en
    `0 101 0`, `/item replace ... ruby_wand` y `use_item` (paquete real
    `Serverbound::UseItem`): `latest.log` muestra
    `item use ok: id=1 ... result=success messages=1 actions=3`,
    `/execute if block 0 101 0 ferroloom_content:ruby_ore` pasa,
    `/clear @s ferroloom_content:ruby 0` informa `Found 1 matching item(s)` y el chat
    muestra `La varita de rubí brilla para Player`.
  - Segundo `use_item` inmediato tras cambiar el bloque de arriba a aire (cooldown de
    40 ticks aún activo): no aparece nueva línea `item use ok`, el bloque sigue aire y
    el rubí sigue en 1. Tras 45 ticks, el siguiente `use_item` sí funciona: bloque
    `ruby_ore` y `Found 2 matching item(s)` de rubí.
  - Tras esperar de nuevo el cooldown y poner `stone` en `0 101 0`, el siguiente
    `use_item` devuelve
    `item use actions rejected ... block at [0, 101, 0] is not air; refusing to overwrite`;
    el chat muestra `[FerroLoom] acciones del ítem rechazadas: ...`, el bloque sigue
    `stone` y el rubí sigue en 2 (no se aplicó a medias el `give_item`).
  - Variante temporal del mod de contenido (fuera del repo, restaurada después)
    proponiendo además `removeItem(new ItemStack(Items.STONE, 1))`: con 2 piedras y un
    clic se obtuvo 1 rubí, 1 piedra (2→1) y `ruby_ore` encima; con el bloque de arriba
    ocupado el lote se rechazó y ni el rubí ni la piedra cambiaron. La fuente final se
    restauró y se reconstruyó `ferroloom-content.jar`.
  - Comprobación de arranque con
    `HORIZON_LAUNCHER_HOME=<instancia-de-prueba>/launcher-home` y la
    versión copiada: sin error de `run-leases` (la clave de lease es
    `sha256(<dev>:<ino>)` del directorio de versión).
- `<instancia-de-prueba>` actualizado sin abrir el juego con ventana:
  nueva versión nativa `native-c666da0-4cf798318358` en
  `launcher-home/versions/` con lease
  `f78972d430997fb47136aae140fcf483149fd886651d4c765ef109ba727a7090`;
  `instances.json` y `run-test.sh` apuntan a ella; bridge y runtime nuevos con
  `tools/install_dev.py --skip-example`; `ferroloom-content.jar` final en
  `fabric-mods/`; sincronización ejecutada (`2 item(s), 1 block(s), 19 content file(s)`)
  y `README.txt` actualizado con la versión, el comportamiento de la varita y su prueba.

### 20.4 Límites actuales de las acciones desde Java

- Solo se traducen las escrituras diferidas listadas en 20.1. Las lecturas reales de
  estado (bloque, inventario, cooldown, entidades, tiempo, etc.) no están modeladas: o
  se rechazan con `UNSUPPORTED_CONTEXT` antes de ejecutar el `Item.use`, o el `Item.use`
  no puede completarse. No hay evaluación de condiciones ni ramas basadas en estado real.
- Los booleanos de `add`/`setBlock` significan “acción encolada para validar”, no
  confirmación inmediata; el `InteractionResult` de Java se registra pero el resultado
  del clic nativo ya se canceló con `SuccessServer`. Si el lote se rechaza, el jugador
  recibe el error por chat y no se aplica ninguna acción ni mensaje de éxito.
- Las acciones se aplican en `server_tick`, después de que responda el pool Java
  asíncrono: el cooldown empieza cuando se aplica el lote, no en el instante del clic.
  Varios clics enviados antes de que llegue esa primera respuesta podrían encolar más de
  una petición; en la varita el segundo lote se rechaza al encontrar el bloque ya
  ocupado, pero no hay una reserva de cooldown síncrona en el hook.
- No se soportan `removeBlock`, `destroyBlock`, block entities, partículas, sonidos,
  entidades, menús, componentes/NBT en stacks, slots exactos (dar/quitar operan por id
  y cantidad; `remove_item` recorre slots y `give_stack` usa la semántica de `/give`,
  incluido el desbordamiento al suelo), estados de bloque con propiedades no
  serializables ni flags de actualización desconocidos.
- El contexto Java sigue siendo un sustituto mínimo con `Unsafe.allocateInstance`, así
  que puede romperse al actualizar Minecraft/Horizon. En el harness del bridge (sin
  mundo real), los componentes por defecto de ítems vanilla no están enlazados; los
  fixtures usan ítems de su propio namespace. En el juego real los componentes están
  enlazados y la verificación headless usó `ferroloom_content:ruby` y `Items.STONE`
  (variante temporal).
- El cliente cancela con `Consume` sin predicción; Horizon aplica los cambios en
  servidor y los sincroniza a cliente en ticks posteriores. `right_click_item` sigue
  limitado a clics en el aire que caen al uso del ítem y a la lista de ítems con
  comportamiento fijada al arrancar el bridge.

## 21. Prueba con 3 mods Fabric reales para 26.3 (sin implementar funciones nuevas)

Fecha: 2026-12-23. Objetivo: elegir 3 mods Fabric reales, pequeños y de código abierto
para Minecraft 26.3 que añadan ítems o bloques, descargarlos con SHA-256 a `build/`
(gitignored), revisar su código y ejecutarlos solo en instancias temporales para anotar
qué carga, qué falla y qué falta. No se implementaron funciones nuevas, no se cambió el
pin de Horizon (`c666da0`) y no se tocaron instancias/mundos reales ni
`ferroloom-test`. Los jars y el listado de checksums viven solo en `build/mods/` y no se
versionan.

### 21.1 Artefactos descargados y fuentes revisadas

Verificados contra el SHA-512 de Modrinth y anotados con su SHA-256 en
`build/mods/RESEARCH-26.3.sha256`:

| Mod | Versión | Licencia | Jar / URL | SHA-256 | Fuente revisada |
|---|---|---|---|---|---|
| Adventurer's CookBook | 0.1.9 (`G1l3iiQT`, beta) | GPL-3.0-or-later (`GPLv3` en el jar) | `adventurers-cookbook-0.1.9.jar`, 240 748 B; https://cdn.modrinth.com/data/a97uR94V/versions/G1l3iiQT/adventurers-cookbook-0.1.9.jar | `cee849b0585bdd6f551d8f33e5384758760f3bee2e47574d2d083a4e4eb748b0` | https://github.com/bayhasoft/adventurers-cookbook, rama `production-26.3`, commit `0437f40384f4572eccad72c0633a71df015089a3` |
| The Copper Rail | 0.9.12 (`FDBIayx9`) | MIT | `thecopperrail-0.9.12.jar`, 21 820 B; https://cdn.modrinth.com/data/P8zXItsV/versions/FDBIayx9/thecopperrail-0.9.12.jar | `2784c9161a01a1cfa6a759cece7a5976cb75bc11b7c597f28c7f8f4141e6bbf3` | https://github.com/iluha168/MCTheCopperRail, commit `f86794e1ff08c8cf6e13f2bb365d41dd873f169e` (0.9.12) |
| Copper Hopper | 0.25.2+26.3 (`srILbFOk`) | MIT | `copperhopper-fabric-0.25.2+26.3.jar`, 58 014 B; https://cdn.modrinth.com/data/mTI5Xg5F/versions/srILbFOk/copperhopper-fabric-0.25.2%2B26.3.jar | `1c5f5e1b3a513e1b9f61ff241531a92ebb607f545fbce24be3dc405563e6acec` | https://github.com/pcal43/copper-hopper, tag `0.25.2+26.3`, commit `338b1d038c55c12b87b9d9dc7f1cb00d37bca37b` |

Los tres declaran `environment: "*"`, `minecraft: ~26.3` (Copper Hopper `>=26.3`),
`java >= 21/25`, entrypoint `main` y un `mixins` en `fabric.mod.json`. Adventurer's
CookBook y The Copper Rail declaran además dependencia requerida de Fabric API; Copper
Hopper importa APIs de Fabric pero no la declara en `depends`. Todos los jars incluyen
solo su propio código y assets/data (no traen jars anidados de dependencias). Se
revisaron las fuentes Java y los `fabric.mod.json`/mixins de los commits indicados.

### 21.2 Qué hace cada mod (revisión de código)

- **Adventurer's CookBook 0.1.9**: 36 ficheros Java. Registra 21 ítems
  (`drinking_glass`, `juice`, 4 zumos, `fried_egg`, `frog_legs`, `frog_legs_cooked`,
  `green_tomato`, `mango`, `rice`, `rice_bag`, `rice_seeds`, `rice_bowl`, `sushi`,
  `tomato`, `tomato_seeds`, `corn`, `corn_seeds`, `ancient_fruit`, `ancient_seed`,
  `mud_ball`), 5 bloques (cultivos `rice_crop`, `tomato_crop`, `corn_crop`,
  `ancient_fruit_crop` y `seed_maker` con block entity + `ExtendedMenuType`/screen),
  3 pociones de vitalidad, recetas propias (`SeedMakerRecipe`, `JuiceRecipe` con
  `RecipeSerializer`/`RecipeType`), `LootTableEvents.MODIFY` para bloques/cofres/
  entidades, `CreativeModeTabEvents`, componentes de comida/compostables/tooltips y
  clases de ítem propias (`JuiceItem`, `DynamicJuiceItem`, `FoodBowlItem`,
  `MudBallItem`). Tiene entrypoints `main`, `client` y `fabric-datagen`; su
  `adventurerscookbook.mixins.json` declara la lista de mixins vacía. Incluye
  21 modelos/definiciones de ítem, 6 blockstates, 30 recetas propias y datos de aldeanos.
- **The Copper Rail 0.9.12**: 4 ficheros Java + 3 mixins. Registra un bloque
  `thecopperrail:copper_rail` (`CopperRailBlock extends PoweredRailBlock`, con estado
  `INVERTED` además de `SHAPE`/`POWERED`/`WATERLOGGED`, `getStateForPlacement` y
  `getPushForce`), su `BlockItem`, lo inserta tras `ACTIVATOR_RAIL` con
  `CreativeModeTabEvents` y modifica el loot de `ABANDONED_MINESHAFT` con
  `LootTableEvents.MODIFY`. Los 3 mixins (`AbstractMinecartMixin`,
  `OldMinecartBehaviorMixin`, `NewMinecartBehaviorMixin`, con MixinExtras) cambian la
  dirección/velocidad de vagonetas sobre el raíl. Incluye blockstate, modelos,
  texturas, receta, loot table, tags y traducciones en inglés/ruso.
- **Copper Hopper 0.25.2+26.3**: 10 ficheros Java + 2 mixins. Registra 8 bloques
  `CohoBlock extends HopperBlock implements WeatheringCopper` (cobre, expuesto,
  desgastado, oxidado y sus 4 variantes enceradas), sus 8 `CohoItem`, un block entity
  `CohoBlockEntity`/tipo con `FabricBlockEntityTypeBuilder`, un `MenuType`/screen
  handler, una entidad de vagoneta (`CohoMinecartEntity`) y su ítem
  (`CohoMinecartItem`); registra etapas de oxidación/wax con
  `OxidizableBlocksRegistry` y eventos de pestaña creativa. Los mixins
  (`HopperBlockEntityMixin`, `MinecartItemMixin`) implementan el filtrado/carga; crea y
  lee `config/copperhopper.properties` (por defecto `weatheringEnabled=true`,
  `redstoneStrengthIgnoresFilterItems=true`, lista de ids con NBT) en el cwd del
  proceso. Incluye blockstates/modelos/texturas, 8 loot tables de bloque, 2 recetas y
  traducciones en 10 idiomas.

### 21.3 Ejecución en instancias temporales

Se ejecutó el pipeline existente `tools/sync_content_mods.py --instance-dir <temp>` con
el cwd dentro de un directorio temporal por mod, copiando solo su jar en
`<temp>/fabric-mods/`. No se instaló nada en `ferroloom-test`, no se abrió el juego con
ventana y no se modificó código del repo. En los tres casos el resultado fue
`sync: 0 generated, 0 unchanged, 0 skipped, 0 removed, 1 failed`: no se escribió
`content-state.json` de tipo generated, no se generó `.hmod`, no se creó
`horizon-mods.txt` y no se llegó a una instancia de juego con contenido.

- **Adventurer's CookBook 0.1.9**
  - **Qué carga**: Fabric Loader descubre el mod y ejecuta el entrypoint `main`
    (`AdventurersCookBook.onInitialize`); se cargan `ModItems`/`ModBlocks` y se ejecutan
    las llamadas estáticas de registro de ítems/bloques (los ítems `BlockItem` de
    cultivos disparan la inicialización de `ModBlocks`). El log muestra
    `Registering Potions for adventurerscookbook`.
  - **Qué falla**: `IllegalAccessError` en `ModItems.addItemsToItemGroup` (línea 134)
    al acceder al campo privado `net.minecraft.world.item.CreativeModeTabs.FOOD_AND_DRINKS`.
    El bridge responde `ENTRYPOINT_FAILED` y `sync_content_mods.py` marca el jar como
    failed. Aunque las clases estáticas ya habían tocado los registros, el fallo de
    entrypoint impide la fase de `collectContent`/content report y no se exporta nada.
  - **Qué falta**: (1) aplicar los *access wideners/class tweakers* de Fabric API
    (`fabric-creative-tab-api-v1.classtweaker` y
    `fabric-transitive-access-wideners-v1.classtweaker`, que marcan
    `CreativeModeTabs.FOOD_AND_DRINKS` como `transitive-accessible`) y los de cada mod;
    (2) representar bloques personalizados con propiedades de estado (`CropBlock`,
    `DoublePlantBlock`, etc.) y block entities (`seed_maker`, `FabricBlockEntityTypeBuilder`),
    incluyendo block items de semillas; (3) exportar registros/eventos dinámicos:
    `LootTableEvents.MODIFY`, `ModRecipes` (serializers/tipos propios), pociones
    (`Registry.registerForHolder`), `ExtendedMenuType`/screen; (4) conservar
    componentes/clases de ítem (comida, compostable, tooltip, `JuiceItem`,
    `DynamicJuiceItem`, `FoodBowlItem`, `MudBallItem`) en lugar de sustituirlos por un
    template genérico; (5) entrypoints `client`/`fabric-datagen` no se ejecutan (el
    bridge solo corre `main`). El mixin config está vacío, así que Mixin no es su
    bloqueo actual.
- **The Copper Rail 0.9.12**
  - **Qué carga**: Fabric Loader descubre el mod; la inicialización estática de
    `TCRMod` registra el bloque `CopperRailBlock` y su `BlockItem` antes de entrar en
    `onInitialize`.
  - **Qué falla**: `IllegalAccessError` en `TCRMod.onInitialize` (línea 51) al acceder
    al campo privado `CreativeModeTabs.REDSTONE_BLOCKS`; termina en
    `ENTRYPOINT_FAILED` y `0 generated ... 1 failed`. No hay `.hmod`.
  - **Qué falta**: (1) access wideners/class tweakers de Fabric API
    (`fabric-creative-tab-api-v1`/transitivos) para `CreativeModeTabs`, igual que el
    mod anterior; (2) runtime de Mixin + MixinExtras con transformación real del juego
    para sus 3 mixins de vagonetas (sin esto el bloque podría registrarse pero no
    cambiaría el comportamiento del raíl); (3) representar `CopperRailBlock`, subclase
    de `PoweredRailBlock` con propiedades de estado y lógica de empuje, no solo
    `Block` simple; el generador actual rechazaría el bloque por clase no simple y
    propiedades, y descartaría su `BlockItem`; (4) exportar el modificador dinámico de
    `LootTableEvents.MODIFY` para minas abandonadas. Es el más cercano a registrar
    contenido porque su único bloque/ítem ya se registra antes del fallo; su bloque
    sigue sin ser representable por el generador.
- **Copper Hopper 0.25.2+26.3**
  - **Qué carga**: Fabric Loader descubre el mod y ejecuta el entrypoint `main`
    (`FabricMainInitializer`); el bloque estático `ExactlyOnceInitializer` escribe/lee
    la configuración por defecto (`Wrote default copperhopper.properties`,
    `Configuration loaded: ...`). En la prueba temporal el archivo
    `config/copperhopper.properties` quedó dentro del directorio temporal usado como
    cwd (no en el repo ni en `ferroloom-test`).
  - **Qué falla**: `IllegalAccessError: failed to access class
    net.minecraft.world.inventory.MenuType$MenuSupplier` en
    `FabricMainInitializer$ExactlyOnceInitializer.doStandardRegistrations` (línea 112)
    al ejecutar `new MenuType<>(CohoScreenHandler::new, FeatureFlags.VANILLA_SET)`.
    No llegó a registrar menú, bloques, ítems, block entity ni vagoneta;
    `ENTRYPOINT_FAILED` y `0 generated ... 1 failed`.
  - **Qué falta**: (1) access wideners/class tweakers de Fabric API
    (`fabric-menu-api-v1.classtweaker`: `MenuType$MenuSupplier` y constructor de
    `MenuType`; probablemente también los de `fabric-object-builder-api-v1` para
    `BlockEntityType$BlockEntitySupplier` y los transitivos); (2) Mixin runtime +
    MixinExtras para `HopperBlockEntityMixin` y `MinecartItemMixin` (filtrado de
    ítems/vagoneta); (3) representar bloques personalizados `CohoBlock` con
    `WeatheringCopper`, block entity/ticker y `CohoItem`, no simples `Block`; (4)
    entidad de vagoneta, `MenuType`/screen handler, registro dinámico de
    oxidación/wax (`OxidizableBlocksRegistry`) y configuración; (5) block entities con
    `FabricBlockEntityTypeBuilder`. Es el que más bloqueos acumula de los tres.

### 21.4 Carencias ordenadas por cuántos mods desbloquearían

1. **Access wideners / class tweakers de Fabric (y de mods) — 3/3 mods.** Es el fallo
   inmediato y común de los tres: el bridge carga Minecraft con el jar tal cual
   (campos/constructores privados o package-private) y los mods se compilaron contra
   las clases ensanchadas por Fabric API (`fabric-creative-tab-api-v1`,
   `fabric-menu-api-v1`, `fabric-transitive-access-wideners-v1`, etc.). Sin aplicar
   esos `.classtweaker`/`.accesswidener` y `transitive-accessible`/`inject-interface`,
   los tres mueren en `onInitialize` por `IllegalAccessError`. Es también el único
   cambio que, por sí solo, permitiría seguir más allá del primer fallo a los tres.
2. **Bloques personalizados (subclases, propiedades de estado, block entities y
   block items) — 3/3 mods.** CookBook tiene 5 bloques custom + block entity; Copper
   Rail tiene `CopperRailBlock` con propiedades; Copper Hopper tiene 8 `CohoBlock` con
   `WeatheringCopper` y block entity. El `ContentCollection` actual solo acepta
   `net.minecraft.world.level.block.Block` simple, sin propiedades ni block entity, y
   descarta bloques y sus `BlockItem`. Para Copper Rail es además su único contenido
   registrable.
3. **Exportar registros/eventos dinámicos y datos ligados a lógica Java — 3/3 mods.**
   `LootTableEvents.MODIFY` (CookBook y Copper Rail), `OxidizableBlocksRegistry`
   (Copper Hopper), recetas/pociones/block entity/menú registrados en Java (CookBook y
   Copper Hopper) no se capturan en el content report ni se traducen a `.hmod`; los
   assets/data estáticos sí se copian, pero no las modificaciones en runtime.
4. **Runtime de Mixin + MixinExtras con transformación de Minecraft — 2/3 mods.**
   The Copper Rail (3 mixins de vagoneta) y Copper Hopper (2 mixins de hopper/vagoneta)
   lo necesitan para su comportamiento jugable; Adventurer's CookBook declara la
   configuración pero con lista de mixins vacía. El bridge actual no aplica Mixin.
5. **Block entities/entidades/menús/screens y entrypoint `client` — 2/3 mods.**
   CookBook (`SeedMakerBlockEntity`, `ExtendedMenuType`, `SeedMakerScreen`, entrypoint
   `client`) y Copper Hopper (`CohoBlockEntity`, `MenuType`/`CohoScreen`, entidad
   `CohoMinecartEntity`, entrypoint `client`); Copper Rail no tiene nada de esto. Hoy
   solo se ejecuta `main` y no hay modelo de contenido para block entities, menús,
   entidades ni pantallas.
6. **Ítems con clases/componentes/comportamiento Java — 2/3 mods.** CookBook
   (comida/compostables/tooltips y clases `JuiceItem`/`DynamicJuiceItem`/`FoodBowlItem`/
   `MudBallItem`) y Copper Hopper (`CohoItem`/`CohoMinecartItem`); Copper Rail solo
   tiene un `BlockItem` normal. El generador actual usa un template de ítem genérico
   (`minecraft:stick` por defecto para clases no reconocidas) y no conserva
   componentes ni lógica de uso.
7. **Tolerar registros parciales cuando falla `onInitialize` (diagnóstico/exportación
   parcial) — 1-2/3 mods.** Adventurer's CookBook y The Copper Rail ya registraron
   ítems/bloques en la inicialización estática antes del fallo de entrypoint, pero el
   bridge convierte cualquier `ENTRYPOINT_FAILED` en fallo total y no ejecuta
   `collectContent`; es una carencia secundaria, no suficiente para un mod funcional
   por sí sola.

Conclusión: las tres pruebas confirman que el siguiente cuello de botella real para
mods Fabric de contenido no es el registro básico de ítems (ya cubierto por la Tarea 10
y siguientes), sino la **fidelidad del runtime Fabric** (access wideners/classtweakers,
Mixins) y la **representación de bloques/entidades/eventos con lógica Java** en el
`.hmod`. El punto 1 (access wideners/class tweakers de acceso) se implementó en la
sección 22.

## 22. Tarea 15: access wideners y class tweakers de acceso en el classloader del bridge

Fecha: 2026-12-23. Objetivo: implementar **solo** access wideners y class tweakers de
acceso (los de Fabric API y los de los mods) en el classloader del bridge, usando lo que
ya ofrece Fabric Loader, sin Mixin y sin modificar el jar de Minecraft en disco. Se
amplió con un mod de prueba propio que usa un access widener y se volvieron a ejecutar
los 3 mods reales de la sección 21 en instancias temporales.

### 22.1 Implementación

- **`AccessTweakers` (nuevo, `bridge/src/main/java/dev/ferroloom/bridge/AccessTweakers.java`)**:
  - Lee los `classTweaker`/`accessWidener` declarados por los mods descubiertos con
    `loader.getAllMods()` y `LoaderModMetadata.getClassTweaker()` (la misma ruta
    `ModContainer.findPath`) y los de los módulos de Fabric API. Para Fabric API,
    localiza el jar envoltorio `fabric-api` en el classpath del bridge (o, como
    fallback, los jars de módulos `fabric-*` del `FERROLOOM_GAME_CLASSPATH`), lee sus
    `fabric.mod.json` y sus `META-INF/jars/*.jar` anidados, y extrae el `accessWidener`
    de cada módulo.
  - Usa el parser/lector de Fabric Loader (`ClassTweakerReader`, `ClassTweaker`,
    `ClassTweakerVisitor`, `AccessWidenerVisitor` del jar fijado `fabric-loader-0.20.1`)
    y carga el resultado en `FabricLoaderImpl.INSTANCE.getClassTweaker()`. El visitor
    solo reenvía `visitHeader` y `visitAccessWidener`: se aplican entradas de acceso
    (`accessible`/`extendable`/`transitive-*`), y se ignoran deliberadamente
    `inject-interface`, extensiones de enum y Mixin (fuera de alcance de este corte).
  - En la ejecución de prueba se cargaron **34 ficheros de class tweaker de módulos de
    Fabric API** con **277 clases objetivo**; con el fixture propio se cargaron 35
    ficheros. El estado se registra en el log como
    `Access class tweakers loaded: N file(s), M target class(es)`.
- **`Bridge` / `GameClassLoader`**:
  - El orden de arranque cambió para no cargar clases de Minecraft antes de tener los
    tweakers: se crea el `GameClassLoader` (sin cargar clases), se ejecuta Fabric
    Loader (`load`/`freeze`), se cargan los class tweakers, y solo entonces se instancia
    y se hace `bootstrap()` del adaptador de Fabric API y se ejecutan los entrypoints.
  - El `GameClassLoader` propio sustituye al `URLClassLoader` directo: al definir una
    clase del classpath de juego lee sus bytes y llama a
    `FabricTransformer.transform(false, envType, name, bytes)` de Fabric Loader.
    `BridgeGameProvider.getBuiltinTransforms` declara `CLASS_TWEAKS`; el transformador
    aplica `ClassTweaker.createClassVisitor` en memoria antes de `defineClass`. No se
    toca ningún jar en disco: el jar `minecraft-26.3-client.jar` queda intacto y solo se lee.
  - Como ahora el adaptador se carga después de `freeze()`, `BridgeGameProvider` sigue
    recibiendo el flag de Fabric API adapter para registrar el mod incorporado
    `fabric-api` con la misma semántica que antes.
- **Prueba propia**: nuevo fixture `tests/fixtures/access-widener` (`ferroloom-awtest`)
  y script `tools/test_access_widener.py`. El fixture declara
  `"accessWidener": "ferroloom.accesswidener"` y su fichero
  (`accessWidener v2 official`) ensancha el campo privado
  `CreativeModeTabs.PAINTING_COMPARATOR`; además accede directamente a
  `CreativeModeTabs.FOOD_AND_DRINKS` y construye `new MenuType<>(...)`, que dependen
  del class tweaker de `fabric-menu-api-v1`/`fabric-creative-tab-api-v1` de Fabric API
  (`MenuType$MenuSupplier` y constructor package-private/privado). El script compila el
  fixture contra stubs temporales en el directorio temporal para poder emitir los
  accesos directos sin modificar el jar de Minecraft, y verifica el marcador
  `FERROLOOM_ACCESS_WIDENER_OK minecraft:food_and_drinks` y el `entrypoint_ok`.

### 22.2 Pruebas automáticas

- `python3 tools/test_access_widener.py`: pasa
  (`Access widener/class tweaker bridge test passed.`), con
  `Access class tweakers loaded: 35 file(s), 277 target class(es)`.
- `python3 tools/test_bridge.py` (8 tests), `python3 tools/test_real_api.py`,
  `python3 tools/test_item_use.py`, `python3 tools/test_content_generation.py` y
  `python3 tools/test_sync_content_mods.py`: pasan sin regresiones.
- `cargo test --offline`: 45 tests pasan; `cargo fmt -- --check` y
  `cargo clippy --offline --all-targets -- -D warnings`: limpios.

### 22.3 Nueva ejecución temporal de los 3 mods reales

Se repitió `tools/sync_content_mods.py --instance-dir <temp>` con el cwd dentro de una
instancia temporal por mod, con los mismos jars y SHA-256 de la sección 21. Ninguno se
instaló en `ferroloom-test` y no se abrió ventana. Todos superaron ahora el
`IllegalAccessError` inicial y el log registró
`Access class tweakers loaded: 34 file(s), 277 target class(es)`.

- **Adventurer's CookBook 0.1.9**: pasa `ModItems`, `ModBlocks`, `ModBlockEntities`
  (`FabricBlockEntityTypeBuilder`), los `LootTableEvents.MODIFY`, y llega a
  `ModPotions.registerPotions`. **Siguiente fallo**:
  `AssertionError: Missing intrusive holder for ResourceKey[minecraft:potion /
  adventurerscookbook:vitality_potion]` en `MappedRegistry.register` llamado desde
  `ModPotions.registerPotion` (línea 33) al usar
  `Registry.registerForHolder(BuiltInRegistries.POTION, ...)`. `POTION` es un registro
  no-intrusive en 26.3 y el adaptador, al reabrirlo sin Mixin, le pone un
  `unregisteredIntrusiveHolders` vacío; el `register` de Minecraft exige entonces un
  holder intrusivo y falla. No se generó `.hmod` (`0 generated ... 1 failed`). Sigue
  pendiente la reapertura correcta de registros de Minecraft (sin Mixin) y, después,
  la representación de bloques/entidades/eventos.
- **The Copper Rail 0.9.12**: el entrypoint termina en `entrypoint_ok` y
  `sync_content_mods.py` genera `horizon-mods/thecopperrail.hmod` con **0 ítems, 0
  bloques y 17 ficheros de assets/data**; avisa que `CopperRailBlock` no es
  representable (clase no simple y propiedades `[inverted, powered, shape, waterlogged]`)
  y omite el bloque y su `BlockItem`. **Verificación real en Horizon temporal**: se
  montó una instancia temporal con el `.hmod` generado, runtime del bridge y mundo
  nuevo `T15Rail` en `horizon-client --headless`; el juego **no llega a abrir el
  mundo** y termina con código 1:
  `Horizon: recipe data/thecopperrail/recipe/copper_rail.json: result: unknown item
  thecopperrail:copper_rail` / `Horizon crashed`. Por tanto **no es compatible**: el
  `.hmod` no declara ítem ni bloque, y la receta copiada rompe la carga de Horizon. El
  siguiente bloqueo es el modelo de contenido para bloques personalizados/estados y la
  coherencia de assets/data (recetas/loot tables) cuando se omiten bloques; además sus
  3 mixins de vagonetas siguen sin ejecutarse.
- **Copper Hopper 0.25.2+26.3**: pasa la configuración y la creación/acceso a
  `MenuType` (el class tweaker de `fabric-menu-api-v1` ya ensancha
  `MenuType$MenuSupplier` y su constructor), pero falla al registrar el menú en
  `BuiltInRegistries.MENU`. **Siguiente fallo**:
  `AssertionError: Missing intrusive holder for ResourceKey[minecraft:menu /
  copperhopper:copper_hopper]` en `MappedRegistry.register` (línea 112 de
  `FabricMainInitializer`), el mismo problema de reapertura de registros no-intrusivos
  que Adventurer's CookBook. No se generó `.hmod` (`0 generated ... 1 failed`). Siguen
  pendientes la reapertura correcta de registros, Mixin/entidad/block entity y el
  modelo de bloques personalizados.

### 22.4 Resumen del avance

El access widener/class tweaker de acceso queda cubierto y verificado con un mod propio
y con los 3 mods reales: ya no es el bloqueo de entrada. Los siguientes fallos reales
son ahora (1) la reapertura de registros de Minecraft en el adaptador sin Mixin
(`Missing intrusive holder` en registros no-intrusivos como `POTION` y `MENU`), que
bloquea a Adventurer's CookBook y Copper Hopper; y (2) la representación de bloques
personalizados/estados y la coherencia de recetas/loot tables en el `.hmod`, que deja a
The Copper Rail generando un paquete vacío que además hace fallar la carga de Horizon.
No se ha declarado compatible ningún mod: The Copper Rail solo termina `onInitialize`,
pero su contenido generado no funciona en el juego.

## 23. Tarea 16: validación de referencias a contenido omitido y análisis de `Missing intrusive holder`

Fecha: 2026-12-23. Prioridad: un `.hmod` generado no puede impedir que se abra el
juego. Con The Copper Rail (sección 22) una receta apuntaba a un ítem omitido y
Horizon fallaba al cargar el mundo; `cargo horizon-mod check` no detectaba esa
referencia. Se implementó la validación/rechazo, se conservó la versión anterior y se
verificó en una instancia temporal que el mundo abre. Después se investigó el error
`Missing intrusive holder` de pociones y menús **sin implementar** su solución.

### 23.1 Implementación de la validación antes de instalar

- **Bridge Java**:
  - `ContentCollection` añade `omittedItems` y `omittedBlocks`.
    `FabricCommandAdapter.collectBlocks` registra en `omittedBlocks` todo bloque que
    se omite (clase no simple, block entity, propiedades de estado, sonido/map color no
    representables, BlockItem con id/clase/description id incompatible) y
    `collectContent` registra en `omittedItems` los `BlockItem` cuyo bloque fue omitido.
    `Bridge.writeContentReport` escribe `omittedItems` y `omittedBlocks` en el content
    report.
  - Se corrigió `captureCreativeTabs` para invocar los eventos con
    `FeatureFlags.VANILLA_SET` en vez de `FeatureFlagSet.of()`: con el conjunto vacío,
    `Item.isEnabled(...)` devolvía `false` para todos los ítems y `creativeTabItems`
    quedaba vacío; ahora las referencias de pestañas se observan y validan de verdad.
- **`tools/generate_content_mod.py`**:
  - Nuevas funciones `_reference_kind`, `_json_strings` y
    `_validate_omitted_references`. Antes de escribir el árbol ni el `.hmod`, se
    recorren los ficheros que se van a empaquetar en:
    - `data/<ns>/recipe/` y `data/<ns>/recipes/`;
    - `data/<ns>/loot_table/` y `data/<ns>/loot_tables/`;
    - `data/<ns>/tags/`;
    - `data/<ns>/horizon/creative_tab/` (incluida la pestaña sintética generada);
    y se comprueba que ningún valor/string JSON coincide con un id de
    `omittedItems`/`omittedBlocks`. También se revisan los ids de
    `creativeTabItems` del content report (eventos `CreativeModeTabEvents` de Fabric).
  - Los JSON inválidos en esas categorías también rechazan la generación con un error
    claro. Si hay cualquier dependencia de contenido omitido se lanza un
    `RuntimeError` antes de borrar/escribir el árbol o el `.hmod`:
    `mod <id> depends on omitted content; refusing partial package: <referencia> ...`
    (se listan todas las referencias encontradas, no solo la primera).
  - `sync_content_mods.py` ya ejecutaba la generación en un directorio temporal y solo
    escribía el `.hmod` tras generarlo correctamente; al recibir la excepción deja
    intactos el `.hmod` anterior, `content-state.json`, `horizon-mods.txt` y cualquier
    otro fichero de la instancia. No se instala una versión a medias.
  - Reejecutado el caso real de The Copper Rail 0.9.12 en una instancia temporal:
    ahora `sync_content_mods.py` lo rechaza (`0 generated ... 1 failed`) con el
    mensaje que lista `tag .../mineable/pickaxe.json`, `tag .../rails.json`,
    `loot_table .../copper_rail.json` y `recipe .../copper_rail.json` referenciando
    `thecopperrail:copper_rail`, y no crea `horizon-mods/thecopperrail.hmod`.

### 23.2 Fixture y pruebas

- **Fixture propio**: `tests/fixtures/omitted-reference` (`ferroloom_omitted`). Registra
  siempre un bloque simple representable (`simple_block` con BlockItem, assets, receta,
  loot table y tag válidos). La variante rota (recurso `broken.mode`, versión 1.1.0)
  registra además `custom_block` (`CustomBlock extends Block`, omitido por el puente) y
  lo referencia en:
  - `data/ferroloom_omitted/recipe/custom_block.json`;
  - `data/ferroloom_omitted/loot_table/blocks/custom_block.json`;
  - `data/ferroloom_omitted/tags/block/custom_blocks.json`;
  - una pestaña creativa vía `CreativeModeTabEvents` (`minecraft:building_blocks`).
- **`tools/test_omitted_references.py`**:
  - La versión válida genera un `.hmod` con `simple_block` (0 items, 1 block, 9
    ficheros) y `cargo horizon-mod check` pasa.
  - La versión rota es rechazada por `generate_content_mod` antes de escribir nada:
    el mensaje contiene las cuatro referencias (`recipe`, `loot table`, `tag` y
    `creative tab`) al ítem/bloque omitido `ferroloom_omitted:custom_block`, y no
    existe ni el árbol ni el `.hmod` en el directorio de salida.
  - En `sync_content_mods.py`, tras generar la versión válida se sustituye el jar por
    la versión rota: el sync reporta `failed`, el `.hmod` anterior conserva exactamente
    sus bytes, `content-state.json` y `horizon-mods.txt` no cambian y no quedan
    ficheros temporales/hmod nuevos.
- **Verificación en instancia temporal**: se creó una instancia temporal con el jar
  válido y se sincronizó (`.hmod` generado); se sustituyó por el jar roto y el sync lo
  rechazó conservando el `.hmod` anterior; se instaló el runtime del bridge y se abrió
  un mundo nuevo `T16Omitted` con `horizon-client --headless` (sin ventana). El juego
  **abrió el mundo**, terminó con código 0 y los comandos
  `/give @s ferroloom_omitted:simple_block 1` y
  `/execute if items entity @s hotbar.* ferroloom_omitted:simple_block` pasaron
  (`Gave 1 [Simple Block]`, `Test passed. Count: 1`). El puente cargó el jar roto para
  ejecutar su entrypoint, pero el contenido instalado siguió siendo la versión válida
  anterior; el mundo abrió sin el crash de recetas desconocidas de Copper Rail.
- **Suite**: `python3 tools/test_omitted_references.py` pasa;
  `test_bridge.py`, `test_real_api.py`, `test_item_use.py`,
  `test_access_widener.py`, `test_content_generation.py` y
  `test_sync_content_mods.py` pasan; `cargo test --offline` (45 tests),
  `cargo fmt -- --check` y `cargo clippy --offline --all-targets -- -D warnings`
  limpios.

### 23.3 Investigación de `Missing intrusive holder` (propuesta, NO implementada)

Los dos fallos restantes de la sección 22 (`adventurerscookbook:vitality_potion` en
`BuiltInRegistries.POTION` y `copperhopper:copper_hopper` en
`BuiltInRegistries.MENU`) tienen la misma causa en el adaptador sin Mixin:

- En Minecraft 26.3, `MappedRegistry` tiene un campo privado
  `unregisteredIntrusiveHolders`. Su constructor decide si es un `Map` (registros
  creados con `registerDefaultedWithIntrusiveHolders`/`registerSimpleWithIntrusiveHolders`)
  o `null` (registros normales). `freeze()` exige que el mapa esté vacío y después lo
  pone a `null` en ambos casos.
  En `BuiltInRegistries` 26.3 solo son intrusivos `FLUID`, `BLOCK`, `ENTITY_TYPE`,
  `ITEM` y `BLOCK_ENTITY_TYPE`; `POTION` y `MENU` se crean con `registerSimple` y son
  **no intrusivos**.
- `MappedRegistry.register(key, value, info)` (línea 113 en el jar 26.3) hace:
  - si `unregisteredIntrusiveHolders != null`: `remove(value)` debe devolver el
    `Holder.Reference` creado antes por `createIntrusiveHolder` (es lo que usan los
    constructores de `Item` y `Block`); si no lo encuentra lanza
    `AssertionError: Missing intrusive holder for <key>:<value>`;
  - si el mapa es `null`: crea el holder normal en `byKey.computeIfAbsent(...)`.
- `FabricCommandAdapter.bootstrap()` ejecuta `Bootstrap.bootStrap()` (que deja los
  registros congelados y con `unregisteredIntrusiveHolders == null`) y luego, al
  desbloquearlos, escribe `unregisteredIntrusiveHolders = new IdentityHashMap<>()` en
  **todos** los `MappedRegistry`. Eso fuerza a `POTION` y `MENU` (no intrusivos) a
  entrar por la rama intrusiva: el mapa está vacío para el nuevo valor y salta el
  `AssertionError`. En `ITEM`/`BLOCK` sí hace falta el mapa para que
  `createIntrusiveHolder` funcione, por eso el contenido propio y el bloque simple del
  fixture sí registran.

**Propuesta para resolverlo (sin implementar en esta tarea):**

1. En el desbloqueo de registros del adaptador, separar ambos casos. Para cada
   `MappedRegistry`, poner `frozen = false`, pero asignar
   `unregisteredIntrusiveHolders = new IdentityHashMap<>()` **solo** a los registros
   que originalmente aceptan holders intrusivos (`BuiltInRegistries.BLOCK`, `ITEM`,
   `FLUID`, `ENTITY_TYPE`, `BLOCK_ENTITY_TYPE`, idealmente identificados por una lista
   explícita derivada de `BuiltInRegistries` o por su `Registry.key()`); dejar el campo
   como `null` en `POTION`, `MENU` y el resto de registros no intrusivos. Así
   `Registry.register`/`registerForHolder` en pociones y menús usará la creación normal
   de `Holder.Reference` en `byKey`, mientras los constructores de `Item`/`Block`
   seguirán teniendo su holder intrusivo.
2. Como comprobación de regresión, añadir un test/fixture que registre una poción y un
   `MenuType` en una instancia temporal, además de ítems/bloques, y volver a ejecutar
   Adventurer's CookBook y Copper Hopper para observar su siguiente fallo real (previsiblemente
   bloques personalizados/block entities, Mixin, etc.).
3. No se propone tocar `MappedRegistry` ni el jar de Minecraft en disco: el cambio es
   solo la reapertura selectiva de los campos de instancia en el adaptador. Si en el
   futuro se necesita soportar tags dinámicos, habría que revisar además
   `frozenTags`/`allTags` tras añadir entradas, pero para el error actual la causa y el
   cambio mínimo están acotados al mapa intrusivo.

La propuesta se implementó en la sección 24.

## 24. Tarea 17: reapertura selectiva de registros, rechazo de registros no representables y siguiente fallo de los 3 mods

Fecha: 2026-12-24. Se implementó la propuesta de la sección 23.3 (solo la reapertura
selectiva de `unregisteredIntrusiveHolders` en el adaptador, sin tocar el jar de
Minecraft), se añadieron pruebas de registro de poción y menú propios junto con ítems y
bloques, y se añadió el rechazo explícito de registros que Horizon no puede representar
para que no se pierdan en silencio.

### 24.1 Implementación

- **`FabricCommandAdapter.bootstrap`**: al desbloquear los `MappedRegistry` de
  `BuiltInRegistries`, se restaura `unregisteredIntrusiveHolders = new
  IdentityHashMap<>()` únicamente en los registros que usan holders intrusivos
  (`FLUID`, `BLOCK`, `ENTITY_TYPE`, `ITEM`, `BLOCK_ENTITY_TYPE`, vía
  `usesIntrusiveHolders`). En `POTION`, `MENU` y el resto de registros no intrusivos el
  campo queda `null`, de modo que `MappedRegistry.register` sigue la vía normal
  `byKey.computeIfAbsent` en lugar de buscar un holder intrusivo inexistente. Los
  constructores de `Item`/`Block` siguen teniendo su mapa intrusivo y registrando
  ítems/bloques como antes.
- **Registros no representables**:
  - `ContentCollection` añade `unsupportedRegistries` (`Map<String, List<String>>`).
  - `FabricCommandAdapter.collectUnsupportedRegistries` recorre todas las registries de
    `BuiltInRegistries.REGISTRY` salvo `ITEM` y `BLOCK` y anota las entradas cuyo
    namespace pertenece al mod (p. ej. `minecraft:potion`,
    `minecraft:menu`, `minecraft:block_entity_type`, `minecraft:entity_type`,
    `minecraft:recipe_serializer`, `minecraft:recipe_type`, etc.).
  - `Bridge.writeContentReport` escribe `unsupportedRegistries` en el content report.
  - `tools/generate_content_mod.py` rechaza antes de escribir árbol/`.hmod` si hay
    `omittedItems`/`omittedBlocks` no referenciados (los referenciados ya se rechazan
    con el mensaje de la sección 23) o si `unsupportedRegistries` no está vacío, con un
    mensaje `mod <id> registers content Horizon cannot represent; refusing partial
    package: ...` que lista registro y ids. Así ningún registro no representable se
    pierde en silencio y no se instala una versión a medias. El rechazo de un bloque
    omitido no referenciado también sustituye al antiguo `None` con warning del fixture
    `unsupported-block`, que ahora se espera como error claro.

### 24.2 Pruebas añadidas y ejecutadas

- **Fixture `tests/fixtures/registry-kinds` (`ferroloom_regtest`)** y
  `tools/test_registry_registration.py`:
  - Registra un ítem (`reg_item`), un bloque simple + BlockItem (`reg_block`), una
    poción con `Registry.registerForHolder(BuiltInRegistries.POTION, ...)` y un menú
    con `new MenuType<>(...)`/`Registry.register(BuiltInRegistries.MENU, ...)`; el
    menú se compila contra un stub temporal de `MenuType` (como en el fixture de
    access widener) y en runtime usa el constructor ya ensanchado por el class tweaker
    de Fabric API.
  - Verifica `entrypoint_ok`, el marcador `FERROLOOM_REGISTRY_OK` y el content report:
    `items` contiene `reg_item`, `blocks` contiene `reg_block`, no hay
    `omittedItems`/`omittedBlocks`, y `unsupportedRegistries` contiene
    `minecraft:potion: [ferroloom_regtest:reg_potion]` y
    `minecraft:menu: [ferroloom_regtest:reg_menu]`.
  - `generate_content_mod` rechaza el jar con
    `mod ferroloom_regtest registers content Horizon cannot represent; refusing partial
    package: minecraft:menu [ferroloom_regtest:reg_menu]; minecraft:potion
    [ferroloom_regtest:reg_potion]` y no deja `.hmod`.
  - El test de contenido `test_content_generation.py` actualizado comprueba el rechazo
    claro del fixture de bloque custom no representable; `test_omitted_references.py`
    sigue pasando.
- **Suite**: `test_bridge.py`, `test_real_api.py`, `test_item_use.py`,
  `test_access_widener.py`, `test_content_generation.py`, `test_sync_content_mods.py`,
  `test_omitted_references.py` y `test_registry_registration.py` pasan;
  `cargo test --offline` (45 tests), `cargo fmt -- --check` y
  `cargo clippy --offline --all-targets -- -D warnings` limpios.

### 24.3 Nueva ejecución temporal de los 3 mods reales (siguiente fallo)

Se volvió a ejecutar `tools/sync_content_mods.py` en una instancia temporal aislada
por mod, con los mismos jars y SHA-256 de la sección 21. Los tres pasan ya el registro
de pociones/menús o quedan en el siguiente punto real:

- **Adventurer's CookBook 0.1.9**: el entrypoint `main` ahora termina en
  `entrypoint_ok` (pasan `ModItems`, `ModBlocks`, `ModBlockEntities`, loot tables,
  `ModPotions`, `ModScreenHandlerType`, `ModRecipes`). **Siguiente fallo**:
  `CONTENT_REPORT_FAILED: java.lang.IllegalArgumentException: Cannot add empty stack`
  al ejecutar `captureCreativeTabs`: el callback del mod
  `ModBlocks.lambda$registerModBlocks$0` llama a `SEED_MAKER.asItem()` y
  `Block.asItem()` devuelve `Items.AIR` (stack vacío) porque el `BlockItem` del mod no
  está en `Item.BY_BLOCK`: en Fabric real lo rellena el tracker/mixin de
  `fabric-registry-sync-v0`, que el bridge sin Mixin no ejecuta. No se llega a generar
  `.hmod`; no es compatible. (Además, si se registrara, sus pociones/menús/block
  entity/recetas custom serían rechazados por `unsupportedRegistries`.)
- **The Copper Rail 0.9.12**: entrypoint OK, pero el sync lo rechaza por referencias a
  contenido omitido: `tag .../mineable/pickaxe.json`, `tag .../rails.json`, `loot_table
  .../copper_rail.json`, `recipe .../copper_rail.json` y ahora también la pestaña
  creativa `minecraft:redstone_blocks` referencian el ítem/bloque omitido
  `thecopperrail:copper_rail` (`0 generated ... 1 failed`). Sigue sin `.hmod`; no es
  compatible.
- **Copper Hopper 0.25.2+26.3**: pasa configuración, registro del menú, bloques/ítems,
  block entity, vagoneta y el registro de la entidad; **siguiente fallo**:
  `ENTRYPOINT_FAILED` / `ExceptionInInitializerError` causado por
  `java.lang.UnsupportedOperationException` en
  `com.google.common.collect.ImmutableMap.put` desde
  `OxidizableBlocksRegistryImpl.registerNextStage` (Fabric API
  `fabric-content-registries-v0`): intenta hacer mutable `WeatheringCopper.NEXT_BY_BLOCK`
  mediante el mixin `WeatheringCopperMixin` de Fabric API, que el bridge sin Mixin no
  aplica y el `Supplier` sigue devolviendo un `ImmutableMap`. No se generó `.hmod`
  (`0 generated ... 1 failed`). Sigue pendiente Mixin/Fabric API Mixin para ese mapa y
  el modelo de bloques personalizados.

## 25. Tarea 18: alcance de la versión 0.1, análisis estático previo y prueba de 5 mods de Modrinth

Fecha: 2026-12-24. Se definió en `README.md` el alcance público de la versión 0.1
(ítems, bloques sencillos, recetas y comandos, con sus límites), se añadió el comando
`tools/analyze_mod.py` para analizar un jar **sin ejecutar código del mod** antes de
instalarlo y se buscaron y probaron 5 mods Fabric 26.3 de código abierto de Modrinth en
instancias temporales aisladas. No se tocó `ferroloom-test`, no se abrió ninguna
ventana y no se modificó el jar de Minecraft en disco.

### 25.1 Alcance de la versión 0.1 en README

`README.md` tiene ahora una sección **«Versión 0.1: alcance y límites»** que define:

- **Incluido**: ítems simples (`Item` base, `max_stack_size`/`rarity`, recursos y
  recetas propias; los `BlockItem` de bloques sencillos se generan con el bloque; la
  pestaña creativa es propia del mod y no se editan pestañas vanilla), bloques sencillos
  (`net.minecraft.world.level.block.Block` directo, sin estados/block entity, con
  `BlockItem` del mismo id y recursos/loot/tags del jar), recetas vanilla de data pack
  en namespaces propios, comandos `CommandRegistrationCallback`/`FerroLoomCommands`, el
  subconjunto experimental de `Item.use` con acciones diferidas ya soportadas, y
  `sync_content_mods.py` + el nuevo análisis estático previo.
- **Límites claros**: solo entrypoint `main`; sin Mixin/MixinExtras ni transformación
  general (solo class tweakers de acceso); sin submódulos de Fabric API como ids de mod
  separados (`fabric-api` sí está satisfecho); sin subclases propias de ítem/bloque,
  comidas/componentes/durabilidad, block entities, entidades, menús, pociones, fluidos,
  recetas con tipos/serializers propios, pestañas registradas, networking, worldgen/
  dimensiones ni render cliente; recursos solo en namespaces propios válidos
  (`[a-z0-9_]{1,64}`, se ignoran `assets/minecraft/**` y `data/minecraft/**` fuera de
  `tags/**`); sin jars anidados/nativos; comandos sin contexto real de jugador/servidor/
  mundo; sin servidor dedicado ni sandbox; limitaciones conocidas del cliente headless.

### 25.2 Comando de análisis estático (`tools/analyze_mod.py`)

Se añadió `tools/analyze_mod.py` (solo biblioteca estándar de Python). No lanza JVM ni
ejecuta `onInitialize` ni carga clases del mod: abre el ZIP en solo lectura, parsea
`fabric.mod.json`, inspecciona recursos JSON y parsea los `.class` (constant pool,
clase base, interfaces, referencias de campos/métodos y descriptores) para clasificar el
jar.

- **Uso**: `python3 tools/analyze_mod.py <jar>` imprime `Archivo`, `Mod`, `Veredicto` y
  los motivos agrupados en `[bloqueo]`, `[parcial]` y `[soportado/detectado]`;
  `--json` emite un objeto con `verdict`, `blockers`, `partial_reasons`, `supported` y
  `resources`.
- **Códigos de salida**: 0 `compatible`, 1 `parcial`, 2 `no compatible`, 3 error de
  lectura (jar inexistente/inválido).
- **Veredictos**:
  - `no compatible`: hay un bloqueo definido (metadatos/ids/namespaces inválidos,
    `environment: server`, falta `main`, entrypoint `preLaunch` o adapter no Java,
    Mixin/plugin/config no vacía, directiva no soportada en access widener/class
    tweaker, jars anidados o librerías nativas, dependencia de un submódulo `fabric-*`
    no expuesto, registro fuera de `ITEM`/`BLOCK` como `POTION`/`MENU`/
    `CREATIVE_MODE_TAB`/`BLOCK_ENTITY_TYPE`/`ENTITY_TYPE`/`FLUID`/`RECIPE_SERIALIZER`,
    subclase propia o clase no simple de bloque, `EntityBlock`, receta con tipo no
    vanilla, JSON inválido en recursos copiados, o recursos solo en
    `assets/minecraft`/`data/minecraft` no tags que el generador no copia).
  - `parcial`: hay contenido soportado o posible, pero también partes no verificables
    estáticamente o fuera del subconjunto fiel: entrypoints `client`/`server`,
    subclase propia de `Item`, propiedades de `Item.Properties`/`BlockBehaviour.Properties`
    no conservadas, reflexión/`Class.forName`/nombres obfuscados multiversión,
    worldgen/biomas/dimensiones, networking, APIs de Fabric/Minecraft no modeladas,
    comandos que usan contexto de jugador/servidor, recursos de `minecraft` no
    copiados junto a otros sí copiados, funciones de datapack o clases Mixin no
    declaradas. También es `parcial` si no se detectó contenido del alcance 0.1 de
    forma estática. No se declara `compatible` si queda algo sin clasificar.
  - `compatible`: no hay bloqueos ni salvedades y se detectó contenido del alcance
    (registro en `BuiltInRegistries.ITEM`/`BLOCK`, comandos, o recursos/recetas
    propios). El propio comando imprime la nota de que es un veredicto solo estático y
    no garantiza el resultado de `onInitialize`.
- **Hallazgo durante las pruebas**: el puente satisface el mod `fabric-api`, pero no
  expone los submódulos de Fabric API (`fabric-resource-loader-v0`, etc.) como ids de
  mod independientes. Un `depends` de uno de ellos falla en la resolución de Fabric
  Loader (`MOD_RESOLUTION`). El analizador los marca como bloqueo desde el principio.
- **Pruebas (`tools/test_mod_analysis.py`)**: compila fixtures temporales y comprueba:
  - jar simple (Item + `CreativeModeTabEvents` + receta + estático que escribiría un
    marcador si se ejecutara) → `compatible`, exit 0, y el marcador **no** existe tanto
    con la API como con el CLI (el análisis no ejecuta código);
  - jar con `BuiltInRegistries.POTION` → `no compatible`, exit 2;
  - fixture `unsupported-block` con subclase de `Block` → `no compatible` con motivo
    de bloque propio;
  - jar con subclase propia de `Item` → `parcial`;
  - `depends` de `fabric-resource-loader-v0` → `no compatible`;
  - `fabric.mod.json` con config Mixin no vacía → `no compatible`;
  - jar corrupto → `AnalysisError`.
  Resultado: `Mod analysis test passed.`

### 25.3 Búsqueda en Modrinth y prueba de 5 mods Fabric 26.3 de código abierto

Se consultó la API v2 de Modrinth con facetas `versions:26.3`, `categories:fabric`,
`project_type:mod`, licencias de código abierto y repositorio/source URL cuando aplica, y
se revisaron metadatos, recursos y bytecode de los candidatos. Se descartó Dirt &
Diamonds (`dirtmond`) porque Modrinth no le asigna una licencia de código abierto ni
repositorio (licencia personalizada; el jar declara `CC0-1.0`); además, al probarlo su
generación fallaba con `Cannot add empty stack` en `captureCreativeTabs` porque el
callback acepta un `Block` cuyo `BlockItem` no está en `Item.BY_BLOCK` (el tracker/mixin
de `fabric-sync` no se aplica). No se cuenta entre los 5 mods de código abierto
probados.

Los 5 mods open source probados (jars y checksums solo en `build/`/temporales, no se
versionan):

| Mod | Versión | Licencia | Fuente | URL / SHA-256 | Analizador | Resultado real |
|---|---|---|---|---|---|---|
| Compressed Blocks | 1.0.3 (`ZhWlIy4I`) | CC0-1.0 | https://github.com/simonLeary42/compressed_blocks | https://cdn.modrinth.com/data/bOVN93ek/versions/ZhWlIy4I/compressed_blocks-1.0.3.jar · `cbd7e39616b25d76f4cfb38981ce0d9dcf9612c8ebbb101a77cba357a702d833` | `compatible` | **Funciona** (ítems + recetas) |
| Craft Infested Blocks | 1.0.0+mod (`UW8ACwbY`) | MIT | https://codeberg.org/jodeks-datapacks/craft-infested-blocks | https://cdn.modrinth.com/data/QyM4ptvi/versions/UW8ACwbY/craft-infested-blocks-1.0.0.jar · `83df648148a648b5f3df0278f8a031ffd95de1ffaaf59919e36687173e8cbe50` | `no compatible` | **No carga**: falta `fabric-resource-loader-v0` |
| Simple Playtime Command | 1.1.0+mc26.3 (`PxrVrsA8`) | MIT | (sin `source_url` en Modrinth; jar del proyecto `NYnKGxNW`) | https://cdn.modrinth.com/data/NYnKGxNW/versions/PxrVrsA8/simple-playtime-command-1.1.0%2Bmc26.3.jar · `7bd966db5aadd661d0fd1b2e7bcef39a0f45b581fce57770bc0b02bc7311c382` | `parcial` | **Comando registrado, ejecución falla** por contexto sin jugador |
| Unobtainable Blocks | 1.4.0+mc26.3 (`GECsGAPM`) | MIT | https://github.com/telecter/UnobtainableBlocks | https://cdn.modrinth.com/data/JQpkGd3T/versions/GECsGAPM/unobtainableblocks-1.4.0%2Bmc26.3.jar · `49f4354adcb802a15ffb3c31699aecac26ee9ec71dbe56cb440f5848283df25f` | `parcial` | **Parcial**: ítems existen; BlockItem vanilla no coloca bloque |
| Stacked Blocks | 26.09.15-26.3-fabric (`VBD7okxm`) | MIT | https://github.com/axperty/stackedblocks | https://cdn.modrinth.com/data/UYrNpKJN/versions/VBD7okxm/stackedblocks-26.09.15-26.3-fabric.jar · `f5aa5b7dea64d908d19c08a8f886b5967f32477f26fa135029053c91212ce081` | `no compatible` | **Sin `.hmod`**: bloques omitidos por sonidos no mapeados y pestaña propia |

Resultados detallados de la ejecución temporal (cwd y `HORIZON_HOME`/`XDG_*`/mundo
nuevos por mod, cliente `horizon-client --headless` con command harness, copia temporal
del launcher y `--resources` en solo lectura de `ferroloom-test`, sin modificar
`ferroloom-test`):

- **Compressed Blocks 1.0.3**: `sync_content_mods.py` generó
  `horizon-mods/compressed_blocks.hmod` con **12 ítems, 0 bloques y 75 ficheros**
  (incluye sus 24 recetas propias). El juego abrió el mundo (`content from 3 mod(s)`;
  catálogo de 1670 ítems, 12 más que vanilla) y el command harness registró:
  `/give @s compressed_blocks:compressed_stone 1` → `Gave 1 [Compressed Stone]`;
  `/execute if items entity @s hotbar.* compressed_blocks:compressed_stone` → `Test
  passed. Count: 1`; `/recipe give @s compressed_blocks:compressed_stone` → `Unlocked
  1 recipe(s)`; `/clear ...` → `Removed 1 item(s)`. Los ítems usan la plantilla
  `minecraft:stick` y una pestaña creativa propia generada; los recursos propios
  (modelos/texturas/nombres) y las recetas cargan. Es el único mod de la muestra que
  funciona de extremo a extremo dentro del alcance 0.1.
- **Craft Infested Blocks 1.0.0+mod**: el análisis estático ya avisa
  `no compatible` por requerir `fabric-resource-loader-v0`. `sync_content_mods.py`
  falla con `MOD_RESOLUTION` (`requires any version of fabric-resource-loader-v0,
  which is missing!`) y no crea `.hmod`. Al abrir el mundo con el jar en
  `fabric-mods/` el puente falla la carga de mods y el juego abre sin contenido;
  `/recipe give @s craft_infested_blocks:infested_stone` responde `Unknown recipe`.
- **Simple Playtime Command 1.1.0+mc26.3**: `sync_content_mods.py` lo marca como
  `skipped` (`no Horizon content found`, no genera `.hmod`, estado `skipped`), pero el
  jar sigue en `fabric-mods/` y el bridge ejecuta su `main`. En el juego el bridge
  carga el mod, `entrypoint ok`, registra la raíz `playtime` (`fabric commands
  registered: playtime (0 rejected)`) y llega a `bridge ready`; al ejecutar
  `/playtime` el handler Java falla con `CommandSyntaxException: A player is required
  to run this command here` (`HANDLER_FAILED`) y el chat muestra
  `[FerroLoom] Error en el mod Java (HANDLER_FAILED)`. El comando queda registrado,
  pero no es funcional en el puente 0.1 porque necesita un jugador real. Coincide con
  el veredicto `parcial` del analizador (`CommandSourceStack.getPlayerOrException` y
  `ServerPlayer`/stats).
- **Unobtainable Blocks 1.4.0+mc26.3**: el análisis da `parcial` (ítems con
  `BlockItem` de bloques vanilla, pestaña por eventos, recursos propios). El sync
  genera `unobtainableblocks.hmod` con **7 ítems, 0 bloques y 27 ficheros**; cada ítem
  queda con plantilla `minecraft:stick` y rareza `epic` (sin `block`/comportamiento de
  colocación). En el juego el mundo abre (1665 ítems, 7 más que vanilla) y
  `/item replace entity @s hotbar.0 with unobtainableblocks:nether_portal 1` →
  `Replaced 1 slot(s) ... [Nether Portal]`; `/execute if items ...` pasa;
  `/give @s unobtainableblocks:fire 1` y `/clear` pasan. Sin embargo, tras equipar el
  ítem y enviar `use_block` sobre el bloque de suelo, `/execute if block 0 100 0
  minecraft:air` sigue pasando y `minecraft:nether_portal` no aparece: el ítem existe
  como objeto simple, pero **no coloca** el bloque vanilla que representa.
- **Stacked Blocks 26.09.15-26.3-fabric**: el análisis estático da `no compatible`
  (registro `BuiltInRegistries.CREATIVE_MODE_TAB`, constructor de pestaña propia, etc.).
  El sync no genera `.hmod` (`0 generated ... 1 failed`): el puente omite todos los
  bloques por sonidos de 26.3 no mapeados (`SoundType` de cherry/bamboo/crimson/warped/
  netherite/resin) y el generador rechaza el paquete porque tags, loot tables y recetas
  referencian esos bloques omitidos; además el registro de pestaña propia caería en
  `unsupportedRegistries`. El juego abre sin contenido y
  `/give @s stackedblocks:stacked_stone_blocks 1` responde
  `Unknown item`.

Conclusión de la muestra: el alcance 0.1 se cumple de verdad con un mod de ítems y
recetas simples (`Compressed Blocks`), mientras que los límites documentados explican
los fallos reales: submódulo de Fabric API no expuesto (`Craft Infested Blocks`),
comandos que requieren jugador real (`Simple Playtime Command`), `BlockItem` de un
bloque vanilla tratado como ítem simple (`Unobtainable Blocks`) y bloques omitidos/
pestaña propia (`Stacked Blocks`).

### 25.4 Verificación y limpieza

- Nuevo test `tools/test_mod_analysis.py`: `Mod analysis test passed.`
- Suite Python completa (`test_bridge.py`, `test_real_api.py`, `test_item_use.py`,
  `test_access_widener.py`, `test_content_generation.py`, `test_sync_content_mods.py`,
  `test_omitted_references.py`, `test_registry_registration.py`,
  `test_mod_analysis.py`): todo pasa.
- `cargo test --offline` (45 tests), `cargo fmt -- --check` y
  `cargo clippy --offline --all-targets -- -D warnings`: limpios.
- Los directorios temporales de instancias/juegos/pruebas (jars de Modrinth, mundos,
  copias temporales del launcher) se eliminaron al terminar; no se versionó ningún jar,
  `.hmod`, build ni artefacto generado.

## 26. Tarea 19: cierre de carencias de la 0.1 (resource-loader, BlockItem vanilla, sonidos y pestañas propias)

Fecha: 2026-12-24. Se cerraron las tres carencias de la sección 25 en commits
separados (`e2df771`, `05f7ee0`, `601b20e`, más el arreglo `b5d1f75` de versión de
manifiesto), se actualizaron las pruebas y el analizador, y se volvieron a probar los
5 mods de Modrinth en instancias temporales nuevas. No se cambió el pin de Horizon
(`c666da0`), no se tocaron mundos ni instancias reales, no se modificó el jar de
Minecraft en disco y no se versionaron jars, `.hmod` ni assets de terceros.

### 26.1 `fabric-resource-loader-v0` como dependencia real

- **Bridge**: `BridgeGameProvider` añade, cuando el adaptador de Fabric API está
  activo, los mods incorporados `fabric-resource-loader-v0` (`3.3.31+4fc5413f5d`) y
  `fabric-resource-loader-v1` (`3.1.4+67333dbc5d`), las versiones de los módulos
  reales de Fabric API 0.170.0+26.3 que ya están en el classpath de juego. Un
  `depends` de `fabric-resource-loader-v0` ya no falla con `MOD_RESOLUTION`.
- **Parte representable implementada**: los assets y data del jar se cargan como
  recursos del paquete de contenido generado (se siguen copiando todos los namespaces
  propios y los tags permitidos), de modo que un mod solo de datos como Craft Infested
  Blocks instala sus recetas/advancements en Horizon sin ejecutar Java. Lo que no se
  puede representar —reload listeners de Java o resource packs incorporados con
  lógica— no se ejecuta en Horizon; el analizador lo marca como `parcial` si el mod
  referencia esas APIs de `net/fabricmc/fabric/api/resource/`.
- **Analizador**: `TARGET_VERSIONS` incluye `fabric-resource-loader-v0`/`v1`; los
  `depends` de esos ids se aceptan como soportados. Otros submódulos de Fabric API
  siguen siendo bloqueo (`no compatible`).
- **Pruebas**: nuevo fixture `tests/fixtures/resource-loader` (mod solo de datos con
  `depends.fabric-resource-loader-v0`, una receta y un `lang`) y
  `tools/test_resource_loader.py`: el bridge llega a `ready`, el content report incluye
  su namespace, el `.hmod` contiene la receta y el lang, y el analizador da
  `compatible`; un segundo jar que referencia `ResourceManagerHelper` se analiza como
  `parcial`.

### 26.2 `BlockItem` de bloques vanilla coloca su bloque

- **Bridge/adaptador**: `ContentRegistration` guarda `block`; un `BlockItem` cuyo
  bloque no pertenece a los namespaces del mod (por ejemplo `Blocks.NETHER_PORTAL` de
  Unobtainable Blocks) se exporta como ítem con `block: "minecraft:<path>"` si su
  clase es exactamente `net.minecraft.world.item.BlockItem`. Un `BlockItem` con
  subclase propia se omite con warning en lugar de convertirse en un ítem simple.
  `Bridge.writeContentReport` escribe el campo `block`.
- **Generador**: `_item_declaration` emite `"block"` junto a `template`,
  `max_stack_size` y `rarity`; Horizon ya admite ese campo en `horizon/item/*.json` y
  lo usa para crear el `BlockItem` que coloca el bloque vanilla.
- **Analizador**: las referencias a `net/minecraft/world/level/block/Blocks` dejan de
  ser una salvedad `parcial` (son representables para `BlockItem` y
  `ofFullCopy`); se siguen bloqueando las subclases propias de bloque.
- **Pruebas**: nuevo fixture `tests/fixtures/vanilla-blockitem` y
  `tools/test_vanilla_block_item.py`: el ítem
  `ferroloom_vanilla_item:nether_portal` se genera como
  `{"template":"minecraft:stick","rarity":"epic","block":"minecraft:nether_portal"}`
  y el analizador lo da por `compatible`.

### 26.3 Sonidos de bloque de 26.3 y pestañas creativas propias

- **Sonidos**: `FabricCommandAdapter` mapea los 131 `SoundType` vanilla de Minecraft
  26.3 a un bloque vanilla con ese sonido (mapa diferido, inicializado tras el
  bootstrap porque tocar `SoundType` antes dispara `SoundEvents` sin bootstrap). Se
  añadieron los sonidos que faltaban, entre ellos `CHERRY_WOOD` →
  `minecraft:cherry_planks`, `BAMBOO_WOOD` → `minecraft:bamboo_planks`,
  `NETHER_WOOD` → `minecraft:crimson_planks`, `NETHERITE_BLOCK` →
  `minecraft:netherite_block`, `RESIN` → `minecraft:resin_block` y `RESIN_BRICKS` →
  `minecraft:resin_bricks`. También se corrigió `METAL` (ahora `minecraft:gold_block`)
  e `IRON` (`minecraft:iron_block`), y se busca por firma de eventos para `SoundType`
  personalizados equivalentes; los dos `SoundType` sin bloque vanilla propio
  (`TWISTING_VINES`, `DECORATED_POT_CRACKED`) se aproximan a `twisting_vines` y
  `decorated_pot`.
- **Pestañas creativas propias**: nuevo `CreativeTabRegistration` en el reporte
  (`creativeTabs`). El adaptador lee las pestañas registradas por los mods en
  `BuiltInRegistries.CREATIVE_MODE_TAB` (usando el mapa `byValue` del `MappedRegistry`
  para obtener los valores aunque sus holders no estén enlazados antes de un freeze),
  ejecuta `buildContents` con `ItemDisplayParameters` para capturar los ítems en orden,
  y guarda título, icono y elementos. `CREATIVE_MODE_TAB` deja de estar en
  `unsupportedRegistries`.
- **Generador**: escribe `data/<ns>/horizon/creative_tab/<path>.json` para cada
  pestaña propia, resuelve claves de traducción contra los `lang/en_us.json` copiados
  (por ejemplo `itemGroup.stackedblocks` → `Stacked Blocks`) y no duplica la pestaña
  por defecto si la pestaña propia ya cubre todo el contenido; si quedan ítems sin
  cubrir genera la pestaña de respaldo. Las referencias a contenido omitido en una
  pestaña propia se validan como cualquier otro JSON `horizon/creative_tab`.
- **Analizador**: permite `BuiltInRegistries.CREATIVE_MODE_TAB`, las clases
  `CreativeModeTab$Builder`/`DisplayItemsGenerator`/`Row`/`Type`/`TabVisibility` y
  `FabricCreativeModeTab`; informa del soporte de pestaña propia registrada.
- **Pruebas**: nuevo fixture `tests/fixtures/sounds-custom-tab` y
  `tools/test_sounds_custom_tab.py`: seis bloques con los sonidos nuevos se mapean a
  los bloques vanilla esperados y una pestaña registrada con
  `FabricCreativeModeTab.builder()` conserva título traducido, icono y los seis ítems;
  el analizador da `compatible`.

### 26.4 Normalización de versión Fabric para Horizon

Al probar Stacked Blocks, `cargo horizon-mod check` rechazó la versión Fabric
`26.09.15-26.3-fabric` con `invalid leading zero in minor version number`. El
generador normaliza ahora la parte numérica del núcleo a semver
(`26.09.15-26.3-fabric` → `26.9.15-26.3-fabric`) en `horizon-mod.toml` sin cambiar la
versión guardada en el estado de sincronización. `tools/test_sync_content_mods.py`
cubre el caso.

### 26.5 Pruebas automáticas

- Suite Python completa, ejecutada de nuevo tras todos los cambios:
  - `tools/test_bridge.py`: `All 8 bridge tests passed.`
  - `tools/test_real_api.py`: `Real API command bridge test passed.`
  - `tools/test_item_use.py`: `Java item-use bridge test passed.`
  - `tools/test_access_widener.py`: `Access widener/class tweaker bridge test passed.`
  - `tools/test_content_generation.py`: `Content generation test passed.`
  - `tools/test_sync_content_mods.py`: `Content sync test passed.`
  - `tools/test_omitted_references.py`: `Omitted reference validation test passed.`
  - `tools/test_registry_registration.py`: `Registry kind registration test passed.`
  - `tools/test_mod_analysis.py`: `Mod analysis test passed.`
  - `tools/test_resource_loader.py`: `Resource loader bridge test passed.`
  - `tools/test_vanilla_block_item.py`: `Vanilla BlockItem generation test passed.`
  - `tools/test_sounds_custom_tab.py`: `Block sounds and custom creative tab test passed.`
- `cargo test --offline`: 45 tests pasan; `cargo fmt -- --check` y
  `cargo clippy --offline --all-targets -- -D warnings` limpios. No hubo cambios en
  Rust ni se regeneró el `.hmod` nativo.

### 26.6 Reejecución temporal de los 5 mods y coincidencia con el analizador

Se preparó cada mod en una instancia temporal aislada nueva bajo
`/tmp/ferroloom/ferroloom-t19/runs/<mod>` con una copia temporal de la versión nativa
`native-c666da0-4cf798318358` (protocolo 5), runtime del bridge recién compilado,
`sync_content_mods.py`, `HORIZON_COMMAND_SCRIPT`/`HORIZON_COMMAND_OUTPUT`, mundo nuevo
con `--seed 1 --radius 2` y `--resources` en solo lectura de
`ferroloom-test/resources`; no se tocaron `ferroloom-test`, sus mundos ni sus
instancias. Los cinco terminaron con exit 0 y sin procesos Java huérfanos.

| Mod | Analizador tras los cambios | Resultado real en instancia temporal |
|---|---|---|
| Compressed Blocks 1.0.3 | `compatible` | **Funciona**: `.hmod` con 12 ítems y 75 ficheros; `/give`, `/execute if items`, `/recipe give` y `/clear` pasan. |
| Craft Infested Blocks 1.0.0 | `compatible` | **Funciona**: ya no falla `MOD_RESOLUTION`; `.hmod` con 14 ficheros de datos (7 recetas y 7 advancements); `/recipe give @s craft_infested_blocks:infested_stone` y `...:infested_deepslate` responden `Unlocked 1 recipe(s)`. |
| Simple Playtime Command 1.1.0+mc26.3 | `parcial` | **Comando registrado, ejecución falla por contexto sin jugador**: el bridge descubre el mod, ejecuta `main`, registra `playtime` y llega a `ready`; `/playtime` devuelve resultado de comando y el chat muestra `[FerroLoom] Error en el mod Java (HANDLER_FAILED): ... A player is required to run this command here`. Coincide con el motivo `getPlayerOrException` del analizador. |
| Unobtainable Blocks 1.4.0+mc26.3 | `compatible` | **Funciona**: `.hmod` con 7 ítems (declaración `nether_portal` con `"block":"minecraft:nether_portal"`) y 27 ficheros; `/item replace ... unobtainableblocks:nether_portal` y `use_block` sobre piedra colocan `minecraft:nether_portal` (`/execute if block 0 100 0 minecraft:nether_portal` → `Test passed`). |
| Stacked Blocks 26.09.15-26.3-fabric | `parcial` | **Contenido instalado y funcional**: el sync instala `stackedblocks.hmod` con 56 bloques, 714 ficheros y la pestaña propia `stackedblocks:stackedblocks_itemgroup` (título `Stacked Blocks`, icono `stackedblocks:stacked_melons`, 56 ítems); los sonidos nuevos se generan con `cherry_planks`, `bamboo_planks`, `crimson_planks`, `netherite_block`, `resin_block` y `resin_bricks`; `/item replace ... stackedblocks:stacked_cherry_planks` + `use_block` coloca el bloque, `/give`, `/recipe give` y `/clear` de `stacked_stone_blocks` pasan. El veredicto `parcial` corresponde a las dos entradas `data/minecraft/recipe/lead.json` y `data/minecraft/advancement/recipes/lead.json` que el generador no copia por pertenecer al namespace `minecraft` fuera de tags (en esta muestra son idénticas a las de vanilla); Horizon rechaza ficheros de mod en `minecraft` fuera de sus destinos permitidos. |

Conclusión: el analizador coincide con la realidad observada. Los tres mods con
veredicto `compatible` funcionan de extremo a extremo en el alcance 0.1; Simple
Playtime Command queda `parcial` y falla exactamente por el contexto de jugador no
modelado; Stacked Blocks queda `parcial` por una limitación de recursos que el
analizador declara (namespace `minecraft` no copiado) mientras todo su contenido
representable (bloques, ítems, recetas propias, sonidos y pestaña creativa propia)
funciona en el juego. Los directorios temporales de esta verificación se limpiaron al
terminar.

## 27. Tarea 20: preparación de la versión 0.1.0

Fecha: 2026-12-24. Sin funciones nuevas. Se preparó el release 0.1.0 (sin publicarlo
ni hacer público el repositorio): licencia GPL-3.0-only, avisos de terceros, README
para usuarios, guía de desarrollo separada y script único de instalación/arranque
probado en un clon limpio.

### 27.1 Licencia y dependencias

- `Cargo.toml` pasa de `MIT` a `GPL-3.0-only`; se añade `LICENSE` (GPL-3.0) y
  `LICENSES/` con los textos de LGPL-3.0, Apache-2.0, MIT y BSD-3-Clause (ASM).
- `THIRD_PARTY_NOTICES.md` lista las 49 dependencias Rust de `Cargo.lock` con licencia
  y origen, el SDK de Horizon (LGPL-3.0-or-later, compatibilidad con GPLv3), la
  plantilla MIT de Horizon, los 12 jars Java fijados por SHA-256 (Fabric Loader/API
  Apache-2.0, ASM BSD-3-Clause, SLF4J MIT, Gson y Log4j2 Apache-2.0), las herramientas
  externas no distribuidas (Minecraft propietario, JDK 25, Python, Rust, launcher) y
  los 5 mods de terceros probados sin redistribuirlos. Todas las licencias son
  compatibles con GPL-3.0-only.

### 27.2 README de usuarios y guía de desarrollo

- `README.md` queda orientado a usuarios: aviso destacado de que FerroLoom y los mods
  corren **sin sandbox**, requisitos, instalación con el script, cómo añadir mods y
  sincronizar/análisis estático, tabla de mods probados con 0.1.0, alcance y límites,
  solución de problemas y licencia.
- El detalle de compilación, suite de tests, instalación manual, verificación headless
  y estructura se movió a [`docs/development.md`](docs/development.md).

### 27.3 Script único de instalación y arranque Linux

`tools/install_linux.sh` crea una instancia nueva (se niega si el nombre/id ya existe),
fija `nightly-2026-12-20-c666da0`, prepara recursos solo si faltan, compila/instala
bridge, adaptador, mod de ejemplo y mod nativo (en carpeta plana de staging), copia
mods opcionales (`--mods-dir`), sincroniza contenido y arranca con
`horizon-launcher play --instance ...` y `FERROLOOM_GAME_CLASSPATH` exportado. Incluye
`--headless` para verificar el arranque sin ventana: copia los recursos fuera del
directorio del launcher (por los leases de `horizon-client`), ejecuta el cliente con
un mundo nuevo y comprueba `[ferroloom] bridge ready` en `logs/latest.log`.

También se corrigió en `tools/generate_content_mod.py` el orden de la validación del
id Horizon: un mod sin contenido (como `ferroloom-example`, cuyo id lleva guion) debe
marcarse `skipped` antes de validar el id como empaquetable; antes fallaba en una
instancia nueva al ejecutar `sync_content_mods.py`.

Prueba en clon limpio (`<clon-limpio>`), con launcher home, `HORIZON_HOME` y
`XDG_*` aislados en temporales y sin tocar instancias/mundos reales:

- `./tools/install_linux.sh --instance fl-release --world FLReleaseTest --headless`:
  exit 0; `sync: 0 generated, 0 unchanged, 1 skipped, 0 removed, 0 failed`; nativo
  `native-c666da0-4df9234e0c4c built and selected for its instance`; el cliente abrió
  el mundo nuevo, el log contiene el descubrimiento de `ferroloom-example`,
  `entrypoint ok`, `bridge ready (mods=1)` y el crash report (timeout conocido)
  lista `Native Mods: ferroloom 0.1.0, horizon_inventory 0.1.0`; el script devolvió 0.
- La ruta interactiva por defecto (`horizon-launcher play`) no se ejecutó en la prueba
  porque requiere cuenta/window; el script la invoca con los mismos artefactos
  instalados y el `FERROLOOM_GAME_CLASSPATH` exportado.

### 27.4 Auditoría del historial de git

- Revisados todos los blobs de las 31 confirmaciones: no hay jars, `.class`, `.nbt`,
  mundos/saves, `.mca`, claves privadas, tokens, credenciales, `accounts.json`,
  claves de API ni jars de mods de terceros. Los únicos JSON/recursos versionados son
  los ejemplos/fixtures propios del proyecto.
- Sí se encontraron **rutas personales absolutas** en `PLAN.md` y `docs/task-*.md`
  de confirmaciones anteriores y del árbol actual (directorio home del usuario y
  temporales de prueba). No se reescribió el historial: hace falta aprobación
  explícita. En este commit se sanearon las copias actuales de `PLAN.md` y
  `docs/task-*.md` con marcadores genéricos (`<repo>`, `<clon-limpio>`,
  `<instancia-de-prueba>`, `/tmp/ferroloom/...`).

### 27.5 Pruebas ejecutadas

Suite Python completa (12 scripts), `cargo test --offline` (45 tests), `cargo fmt --
--check` y `cargo clippy --offline --all-targets -- -D warnings`: todo pasa tras los
cambios. `bash -n tools/install_linux.sh` limpio.

## 28. Tarea 21: CI con GitHub Actions

Fecha: 2026-12-24. Sin cambios de lógica de FerroLoom ni del pin de Horizon
(`c666da0`). Se añadieron dos workflows en `.github/workflows/` y un clasificador de
las pruebas Python de CI.

### 28.1 Workflow `ci.yml` (push y pull request)

- Disparadores `push` y `pull_request`, runner alojado `ubuntu-24.04` (sin runners
  self-hosted), permisos `contents: read` y acciones fijadas por SHA
  (`actions/checkout`, `actions/setup-java`, `actions/setup-python` y
  `dtolnay/rust-toolchain` para Rust 1.99.1).
- Configura JDK 25 (Temurin), Python 3.12 y Rust 1.99.1 con `rustfmt`, `clippy` y el
  target `wasm32-unknown-unknown` (necesario porque `cargo horizon-mod check` también
  ejecuta `cargo check --target wasm32-unknown-unknown`); instala
  `cargo-horizon-mod` del commit `c666da0ce8ba97d5542e9d321d40f9df10455e29`; prepara el
  SDK fijado con `cargo horizon-mod check`; descarga los jars Java fijados por SHA-256
  y compila bridge y mod de ejemplo; ejecuta `cargo fmt -- --check`,
  `cargo clippy --locked --all-targets -- -D warnings`, `cargo test --locked`, las
  pruebas Python sin Minecraft y `bash -n` de todos los `.sh` versionados.
- No descarga Minecraft ni usa claves personales.

### 28.2 Pruebas Python omitidas y mostradas

`tools/ci_python_tests.py` exige que todo `tools/test_*.py` esté declarado como
ejecutable sin Minecraft o como omitido con su motivo (falla ante tests nuevos sin
clasificar), ejecuta `tools/test_bridge.py`, imprime la lista de omitidos con su
motivo y la vuelca también en `GITHUB_STEP_SUMMARY`. Se omiten sin ejecutarlas ni
marcarlas como aprobadas las 11 pruebas que compilan o ejecutan contra clases locales
de Minecraft 26.3: `test_access_widener.py`, `test_content_generation.py`,
`test_item_use.py`, `test_mod_analysis.py`, `test_omitted_references.py`,
`test_real_api.py`, `test_registry_registration.py`, `test_resource_loader.py`,
`test_sounds_custom_tab.py`, `test_sync_content_mods.py` y
`test_vanilla_block_item.py`.

### 28.3 Workflow `release.yml` (solo etiquetas `v*`)

- Disparador exclusivo `push` de etiquetas `v*`; permisos `contents: write` (mínimo
  necesario para crear el borrador), las mismas acciones fijadas por SHA y Rust
  1.99.1 con el target `wasm32-unknown-unknown`.
- Construye `target/horizon-mod/ferroloom.hmod` con `cargo horizon-mod check/build`
  (sin Minecraft), `build/bridge/ferroloom-bridge.jar` y
  `examples/fabric-mod/build/ferroloom-example.jar`, y valida el `.hmod`.
- Crea una **release en borrador** con `gh release create --draft` usando
  `github.token`: tarball con los tres artefactos, `LICENSE`, `LICENSES/*.txt`,
  `THIRD_PARTY_NOTICES.md`, `README.md` y `SHA256SUMS`, además de esos ficheros
  sueltos. No incluye Minecraft, jars de runtime ni mods de terceros, y no publica
  nada.

### 28.4 Verificación local

Se ejecutaron en el árbol de trabajo (sin push, sin etiquetas y sin publicar):
`cargo fmt -- --check`, `cargo clippy --locked --offline --all-targets -- -D warnings`,
`cargo test --locked --offline` (45 tests), `python3 tools/ci_python_tests.py` (ejecuta
`test_bridge.py` y lista los 11 omitidos) y `bash -n tools/install_linux.sh`. En una
copia limpia temporal (solo ficheros versionados + `.horizon/sdk`) se ejecutaron
`cargo horizon-mod check`, `cargo horizon-mod build` y
`cargo horizon-mod check target/horizon-mod/ferroloom.hmod` (generó un `.hmod` válido
de 75 371 bytes), y se simuló el empaquetado `dist/` con artefactos, licencias,
`SHA256SUMS` y tarball. La sintaxis YAML de ambos workflows se validó localmente. Los
workflows no se ejecutaron en GitHub Actions desde este entorno.

Corrección posterior tras el primer fallo real de CI (`51663130624`): `cargo
horizon-mod check` también ejecuta `cargo check --target wasm32-unknown-unknown`, y
el job solo había instalado `rustfmt` y `clippy` para Rust 1.99.1. Se reprodujo el
error `can't find crate for core` / `the wasm32-unknown-unknown target may not be
installed` en una copia limpia con `cargo +1.99.1 check --target
wasm32-unknown-unknown`; se añadió `targets: wasm32-unknown-unknown` al paso de Rust
en ambos workflows y se verificó `RUSTUP_TOOLCHAIN=1.99.1 cargo horizon-mod check` en
la copia limpia tras instalar ese target.

Corrección posterior tras el fallo de CI del PR #1 (`51842255148`):
`tools/fetch_jvm_libs.py` abortó al descargar `gson-2.14.0.jar` porque Maven Central
respondió HTTP 429 y el script usaba `urllib.request.urlretrieve` una sola vez. Se
reemplazó por una descarga con timeout, hasta 5 intentos y backoff exponencial,
respetando `Retry-After` (segundos o fecha HTTP), solo para 408/425/429/5xx y errores
de red transitorios; los artefactos y hashes fijados no cambian. Se añadió
`tools/test_fetch_jvm_libs.py` (declarado ejecutable en `tools/ci_python_tests.py`)
con un servidor HTTP local para 429 con `Retry-After`, 503/502 con backoff, 404 sin
reintento, agotamiento de intentos y fecha HTTP. Se reprodujo el fallo original en un
clon limpio con un 429 simulado (`HTTPError` en `urlretrieve`, línea 98) y se verificó
la corrección en otro clon limpio con Rust 1.99.1 ejecutando `fetch_jvm_libs.py`,
`build_bridge.py`, `build_example_mod.py`, `cargo horizon-mod check`, `cargo fmt --
--check`, `cargo clippy --locked --all-targets -- -D warnings`, `cargo test --locked`,
`ci_python_tests.py` y `bash -n` sin omitir pruebas ni cambiar permisos, workflows, pin
`c666da0` ni `v0.1.0`.

## 29. Propuesta e implementación para 0.2: contexto de jugador en comandos

Fecha: 2026-12-25. Rama `feat/player-context` creada desde `c832e54` (la etiqueta
`v0.1.0` no se toca). Pin de Horizon sin cambios: `c666da0`. Las secciones 29.1–29.4
son la investigación y propuesta aprobadas; la sección 29.5 registra la
implementación y las pruebas ejecutadas después. El jar de Simple Playtime Command
se descargó solo a `/tmp/opencode/playtime/` para inspeccionarlo y no está
versionado. La investigación se comprobó en el bytecode del jar (SHA-256
`7bd966db5aadd661d0fd1b2e7bcef39a0f45b581fce57770bc0b02bc7311c382`), en el SDK fijado
de `.horizon/sdk/api/` y en el jar local de Minecraft 26.3 leído con `javap` (sin
modificarlo).

### 29.1 Qué necesita Simple Playtime Command 1.1.0+mc26.3

El mod tiene una sola clase (`net.tsche.playtime.PlaytimeMod`). En `onInitialize`
registra `CommandRegistrationCallback` (ya expuesto por el puente) y en el callback
registra el literal `/playtime` con este handler, que es lo único que ejecuta:

1. `CommandContext.getSource()` → `CommandSourceStack`.
2. `CommandSourceStack.getPlayerOrException()` → `ServerPlayer` (lanza
   `CommandSyntaxException` si la fuente no es un jugador).
3. `ServerPlayer.getStats()` → `ServerStatsCounter`.
4. `Stats.CUSTOM.get(Stats.PLAY_TIME)` → `Stat<Identifier>`.
5. `ServerStatsCounter.getValue(stat)` → `int ticks`.
6. `totalSeconds = ticks / 20`; `hours = totalSeconds / 3600`;
   `minutes = (totalSeconds % 3600) / 60`; `String.format("%02d:%02d", hours, minutes)`.
7. `CommandSourceStack.sendSuccess(() -> Component.literal("Playtime: " + formato), false)`
   y devuelve `1`.

No comprueba permisos, no lee ni escribe archivos, no usa eventos, configuración,
mundo, servidor, inventario, posición, otros estados del jugador ni APIs de red.
Tampoco consulta nodos de permiso ni el nivel de operador. Por tanto, para este mod
el contexto mínimo necesario es: **saber quién es el jugador que ejecuta, poder leer
su estadística `minecraft:play_time` (en ticks) y poder devolver el texto de éxito a
la fuente**.

Su `fabric.mod.json` declara `environment: "*"`, `fabricloader >=0.20.1`,
`minecraft ~26.3`, `java >=25` y `fabric-api *`; aparte de
`CommandRegistrationCallback`, no usa ningún submódulo de Fabric API.

### 29.2 Qué datos puede dar el SDK fijado (`c666da0`)

Comprobado en `.horizon/sdk/api/` (código generado de `horizon-mod-vocab`) y en la
documentación de Horizon:

- **Fuente del comando y jugador que ejecuta**:
  - `Hooks::run_mod_command` recibe `event.source: CommandSource` (el origen: quién
    escribió o lanzó el comando). Para un jugador es
    `CommandSource::Player { player: PlayerRef, permission: PermissionLevel }`;
    `event.source.permission()` devuelve el nivel efectivo (incluye overrides de
    funciones; `execute as`/`at`/`in` no cambian el origen).
  - `event.command` (`CommandInvocation`) tiene `player() -> Option<PlayerRef>`: es el
    jugador que ejecuta de verdad tras `execute as` (la entidad efectiva), o `None`
    para consola, bloque de comandos, minecart o entidad no jugadora. También expone
    `dimension`, `position` y `rotation`.
  - Para el significado de `CommandSourceStack.getPlayerOrException()` (la entidad
    efectiva del stack), la fuente correcta es `event.command.player()`; el origen
    `event.source` sigue siendo el destinatario de la respuesta (`detach_reply`).
    En `/playtime` normal ambos son el mismo jugador. Hay que tener en cuenta esta
    diferencia para `/execute as ... run` y funciones.
- **Identidad y perfil**:
  - `PlayerRef::uuid()` da el UUID (`u128`); `player.name(host)` da el nombre;
    `player.profile(host)` da `GameProfile` con UUID, nombre y propiedades de login
    (texturas de skin incluidas cuando el servidor las recibió); `player.is_fake(host)`,
    `player.game_mode(host)`, `player.is_singleplayer_owner(host)` y otras lecturas
    existen para el jugador online. `host.players().player(uuid)`,
    `server_players()` y `player_by_name` resuelven jugadores reales.
- **Permisos**:
  - `PermissionLevel` en el SDK es `All` (0), `Moderators` (1), `Gamemasters` (2),
    `Admins` (3), `Owners` (4), con `from_level(i32)` y `level() -> u8`.
  - El nivel **efectivo del comando** es `event.source.permission()`. El nivel
    **propio del jugador** online es `player.permission_level(host) -> Option<u8>`
    (0..4; un op conserva su nivel aunque su cuerpo esté desplazado). Para un UUID
    online u offline existe `host.operator_level(uuid) -> Option<u8>`, y para antes
    del login `host.pre_login_permission_level(uuid) -> Option<u8>`.
  - Además del nivel de operador, Horizon tiene un sistema de **nodos de permiso
    tipados** independiente de los niveles de vanilla: se declaran en
    `permission_gather_nodes` (`PermissionNode { name, Boolean/Integer/String/Text }`
    con `NodeDefault::Level(PermissionLevel)`, `Value` o `Nobody`), los responde el
    handler integrado (por nivel de operador) o un handler de un mod
    (`permission_gather_handler`/`permission_handler_query`), se consultan con
    `host.permission_query(node, uuid, contexts)` o
    `player.permission_bool(host, &node)`, y pueden filtrar comandos con nodo
    (`with_node`). Esos nodos no son niveles de operador ni los consultan comandos
    vanilla; los errores nunca conceden (`PermissionError`).
- **Estadísticas**:
  - `player.stat(host, StatType::Custom, "minecraft:play_time") -> Option<i32>` es
    exactamente `ServerStatsCounter.getValue` para esa entrada: devuelve `Some(0)`
    cuando la estadística nunca se contó, y `None` si el jugador es stale/no está
    disponible o no es un servidor. En la implementación de Horizon se lee
    `Stats.get("custom", namespaced("minecraft:play_time"))`; el contador
    `play_time` se incrementa por tick en `stats.rs`.
  - `StatType` cubre `mined`, `crafted`, `used`, `broken`, `picked_up`, `dropped`,
    `killed`, `killed_by` y `custom`.
  - `player.statistics(host) -> Option<String>` devuelve el JSON completo vivo
    (`ServerStatsCounter.toJson`); `host.offline_player_statistics(uuid)` devuelve el
    archivo guardado (no vivo) de un jugador desconectado, y `set_statistics` permite
    reemplazarlo. Para `/playtime` no hace falta el JSON completo.
- **Lo que el SDK no da**: no expone un `ServerPlayer`/`ServerStatsCounter` real ni
  el mundo/servidor de Minecraft al proceso Java; da lecturas concretas desde el hilo
  del servidor. Tampoco convierte las respuestas de nodos de permiso de Horizon en un
  `PermissionSet` de Minecraft, ni existe una instantánea atómica de todo el jugador:
  cada valor se lee en el momento del hook.

### 29.3 Qué se puede representar en Java 25 / Minecraft 26.3 sin inventarlo

Se comprobó con `javap` en el jar local de Minecraft 26.3 cómo encajan los datos del
SDK con el contexto Java que ya usa `JavaItemContext` para `Item.use`:

- **Jugador y stack de comando**:
  - `CommandSourceStack.getPlayerOrException()` solo comprueba
    `entity instanceof ServerPlayer` y devuelve ese campo; `getPlayer()` e `isPlayer()`
    usan lo mismo. Se puede pasar un `ContextPlayer extends ServerPlayer` (subclase
    asignada sin constructor, como ya se hace) como último argumento del constructor
    de `CommandSourceStack`, con el `CommandSource` anónimo que captura mensajes.
  - `ContextPlayer` puede sobrescribir identidad (`getUUID`, `getGameProfile`,
    `getName`, `getScoreboardName`) con el UUID/nombre reales del SDK, y
    `sendSystemMessage` si hiciera falta. Cualquier otro método no modelado debe
    lanzar el error de contexto no soportado, no devolver valores inventados.
  - `CommandSourceStack.sendSuccess(supplier, false)` solo llama a
    `source.sendSystemMessage` si `source.acceptsSuccess()` y no está silenciado; no
    toca `broadcastToAdmins`. El `CommandSource` anónimo actual ya captura ese mensaje
    y el puente lo devuelve como `command_response`, así que el feedback de
    `/playtime` encaja sin inventar chat ni un servidor real. Con `flag=true` sí lee
    `level.getGameRules()`/`server` para avisar a ops: sin mundo/servidor real debe
    tratarse como contexto no soportado (no aplica a este mod, que pasa `false`).
- **Permisos**:
  - En Java 26.3 el constructor de `CommandSourceStack` acepta un
    `net.minecraft.server.permissions.PermissionSet`, y existe
    `LevelBasedPermissionSet.forLevel(net.minecraft.server.permissions.PermissionLevel.byId(nivel))`
    (niveles 0..4 con los mismos nombres `ALL/MODERATOR/GAMEMASTER/ADMIN/OWNER`). El
    nivel efectivo del SDK se puede traducir fielmente a ese `PermissionSet` para el
    stack, y `ContextPlayer.permissions()` puede devolver el nivel propio del jugador
    usando `LevelBasedPermissionSet.forLevel(...)` si se envía también su nivel
    propio. No hace falta inventar un `PermissionSet` a mano.
  - Eso cubre comprobaciones vanilla de nivel de operador (`source.permissions()`,
    `player.permissions()`). **No** se pueden representar en Java los nodos de
    permiso tipados de Horizon ni las respuestas de un handler propio de Horizon:
    `PermissionSet` solo pregunta por objetos `Permission` de Minecraft. Si un mod
    Java pidiera un nodo Horizon, habría que declararlo explícitamente como fuera de
    alcance (no responder `true/false` inventado). El gating por nodo de Horizon ya
    ocurre antes de `run_mod_command` y no cambia para el mod.
- **Estadísticas**:
  - `ServerPlayer.getStats()` no es `final` y devuelve `ServerStatsCounter`, que
    extiende `StatsCounter`. Un `ContextStatsCounter extends ServerStatsCounter`
    (asignado sin constructor, patrón actual) puede sobrescribir
    `getValue(Stat<?>)` (y la variante `getValue(StatType<T>, T)` que acaba llamando a
    la anterior) para responder exactamente cuando el `Stat` es
    `Stats.CUSTOM.get(Stats.PLAY_TIME)` con el valor `play_time` en ticks recibido del
    SDK. Para cualquier otra estadística debe fallar como contexto no soportado, no
    devolver `0` inventado. `Some(0)` del SDK sí es un valor real (nunca contado);
    `None` es desconocido y no debe convertirse en `0`.
  - Alternativa futura, no necesaria para este corte: enviar el JSON de
    `player.statistics(host)` y reconstruir más contadores con `Stats`/`StatType`
    reales de Minecraft; añade parseo y tipos de registro (block/item/entity) y no
    hace falta para `/playtime`.
- **Límites del contexto Java**: solo identidad, nivel(es) de permiso y `play_time`.
  Mundo, servidor, inventario, posición, dimensiones, otros stats, recetas,
  advancements, datos persistentes y efectos de escritura siguen sin modelarse; los
  accesos no modelados deben dar un error claro (`UNSUPPORTED_CONTEXT` o equivalente)
  sin tumbar el bridge ni convertir el fallo en un valor falso.

### 29.4 Propuesta concreta de implementación para la 0.2

Sin cambiar el pin de Horizon y después de aprobar esta sección:

1. **Protocolo NDJSON v6** (subir `PROTOCOL_VERSION` de 5 a 6 y añadir
   `COMMAND_CONTEXT_PROTOCOL_VERSION = 6`; `command_request` sigue siendo compatible
   con bridges v2–v5 porque los campos nuevos son opcionales). Ejemplo final:
   ```json
   {"type":"command_request","id":42,"command":"playtime","args":[],
    "sourcePermissionLevel":0,
    "player":{"uuid":"069a79f4-44e9-4726-a5be-fca90e38aaf5","name":"Ender",
              "permissionLevel":0,"playTimeTicks":1234}}
   ```
   - `sourcePermissionLevel` va en el nivel superior para que `requires()` use el
     nivel efectivo de la fuente (`event.source.permission().level()`) también cuando
     no hay jugador (consola o bloque de comandos). `player` se omite si no hay
     jugador efectivo (`event.command.player()` es `None`) o si no se pueden obtener
     identidad/permisos reales; nunca se envía un jugador ficticio.
   - `uuid` canónico y `name` validados como en eventos/`item_use` (máximo 64 bytes
     UTF-8); `permissionLevel` es el nivel propio (`player.permission_level(host)`),
     0..4; `playTimeTicks` es el `i32` de
     `player.stat(host, StatType::Custom, "minecraft:play_time")` y se omite si el SDK
     devuelve `None` (no se sustituye por 0). Límite de línea actual de 16 KiB.
   - El campo viaja en cualquier `command_request`; en el primer corte lo consume el
     adaptador Fabric. `dev.ferroloom.api.CommandRequest` puede exponerlo después sin
     romper a los mods existentes.
2. **Rust (`src/lib.rs`, `src/ipc.rs`, `src/bridge.rs`)**:
   - En `run_mod_command`, capturar la instantánea en el hilo del servidor antes de
     encolar: `event.command.player()`, nombre/perfil y niveles con `host`, y
     `play_time` con `player.stat(host, StatType::Custom, "minecraft:play_time")`.
     No bloquear ni hacer E/S; el `detach_reply`/timeout/sesión de comandos no cambia.
   - `submit_command` acepta `Option<PlayerContext>` y `encode_command_request` lo
     serializa solo si el bridge declara protocolo `>= 6`; el validador rechaza
     UUID/nivel/tamaño inválidos. Tests Rust de encoding/validación y de ausencia de
     contexto con protocolo 5.
   - Mantener `/floom` como está (solo jugadores). Para raíces Fabric, si se relaja
     el rechazo de fuentes no jugador, se envía `player` ausente y Java produce el
     `CommandSyntaxException` estándar del mod (`ERROR_NOT_PLAYER`); si se conserva el
     rechazo actual, se documenta como limitación. En ambos casos no se inventa un
     `ServerPlayer`.
3. **Bridge Java y adaptador (`Bridge.java`, `FabricCommandBridge.java`,
   `examples/real-api-mod/adapter/`)**:
   - Parsear/validar `player` opcional en `handleCommandRequest`; si falta o es
     inválido, `BAD_REQUEST` (si falta no es error: el comando puede ejecutarse sin
     jugador). Pasar el contexto inmutable a `FabricCommandBridge.execute`, que
     construye un `ContextPlayer`/`ContextStatsCounter` nuevo por hilo/petición con el
     mismo patrón `ThreadLocal`/limpieza que `JavaItemContext` (el dispatcher debe
     seguir sin compartir contexto entre peticiones concurrentes).
   - `ContextPlayer` sobrescribe identidad, `getStats()`, `permissions()` y mensajes;
     `ContextStatsCounter` solo responde al `Stat` de `Stats.CUSTOM`/`Stats.PLAY_TIME`
     con el valor recibido. El resto de lecturas del jugador, mundo o servidor falla
     con contexto no soportado. Un `None` de `playTimeTicks` y cualquier otro stat
     fallan explícitamente.
   - El adaptador construye `CommandSourceStack` con `ContextPlayer` como entidad y
     `LevelBasedPermissionSet.forLevel(PermissionLevel.byId(sourcePermissionLevel))`
     como permisos; `ContextPlayer.permissions()` usa `permissionLevel` si está
     presente. El feedback se sigue capturando por `CommandSource.sendSystemMessage`
     como hasta ahora.
4. **Analizador y pruebas (después de implementar, no ahora)**:
   - Actualizar `tools/analyze_mod.py` para reconocer el subconjunto soportado de
     `CommandSourceStack.getPlayerOrException`, `ServerPlayer.getStats`,
     `ServerStatsCounter.getValue`, `Stats.CUSTOM`, `Stats.PLAY_TIME` y los tipos de
     estadística usados; seguir marcando como `parcial` cualquier otra lectura de
     jugador/mundo/servidor no modelada. Simple Playtime debería dejar de ser `parcial`
     solo cuando eso se verifique.
   - Tests: fixtures de bridge para comando que lee `getPlayerOrException` +
     `getStats` + `PLAY_TIME` (devuelve `"Playtime: hh:mm"` con ticks dados), jugador
     ausente (error estándar, no jugador inventado), estadística ausente/otro stat
     (`UNSUPPORTED_CONTEXT`, nunca 0 inventado), `player` inválido (`BAD_REQUEST`) y
     permisos de nivel mapeados; test Rust de protocolo v5 sin contexto y v6 con
     contexto; prueba de integración temporal con Simple Playtime Command 1.1.0 en
     instancia/mundo nuevos (sin tocar mundos existentes) comprobando `/playtime`
     y el texto `Playtime: hh:mm`, además de comprobar que no aparece
     `HANDLER_FAILED`.
   - No decir que funciona hasta ejecutar esas pruebas y la prueba real en instancia
     temporal. La etiqueta `v0.1.0` y el pin `c666da0` permanecen intactos.

### 29.5 Implementación y verificación (Tarea 22, rama `feat/player-context`)

Implementado sin cambiar el pin (`c666da0`) ni la etiqueta `v0.1.0`:

- **Protocolo NDJSON v6**: `PROTOCOL_VERSION = 6` y
  `COMMAND_CONTEXT_PROTOCOL_VERSION = 6`. `command_request` admite
  `sourcePermissionLevel` (0..4) y un `player` opcional con `uuid`, `name`,
  `permissionLevel` (0..4) y `playTimeTicks` opcional (no negativo). El campo
  `sourcePermissionLevel` va en el nivel superior (ajuste respecto a la propuesta de
  §29.4) para que los comandos sin jugador conserven el nivel de su fuente. Un bridge
  v2–v5 sigue recibiendo el `command_request` legado sin contexto. Un `player`
  ausente no es error; uno inválido devuelve `BAD_REQUEST`.
- **Rust (`src/ipc.rs`, `src/bridge.rs`, `src/lib.rs`)**:
  - `CommandContext`/`CommandPlayerContext`, validación y
    `submit_command_with_context`. Las raíces Fabric ya no rechazan fuentes sin
    jugador: `build_command_context` toma `event.command.player()` (None en
    consola/bloque), el nivel efectivo `event.source.permission().level()`, el nombre,
    `player.permission_level(host)` y `player.stat(host, StatType::Custom,
    "minecraft:play_time")`. Si el SDK devuelve `None` para la estadística no se
    envía `playTimeTicks` (nunca se convierte en 0); si falta identidad/permiso del
    jugador se omite `player`. `/floom` conserva su comprobación de jugador y su
    petición sin contexto.
- **Bridge Java y adaptador**:
  - `CommandPlayerContext` y `CommandUnsupportedContextException`; parseo/validación
    del contexto en `Bridge.java`; `FabricCommandBridge.execute(command,
    sourcePermissionLevel, player)`; error `UNSUPPORTED_CONTEXT` para lecturas no
    modeladas y `HANDLER_FAILED` para el `CommandSyntaxException` estándar del mod
    (por ejemplo, sin jugador).
  - Nuevo `JavaCommandContext`: `ContextPlayer`/`ContextStatsCounter` asignados sin
    constructor y ligados por `ThreadLocal` a cada petición (los mensajes capturados
    son por invocación, no un campo compartido). El `CommandSourceStack` recibe
    `LevelBasedPermissionSet.forLevel(PermissionLevel.byId(sourcePermissionLevel))`
    como permisos de la fuente; `ContextPlayer.permissions()` usa el nivel propio del
    jugador. Así `requires()` (y `CommandSourceStack.permissions()`) usa el nivel de
    la fuente, mientras `player.permissions()` refleja el nivel propio. Solo
    `Stats.CUSTOM.get(Stats.PLAY_TIME)` responde en `ContextStatsCounter`; otro `Stat`
    o `playTimeTicks` ausente fallan como contexto no soportado. `getPlayerOrException`
    devuelve el `ContextPlayer` cuando existe `player`; sin `player` el stack no tiene
    entidad y lanza el error estándar de Minecraft.
- **Analizador y pruebas**:
  - `tools/analyze_mod.py` reconoce `CommandSourceStack.getPlayerOrException`,
    `ServerPlayer`, `ServerStatsCounter`/`Stats`/`Stat`/`StatType` y el uso de
    `minecraft:play_time`; el jar de Simple Playtime Command 1.1.0+mc26.3 pasa de
    `parcial` a `compatible` en el análisis estático. `tools/test_mod_analysis.py`
    incluye un fixture de comando con contexto compatible.
  - Nuevo fixture `tests/fixtures/command-context` y `tools/test_command_context.py`
    (clasificado como omitido en CI por requerir Minecraft local en
    `tools/ci_python_tests.py`). Ejecutado y aprobado: dos jugadores (Alice nivel 0 y
    Bob nivel 4) con `playTimeTicks` distintos y respuestas correctas incluso en
    peticiones concurrentes; `restricted` con `requires()` de nivel 4 denegado con
    `sourcePermissionLevel=0` aunque el jugador tenga nivel 4 (equivalente a
    `/execute as` un operador desde una fuente no operadora), permitido con fuente 4;
    `levels` muestra `source=false,player=true` y `source=true,player=false`;
    `playtime` sin `player` (consola) devuelve el error estándar de jugador ausente;
    `playTimeTicks` ausente u otra estadística (`JUMP`) y `player.level()` devuelven
    `UNSUPPORTED_CONTEXT` (nunca 0 inventado); `permissionLevel`/`sourcePermissionLevel`
    fuera de 0..4, `playTimeTicks` negativo o UUID inválido devuelven `BAD_REQUEST`;
    una petición legada sin contexto sigue funcionando.
  - `python3 tools/test_command_context.py`: `Command context bridge test passed.`;
    `python3 tools/test_bridge.py`: 8 tests pasan (protocolo 6);
    `python3 tools/ci_python_tests.py` ejecuta el test de bridge y muestra los 12
    omitidos; la suite Python completa (13 scripts, incluidos
    `test_real_api.py`, `test_item_use.py`, `test_access_widener.py`,
    `test_mod_analysis.py`, `test_content_generation.py`, `test_resource_loader.py`,
    `test_sync_content_mods.py`, `test_omitted_references.py`,
    `test_registry_registration.py`, `test_vanilla_block_item.py` y
    `test_sounds_custom_tab.py`) pasa. `cargo +1.99.1 test --offline`: 47 tests Rust
    pasan, incluidos los nuevos de encoding/validación de contexto y de envío solo a
    protocolo v6. `cargo fmt -- --check` y `cargo clippy --offline --all-targets -- -D
    warnings` limpios.
- **Verificación en instancia temporal con Simple Playtime Command 1.1.0+mc26.3**:
  - Se preparó `/tmp/opencode/ferroloom-t22` con launcher home/XDG temporales, copia
    de recursos y mundo nuevo `T22b` (sin tocar `ferroloom-test`, sus instancias ni
    mundos reales). Se compiló el nativo de esta rama
    (`native-c666da0-a565bab8d521`, 233 s) y se usó el bridge compilado (protocolo
    6), el adaptador real y el jar de Simple Playtime (no versionado). El cliente
    terminó con código 0 y no quedaron JVMs del bridge vivas.
  - Con `HORIZON_COMMAND_SCRIPT`, tras avanzar 1205 ticks con `player_loop` (el
    arnés verificó el delta de `play_time`), esperar al bridge y a
    `refresh_commands`, ejecutar `/playtime` como el jugador conectado dejó
    `native-merchant-stats-player_playtime.json` con
    `minecraft:custom.minecraft:play_time = 1211` ticks; `1211 / 20 = 60` s se
    formatea como `00:01` y `player2/logs/latest.log` contiene exactamente
    `[CHAT] Playtime: 00:01`. Después, `/execute as @s run playtime` dejó
    `minecraft:play_time = 1231` ticks (`1231 / 20 = 61` s -> `00:01`) y otra línea
    `[CHAT] Playtime: 00:01`; ambas ejecuciones devolvieron resultado `[true,1]`.
  - `/playtime` con `source: "console"` no envió `player` y produjo el error estándar
    del mod en el log (`HANDLER_FAILED: java.lang.IllegalArgumentException: A player
    is required to run this command here`), sin tumbar el bridge ni el juego.
  - Límite de esta verificación: en el mundo temporal solo estuvo conectado el dueño
    (nivel 4), así que la separación `/execute as` de un jugador no operador se
    verificó en `tools/test_command_context.py` con las clases reales de
    Minecraft/Brigadier/Fabric API, no con dos clientes reales en un mundo; y el
    primer intento de `/playtime` antes de que el árbol de comandos se refrescara
    respondió `Unknown or incomplete command` (se esperó el tick de refresh en la
    ejecución final). Siguen fuera de este corte los nodos de permiso propios de
    Horizon en Java, otras estadísticas, mundo/servidor/inventario reales y los
    efectos laterales de comandos.

### 29.6 Correcciones tras la revisión de CodeRabbit del PR #1

Revisados y verificados contra el código y el jar local de Minecraft 26.3:

- `ContextPlayer.getId()`: `Entity.getId()` lanza `IllegalStateException` si el id
  es 0 (objeto asignado sin constructor), que no se traducía a
  `UNSUPPORTED_CONTEXT`. Se sobrescribe `getId()` para lanzar el error de contexto no
  soportado y se añade el comando `playerid` a `tools/test_command_context.py`.
- Handles de jugador/estadísticas: se eliminó el `ThreadLocal` compartido; cada
  `ContextPlayer`/`ContextStatsCounter` queda ligado a su `Capture` y, al terminar la
  invocación, `closed` hace que cualquier handle retenido falle con
  `UNSUPPORTED_CONTEXT` en vez de leer el contexto de otra petición. Se añaden los
  comandos `remember`/`stale` al fixture y la prueba correspondiente.
- Analizador estático: se restringen los campos/métodos permitidos de
  `Stats`/`Stat`/`StatType`/`ServerStatsCounter`/`ServerPlayer` al subconjunto
  soportado (`Stats.CUSTOM`, `Stats.PLAY_TIME`, `getValue`, métodos de identidad,
  permisos, mensajes y `getStats`). `Stats.JUMP`, `ServerPlayer.isCreative()` y
  `ServerPlayer.getId()` producen veredicto `parcial`; el fixture de `PLAY_TIME`
  sigue siendo `compatible`. Se añade el fixture negativo a
  `tools/test_mod_analysis.py`.
- `tools/test_command_context.py`: `response_for` reutiliza respuestas ya recibidas
  en `process.events` por id, de modo que una respuesta 4 que llegue mientras se
  espera la 3 no se pierde.

Verificado con `python3 tools/test_mod_analysis.py` y
`python3 tools/test_command_context.py` (clases locales de Minecraft 26.3), incluida
la ejecución de la prueba concurrente.

## 30. Investigación previa a 0.2: Macaw's Doors y Macaw's Fences and Walls (rama `feat/block-variants`)

Fecha: 2026-12-25. Sin cambios de código todavía. Se actualizó `master` (`f690f8e`) y se
creó `feat/block-variants`. No se cambió el pin de Horizon (`c666da0`) ni se tocó
`v0.1.0`, mundos o instancias reales. No se copió ni versionó ningún jar, clase o asset
de Minecraft o de terceros: los jars se descargaron solo a una carpeta temporal fuera
del repo (`/tmp/opencode/ferroloom-research/jars/`) y se inspeccionaron estáticamente
con `zip`, `javap` y `tools/analyze_mod.py` (sin ejecutar ningún mod de Macaw). Para
BetterEnd/BetterNether se ejecutó además Fabric Loader 0.20.1 en el bridge (sin
classpath de juego) solo para comprobar la aceptación de metadatos; la resolución de
dependencias falló antes de invocar ningún entrypoint.

Jars revisados (ninguno está en el repo):

| Jar | Versión | Tamaño | SHA-256 | Origen |
|---|---|---|---|---|
| `mcw-doors-1.1.5-mc26.3fabric.jar` | 1.1.5 | ~1,5 MB | `b3c64f8edf800171dbc69004dc395c90eb3bf2ebef15ebbea1cb7852c2ddadfb` | https://cdn.modrinth.com/data/kNxa8z3e/versions/xfU8SZ7D/mcw-doors-1.1.5-mc26.3fabric.jar |
| `mcw-fences-1.2.1-mc26.3fabric.jar` | 1.2.1 | ~653 KB | `a27fb14e30b8c5ce3fc224a010dc8dabbac4804bfc888ad5ca32682a8d371dcb` | https://cdn.modrinth.com/data/GmwLse2I/versions/IYu8DBo9/mcw-fences-1.2.1-mc26.3fabric.jar |
| `better-end-26.303.0-fabric.jar` | 26.303.0 | ~91 MB | `aea1bebff5b8825d8d3faf41ddc2e75d8b407451a1a4e0e07c9ab1e42368dc83` | https://cdn.modrinth.com/data/gc8OEnCC/versions/bJL5FcNQ/better-end-26.303.0-fabric.jar |
| `better-nether-26.303.0-fabric.jar` | 26.303.0 | ~24 MB | `b34739c4e60d2d951176115d89c6c7fa7db864778cd451513292138c92cf978c` | https://cdn.modrinth.com/data/MpzVLzy5/versions/N7oYJ270/better-nether-26.303.0-fabric.jar |

### 30.1 Macaw's Doors 1.1.5 (26.3): bloques, ítems, registros y recursos

`fabric.mod.json`: `id=mcwdoors`, `depends`: `fabricloader>=0.19.3`, `minecraft~26.3`,
`java>=25`, `fabric-api:*`; entrypoints `main` (`net.kikoz.mcwdoors.MacawsDoors`) y
`client` (`ClientEventBusSubscriber.onInitializeClient` vacío, no ejecutado por el
bridge). No declara Mixin ni access widener. `onInitialize()` llama a
`BlockInit.registerModBlocks()`, `ItemInit.registerModItems()` y
`SoundsInit.registerSounds()`; la inicialización estática de `BlockInit`, `ItemInit` y
`SoundsInit` es la que registra realmente todo.

- **300 bloques** registrados en `BuiltInRegistries.BLOCK`:
  - **240 `net.minecraft.world.level.block.DoorBlock`** directos (235 con
    `BlockItem` normal y 5 metal con `MetalToolTip`): `oak_barn_door`, `metal_door`,
    etc. Usan `BlockSetType` de vanilla (`OAK`..`CHERRY`, `PALE_OAK`, `POPLAR`,
    `CRIMSON`, `WARPED`, `BAMBOO`, `IRON`) y propiedades `strength`, `sound`,
    `mapColor`, `noOcclusion` y en los metal `requiresCorrectToolForDrops`. Son
    equivalentes a las plantillas vanilla de puerta (`minecraft:oak_door`,
    `iron_door`, etc.) y conservan el estado `facing/half/hinge/open/powered`.
  - **28 `net.kikoz.mcwdoors.objects.JapaneseDoors extends DoorBlock`** (27 con
    `BlockItem` normal y `jail_door` con `MetalToolTip`): mismos 5 estados que
    `DoorBlock`. Sobrescriben `getShape`/`getCollisionShape` (forma estrecha propia de
    2 px), y `neighborChanged`/`setOpen`/`useWithoutItem` para reproducir el sonido
    propio `mcwdoors:shoji` (`SoundsInit.SHOJI`) y aplicar la regla de `IRON` (no se
    abre con la mano). Conservan la apertura con redstone, colocación y pareja
    inferior/superior de `DoorBlock`.
  - **26 `net.kikoz.mcwdoors.objects.StableDoor extends JapaneseDoors`**: mismos
    estados y sonido `shoji` heredado; sobrescriben solo `getShape`/`getCollisionShape`
    con cuatro formas propias según `facing`. El estado abierto vacía la colisión.
  - **6 `net.kikoz.mcwdoors.objects.GarageDoor extends Block`**:
    `garage_white_door`, `garage_silver_door`, `garage_gray_door`,
    `garage_black_door`, `wooden_portcullis`, `iron_portcullis`. Estados propios
    `part=top|middle`, `facing`, `open`, `powered`; `toggleDoor` recorre y abre/cierra
    verticalmente todos los bloques contiguos y propaga a los vecinos horizontales,
    `neighborChanged` responde a redstone en el bloque o el de abajo,
    `playerWillDestroy` solo suelta ítem desde `part=top`, y `getShape`/colisión
    dependen de `facing`. No es una puerta vanilla de dos bloques ni una puerta de
    valla: su comportamiento de persiana multibloque no cabe en las plantillas
    vanilla actuales.
- **313 ítems**: los 300 `BlockItem` de los bloques más **13 `net.kikoz.mcwdoors.util.ToolTip extends Item`**
  (`print_oak`... `print_chevron`, ingredientes de crafting). Clases de `BlockItem`
  propias: `MetalToolTip extends BlockItem` (6 bloques: 5 metal `DoorBlock` +
  `jail_door`) y `GarageToolTip extends BlockItem` (6 `GarageDoor`), que sobrescriben
  `getDisplayName`/`appendHoverText` con textos de descripción (`mcwdoors.metaldoor.desc`,
  `mcwdoors.garage.desc`). `ToolTip` sobrescribe `getDisplayName`/`appendHoverText`
  (`mcwdoors.crafting.desc`) y `getBurnTime(ItemStack, RecipeType<?>)` devolviendo
  **120 ticks** (combustible). El `lang` usa claves `item.mcwdoors.*` (no
  `block.mcwdoors.*`), así que el `BlockItem` debe declararse con
  `use_block_description_prefix: false` (el puente ya observa `getDescriptionId`).
- **Recursos**: 313 recetas, todas `minecraft:crafting_shaped` de data pack; 301
  blockstates (hay un `cherry_waffle_door.json` huérfano sin bloque registrado, con su
  definición de ítem/modelo/textura y una entrada de receta inexistente en
  `advancement/recipes/cherry.json`), 1374 modelos de bloque, 860 texturas, 296 loot
  tables, 17 idiomas, 34 tags en `data/minecraft/tags` (incluye `doors`,
  `wooden_doors`, `walls`, `mineable/axe`, `mineable/pickaxe`).
- **Registros**: `BuiltInRegistries.BLOCK`, `ITEM`, `CREATIVE_MODE_TAB` (pestaña propia
  `mcwdoors:mcwdoors`, título `itemGroup.mcwdoors` = "Macaw's Doors") y
  `SOUND_EVENT` (`mcwdoors:garage` y `mcwdoors:shoji` en `SoundsInit`). Los sonidos
  propios están completos como datos: `assets/mcwdoors/sounds.json` y dos `.ogg`.
- **Veredicto actual del analizador**: `no compatible` (exit 2):
  9 bloqueos y 31 motivos parciales. Bloqueos:
  - reales para 0.1/0.2 contenido puro: `GarageDoor`, `JapaneseDoors`, `StableDoor`
    (clases de bloque propias) y `BuiltInRegistries.SOUND_EVENT` (registro no
    representable por el modelo actual de content `.hmod`);
  - falsos positivos del analizador: `net/minecraft/world/entity/Entity` (solo aparece
    como parámetro de métodos; el mod no registra entidades), `RecipeType` (solo en la
    firma de `ToolTip.getBurnTime`; **ninguna** receta usa tipo no vanilla), y las
    referencias a `DoorBlock`/`HorizontalDirectionalBlock`/`Rotation` (clases vanilla
    de plantilla/API que el analizador bloquea porque solo admite `Block` en 0.1).

### 30.2 Macaw's Fences and Walls 1.2.1 (26.3): bloques, ítems, registros y recursos

`fabric.mod.json`: `id=mcwfences`, mismas dependencias (`fabricloader>=0.19.3`,
`minecraft~26.3`, `java>=25`, `fabric-api:*`), entrypoints `main`
(`net.kikoz.mcwfences.MacawsFences`) y `client` vacío. Sin Mixin ni access widener.
`onInitialize()` inicializa la clase `BlockInit`, que registra todo en su bloque
estático.

- **198 bloques** registrados en `BuiltInRegistries.BLOCK`:
  - **82 `net.minecraft.world.level.block.FenceBlock`**: `*_picket_fence`,
    `*_stockade_fence`, `*_horse_fence`, `bamboo_fence`, y además los
    `modern_*_wall`, `railing_*_wall` y `*_pillar_wall` (42 bloques con sonido
    `STONE`, 33 `WOOD`, 3 `CHERRY_WOOD`, 3 `BAMBOO_WOOD`, 1 `SCAFFOLDING`). Aunque se
    llamen `*_wall`, **son `FenceBlock`**, no `WallBlock`; su plantilla correcta es
    una valla vanilla (p. ej. `minecraft:oak_fence`/`nether_brick_fence`), no un muro.
  - **41 `net.minecraft.world.level.block.FenceGateBlock`**: `*_highley_gate`,
    `*_pyramid_gate`, `*_railing_gate`; 15 usan `WoodType.OAK` con sonido `STONE`
    (railing gates) y 26 usan el `WoodType` de su madera (incluidas `PALE_OAK` y
    `POPLAR`). Los 15 railing gates de piedra (y los 5 `DoubleGate` de metal) llaman
    `forceSolidOn()`, propiedad que el generador actual no conserva (motivo `parcial`
    real). Sus blockstates solo listan `facing`/`open`, mientras la plantilla 26.3
    `FenceGateBlock` tiene además `powered`/`in_wall`; en Horizon el `bind` por
    subconjunto cubre los 32 estados (los modelos ignoran `powered`/`in_wall`), sin
    bloqueo de carga, pero conviene verificarlo en ejecución cuando se implemente.
  - **28 `net.kikoz.mcwfences.objects.FenceHitbox extends FenceBlock`**: 14 setos
    (`*_hedge`, incluidos los de `pale_oak` y `poplar`) y 14 `*_grass_topped_wall`.
    Mismos estados que `FenceBlock` (`north/east/south/west/waterlogged`);
    solo sobrescriben `getShape` con cajas propias (POST + SIDE_0/90/180/270). Se
    pueden representar con plantilla de valla + `shapes`/`collision_shapes`
    declarativos si el generador extrae las cajas.
  - **14 `net.kikoz.mcwfences.objects.WiredFence extends FenceBlock`** y
    **1 `StoneWiredFence extends FenceBlock`** (`iron_cheval_de_frise`): mismos estados
    que `FenceBlock`; solo sobrescriben `entityInside` para hacer daño de cactus
    (`Entity.hurt(damageSources().cactus(), 1.0f)` en `WiredFence`, `4.0f` en
    `StoneWiredFence`). La plantilla de valla conservaría la conexión, no el daño al
    entrar.
  - **5 `net.kikoz.mcwfences.objects.MetalFence extends Block`** y **9
    `MetalFenceMiddle extends Block`**: estados propios `north/east/south/west` +
    `part` (`TOP/BOTTOM` o `TOP/MIDDLE/BOTTOM`), colocación/actualización de
    `part` según bloques encima/debajo, formas y colisiones propias, `placeAt`,
    `getRenderShape` y `canConnect` propio que conecta con `FenceBlock`,
    `FenceGateBlock`, `WallBlock`, `FenceHitbox`, `DoubleGate` y la misma valla. No
    caben en una plantilla vanilla de valla sin perder el estado `part` y su lógica.
  - **18 `net.kikoz.mcwfences.objects.DoubleGate extends Block`**: `*_curved_gate` y
    `*_metal_fence_gate`; estados propios `fencepart=bottom|top`, `facing`,
    `hinge=left|right`, `open`. Colocación con bisagra según el clic, emparejamiento
    vertical (`updateShape`/`setPlacedBy`), apertura de ambas mitades y propagación a
    vecinos, `mirror`/`rotate`, reacción a pistón `POPPED`, colisión de 1,5 bloques.
    No es una `FenceGateBlock` vanilla (que es de un solo bloque y no tiene
    `fencepart`/`hinge`).
- **198 ítems**: todos `BlockItem` de los 198 bloques; 32 usan
  `StackableTooltip extends BlockItem` (5 `MetalFence` + 9 `MetalFenceMiddle` + 18
  `DoubleGate`), que sobrescriben `getDisplayName`/`appendHoverText` con
  `mcwfences.stackable.desc`. El `lang` usa `item.mcwfences.*`, por lo que también
  necesitan `use_block_description_prefix: false`.
- **Recursos**: 240 recetas (184 `minecraft:crafting_shaped` y 56
  `minecraft:stonecutting`, todas vanilla), 198 blockstates, 730 modelos de bloque, 59
  texturas, 200 loot tables, 14 idiomas, tags `minecraft` (`fences`, `wooden_fences`,
  `walls`, `fence_gates`, `mineable/axe|hoe|pickaxe`). Hay un namespace auxiliar
  `diagonalfences` con un tag en formato antiguo `data/diagonalfences/tags/blocks/`
  (integración con Diagonal Fences; no lo usa el juego base).
- **Registros**: `BLOCK`, `ITEM` y `CREATIVE_MODE_TAB` (`mcwfences:mcwfences`, título
  `itemGroup.mcwfences` = "Macaw's Fences & Walls"). No registra sonidos, entidades,
  fluidos ni tipos de receta propios.
- **Veredicto actual del analizador**: `no compatible` (exit 2), 17 bloqueos y 33
  parciales. Bloqueos reales: `DoubleGate`, `FenceHitbox`, `MetalFence`,
  `MetalFenceMiddle`, `StoneWiredFence`, `WiredFence`; bloqueos falsos positivos:
  `Entity`/`LivingEntity`/`InsideBlockEffectApplier` (solo parámetros/API de
  `entityInside`/`setPlacedBy`; no hay registro de entidades), `PushReaction`
  (clasificado erróneamente como "fluidos/materiales"; es el enum de reacción a
  pistones ya soportado como `push_reaction`), y las clases vanilla
  `FenceBlock`/`FenceGateBlock`/`WallBlock`/`HorizontalDirectionalBlock`/`Mirror`/
  `Rotation`/`RenderShape` (plantillas/API de bloque; `WallBlock` solo aparece en un
  `instanceof` de `canConnect`, no hay ningún `WallBlock` registrado). `forceSolidOn`
  es un motivo parcial real de propiedad no conservada.

### 30.3 Comprobación de bloqueos de entidades, fluidos, sonidos y recetas

| Bloqueo del analizador | Macaw's Doors | Macaw's Fences and Walls | Diagnóstico |
|---|---|---|---|
| Entidades (`net/minecraft/world/entity/*`) | `Entity`, `Player` en métodos de `JapaneseDoors`/`GarageDoor` | `Entity`, `LivingEntity`, `InsideBlockEffectApplier` en métodos de `DoubleGate`/`WiredFence`/`StoneWiredFence` | **Falso positivo** como registro: no se registra ningún `EntityType`; el comportamiento que los usa está en clases de bloque propias, que sí son un límite real. |
| Fluidos/materiales | No hay fluidos; solo `MapColor` (permitido) | No hay fluidos; solo `MapColor` y `PushReaction` | **Falso positivo**: `PushReaction` se clasifica como fluido/material por el prefijo `world/level/material/`; no hay `Fluid`/`FluidState` ni registro `FLUID`. |
| Sonidos (`BuiltInRegistries.SOUND_EVENT`) | 2 sonidos propios (`garage`, `shoji`) registrados en `SoundsInit` | Ninguno propio; solo `SoundType`/`SoundEvents` vanilla desde clases custom | **Real** en Doors para el modelo actual: el registro no está permitido y `sounds.json`+`.ogg` se copian como datos, pero el sonido de apertura/cierre de puertas custom lo reproduce código Java (`JapaneseDoors.playSound`) y el esquema de contenido solo tiene `open_sound`/`close_sound` para `*_fence_gate`. En Fences no hay registro de sonido; las referencias a `SoundEvents` son parte del comportamiento custom. |
| Recetas/tipos de receta | `RecipeType` solo en `ToolTip.getBurnTime`; 313 recetas `minecraft:crafting_shaped` | 240 recetas vanilla (184 shaped + 56 stonecutting); sin clases de receta propias | **Falso positivo** en el bloqueo de recetas: no hay `RecipeSerializer`/tipo custom; el `getBurnTime=120` de los `print_*` sí es comportamiento que se perdería si se tratan como `Item` base. |

Otros puntos comprobados: todos los `SoundType` usados (`WOOD`, `STONE`, `METAL`,
`GRASS`, `CHERRY_WOOD`, `BAMBOO_WOOD`, `NETHER_WOOD`, `SCAFFOLDING`,
`POPLAR_LEAVES`, `AZALEA_LEAVES`, `CHERRY_LEAVES`, etc.) son vanilla y el puente ya
mapea los 131 de 26.3. Los `BlockItem` con subclase propia y los `ToolTip`/`print_*`
son hoy un límite real del adaptador/generador (el bloque con `BlockItem` no exacto
se omite y el generador rechaza el paquete; los `ToolTip` se exportan como ítem
simple perdiendo nombre/tooltip/combustible).

### 30.4 BetterEnd y BetterNether: `fabric.mod.json` y validación de Fabric Loader

El analizador rechaza ambos jars con un único bloqueo:
`fabric.mod.json inválido: Invalid control character at: line 6 column 132 (char 233)`
en BetterEnd y `line 6 column 50 (char 157)` en BetterNether. Causa: el campo
`description` contiene saltos de línea literales sin escapar dentro de la cadena JSON
(JSON estricto los prohíbe). `tools/analyze_mod.py` usa `json.loads` en modo estricto;
`tools/sync_content_mods.py` y `tools/generate_content_mod.py` también leen metadatos
con `json.loads` estricto, así que tropezarían igual.

Sin embargo, **Fabric Loader 0.20.1 acepta los metadatos**: se pasó cada jar por el
bridge real (solo con el jar en un `mods` temporal, sin classpath de juego, sin
ejecutar entrypoints) y Loader descubrió los mods `betterend 26.303.0` y
`betternether 26.303.0` y pasó a resolver dependencias; el único error fue
`MOD_RESOLUTION` por faltar `fabric-api` (en esa prueba sin adaptador), `bclib`,
`wover` y `wunderlib` `26.303.x`. No se llegó a `main`. El parser JSON de Fabric
Loader (Gson `JsonReader`) tolera esos caracteres de control en cadenas. Por tanto,
el rechazo del analizador es un **falso positivo de metadatos**; el arreglo sería
aceptar el mismo JSON que acepta Fabric Loader (p. ej. parseo tolerante solo para
`fabric.mod.json`/metadatos) y no relajar la validación de recursos propios.

Aun corrigiendo eso, BetterEnd/BetterNether no son viables para 0.2: declaran dos
configs de Mixin (`common`/`client`), `accessWidener`, dependencias pesadas
`bclib`/`wover`/`wunderlib`, worldgen/biomas/entidades y lógica Java; el analizador
los seguiría rechazando por Mixin y contenido no representable.

### 30.5 Licencias

- **Macaw's Doors**: MIT según `fabric.mod.json`, Modrinth y el repositorio
  `sketchmacaw/MacawsDoors` (GitHub API: licencia MIT). El jar no incluye un fichero
  `LICENSE` raíz. Compatible con GPL-3.0-only; el jar no se redistribuye.
- **Macaw's Fences and Walls**: MIT según `fabric.mod.json`, Modrinth y
  `sketchmacaw/Fences` (GitHub API: licencia MIT). Igual: compatible, jar no
  redistribuido.
- **BetterEnd / BetterNether**: el código es **MIT** (`LICENSE` en el jar), pero los
  **assets no**: `LICENSE.ASSETS` (fecha 2026-10-30) reserva todos los derechos
  salvo una lista concreta bajo **CC BY-NC-SA 4.0** (en BetterEnd tres ficheros; en
  BetterNether barcos, cofres-bote, libros, composteras, obsidiana llorosa, etc.), y
  prohíbe copiar/extraer/modificar/redistribuir assets no permitidos. Aunque el campo
  de licencia de Modrinth diga MIT, no conviene usar estos mods como fixtures
  versionados ni redistribuir sus assets; además sus ecosistemas de dependencias no
  encajan en 0.2.

### 30.6 Viabilidad de la meta y coste

**Conclusión: la meta «que funcionen Macaw's Doors y Macaw's Fences and Walls» con
fidelidad completa no es viable en 0.2 con el enfoque actual de contenido declarativo
sin portar comportamiento Java a código nativo/Wasm.** Parte importante de los
bloques sí son plantillas vanilla o subclases con solo forma/sonido, pero hay bloques
con lógica propia que ninguna plantilla de Horizon puede reproducir sin hooks
nativos. Desglose (sin ejecutar nada, cifras del bytecode):

- **Doors (300 bloques)**:
  - 240 `DoorBlock` directos: representables con plantilla de puerta y `BlockSetType`
    equivalente. Coste bajo.
  - 28 `JapaneseDoors` + 26 `StableDoor`: misma máquina de estados que `DoorBlock`;
    se pueden generar con plantilla de puerta + `shapes`/`collision_shapes`
    declarativos, pero se pierde el sonido custom `shoji` (el esquema de contenido no
    tiene sonido de apertura/cierre de puerta; solo de fence gate) y hay que verificar
    diferencias menores de `neighborChanged`/`setOpen`/`useWithoutItem`. Sin las
    formas propias se sustituiría la silueta por la vanilla, algo que debe figurar
    como pérdida explícita, no silenciosa.
  - 6 `GarageDoor`: no representables como contenido puro (persiana vertical
    multibloque, `part` propio, apertura recursiva y redstone); requieren port
    nativo/Wasm por bloque o quedar fuera con aviso explícito.
  - 13 `print_*`: ítems de crafting simples; se pierde como mínimo el tooltip y el
    `getBurnTime=120` si se tratan como `Item` base (se podría estudiar componente de
    combustible/descripción, pero no está en el generador actual).
- **Fences and Walls (198 bloques)**:
  - 123 (`82 FenceBlock` + `41 FenceGateBlock`): representables con plantillas
    vanilla de valla/puerta de valla; los gates de madera necesitan mapear su
    `WoodType` para conservar sonidos de apertura/cierre; los de piedra usan
    `WoodType.OAK` con sonido `STONE`; los 15 railing gates usan `forceSolidOn`
    (propiedad no conservada hoy).
  - 28 `FenceHitbox`: plantilla de valla + formas declarativas propias (hay que
    extraer las cajas `POST/SIDE_*`); sin formas se sustituiría la forma.
  - 15 `WiredFence`/`StoneWiredFence`: plantilla de valla conserva conexión, pero se
    pierde el daño `damageSources().cactus()` (1 o 4) al entrar; para conservarlo hace
    falta un hook `entity_inside` en un mod nativo/Wasm.
  - 32 (`5 MetalFence` + `9 MetalFenceMiddle` + `18 DoubleGate`): estados y lógica
    propios (partes verticales, doble puerta, conexión custom); no representables con
    plantillas vanilla actuales sin port nativo/Wasm.
  - 32 bloques con `StackableTooltip`: se pierde el tooltip/nombre de descripción si
    se tratan como `BlockItem` base.

Coste orientativo de ingeniería (sin contar BetterEnd/Nether):

| Fase | Contenido | Coste estimado | Riesgo |
|---|---|---|---|
| A | Plantillas de bloque variante en adaptador/generador (`DoorBlock`, `FenceBlock`, `FenceGateBlock`, `WallBlock`), `BlockSetType`/`WoodType`, `use_block_description_prefix`, tags, `open_sound`/`close_sound` en gates, pruebas y verificación temporal | ~1–2 días | Bajo/medio; desbloquea 240 puertas + 123 vallas/gates sin pérdida de comportamiento vanilla |
| B | Corregir falsos positivos del analizador (entidades, `PushReaction`, `RecipeType`, clases vanilla de plantilla/API), parseo tolerante de metadatos como Fabric Loader, y política explícita de advertencias/pérdidas (nunca sustituir en silencio) | ~0,5–1 día | Bajo; mejora veredictos sin ampliar el alcance de ejecución |
| C | `shapes`/`collision_shapes` declarativos extraídos para `JapaneseDoors`, `StableDoor`, `FenceHitbox`; documentar pérdida de `shoji` y de tooltips/combustible; pruebas | ~1–2 días | Medio; requiere extraer cajas de forma fiable y comprobar estados |
| D | Port de comportamiento para `GarageDoor`, `DoubleGate`, `MetalFence`/`MetalFenceMiddle` y daño de `WiredFence`/`StoneWiredFence` mediante hooks nativos/Wasm de Horizon | ~5–10+ días y fuera de «contenido declarativo»; cambiaría la arquitectura del generador | Alto; no recomendable para 0.2 |

Además, la política actual del generador **rechaza el paquete completo** si hay
cualquier bloque/ítem omitido o registro no soportado, y valida recetas/pestañas
contra los ids omitidos. Por tanto, mientras no se decida una política explícita de
paquete parcial (avisos por bloque y poda coherente de recetas/pestaña, o exclusión
del mod), Macaw's Doors/Fences no se pueden instalar «a medias» sin incumplir esa
regla. **No se propone sustituir `GarageDoor`/`DoubleGate`/etc. por una puerta o valla
vanilla en silencio.**

### 30.7 Propuesta

1. **No fijar Macaw's completos como criterio de éxito de 0.2.** Usarlos como banco de
   pruebas de casos límite y, si se quiere, aceptar un alcance explícito:
   - opción recomendada para 0.2: plantillas de variantes de bloque (Fase A) + arreglo
     de analizador y advertencias (Fase B), con un mod de prueba propio de puerta,
     valla, muro y puerta de valla generado desde clases vanilla;
   - opción Macaw parcial (Fase C) solo con una decisión explícita del usuario sobre
     política de paquetes parciales, lista de bloques omitidos y pérdidas documentadas
     (sonido `shoji`, tooltips, `forceSolidOn`, etc.).
2. **Familia alternativa propuesta** si se quiere una meta 0.2 de mods reales que
   encaje de verdad en contenido declarativo: mods de **variantes de bloque basadas
   solo en clases vanilla** (`SlabBlock`, `StairBlock`, `WallBlock`, `FenceBlock`,
   `FenceGateBlock`, `DoorBlock`, etc.), sin subclases propias ni lógica Java de
   bloque. Candidatos 26.3 de licencia permisiva a revisar antes de elegir (solo
   listados en Modrinth en esta investigación, **no** descargados ni verificados
   todavía): `new-slabs-stairs-walls` (MIT), `guts` (MIT), `morebricks` (MIT),
   `terracotta-things` (MIT), `gimmie-some-block-variants` (MIT, slug
   `gimme-some-block-variants`). Habría que repetir con ellos la inspección de clases
   y licencias antes de fijar el objetivo.
3. Cuando se apruebe el alcance, implementar por commits pequeños: analizador
   (falsos positivos y metadatos tolerantes) con tests; adaptador de plantillas
   vanilla y generador con tests; política de advertencias/omisiones sin sustituciones
   silenciosas; verificación en instancia temporal aislada. No tocar el pin de
   Horizon ni `v0.1.0`.

## 31. Implementación de variantes de bloque vanilla y prueba con candidatos MIT (rama `feat/block-variants`)

### 31.1 Implementación

Sin modificar el pin de Horizon (`c666da0`) ni `v0.1.0`:

- **Metadatos**: `tools/fabric_json.py` aporta el parseo de `fabric.mod.json` con la
  misma tolerancia que Fabric Loader (saltos de línea literales dentro de cadenas,
  rechazo de `NaN`/`Infinity`, sin comentarios, comas finales ni comillas simples) y se
  usa desde `tools/analyze_mod.py`, `tools/sync_content_mods.py` y
  `tools/generate_content_mod.py`.
- **Analizador**: se dejan de clasificar como bloqueo falsos positivos confirmados
  (`PushReaction`, `RecipeType`, `Abilities`, `Ingredient`, clases vanilla de
  plantilla/estados y entidades/API usadas solo en firmas) y se rechazan subclases de
  bloque/ítem con métodos sobrescritos no representables. En este PR las propiedades
  `forceSolidOn`/`forceSolidOff` se consideraban no representables; §32 ajusta
  `forceSolidOn` cuando la plantilla elegida ya lo activa en el pin.
- **Adaptador** (`FabricCommandAdapter`):
  - `DoorBlock` → `minecraft:<BlockSetType>_door`; `FenceBlock` →
    `minecraft:oak_fence`; `FenceGateBlock` → `minecraft:<WoodType>_fence_gate`;
    `StairBlock` → plantilla vanilla con el mismo bloque base o
    `minecraft:oak_stairs`; `SlabBlock` → `minecraft:oak_slab`; `WallBlock` →
    `minecraft:cobblestone_wall`.
  - La búsqueda de plantilla de escalera filtra ahora solo bloques vanilla: antes
    podía devolver la propia escalera del mod (`newwalls:calcite_stairs`) como
    plantilla.
  - Subclases de plantilla admitidas solo si no declaran métodos ni interfaces
    propias; `BlockItem` propio solo si es una subclase neutral; `Item` propio solo
    permite sobrescribir `use(Level, Player, InteractionHand)`.
  - Antes de recoger contenido se rellena `Item.BY_BLOCK` con los `BlockItem`
    registrados por los mods, para que `Block.asItem()` (usado por
    `CreativeModeTab.Output.accept(Block)`) no devuelva aire en pestañas creativas.
  - `Bridge.modNamespaces` no reclama el namespace `c` de tags de convención Fabric
    (Horizon rechaza declararlo en el manifiesto; el generador sigue copiando sus
    tags sin incluirlo en `namespaces`).
- **Loot tables legacy**: `tools/loot_tables.py` normaliza las tablas de botín de los
  mods antes de copiarlas al `.hmod`: objetos de condición con clave `condition` →
  `type`, cadenas de funciones `functions` → `modifier`, funciones con clave
  `function` → `type`, `match_tool` antiguo (`enchantments`/`enchantment`, `items` en
  lista de un elemento) → `predicates.minecraft:enchantments`/`enchantments`/cadena,
  y rutas `loot_tables/` → `loot_table/`. También rechaza con un error explícito
  cualquier condición, función o tipo de entrada que Horizon no evalúe; nunca instala
  un bloque cuyos drops pudieran perderse o cambiar en silencio. El analizador usa la
  misma validación/normalización.
- **Fixture propio** (`tests/fixtures/block-variants`, `tools/build_block_variants_mod.py`
  y `tools/test_block_variants.py`): registra puerta, valla, puerta de valla,
  escalera, losa y muro con `BlockItem`, recursos y su test de generación/rechazo de
  subclases con comportamiento.

### 31.2 Pruebas automáticas

Ejecutadas en local:

- Todos los `tools/test_*.py` (16 scripts) pasan: `test_block_variants.py` genera las
  6 variantes con sus plantillas, tags, blockstates, modelos, loot tables y rechaza la
  subclase con `getShape` sobrescrito; además comprueba la traducción de una loot table
  legacy y el rechazo de una condición desconocida por generador y analizador.
  `test_loot_tables.py` cubre condiciones legacy, `functions`→`modifier`, losa doble
  (`block_state_property` + `set_count` + `explosion_decay`), `survives_explosion`,
  `silk touch` (`match_tool` antiguo y predicado con nombre) y el rechazo de
  condiciones/funciones/entradas no soportadas; `test_mod_analysis.py` cubre metadatos
  con saltos de línea, comentarios/comas finales rechazados, `Abilities`/`Ingredient`,
  `Item` con override y loot tables legacy/incompatibles; el resto de pruebas de
  bridge, comandos, ítems, contenido, sincronización, resource loader, sonidos,
  pestañas, BlockItem vanilla y access wideners también pasa.
- `cargo fmt -- --check`, `cargo clippy --offline --all-targets -- -D warnings` y
  `cargo test --offline`: 47 tests Rust pasan.

### 31.3 Verificación headless del fixture propio

En instancia temporal nueva (`/tmp/opencode/fl-block-variants/run4`, mundo
`Variants4`, cliente del pin `c666da0`), con salida `command-output.jsonl` y código de
salida 0:

- **Puerta**: colocada en `half=lower`/`half=upper`; abierta con `use_block`
  (`open=true` en ambas mitades); rota (aire en ambas posiciones); drop recogido
  (`/clear` → `Removed 1 item(s)`).
- **Valla**: dos vallas conectadas (`east=true`/`west=true`); rotas ambas; 2 drops
  recogidos.
- **Puerta de valla**: `open=false` → `use_block` → `open=true`; rota; drop recogido.
- **Escalera**: colocada, rota y drop recogido.
- **Losa**: `type=bottom`, rota y drop recogido.
- **Muro**: dos muros conectados (`east=low`/`west=low`); rotos ambos; 2 drops
  recogidos.
- Resultado: 21 comprobaciones `/execute if block` correctas y 8 `/clear` con
  `Removed 1 item(s)`; sin incidencias. Se usó terreno normal (sin `--test-terrain`;
  con este pin, `--test-terrain` en nuestros arranques temporales se quedó en
  `Selecting global world spawn`).

### 31.4 Candidatos MIT probados en instancias temporales

Los jars y assets de terceros se mantuvieron solo en `/tmp` (no se copiaron al repo).
Licencias MIT comprobadas en `fabric.mod.json`/Modrinth:

| Mod (versión) | ID | Analizador | Generación / ejecución |
|---|---|---|---|
| New Slabs, Stairs & Walls 2.0.23 | `newwalls` | `parcial`, 0 bloqueos; 66 loot tables legacy detectadas y normalizables | Genera **66 bloques** (0 ítems separados: los `BlockItem` son implícitos; 1119 ficheros) y arranca. En mundo temporal `LootAll1` con supervivencia y pico de diamante: **66/66 bloques** colocados, rotos y con 1 drop recogido, y **13/13 losas dobles** (`type=double`) colocadas, rotas y con 2 drops recogidos; 171 comprobaciones `/execute if block`, 0 errores. |
| MoreBricks 2.0.0+26.3 | `morebricks` | `parcial` (`forceSolidOn`) | En este PR el generador rechazaba el paquete porque los muros invocan `forceSolidOn`; §32 lo acepta (la plantilla `cobblestone_wall` ya lo activa en el pin) y lo verifica en juego. |
| Log Stairs & Slabs 0.3.1+mc26.3 | `logstairs` | `parcial` (sin bloqueos tras aceptar `Abilities`) | Falla en `onInitialize`: `RuntimeException: Not a hookable fire block: Block{minecraft:fire}` desde `FlammableBlockRegistry`; el Mixin de `fabric-content-registries-v0` no se aplica en el bridge. No se ejecutó en juego. |

**Loot tables legacy observadas en New Slabs, Stairs & Walls.** Sin la normalización,
Horizon no evalúa dos formas antiguas del jar:

- **53 tablas** (todos los bloques no-losa) usan en el pool
  `"conditions": [{"condition": "minecraft:survives_explosion"}]`. Horizon lee `type`
  en los objetos de condición y no `condition`; al obtener una condición desconocida
  devuelve `false` y omite el pool completo, por lo que el bloque no suelta nada.
- **13 tablas de losa** usan `"functions"` en la entrada, pero Horizon solo lee
  `"modifier"`; por tanto ignora `minecraft:set_count` (que debe dar 2 en
  `type=double`), `minecraft:explosion_decay` y la condición
  `{"condition":"minecraft:block_state_property", ...}` (clave `condition` en lugar
  de `type`). La losa normal suelta 1 bien, pero la doble también soltaría 1 y las
  explosiones no aplicarían `explosion_decay`.
- El generador traduce esas formas equivalentes a las que sí evalúa Horizon
  (`condition`→`type`, `functions`→`modifier`, `function`→`type`), conservando
  `survives_explosion`, `set_count` con `count=2` y `explosion_decay`; la condición
  `block_state_property` con `block`/`properties` se traduce a `match_block` con
  `blocks`/`state` (ver §31.7). Para `silk touch`, traduce el `match_tool`
  antiguo (`enchantments`/`enchantment` y `items` en lista de un elemento) a
  `predicates.minecraft:enchantments`/`enchantments`/cadena o lo conserva si ya es un
  predicado con nombre. Cualquier condición, función o entrada no soportada se
  rechaza con mensaje explícito en generador y analizador (ver `tools/loot_tables.py`
  y `test_loot_tables.py`). NewWalls generó 171 constructos legacy traducidos
  (incluidas las condiciones plurales convertidas a `condition` singular); sus 66
  loot tables quedaron normalizadas en el `.hmod`.

Descartados antes de ejecutar por reglas de representabilidad: `gimme-some-block-variants`
(`ButtonBlock`/`PressurePlateBlock`), `terracotta-things` (subclase de losa con métodos
sobrescritos), `terracotta-stairs` (namespace inválido, recetas/API no representables)
y Universal Wood (Mixins, block entities y lógica propia).

### 31.5 Estado y actualización de `ferroloom-test`

- Variantes de bloque vanilla implementadas y verificadas de extremo a extremo con el
  fixture propio (colocar, abrir, conectar, romper y drops). Un mod MIT real
  (`newwalls`) demuestra el flujo completo de generación/carga/colocación/estados/
  rotura y drops: sus 66 bloques y sus 13 losas dobles se probaron en supervivencia
  con los drops correctos, incluidas las condiciones/funciones legacy traducidas y el
  rechazo de construcciones no soportadas.
- `ferroloom-test` se actualizó sin abrir el juego: runtime del bridge en
  `ferroloom/bridge`, `sync_content_mods.py` con 5 mods sin cambios, 2 omitidos y 0
  fallos; los 68 ficheros de `saves/` conservaron el mismo SHA-256 antes y después y
  no se tocaron logs, opciones ni historial.


### 31.6 Correcciones tras la revisión de CodeRabbit del PR #2

- **`c` en el puente/generador**: `modNamespaces` vuelve a incluir `c` para recolectar
  contenido y registros no soportados en ese namespace; el generador ya no lo declara
  en `namespaces` del manifiesto, copia solo `data/c/tags/` y rechaza el resto de
  recursos/contenido en `c` con mensaje claro. El analizador aplica la misma regla.
- **Métodos auxiliares de `Item.use`**: el adaptador y el analizador dejan de tratar
  métodos `private`/`static`/sintéticos (incluidos lambdas del compilador) como
  overrides no representables; los hooks reales sobrescritos siguen rechazándose.
- **Luz variable por estado**: el adaptador compara la emisión de luz de todos los
  estados del bloque; si difiere del estado por defecto, omite el bloque con aviso.
- **Parser de clases truncadas**: las lecturas fuera de rango del class file lanzan
  `AnalysisError` y se registran como bloqueo de clase inválida, sin traza Python.
- **Colisiones y namespace en loot tables**: las rutas `loot_tables/` e
  `item_modifiers/` se traducen reemplazando solo el segmento de directorio (se
  conserva un namespace llamado `loot_tables`); generador y analizador rechazan
  colisiones entre ruta singular y plural.
- **Loot tables anidadas y modificadores**: se normalizan entradas dentro de
  `set_contents`, se traduce `loot_table.name` → `value` con validación, las
  condiciones plurales se convierten a `condition` singular (con `all_of` si son
  varias) y las referencias de modificador con nombre se resuelven desde los
  `item_modifier` copiados inlineando su definición; las referencias sin definición
  se rechazan. La prueba de juego confirmó que el motor de drops de bloques ya
  evaluaba las condiciones plurales, pero la forma singular es equivalente y cubre
  también al motor de loot del mundo.
- **Sync**: se añadió `generator_version` al estado de paquetes generados para
  regenerar artefactos de reglas anteriores; si el artefacto antiguo no supera las
  reglas actuales se deja de activar. Un fallo de generación de un reemplazo con el
  mismo mod id y otro nombre de fichero ya no elimina el paquete/anterior estado por
  la pasada de limpieza.
- Pruebas añadidas en `test_mod_analysis.py`, `test_block_variants.py`,
  `test_loot_tables.py` y `test_sync_content_mods.py`; toda la suite Python (16
  scripts), `ci_python_tests.py`, Rust (47 tests), `cargo fmt --check` y clippy pasan.

### 31.7 Corrección: `block_state_property` → `match_block` y prueba de mundo abierto

El commit `3653c4d` dejó en el `.hmod` de NewWalls la condición legacy
`minecraft:block_state_property` en las 13 tablas de losa. Al abrir el mundo, el
cliente del pin `c666da0` abortó con
`Unknown minecraft:loot_condition_type minecraft:block_state_property` en esas 13
tablas (reproducido en instancia temporal con una copia del `.hmod` instalado, sin
tocar `ferroloom-test` ni usar `--safeMode`).

Comprobado en el pin `c666da0` (fuentes del commit y `registries.json` preparado):

- **Carga del datapack**: `registry_graph/fields.rs` valida el campo `type` de toda
  condición contra el registro `minecraft:loot_condition_type`; en 26.3 ese registro
  contiene `minecraft:match_block` y no `minecraft:block_state_property`, así que el
  cargador solo admite `type: "minecraft:match_block"`.
- **Drops de bloque**: `horizon-items/src/items.rs` (`LootContext::condition` y
  `matches_block_state`) evalúa tanto `minecraft:match_block` como
  `minecraft:block_state_property` y lee `blocks` o `block` y `state` o
  `properties`; las loot tables vanilla 26.3 usan `match_block` con `blocks` y
  `state`. La forma común a ambos evaluadores es, por tanto,
  `{"type":"minecraft:match_block","blocks":"<id>","state":{...}}`.

Correcciones:

- `tools/loot_tables.py` traduce el alias legacy `minecraft:block_state_property` a
  `minecraft:match_block` y normaliza `block`→`blocks` y `properties`→`state`
  (rechazando conflictos, tipos inválidos, ausencia de bloque o el alias como cadena
  sin payload). `block_state_property` deja de ser un tipo emitido; generador y
  analizador comparten la traducción.
- `tools/sync_content_mods.py`: `GENERATION_VERSION = 2` para regenerar los `.hmod`
  instalados con la versión 1; `test_sync_content_mods.py` comprueba la regeneración
  desde la versión anterior.
- Pruebas unitarias nuevas en `test_loot_tables.py` (forma canónica `match_block`,
  conflictos y bloque ausente) y expectativas actualizadas en `test_block_variants.py`.
- `test_block_variants.py` añade `verify_generated_world_load`: abre un mundo en una
  instancia temporal con el `.hmod` generado a partir del jar con loot legacy, usando
  el cliente del pin `c666da0` y el arnés de comandos. Comprueba que el mundo carga sin
  errores de datapack y que una losa simple suelta 1 objeto y una losa doble suelta 2
  al romperlas con pico de diamante (`/clear` → 1 y 2). El `.hmod` conserva además
  `explosion_decay` y el test de `test_loot_tables.py` cubre la traducción de
  `match_tool`/silk touch.
- Reverificación temporal de NewWalls con el `.hmod` regenerado: 66/66 bloques y
  13/13 losas dobles, 171 comprobaciones de estado correctas y 79 `/clear` (66 con 1
  objeto y 13 con 2), sin errores de carga.
- `ferroloom-test` actualizado con `sync_content_mods.py` sin abrir el juego: 6 mods
  regenerados con `generator_version=2`, 2 omitidos y 0 fallos; `newwalls.hmod` ya no
  contiene `block_state_property` (13 `match_block` y 53 `survives_explosion`). Los 68
  ficheros de `saves/` mantienen su SHA-256 y no se tocaron logs/opciones/historial.


## 32. `forceSolidOn` en plantillas vanilla que ya lo activan (rama `fix/force-solid`)

Rama creada tras actualizar `master` y comprobar que el PR #2 está fusionado
(`5246a09 Merge pull request #2 from enderliker/feat/block-variants`). Sin cambios en
el pin de Horizon (`c666da0`) ni en `v0.1.0`.

### 32.1 Datos del pin

Comprobado en `worldgen/blocks/block-properties.nbt` de los recursos preparados del pin
`c666da0` (bit 0 = `forceSolidOn`, bit 1 = `forceSolidOff`):

- `forceSolidOn` activo en los **32 muros** (`*_wall`), las **13 puertas de valla**
  (`*_fence_gate`) y `minecraft:oak_fence` (plantilla elegida por el adaptador para
  `FenceBlock`).
- `forceSolidOn` inactivo en las **22 puertas**, **97 escaleras**, **101 losas** y
  `minecraft:stone` (plantilla de `Block` simple).
- `forceSolidOff` activo solo en 8 bloques vanilla que no son plantillas soportadas
  (`ladder`, `chorus_flower`, `azalea`, `snow`, `big_dripleaf`, `end_rod`,
  `flowering_azalea`, `chorus_plant`).

Como el generador declara la plantilla vanilla y Horizon hereda sus flags de
`block-properties.nbt`, no hace falta emitir `forceSolidOn` en la declaración: un muro,
valla o puerta de valla del mod ya obtiene la misma solidez que su plantilla.

### 32.2 Cambios

- **Adaptador** (`FabricCommandAdapter`): acepta `forceSolidOn` solo si la propiedad
  está activa en la plantilla vanilla elegida (`blockTemplate()`); si la plantilla es
  `null` o no lo activa, omite el bloque con aviso. `forceSolidOff` se sigue rechazando
  siempre, igual que el resto de casos no coincidentes. Los bloques de la fixture de
  variantes usan `forceSolidOn` en valla, puerta de valla y muro (casos positivos).
- **Analizador** (`analyze_mod.py`): aplica la misma regla estática con el mapa derivado
  del pin (`FenceBlock`/`FenceGateBlock`/`WallBlock` → plantilla con `forceSolidOn`;
  `DoorBlock`/`StairBlock`/`SlabBlock`/`Block` simple → sin `forceSolidOn`). Rechaza
  con bloqueo `forceSolidOff` en cualquier caso y `forceSolidOn` si la clase no
  referencia ninguna plantilla que lo active en vanilla 26.3; cuando coincide lo
  registra como soportado y no deja motivo parcial por `forceSolidOn`.
- **Generación**: `tools/sync_content_mods.py` sube `GENERATION_VERSION` de 2 a **3**,
  porque cambia el resultado generado (antes un mod con muros `forceSolidOn` se
  rechazaba; ahora genera paquete) y los `.hmod` antiguos deben regenerarse.
- **Pruebas** (`tools/test_block_variants.py`, fixture):
  - Positivos: valla, puerta de valla y muro con `forceSolidOn` generan las 6
    variantes y el analizador las declara `compatible` con el soporte de
    `forceSolidOn`.
  - Negativos: `forceSolidOn` en losa (plantilla `minecraft:oak_slab` no lo activa),
    `forceSolidOn` en `Block` simple (`minecraft:stone` no lo activa) y
    `forceSolidOff` en muro son rechazados por generador y analizador (`no compatible`).

### 32.3 Verificación local

- Todos los `tools/test_*.py` (16 scripts) pasan, incluidos
  `test_block_variants.py` (mundo temporal con el fixture y los casos de `forceSolidOn`)
  y `test_mod_analysis.py`.
- `cargo fmt -- --check`, `cargo clippy --offline --all-targets -- -D warnings` y
  `cargo test --offline`: **47 tests Rust pasan**.

### 32.4 MoreBricks 2.0.0+26.3 en instancia temporal

Probado con el jar de MoreBricks 2.0.0+26.3 (MIT, solo en `/tmp`, no versionado) en una
instancia temporal nueva con el cliente del pin `c666da0`, terreno normal, mundo
`MoreBricksForceSolid` abierto con el arnés de comandos (`command-output.jsonl`, código
de salida 0):

- **Analizador**: `parcial` (29 motivos de datagen/cliente/loot no verificados; ningún
  motivo por `forceSolidOn`, que aparece como plantilla soportada).
- **Generación**: `morebricks.hmod` con **12 bloques** (`granite`, `diorite` y
  `andesite`: `*_bricks`, `*_brick_stairs`, `*_brick_slab`, `*_brick_wall`), plantillas
  `minecraft:stone`, `minecraft:oak_stairs`, `minecraft:oak_slab` y
  `minecraft:cobblestone_wall`, y **181 ficheros** de contenido (45 recetas,
  45 advancements, 12 loot tables, tags, assets y pestaña creativa).
- **Recetas**: las **45/45** responden `Unlocked 1 recipe(s)` con
  `/recipe give @s morebricks:<receta>`.
- **12 bloques**: los 12 se colocan con su ítem (`use_block`), se comprueban con
  `/execute if block` y se rompen con pico de diamante en supervivencia (21
  colocaciones y 18 roturas; los muros se rompen por pares).
- **Conexiones de muros**: en los tres sets, dos muros adyacentes en
  `(0,100,0)`/`(1,100,0)` quedan con `east=low`/`west=low` (`Test passed` en ambos).
- **Drops**: 39 comprobaciones `/execute if block` correctas y 15 `/clear` con los
  recuentos esperados (21 objetos en total): 1 por bloque/escalera/muro, 1 por losa
  simple y **2 por losa doble** (`type=double`), en los tres sets.
- **`forceSolidOn` de los muros**: los muros usan la plantilla `cobblestone_wall`
  (que ya tiene `forceSolidOn` en el pin); no se emite propiedad extra y el mundo abre
  sin errores de datapack ni de bloques.

## 33. Tarea 23: preparación de la versión 0.2.0

Fecha: 2026-12-26. Sin funciones nuevas. Rama `release/0.2.0` creada desde `master`
(`f470934`) sin tocar la etiqueta `v0.1.0` ni el pin de Horizon (`c666da0`).

### 33.1 Manifiestos, changelog y documentación

- Versión `0.2.0` en `horizon-mod.toml`, `Cargo.toml`, `Cargo.lock` (paquete
  `mod-ferroloom`), `BRIDGE_VERSION` de `Bridge.java` y textos de versión de
  `tools/install_linux.sh`.
- Nuevo `CHANGELOG.md` con 0.2.0 (contexto de jugador en comandos, variantes de bloque
  vanilla, `forceSolidOn` heredado de plantilla, normalización de loot tables legacy,
  analizador y sincronización) y 0.1.0.
- `README.md` actualizado a 0.2.0: mods probados separando lo comprobado con ventana
  (solo resultados de 0.1.0, no repetidos con ventana en 0.2.0) de lo comprobado sin
  ventana (`--headless` en instancias temporales), alcance y límites de 0.2; se indica
  que `install_linux.sh --headless` se verificó desde un clon limpio y que la ruta
  interactiva con ventana no se ejecutó en esta verificación.
- `docs/development.md` (47 tests Rust, versión 0.2.0, pruebas de CI actualizadas) y
  `THIRD_PARTY_NOTICES.md` (tabla de mods probados al día).

### 33.2 `tools/install_linux.sh` desde un clon limpio

Clon limpio de la rama `release/0.2.0` (`0e3b218`), con launcher home, `HORIZON_HOME`
y `XDG_*` temporales aislados (sin tocar instancias ni mundos reales):

```sh
./tools/install_linux.sh --instance fl-release-020 --world FL020Test --headless
```

Resultado: exit 0 tras crear la instancia nueva y compilar/instalar el nativo
`native-c666da0-9836565ca91d`; `sync: 0 generated, 0 unchanged, 1 skipped, 0 removed,
0 failed`; el cliente abrió `FL020Test`, `latest.log` muestra `bridge hello:
protocol=6 bridge=0.2.0` y `bridge ready (mods=1)`, y el crash report (timeout
conocido) lista `Native Mods: ferroloom 0.2.0, horizon_inventory 0.1.0`. La ruta con
ventana (`horizon-launcher play`) no se ejecutó.

### 33.3 Actualización desde 0.1.0 en una instancia temporal

Instancia temporal nueva `fl-upgrade-010` creada con un clon limpio de `v0.1.0`
(`c832e54`) mediante `./tools/install_linux.sh --instance fl-upgrade-010 --world
UpgradeBase --mods-dir <mods> --headless`, con los jars de Compressed Blocks 1.0.3,
Craft Infested Blocks 1.0.0, Unobtainable Blocks 1.4.0+mc26.3, Stacked Blocks
26.09.15-26.3-fabric y `ferroloom_content` (más el mod de ejemplo). El estado
generado por 0.1.0 no tenía `generator_version`.

- En el mundo `UpgradeBase` se colocaron con `--headless` y el arnés de comandos los
  bloques `ferroloom_content:ruby_ore` y `stackedblocks:stacked_stone_blocks` usando
  `use_block`; ambas comprobaciones `/execute if block` pasaron antes de actualizar.
- Actualización: `tools/install_dev.py` del clon 0.2.0, `tools/sync_content_mods.py`
  del clon 0.2.0 y compilación/instalación del nativo 0.2.0
  (`native-c666da0-9836565ca91d`) sobre la misma instancia. El sync informó
  `5 generated, 0 unchanged, 1 skipped, 0 removed, 0 failed`: los 5 paquetes
  generados pasaron a `generator_version = 3` y cambiaron de SHA-256 (regenerados);
  `ferroloom-example` siguió `skipped`.
- Al reabrir `UpgradeBase` con 0.2.0 (`--headless`, exit 0), el log mostró
  `bridge hello: protocol=6 bridge=0.2.0`, `bridge ready (mods=6)`, `entrypoint ok` de
  los mods, `Welcome, Player90638!`, `Horizon: content from 7 mod(s)` y el aviso
  esperado de que el mundo se guardó con `ferroloom 0.1.0`; sin errores de datapack ni
  de loot tables. Las dos comprobaciones `/execute if block` de los bloques colocados
  pasaron (tras `/tp @s 2.5 100 0.5` en la comprobación final), `/give @s
  compressed_blocks:compressed_stone` funcionó, `/recipe give @s
  craft_infested_blocks:infested_stone` desbloqueó la receta en la primera apertura
  posterior y `/floom hello Ender` fue recibido por `ferroloom-example`.

### 33.4 Pruebas locales

- `cargo +1.99.1 test --offline`: 47 tests pasan; `cargo +1.99.1 fmt -- --check` y
  `cargo +1.99.1 clippy --offline --all-targets -- -D warnings` limpios;
  `bash -n tools/install_linux.sh` limpio.
- `python3 tools/ci_python_tests.py`: `test_bridge.py` (8 tests), `test_fetch_jvm_libs.py`
  (5 tests) y `test_loot_tables.py` pasan; los 13 tests que requieren Minecraft local
  se muestran como omitidos.
- `python3 tools/test_block_variants.py`, `python3 tools/test_command_context.py` y
  `python3 tools/test_sync_content_mods.py`: pasan tras los cambios de versión.

## 34. Incidencia de `horizon-launcher play`: el mod nativo no se cargaba con ventana

Fecha: 2026-12-26. Rama `release/0.2.0`, sin publicar ni etiquetar. El usuario probó
con ventana `./tools/install_linux.sh --instance prueba-020 --world Prueba020
--mods-dir ...`: los bloques de contenido cargaban, pero no había saludo, `/floom` ni
`/playtime`, y `prueba-020/logs/latest.log` no tenía líneas `[ferroloom]`.

### 34.1 Causa comprobada

- La instancia `prueba-020` estaba fijada a `native-c666da0-9836565ca91d`, cuyo
  `native-mods.json` sí contenía `ferroloom 0.2.0` y `libmod_ferroloom.so`. Pero la
  instancia **no tenía** `<game-dir>/horizon-native-mods/ferroloom.hmod` ni la línea
  `mod.ferroloom:true` en `horizon-mods.txt` (solo los mods de contenido).
- En el launcher (`horizon/launcher/src/instances.rs::resolve_version`), si no hay
  ningún mod nativo instalado y activado en la instancia, la versión nativa se sustituye
  por su versión base (`unmodded_base`). Así `horizon-launcher play --instance
  prueba-020` ejecutó el binario base
  `versions/nightly-2026-12-20-c666da0/horizon-client` (215 564 728 bytes, sin
  `native-mods.json` ni `libmod_ferroloom.so`), no el nativo
  `versions/native-c666da0-9836565ca91d/horizon-client` (1 132 520 bytes); por eso el
  log mostraba `Horizon Nightly 2026-12-20 · c666da0` y ninguna línea `[ferroloom]`.
  `horizon-launcher mods list --instance prueba-020 --json` devolvía `[]`.
- La ruta `--headless` de `install_linux.sh` invocaba directamente el binario nativo de
  `versions/native-.../horizon-client` con `--headless`, saltándose la resolución del
  launcher; por eso sí cargaba FerroLoom (`bridge hello: protocol=6 bridge=0.2.0`).
- `tools/install_linux.sh` llamaba a `horizon-launcher native-build <carpeta>`, que
  compila y selecciona la versión nativa pero no instala el `.hmod` en
  `horizon-native-mods/` ni activa `mod.ferroloom:true` en la instancia.

### 34.2 Corrección

- `tools/install_linux.sh`: construye `ferroloom.hmod` con `cargo horizon-mod build`,
  lo valida, lo copia a `<game-dir>/horizon-native-mods/ferroloom.hmod`, activa
  `mod.ferroloom:true` en `horizon-mods.txt` y llama a `horizon-launcher native-build`
  sin carpeta (compila los mods nativos instalados y activados de la instancia). Antes
  de arrancar comprueba que el `.hmod` está instalado, `mod.ferroloom:true` está
  activo, la versión de la instancia es nativa, su `native-mods.json` incluye
  `ferroloom` con la versión del manifiesto y existe la librería nativa; si algo falla
  aborta con un mensaje claro.
- `README.md`: corregida la ayuda de logs; `horizon-launcher logs --instance` no existe.
  Para una instancia propia hay que leer `<game-dir>/logs/latest.log`;
  `horizon-launcher logs` solo lee la instancia por defecto y `--launcher` el log del
  launcher. Actualizados los pasos del script y `docs/development.md` (instalación
  manual del `.hmod` y su activación) y `CHANGELOG.md`.

### 34.3 Verificación

- En launcher home, `HORIZON_HOME` y `XDG_*` temporales aislados (sin tocar otras
  instancias ni mundos del usuario),
  `./tools/install_linux.sh --instance fl-fix-020 --world Fix020 --headless` terminó con
  exit 0: creó `horizon-native-mods/ferroloom.hmod`, dejó `mod.ferroloom:true` en
  `horizon-mods.txt`, compiló `native-c666da0-80cc37d7cbb8` (con `ferroloom 0.2.0` en
  `native-mods.json` y `libmod_ferroloom.so`), y el log mostró `bridge hello:
  protocol=6 bridge=0.2.0` y `bridge ready (mods=1)`; el crash report listó
  `Native Mods: ferroloom 0.2.0, horizon_inventory 0.1.0`.
- La comprobación de fallo ejecutada en solo lectura contra `prueba-020` (sin
  modificarla) devolvió exit 1 con el mensaje claro: `el mod nativo ferroloom no ha
  quedado activo en la instancia 'prueba-020': falta el paquete
  .../horizon-native-mods/ferroloom.hmod`.
- `bash -n tools/install_linux.sh` limpio.

## 35. Rama `feat/26.4.1`: investigación y plan para Minecraft 26.4.1 con Horizon `0342a42`

Fecha: 2026-12-26. Rama `feat/26.4.1` creada desde `release/0.2.0` (`38dc662`), sin
cambiar código todavía. Solo se investigó y se añade este plan. El árbol ya tenía un
cambio sin commitear en `tools/install_linux.sh` (no se tocó ni se incluye en el commit
de este apartado); su diagnóstico coincide con §35.4. No se tocaron mundos, instancias,
`ferroloom-test` ni la instancia actual del usuario; no se ejecutó `--safeMode`; no se
subió nada, ni etiquetas, ni release. Todos los artefactos de inspección quedaron en
`/tmp/opencode/fl-investigate/` (fuera del repo).

### 35.1 SDK de Horizon `0342a42`: sí está publicado

- El build pedido está en la lista firmada viva de Horizon como
  **`nightly-2026-12-25-0342a42`** (título `Nightly 2026-12-25 · 0342a42`,
  `minecraft = "26.4.1"`, fecha 2026-12-25) y su commit completo es
  `0342a42bd8279d6d5ba4b06ef6f3271b797f5667` (rama remota
  `nightly/build-2026-12-25-2`). Se fijará siempre ese tag/commit concreto, nunca
  `latest`.
- La lista firmada incluye el SDK **`sdk-0342a42bd8279d6d5ba4b06ef6f3271b797f5667`**
  (título `Mod SDK for 0342a42`). Comprobado por HTTPS el 2026-12-26:
  `sdk.json` responde 200 (24 982 B, SHA-256
  `71eecbca0599a1aa042d04e66567a86277bc8ac87f4be35560a899c335634a47`) y
  `SHA256SUMS` responde 200 (2 274 B) con ese mismo hash para `sdk.json` y
  `04d4a61635e125057c8e72dbb7e7350ebc5f20b800c850f7f9fd1597a5e0460f` para
  `surface.json`. El `sdk.json` descargado declara: build `0342a42...`, game
  `26.4.1`, date `2026-12-25`, `package_format = 6`, `toolchain.rust = "1.99.1"`,
  `content_api = "0.2"`, `mixins.rev = 4b21053b...` y
  `mixins.patch = e3b0c442...` (hash vacío, igual que en `c666da0`).
- La lista que tenía cacheada el `cargo-horizon-mod` local era del 2026-12-22 y no
  incluía todavía `0342a42`; la lista viva de `dl.playhorizon.dev` sí. No se ejecutó
  `cargo horizon-mod check` sobre el repo en esta investigación (para no partir del
  pin viejo ni escribir en `.horizon/`); se validó el SDK descargado en una copia
  temporal (ver §35.2).

### 35.2 Qué cambia y qué se rompe

**Horizon (API nativa Rust) y Rust**

- `0342a42` usa el mismo Rust `1.99.1`, formato de paquete 6, API de contenido `0.2`
  y revisión de mixins que `c666da0`; no cambia el toolchain ni el formato del
  `.hmod`.
- La superficie nativa crece de 5 984 a 6 331 entradas (`hooks` 938→965, `types`
  2 186→2 292, `handles` 2 480→2 668, `functions` 76→82, `traits` 278→294,
  `capabilities` 13→16); los cambios del build son mayoritariamente aditivos. Se
  compararon los hashes de los 11 hooks que implementa FerroLoom (`register`,
  `register_commands`, `run_mod_command`, `player_logged_in/out`, `right_click_item`,
  `server_starting/started/tick/stopping/stopped`) y de los tipos/llamadas que usa:
  ninguno cambió ni desapareció.
- Comprobación realizada en copia temporal con `src/` y `Cargo.*` sin modificar:
  `cargo +1.99.1 check --offline` contra el `api-source.tar.xz` de `0342a42` terminó
  correctamente. Por tanto el código Rust de FerroLoom no necesita cambios por la API;
  el manifiesto debe pasar a `game = "26.4.1"` y
  `horizon = "0342a42bd8279d6d5ba4b06ef6f3271b797f5667"`. Conviene actualizar también
  el `--rev` documentado/CI de `cargo-horizon-mod` a `0342a42...` (o verificar
  explícitamente que el binario del pin viejo acepta el SDK nuevo) y comprobar que
  `cargo horizon-mod check/build` refresca la lista de lanzamientos y descarga
  `sdk-0342a42...`.

**Minecraft 26.4.1 (la rotura real está en el lado Java)**

- **Sonidos de bloque**: `net.minecraft.world.level.block.SoundType` ya no existe en
  26.4.1. Los sonidos son ahora datos (`data/minecraft/block_sound_set/*.json`,
  137 conjuntos usados por bloques vanilla) y clases
  `net.minecraft.world.level.block.sounds.BlockSoundSet` / `BlockSoundSets`;
  `BlockBehaviour.Properties.sound` recibe `ResourceKey<BlockSoundSet>` (o
  `noSound()`) y `BlockState` expone `getSounds()` (antes `getSoundType()`). Esto
  rompe la compilación de `FabricCommandAdapter` (import, mapa de ~130 `SoundType`,
  `sameSound`, `soundBlockId`, lectura de `state.getSoundType()`): hay que mapear
  `BlockSoundSet`/su id de registro a un bloque vanilla con ese sonido para seguir
  emitiendo `"sounds": "minecraft:<bloque>"` (Horizon 26.4.1 sigue validando que
  `sounds` nombre un bloque vanilla; lo comprobado en `content.rs` de `0342a42`).
  `BlockSoundSets` incluye conjuntos nuevos (p. ej. hielo, `blue_ice`, etc.) que
  deben resolverse sin dejar bloques fuera en silencio.
- **`BlockSetType`**: pasa a `record` sin `name()` y desaparecen las constantes de
  madera (`OAK`, `SPRUCE`, `BIRCH`, ...); quedan `DEFAULT_WOOD`, `IRON`, `COPPER`,
  `GOLD`, `STONE`, `POLISHED_BLACKSTONE`, `CHERRY`, `CRIMSON`, `WARPED`, `BAMBOO`.
  En vanilla 26.4.1 las puertas de madera comunes comparten
  `BlockSetType.DEFAULT_WOOD`; `WoodType` conserva `name()` y `FenceGateBlock.type`.
  Rompe `FabricCommandAdapter.blockTemplate()` (`type.name() + "_door"`) y la fixture
  `BlockSetType.OAK`: la plantilla de puerta debe elegirse sin depender de `name()`
  (p. ej. comparando el `BlockSetType` con el de puertas vanilla representativas o
  por sus campos/sonido), y las fixtures usar `DEFAULT_WOOD`/constantes existentes.
- **`ServerLevel`**: el constructor de 26.4.1 pierde `isClientSide` y `seed`
  (pasa de 10 a 8 argumentos:
  `MinecraftServer, Executor, LevelStorageAccess, ServerLevelData, ResourceKey<Level>,
  LevelStem, List<CustomSpawner>, boolean`). Rompe la llamada `super(...)` de
  `JavaItemContext.ContextLevel`; hay que adaptarla y volver a probar el contexto de
  `Item.use` (el resto de overrides de `ServerLevel` y `ServerPlayer` compila).
- **Clases de herramientas de ítem**: desaparecen `SwordItem`, `PickaxeItem`,
  `AxeItem`, `ShovelItem` y `HoeItem`; en 26.4.1 `iron_sword`, `iron_pickaxe`, etc.
  son `Item` normal con componente `Tool` (verificado con Bootstrap real). Las
  entradas de texto de `ITEM_TEMPLATES`/`material` del adaptador para esas clases
  quedan obsoletas (no impiden compilar pero deben revisarse) y el analizador no debe
  esperar esas clases; el alcance de FerroLoom ya no conserva componentes de
  herramienta, así que no se gana soporte nuevo sin decidirlo aparte.
- **Lo que NO se rompe** (comprobado con `javap`/sonda real sobre 26.4.1): los campos
  reflectivos que usa el adaptador siguen existiendo con el mismo nombre
  (`StairBlock.base`, `FenceGateBlock.type`, `BlockBehaviour.Properties.forceSolidOn`
  y `forceSolidOff`, `MappedRegistry.byValue/frozen/unregisteredIntrusiveHolders`,
  `DataComponentInitializers.initializers`). El jar de Minecraft 26.4.1 sigue
  desobfuscado (`net/minecraft/...`, 11 761 clases frente a 11 383 en 26.3; 216
  eliminadas y 594 añadidas). Las recetas, advancements y loot tables muestreadas
  mantienen el mismo formato que 26.3 (los ficheros vanilla crecen: +65 recetas,
  +26 loot tables, +25 blockstates, etc.).
- **Analizador/generador y fixtures**: `tools/analyze_mod.py` fija
  `TARGET_VERSIONS` a 26.3/`0.170.0`/`3.3.31`/`3.1.4` y en su allowlist de bloques
  solo tiene `SoundType`; hay que actualizarlo a 26.4.1/`0.170.1`/versiones nuevas de
  resource-loader, admitir las clases `world/level/block/sounds/BlockSoundSet` y
  `BlockSoundSets` (y retirar/admitir según corresponda `SoundType`), y actualizar
  mensajes de plantilla/pin. Las fixtures y `examples/content-mod` usan
  `SoundType.STONE`/`WOOD` y `BlockSetType.OAK` (archivos:
  `examples/content-mod/.../ContentMod.java`,
  `tests/fixtures/block-variants/.../BlockVariantsMod.java`,
  `tests/fixtures/omitted-reference/.../OmittedReferenceMod.java`,
  `tests/fixtures/registry-kinds/.../RegistryKindsMod.java`).
  `tools/test_sounds_custom_tab.py` usa bloques vanilla como fuente de sonido
  (`ofFullCopy`), así que debe seguir pasando con el mapeo por `BlockSoundSet`.
  `tools/loot_tables.py` mantiene el formato de 26.3; hay que comprobar sus tests
  contra 26.4.1. Si cambia la salida generada, valorar subir `GENERATION_VERSION` en
  `tools/sync_content_mods.py`.

**Fabric API, Fabric Loader y Java**

- **Fabric API**: última versión publicada para 26.4.1 es **`0.170.1+26.4.1`**
  (metadatos Maven actualizados el 2026-12-22; el jar de Maven tiene 1 846 734 B y
  SHA-256 `f12968c58ba86ada3840f3cab59db7e695974498b7aa85f7b8c759201a1f977b`, igual
  que la copia local de PrismLauncher). Sigue teniendo 45 módulos anidados, pero suben
  de versión: `fabric-command-api-v2` 3.1.6→4.0.6,
  `fabric-creative-tab-api-v1` 5.0.26→5.0.33,
  `fabric-object-builder-api-v1` 24.1.18→25.0.21,
  `fabric-registry-sync-v0` 8.0.10→8.1.17,
  `fabric-resource-loader-v0` 3.3.31→3.3.37 y
  `fabric-resource-loader-v1` 3.1.4→3.1.9. Sus metadatos piden
  `fabricloader >=0.20.0`, `java >=25` y `minecraft ~26.4-`. El adaptador
  compila contra los módulos nuevos (salvo los errores de Minecraft anteriores). Hay
  que actualizar `tools/fetch_jvm_libs.py` (URL, nombre y SHA-256),
  `tools/build_real_api_mod.py` (`FABRIC_API_JAR` y `MC_VERSION` por defecto),
  las versiones de resource-loader que sintetiza `BridgeGameProvider` y
  `TARGET_VERSIONS` del analizador. La tarea 9/15/26 ya detectó que no se carga el
  jar real de Fabric API en el bridge (se usan adaptadores y el classpath de
  módulos), así que el cambio de versión debe validarse con la suite real.
- **Fabric Loader**: sigue siendo **0.20.1**; `/v2/versions/loader/26.4.1` lista
  0.20.1 como la última y la instancia PrismLauncher de 26.4.1 usa 0.20.1. No hace
  falta actualizar el pin ni el jar; sí actualizar `BridgeGameProvider.GAME_VERSION`
  de `26.3` a `26.4.1` (y las expectativas de `test_bridge.py`/docs).
- **Java**: sigue siendo **25** (`javaVersion.majorVersion = 25`, componente
  `java-runtime-epsilon`, también en 26.3). El JDK local Temurin 25.0.5.1 y el
  runtime Microsoft 25.0.1 de la instancia Prism sirven; no hay que subir de Java.
  Sí cambian librerías de Minecraft 26.4.1 frente a 26.3 (Gson 2.14.0→2.15.0,
  DataFixerUpper 10.0.21→11.0.22, SLF4J 2.0.17→2.0.20; Log4j2 2.26.0 igual). El
  runtime del bridge fija Gson 2.14.0, SLF4J 2.0.16 y Log4j2 2.24.3; hay que probar
  la convivencia con el classpath de 26.4.1 y decidir si se actualizan los pins solo
  si es necesario (sin inventar versiones nuevas sin comprobarlas).

### 35.3 Mods probados: qué hay para 26.4.1

Consulta a la API v2 de Modrinth el 2026-12-26 (filtrando `game_versions` que
contengan `26.4.1`):

| Mod probado en 0.2.0 | Versión probada (26.3) | ¿Versión para 26.4.1? | Datos |
|---|---|---|---|
| Compressed Blocks (`bOVN93ek`) | 1.0.3 | **No etiquetada** | Última 1.0.4 (`qHUNi8ZY`, solo 26.4, no 26.4.1); su `fabric.mod.json` declara `minecraft: ~26.4`, `java >=25`, `fabric-api: *`; habría que probarla aparte y no presentarla como versión 26.4.1 |
| Craft Infested Blocks (`QyM4ptvi`) | 1.0.0 (`UW8ACwbY`) | **Sí** | La misma 1.0.0+mod (`UW8ACwbY`) sale para 26.4.1 (y 26.3); solo depende de `fabric-resource-loader-v0: *`, sin Mixin |
| Unobtainable Blocks (`JQpkGd3T`) | 1.4.0+mc26.3 | **No** | Última 1.4.0+mc26.3; solo llega a 26.3 |
| Stacked Blocks (`UYrNpKJN`) | 26.09.15-26.3-fabric | **No** | Última 26.09.15-26.3-fabric; solo 26.3 |
| Simple Playtime Command (`NYnKGxNW`) | 1.1.0+mc26.3 | **No** | Última 1.1.0+mc26.3; solo 26.3 |
| New Slabs, Stairs & Walls (`cs2FJDAu`) | 2.0.23 | **Sí** | `2.0.23+fabric-26.4` (`eTwD6csy`, `NewSlabsStairs&Walls-fabric-26.4-2.0.23.jar`), lista 26.4.1, `fabricloader >=0.20.1`, `minecraft >=26.4`, `fabric-api: *` (también hay variante Forge, no aplica) |
| MoreBricks (`28Z4jb8Q`) | 2.0.0+26.3 | **No** | Última 2.0.0+26.3-fabric; solo 26.3 |
| Ejemplos propios (`ferroloom-example`, `ferroloom_content`) | fuente del repo | **Propios** | Habrá que recompilarlos/actualizarlos contra 26.4.1 (`SoundType`→`BlockSoundSets`) y repetir las pruebas |

Notas adicionales:

- **Log Cleaner** (`hwRo6mwQ`, probado en la Tarea 6, no incluido en la tabla 0.2):
  su única 1.0.0 no está etiquetada para 26.4.1 (lista versiones antiguas) pero su
  `fabric.mod.json` solo pide `fabricloader >= 0.9.0`, sin Minecraft ni Fabric API;
  puede cargar, pero no es una versión declarada para 26.4.1.
- En la investigación previa (Tarea 18/21) se revisaron otros mods que sí tienen
  versión 26.4.1: **Adventurer's CookBook 0.1.10** (`RwHXPVwo`, Fabric) y
  **Copper Hopper 0.27.0+26.4.1** (`940lRLKe`, Fabric). No están en la tabla de
  probados de 0.2.0 y sus funciones (recetas/serializers/mixins/block entities) siguen
  fuera del alcance 0.2; se pueden usar solo como comprobación de que el analizador
  las sigue clasificando como no compatibles/parciales, no como pruebas de contenido
  funcional. The Copper Rail sigue solo en 26.3.

### 35.4 Por qué `install_linux.sh` dijo «has no build for this platform» y descargó 26.4.1

Dos efectos distintos del mismo comando del launcher, comprobados en
`horizon/launcher/src/cli.rs`, `backend.rs` y `refusals.rs`:

1. **El error `{tag} has no build for this platform.`**: el script original
   (commit `38dc662`) comprueba la instalación con
   `horizon-launcher versions --installed | grep -Fq "$HORIZON_TAG"`. El comando
   `versions` ejecuta primero `reuse_prepared_everywhere()`, y además `grep -q` cierra
   la tubería en cuanto encuentra la coincidencia. Con `set -o pipefail`, si el
   launcher recibe `Broken pipe` al seguir escribiendo la lista de versiones
   instaladas, el pipeline se considera fallido aunque `grep` haya encontrado el tag; el
   script entra entonces en la rama de instalación y llama a
   `horizon-launcher install nightly-2026-12-20-c666da0`. En la lista firmada viva,
   `nightly-2026-12-20-c666da0` ya **solo conserva `sdk.json`** (y tampoco
   `nightly-2026-12-23-fe2aeab` tiene ya archivo de juego): no hay
   `horizon-linux-x86_64.tar.gz` para esa plataforma, `Release.asset` queda a `None` y
   `install_tag_with` devuelve exactamente
   `nightly-2026-12-20-c666da0 has no build for this platform.` (mismo mensaje que
   `refusals::no_build`). En un launcher home aislado sin `c666da0` instalado, el
   script también acaba en esa llamada y en el mismo error.
2. **La descarga de Minecraft 26.4.1**: `versions --installed` (igual que `versions` o
   `update`) llama siempre a `reuse_prepared_everywhere()` antes de imprimir. Esa
   función recorre **todas** las versiones instaladas y, entre otras cosas, llama a
   `refill_own_store(tag)` y `complete_assets(tag)`. Si hay una versión instalada de
   Minecraft 26.4.1 (p. ej. `nightly-2026-12-23-fe2aeab`) y el almacén propio del
   launcher (`<launcher-data>/minecraft`) no tiene completos sus recursos,
   `refill_own_store` usa los `Pins` de su `research-lock.json` y llama a Mojang
   (`download_for_owner`, con la cuenta con licencia) para descargar lo que falte; por
   eso aparecieron `minecraft/versions/26.4.1/26.4.1.json` y el jar de 26.4.1 en
   `~/.local/share/horizon-launcher/minecraft/` aunque el script solo quería saber si
   había una versión de Horizon instalada. No es que el script pidiera 26.4.1: es un
   efecto colateral de `versions --installed`.
   El cambio local sin commitear en `tools/install_linux.sh` evita `versions
   --installed` mirando directamente `versions/<tag>/.installed`; el plan lo
   incorporará/verificará, y además habrá que actualizar las rutas de recursos
   hardcodeadas de `26.3` a `26.4.1` (o leerlas de `research-lock.json`) y el prefijo
   nativo `native-c666da0-*`→`native-0342a42-*`.

### 35.5 ¿Sirve la copia local de Minecraft 26.4.1 para compilar el adaptador?

**Sí, como fuente de clases y metadatos, una vez actualizados los pins y el código del
adaptador.** Comprobado en frío:

- `~/.local/share/PrismLauncher/libraries/com/mojang/minecraft/26.4.1/minecraft-26.4.1-client.jar`
  existe (42 629 497 B), su SHA-1 es
  `c51ee711a01fe08367403248f57ab6be85b372ac`, que coincide exactamente con
  `downloads.client.sha1` del JSON oficial de 26.4.1 y con el jar propio del launcher
  en `~/.local/share/horizon-launcher/minecraft/versions/26.4.1/26.4.1.jar`. Contiene
  clases con nombres reales `net/minecraft/...` (11 761 clases, 0 con patrón
  `class_...`), así que no hace falta remapear.
- `~/.local/share/PrismLauncher/meta/net.minecraft/26.4.1.json` tiene las 52
  librerías del perfil de Prism; en Linux están presentes 46 (faltan solo las de
  macOS/Windows y `java-objc-bridge`, que no se usan para compilar). El script
  `tools/build_real_api_mod.py` ignora las que faltan; con el classpath resultante se
  compiló el adaptador contra 26.4.1 y solo falló por los cambios de API de §35.2
  (`SoundType`, `BlockSetType.name()`, constructor de `ServerLevel`), no por falta de
  Minecraft/librerías.
- También está la Fabric API de 26.4.1 en
  `~/.local/share/PrismLauncher/instances/26.4.1 Fabric/minecraft/mods/fabric-api-0.170.1+26.4.1.jar`
  (SHA-256 igual al jar de Maven); al usarla en lugar de `0.170.0+26.3`, los imports
  del adaptador compilan salvo los tres cambios de Minecraft. `build_real_api_mod.py`
  hoy apunta a `runtime/fabric-api-0.170.0+26.3.jar` y a `26.3` por defecto: hay que
  actualizar esos pins/valores (o usar las variables de entorno
  `FERROLOOM_MINECRAFT_*` mientras tanto). No se copió ningún jar de Minecraft ni de
  terceros al repo.

### 35.6 Plan propuesto (sin ejecutar hasta aprobación)

1. **Pin y tooling de Horizon**
   - `horizon-mod.toml`: `game = "26.4.1"`, `horizon =
     "0342a42bd8279d6d5ba4b06ef6f3271b797f5667"`; mantener `api = "0.2"`,
     `side = "both"`, `capabilities = ["registries"]` y `mixins`.
   - Actualizar el `cargo-horizon-mod` documentado y de CI de `c666da0` a
     `0342a42...` (o demostrar con `cargo horizon-mod check/build` que el binario
     anterior acepta el SDK nuevo); comprobar que descarga y verifica
     `sdk-0342a42...` en `.horizon/sdk/` y que `cargo horizon-mod check/build` pasa
     sin tocar el código Rust.
   - Actualizar `README.md`, `docs/development.md`, `CHANGELOG.md` y los workflows de
     `0342a42`/`26.4.1` cuando el código y las pruebas reales estén verificados (no
     antes).
2. **Dependencias Java y bridge**
   - `tools/fetch_jvm_libs.py`: fijar `fabric-api-0.170.1+26.4.1.jar` con su URL y
     SHA-256 `f12968...f977b`; actualizar la lista de artefactos y pruebas de fetch.
     En desarrollo, retirar el jar viejo de `runtime/` para que no quede doble wrapper
     en el classpath.
   - `tools/build_real_api_mod.py`: `MC_VERSION = "26.4.1"` por defecto y
     `FABRIC_API_JAR` al pin nuevo; actualizar su ayuda/comprobaciones.
   - `BridgeGameProvider`: `GAME_VERSION = "26.4.1"`, versiones sintéticas de
     `fabric-resource-loader-v0`/`v1` a `3.3.37+4fc5413fed`/`3.1.9+d014d2f6ed`
     (verificar metadatos reales de los módulos). Mantener Fabric Loader `0.20.1`.
   - Revisar la convivencia de librerías (Gson/SLF4J/Log4j2) entre el runtime del
     bridge y el classpath de 26.4.1; actualizar pins solo si una prueba real lo exige.
3. **Adaptador Java de Minecraft 26.4.1**
   - Sustituir `SoundType` por `BlockSoundSet`/`BlockSoundSets`: construir el mapa
     `id de BlockSoundSet → bloque vanilla` (preferentemente derivado en runtime de
     los bloques vanilla, con casos explícitos si hace falta) y emitir el mismo
     `sounds` de Horizon; rechazar con aviso los sonidos no representables, incluidos
     `noSound`/vacío y conjuntos nuevos.
   - Resolver la plantilla `DoorBlock` sin `BlockSetType.name()` ni constantes de
     madera eliminadas (buscar la puerta vanilla con el mismo `BlockSetType`, p. ej.
     `DEFAULT_WOOD`→`oak_door`, y cubrir hierro/cherry/crimson/warped/bamboo si
     existen). Mantener `WoodType.name()` para `FenceGateBlock`; conservar el mapa de
     `StairBlock.base`.
   - Actualizar `JavaItemContext.ContextLevel` al constructor de 8 argumentos de
     `ServerLevel` de 26.4.1 y revalidar el contexto de `Item.use`.
   - Revisar `ITEM_TEMPLATES`/`itemBaseClass` y el analizador respecto a la
     desaparición de `SwordItem`/`PickaxeItem`/`AxeItem`/`ShovelItem`/`HoeItem`
     (herramientas como `Item` con componente `Tool` en 26.4.1).
4. **Generador, analizador y fixtures**
   - `tools/analyze_mod.py`: `TARGET_VERSIONS` a `minecraft 26.4.1`,
     `fabric-api 0.170.1`, `fabric-resource-loader-v0 3.3.37`, `v1 3.1.9`; admitir
     `BlockSoundSet`/`BlockSoundSets` y actualizar allowlists/mensajes de pin.
   - Actualizar `examples/content-mod` y las fixtures que usan `SoundType`/
     `BlockSetType.OAK` (`block-variants`, `omitted-reference`, `registry-kinds`);
     actualizar expectativas de tests. Revisar `tools/loot_tables.py`/tests de
     normalización contra 26.4.1.
   - Si cambia el contenido generado, subir `GENERATION_VERSION` en
     `tools/sync_content_mods.py` (y probar la regeneración/upgrade desde 0.2.0).
5. **Pruebas automáticas y compilación**
   - Ejecutar con `FERROLOOM_MINECRAFT_VERSION=26.4.1` (o pin por defecto ya
     actualizado) toda la suite Python que usa Minecraft local, más
     `test_bridge.py`, `test_fetch_jvm_libs.py`, `test_loot_tables.py` y
     `ci_python_tests.py`; actualizar `test_block_variants.py` de `c666da0`/26.3 a
     `0342a42`/26.4.1 y recursos preparados de 26.4.1.
   - `cargo +1.99.1 test --offline`, `cargo +1.99.1 fmt -- --check`,
     `cargo +1.99.1 clippy --offline --all-targets -- -D warnings`,
     `cargo horizon-mod check`, `cargo horizon-mod build` y validación del `.hmod`
     contra el pin nuevo.
   - No decir que algo funciona hasta haberlo ejecutado; los tests que no se puedan
     ejecutar se documentan como omitidos.
6. **Verificación en juego solo en instancias temporales nuevas**
   - Con launcher home, `HORIZON_HOME` y `XDG_*` aislados en `/tmp/...`, crear
     instancias nuevas con `horizon-launcher instance create` y fijar
     `nightly-2026-12-25-0342a42`; preparar recursos de 26.4.1 y usar un mundo nuevo
     por prueba. No tocar mundos, `ferroloom-test`, `prueba-020`, `prueba-release` ni
     ninguna instancia actual.
   - Probar el flujo base/ejemplos propios, y los mods que sí tienen versión 26.4.1
     (**Craft Infested Blocks 1.0.0+mod** y **New Slabs, Stairs & Walls
     2.0.23+fabric-26.4**). Si se decide probar **Compressed Blocks 1.0.4** (solo
     etiquetada 26.4), etiquetar el resultado como candidato 26.4, no como versión
     26.4.1; no presentar los mods sin versión 26.4.1 (Unobtainable, Stacked, Simple
     Playtime, MoreBricks) como soportados en 26.4.1 sin una prueba aparte.
   - Registrar en `PLAN.md`/README solo resultados realmente observados, incluidos
     crash/timeout conocidos si aparecen.
7. **Instalador y limpieza**
   - Incorporar el arreglo de `versions --installed` (`.installed` directo),
     actualizar `26.3`→`26.4.1` y `c666da0`→`0342a42` en `tools/install_linux.sh`,
     y verificar en un launcher home aislado que no descarga versiones ajenas ni falla
     con «has no build»; no usar `--safeMode`.
   - Revisar `README.md` (versión 0.2.0 / pin 0342a42), `docs/development.md`,
     `THIRD_PARTY_NOTICES.md` y workflows solo tras las pruebas; sin push, etiquetas ni
     release.

### 35.7 Decisiones pendientes antes de implementar

- Confirmar si la 0.2.0 para 26.4.1 debe mantener compatibilidad con mods 26.3 o solo
  soportar 26.4.1 (el adaptador y los fixtures se recompilan contra 26.4.1; los jars
  26.3 de mods de contenido sin versión 26.4.1 no se considerarán probados).
- Decidir si se prueba y documenta Compressed Blocks 1.0.4 (solo 26.4) como candidato
  y si se actualizan los pins de librerías Java del bridge (Gson/SLF4J/Log4j2) si
  hiciera falta.
- Decidir si se sube `GENERATION_VERSION` y si se actualiza la versión pública sigue
  siendo `0.2.0` (la meta pedida) o se cambia el número de versión; no se toca hasta
  que el usuario lo confirme.

## 36. Rama `feat/26.4.1`: port completado, pruebas y resultados

Rama creada desde `release/0.2.0` (`38dc662`). Se mantiene la versión pública `0.2.0`
y no se hizo push, etiqueta ni release.

### 36.1 Pines, SDK y compilación Rust

- `horizon-mod.toml`: `game = "26.4.1"`, `horizon =
  "0342a42bd8279d6d5ba4b06ef6f3271b797f5667"`, `api = "0.2"`, formato de paquete 6.
- Se instaló `cargo-horizon-mod` del commit `0342a42...` y se descargó/verificó el SDK
  `0342a42` (`nightly-2026-12-25-0342a42`).
- Con Rust `1.99.1`: `cargo fmt -- --check`, `cargo clippy --offline --all-targets --
  -D warnings` y `cargo test --offline` (47 tests) pasan.
- En una copia plana (`/tmp/opencode/fl-26.4.1/stage`, sin checkouts de referencia en
  la raíz): `cargo horizon-mod check`, `cargo horizon-mod build` y
  `cargo horizon-mod check target/horizon-mod/ferroloom.hmod` pasan. El reporte del
  pin es `ferroloom 0.2.0 (native-mod, format
  native-1/0342a42bd8279d6d5ba4b06ef6f3271b797f5667/4b21053b491513f3991272cca1898e39889de06c, for 26.4.1)`.
- Fabric API fijada a `0.170.1+26.4.1` (SHA-256
  `f12968c58ba86ada3840f3cab59db7e695974498b7aa85f7b8c759201a1f977b`); Fabric Loader
  `0.20.1`; Java 25.
- Adaptador Java: `BlockSoundSet`/`BlockSoundSets` mapeados al bloque vanilla con el
  mismo conjunto (sin sustituir sonidos; `noSound`/conjuntos desconocidos se omiten con
  aviso), plantilla de puerta por identidad de `BlockSetType`, constructor 26.4.1 de
  `ServerLevel` en `JavaItemContext` y fallback explícito para `DISPENSE_BEHAVIOR`.

### 36.2 Pruebas automáticas

Con `FERROLOOM_HORIZON_CLIENT` y `FERROLOOM_HORIZON_RESOURCES` apuntando al entorno
aislado de 26.4.1, pasan los 16 scripts `tools/test_*.py`:

- `test_access_widener.py`, `test_command_context.py`, `test_content_generation.py`,
  `test_item_use.py`, `test_loot_tables.py`, `test_mod_analysis.py`,
  `test_omitted_references.py`, `test_real_api.py`, `test_registry_registration.py`,
  `test_resource_loader.py`, `test_sounds_custom_tab.py`, `test_sync_content_mods.py`
  y `test_vanilla_block_item.py`.
- `test_block_variants.py`: además de generar y analizar la fixture, abre un mundo
  headless real con 26.4.1 y verifica losa simple (1 drop) y losa doble `type=double`
  (2 drops). Incluye un fixture negativo nuevo (`noSound`) que debe rechazarse con
  aviso explícito y sin `.hmod`.
- `test_bridge.py`: 8 tests; `test_fetch_jvm_libs.py`: 5 tests.
- `test_loot_tables.py` y `test_fetch_jvm_libs.py` no necesitan Minecraft local.

### 36.3 Instalador

- Commit aparte `547fc89` para el arreglo inicial que evita el barrido
  `versions --installed` durante la instalación.
- Cambios 26.4.1: pin `nightly-2026-12-25-0342a42`, `MINECRAFT_VERSION=26.4.1`,
  prefijo nativo `native-0342a42-*`, aviso antes de `horizon-launcher prepare`
  explicando que puede leer la instalación local o descargar de Mojang el jar de
  servidor y/o archivos de Minecraft 26.4.1, y opción `--no-launch` que instala,
  verifica y termina sin abrir ventana imprimiendo `export FERROLOOM_GAME_CLASSPATH=...`
  y `horizon-launcher play ...`.
- Probado en entorno aislado
  (`/tmp/opencode/fl-26.4.1/install-env`, `HORIZON_HOME` y `XDG_*` temporales) con
  `--instance fl-264-nolaunch --world FL264 --mods-dir /tmp/opencode/fl-26.4.1/mods-2641
  --no-launch`: creó la instancia nueva, sincronizó los mods 26.4.1, compiló y
  seleccionó `native-0342a42-dff0970bed32`, y terminó sin abrir ventana. Se repitió con
  la instancia nueva `fl-264-nolaunch2` tras ajustar el mensaje de `--no-launch` para
  imprimir `export FERROLOOM_GAME_CLASSPATH=...` y el comando `horizon-launcher play`.
- Aviso de descarga verificado con un `horizon-launcher` envoltorio en un entorno
  vacío: las líneas «Aviso: los recursos de Minecraft 26.4.1...» y «descargar de
  Mojang...» aparecen antes de la llamada a `prepare`; el envoltorio abortó antes de
  descargar nada. `bash -n tools/install_linux.sh` pasa.

### 36.4 Juego headless 26.4.1

Instancia temporal nueva `fl-264-nolaunch`, mods `ferroloom-example`,
Craft Infested Blocks `1.0.0` (Modrinth `1.0.0+mod`) y New Slabs `2.0.23` (Modrinth
`2.0.23+fabric-26.4`), mundo nuevo:

- `[ferroloom] bridge ready (mods=3)`, `Welcome, <jugador>!` y `/floom hello Ender`
  responden en chat (`Hello, Ender!`).
- `/recipe give @s craft_infested_blocks:infested_stone` desbloquea 1 receta.
- New Slabs generó 66 bloques, 275 recetas/advancements y 66 loot tables. En
  supervivencia se colocaron, rompieron con pico de diamante y soltaron 1 ítem cada
  uno: `newwalls:calcite_slab`, `newwalls:calcite_stairs`, `newwalls:calcite_wall`,
  `newwalls:cracked_nether_brick_fence` y
  `newwalls:cracked_nether_brick_fence_gate` (`[execute if block]` y `/clear`
  correctos). La losa doble de 2 drops se verificó con `test_block_variants.py` en
  26.4.1.

### 36.5 Actualización de mundo 26.3 → 26.4.1

Mundo temporal `Upgrade263` creado en 26.3 en `/tmp/opencode/fl-26.4.1/upgrade/game`
con bloques colocados y `.hmod` antiguos (`ferroloom_content` y `newwalls`):

- En 26.3 quedaron `ferroloom_content:ruby_ore` en `(0,100,0)`,
  `newwalls:calcite_slab` en `(1,100,0)` y `minecraft:oak_planks` en `(3,100,0)`
  (`Test passed` en los tres).
- Se compiló `examples/content-mod`, se generaron `.hmod` nuevos con
  `GENERATION_VERSION = 4`, se copió el `content-state.json` anterior a v4 y se ejecutó
  `tools/sync_content_mods.py` sobre el mismo directorio, regenerando los paquetes y
  añadiendo Craft Infested Blocks.
- Al abrir `Upgrade263` con el cliente nativo 26.4.1: `bridge ready (mods=4)`, los tres
  bloques originales siguen presentes (`[execute if block]` → `Test passed`), se colocó
  `newwalls:calcite_stairs` en `(4,100,0)`, se desbloqueó
  `craft_infested_blocks:infested_deepslate`, se entregó
  `ferroloom_content:ruby_wand` y `/floom hello Mundo` mostró `[CHAT] Hello, Mundo!`.

### 36.6 Mods con y sin versión 26.4.1

- **Con versión 26.4.1: probados en headless y confirmados después con ventana en
  `ferroloom-264` (36.9)**:
  - Craft Infested Blocks `1.0.0` (`craft-infested-blocks-1.0.0.jar`, Modrinth
    `1.0.0+mod`):
    analizador `compatible`; recetas y advancements funcionan en headless (también en
    el mundo actualizado) y confirmado con ventana en `ferroloom-264`.
  - New Slabs, Stairs & Walls `2.0.23`
    (`NewSlabsStairsWalls-fabric-26.4-2.0.23.jar`, Modrinth `2.0.23+fabric-26.4`):
    analizador `parcial` solo por entrypoints client/server no ejecutados, 0 bloqueos
    de contenido; 66 bloques generados y 5 variantes probadas en juego headless
    (colocación, rotura, drop), y confirmado con ventana en `ferroloom-264`.
- **Sin versión 26.4.1** (no probados en juego 26.4.1):
  - Compressed Blocks: `1.0.4` solo declara 26.4 (no 26.4.1) y el generador lo
    rechaza con `version "unspecified"`. `1.0.3` es de 26.3.
  - Unobtainable Blocks `1.4.0+mc26.3`, Stacked Blocks
    `26.09.15-26.3-fabric`, Simple Playtime Command `1.1.0+mc26.3` y MoreBricks
    `2.0.0+26.3`: sus últimas versiones son para 26.3; resultados anteriores son
    históricos. Log Cleaner no declara 26.4.1 y no se reprobó en esta ronda.
- Los jars de terceros y de Minecraft quedaron solo en `/tmp/opencode/fl-26.4.1/`, no
  en el repositorio.

### 36.7 Comandos para probar con ventana en una instancia nueva

La prueba con ventana se hizo después en la instancia nueva `ferroloom-264` (36.9). Para
repetirla sin tocar esa instancia ni mundos reales, usa otro nombre nuevo:

```sh
cd /ruta/a/ferroloom

# Opción A: crear una instancia NUEVA e instalar + abrir ventana.
# Cambia mi-instancia-264 por un nombre que no exista en tu launcher.
./tools/install_linux.sh --instance mi-instancia-264 --world Mundo264 \
  --mods-dir /tmp/opencode/fl-26.4.1/mods-2641

# Opción B: instalar/verificar sin abrir ventana y arrancar después.
./tools/install_linux.sh --instance mi-instancia-264 --world Mundo264 \
  --mods-dir /tmp/opencode/fl-26.4.1/mods-2641 --no-launch
# Usa la línea `export FERROLOOM_GAME_CLASSPATH=...` que imprime el script; apunta
# al classpath propio de la instancia (`<game-dir>/ferroloom/game-classpath.txt`).
horizon-launcher play --instance mi-instancia-264 --world Mundo264
```

Si `/tmp/opencode/fl-26.4.1/mods-2641` no existe en tu máquina, omite `--mods-dir` para
probar solo los ejemplos del repo o pasa tu carpeta con los jars 26.4.1. Para incluir
`ferroloom_content`, compila con `python3 tools/build_content_mod.py`, copia
`examples/content-mod/build/ferroloom-content.jar` a `fabric-mods/` de la instancia y
ejecuta `python3 tools/sync_content_mods.py --instance-dir <game-dir>` antes de abrirla.
En la consola del juego: `/floom hello Ender`, y solo si instalaste el mod
correspondiente, `/recipe give @s craft_infested_blocks:infested_stone` (Craft Infested
Blocks) y `/give @s newwalls:calcite_slab 1` (New Slabs, Stairs & Walls). El script
avisa antes de `prepare` si faltan recursos de Minecraft 26.4.1 (puede descargar de
Mojang).

### 36.8 No ejecutado en esta ronda

- La ruta con ventana no fue ejecutada por el agente, pero **el usuario la confirmó con
  ventana en `ferroloom-264`** (36.9).
- Rama `--headless` de `tools/install_linux.sh` con 26.4.1: no ejecutada; la
  verificación headless se hizo con el cliente nativo directo y `test_block_variants.py`.
- Mods sin versión 26.4.1 (Compressed Blocks, Unobtainable, Stacked, Simple Playtime,
  MoreBricks) y Log Cleaner: no probados en 26.4.1.
- La matriz completa de las 66 variantes y 13 losas dobles de New Slabs, el mundo
  actualizado desde 26.3 y las pruebas automáticas no se repitieron con ventana.
- Sin push, etiquetas ni release.

### 36.9 Confirmación con ventana en `ferroloom-264` (Minecraft 26.4.1)

Fecha: 2026-12-26. Instancia nueva `ferroloom-264` en el launcher real del usuario, mundo
`Mundo264`; no se tocaron otras instancias ni mundos reales.

- El usuario probó primero con ventana y confirmó puente, `/floom`, Craft Infested
  Blocks y New Slabs, Stairs & Walls. Faltaba `ferroloom_content`.
- Se compiló `ferroloom_content` para 26.4.1 con
  `python3 tools/build_content_mod.py`
  (`examples/content-mod/build/ferroloom-content.jar`), se copió solo a
  `ferroloom-264/fabric-mods/ferroloom-content.jar` y se ejecutó
  `python3 tools/sync_content_mods.py --instance-dir /home/ender/.local/share/horizon/instances/ferroloom-264`:
  `1 generated, 2 unchanged, 1 skipped, 0 failed`; generó
  `horizon-mods/ferroloom_content.hmod` (2 ítems, 1 bloque, 19 archivos) y añadió
  `mod.ferroloom_content:true` a `horizon-mods.txt` sin modificar los otros mods.
- Después el usuario probó **con ventana** en `ferroloom-264` (26.4.1) y confirmó que
  funcionan: puente, `/floom`, Craft Infested Blocks, New Slabs, Stairs & Walls, y el
  rubí, el mineral y la varita de `ferroloom_content`.
- Alcance confirmado: esas funciones/mods en esa instancia y mundo con ventana. No se
  repitieron con ventana las pruebas automáticas completas ni los mods sin versión
  26.4.1.

### 36.10 Preparación de 0.2.0 para publicar (rama `feat/26.4.1`)

- Versiones revisadas: `horizon-mod.toml`, `Cargo.toml`/`Cargo.lock`, `BRIDGE_VERSION`,
  `tools/install_linux.sh`, `tools/analyze_mod.py`, `tools/fetch_jvm_libs.py`,
  `tools/build_real_api_mod.py`, `BridgeGameProvider`, `README.md`,
  `docs/development.md`, `THIRD_PARTY_NOTICES.md` y workflows apuntan a `0.2.0`,
  Minecraft 26.4.1, Horizon `0342a42` y Fabric API `0.170.1+26.4.1`; `ci.yml` y
  `release.yml` instalan `cargo-horizon-mod` desde el commit
  `0342a42bd8279d6d5ba4b06ef6f3271b797f5667`.
- `CHANGELOG.md`: 0.2.0 describe la versión para 26.4.1 (ya no 26.3), incluye la
  confirmación con ventana, la lista de mods anteriores sin versión compatible con
  26.4.1 y la recomendación de copiar los mundos antes de actualizar.
- `README.md` y este `PLAN.md` marcan «con ventana» solo lo confirmado en
  `ferroloom-264`: puente, `/floom`, Craft Infested Blocks, New Slabs, Stairs & Walls y
  `ferroloom_content` (rubí, mineral y varita). El resto sigue etiquetado como headless,
  histórico 26.3 o no probado en 26.4.1.
- Sin push ni etiquetas; la release queda pendiente de que el usuario la publique.
