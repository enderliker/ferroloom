# FerroLoom — plan de trabajo

> Estado: **Tareas 1–5 completadas; primer hito cerrado.** El primer hito funciona de extremo a extremo en headless y los pasos desde cero están en `README.md` y verificados en un clon limpio.
> Pendiente de revisión; el trabajo restante fuera del primer hito está listado en la sección 5.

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

Trabajo restante fuera del primer hito:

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

## 8. Riesgos, decisiones y limitaciones actuales

- **Toolchain de Horizon (resuelto en Tarea 1)**: `cargo-horizon-mod` se reconstruyó desde `horizon/crates/cargo-horizon-mod`; el template fija `c666da0` (Minecraft 26.3) y ya verifica/compila sin cambios.
- **Recursos de juego (resuelto en Tarea 1)**: se prepararon recursos reales de 26.3 con `horizon-prepare` en `/tmp/ferroloom/ferroloom-t1/resources`; no se tocó `~/.local/share/horizon`.
- **Logging nativo (verificado en Tarea 1 y addendum)**: `log::*` en un mod nativo no escribe en `latest.log` y stderr/stdout no se vuelcan a `latest.log`. Ningún hook de cliente tiene vía de logging en el SDK; la única vía verificada es `ServerHost::messages().console_log(...)` desde hooks de servidor. `side = "both"` aprobado; los logs del bridge se guardan en un buffer acotado hasta vaciarse desde hooks de servidor, y los errores se envían también a stderr de inmediato por si nunca se abre un mundo.
- **Fabric Loader sin Knot (resuelto en Tarea 2, usado en Tarea 3)**: viable con `FabricLauncherBase` propio + `GameProvider` mínimo + `FabricLoaderImpl.load()/freeze()/invokeEntrypoints`, usando solo Loader 0.20.1 y ASM 9.10.1; sin Knot ni Mixin. Limitación: no carga clases de Minecraft ni remapea mods; los mods que las referencien quedan fuera del primer hito.
- **Dependencias Java (Tarea 3)**: `tools/fetch_jvm_libs.py` fija versión y SHA-256 de Fabric Loader 0.20.1, ASM 9.10.1, SLF4J 2.0.16 y Log4j2 2.24.3; se descargan a `runtime/` (gitignored). No se usa `sponge-mixin`.
- **Protocolo y apagado (Tarea 3)**: stdout es solo NDJSON; `System.out` se redirige a stderr antes de cargar mods. `shutdown` o EOF en stdin ejecuta `System.exit(0)` aunque queden hilos no daemon. Una excepción en `onInitialize` emite `error` (`ENTRYPOINT_FAILED`) sin `entrypoint_ok` ni `ready`, deja el bridge vivo esperando cierre y se registra en stderr. Verificado con `tools/test_bridge.py` (4 pruebas).
- **Jars de terceros**: no se versionan; se descargan con versiones y SHA-256 fijados. Los mods Fabric y el bridge no viajan dentro del `.hmod`.
- **Supervisor Rust (Tarea 4)**: `Hooks::register` lanza el hilo supervisor y retorna de inmediato; stdout/stderr se leen en hilos separados; logs van a un buffer acotado y se vuelcan con `console_log` desde `server_starting`/`server_started`/`server_tick`/`server_stopping`; los errores van también a stderr al instante. Java o bridge ausentes y JVM que falla no tumban el juego; si la JVM ignora `shutdown` durante 5 s se mata con `child.kill()` + `wait()`. `Drop` pide apagado y espera acotadamente.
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
