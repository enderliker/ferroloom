# Tarea 3 — Bridge Java y mod Fabric de ejemplo

Fecha: 2026-12-23

Objetivo: implementar el proceso Java del bridge según `PLAN.md`, reutilizando lo
validado en la Tarea 2 (Fabric Loader 0.20.1 sin Knot ni Mixin), y el mod Fabric de
ejemplo. Al terminar esta tarea no se ha empezado el supervisor Rust (Tarea 4).

## 1. Estructura añadida

```text
bridge/
  src/main/java/dev/ferroloom/bridge/
    Main.java             # captura stdout y redirige System.out antes de cargar mods
    BridgeOptions.java    # --game-dir, --mods, --side client|server
    Bridge.java           # ciclo de vida, protocolo, entrypoints, apagado
    Protocol.java         # eventos NDJSON a stdout
    Json.java             # escape mínimo de cadenas JSON
    BridgeLauncher.java   # FabricLauncherBase propio con URLClassLoader hijo
    BridgeGameProvider.java # GameProvider mínimo (minecraft 26.3)
    BridgeLogHandler.java # logs de Fabric Loader a stderr con prefijo
  src/main/resources/log4j2.xml # SLF4J/Log4j2 de los mods a stderr
examples/fabric-mod/
  src/main/java/dev/ferroloom/example/FerroLoomExample.java
  src/main/resources/fabric.mod.json
tools/
  common.py             # rutas y utilidades compartidas
  fetch_jvm_libs.py     # descarga con versión y SHA-256 fijados a runtime/
  build_bridge.py       # compila build/bridge/ferroloom-bridge.jar
  build_example_mod.py  # compila examples/fabric-mod/build/ferroloom-example.jar
  test_bridge.py        # pruebas automáticas de integración
tests/fixtures/
  noisy/                # escribe en System.out en static init y onInitialize
  lingering/            # deja un hilo no daemon vivo indefinidamente
  throwing/             # lanza IllegalStateException desde onInitialize
```

`runtime/`, `build/` y `examples/fabric-mod/build/` están ignorados por git.

## 2. Dependencias Java fijadas

Descargadas por `tools/fetch_jvm_libs.py` con SHA-256 verificado:

- `fabric-loader-0.20.1.jar`
- ASM 9.10.1: `asm`, `asm-analysis`, `asm-commons`, `asm-tree`, `asm-util`
- SLF4J `slf4j-api-2.0.16.jar`
- Log4j2 2.24.3: `log4j-api`, `log4j-core`, `log4j-slf4j2-impl`

No se incluye `sponge-mixin`: el bridge no inicializa Mixin.

## 3. Comportamiento implementado

### stdout solo para el protocolo

`Main.main` captura el `PrintStream` original en `protocolOut` y ejecuta
`System.setOut(System.err)` como primera acción, antes de parsear argumentos,
crear el launcher, inicializar Fabric Loader o cargar cualquier mod. Todos los
eventos NDJSON se escriben y se hacen flush sobre `protocolOut`; cualquier
`System.out.println` de un mod acaba en stderr.

Logging:

- Fabric Loader usa `BridgeLogHandler`, que escribe en stderr con formato
  `@@FERROLOOM_LOG@@ %-5s %s - %s`.
- Los mods usan SLF4J + Log4j2 (`log4j2.xml` empaquetado en el jar del bridge) con
  `Console` target `SYSTEM_ERR` y patrón:
  `@@FERROLOOM_LOG@@ %-5level %logger - %msg%n`.
- Salida real del mod de ejemplo:
  `@@FERROLOOM_LOG@@ INFO  ferroloom-example - FerroLoom example mod initialized (onInitialize)`.
- Otras líneas de stderr (por ejemplo `ferroloom-bridge: shutting down (...)`) son
  diagnósticos del bridge.

### Protocolo y entrypoints

Secuencia normal:

1. `hello` con `protocol: 1`, `bridge: 0.1.0`, versión de Java y
   `fabricLoader: 0.20.1`.
2. `mod_discovered` por cada mod de usuario (mods `fabric` con origen `PATH`,
   excluyendo `fabricloader` y mods anidados como `mixinextras`), ordenados por id,
   con `id`, `version`, `name` y `entrypoints`.
3. Para cada contenedor del entrypoint `main`:
   `entrypoint_begin` → `container.getEntrypoint().onInitialize()` →
   `entrypoint_ok`.
4. `ready` con el número de mods de usuario, solo si ningún `onInitialize` falló.

Si `onInitialize` (o la carga de su clase) lanza cualquier `Throwable`, se emite:

```json
{"type":"error","code":"ENTRYPOINT_FAILED","message":"...","mod":"...","stage":"main","class":"..."}
```

No se emite `entrypoint_ok` para ese entrypoint ni `ready`; el error también se
registra en stderr con stack trace. El bridge sigue vivo hasta `shutdown`/EOF para
que el padre pueda leer el error y cerrar ordenadamente.

Los fallos de Loader durante `load()` (`FormattedException`) se reportan como
`error` con `code = "MOD_RESOLUTION"`; otros fallos de arranque como
`code = "BRIDGE_FAILURE"`. Una orden desconocida por stdin se reporta como
`code = "PROTOCOL"`.

### Cierre por `shutdown` o EOF

Un hilo daemon dedicado (`ferroloom-stdin`) lee líneas UTF-8 de `System.in`:

- `{"type":"shutdown"}` → apagado inmediato.
- EOF (`readLine()` devuelve `null`) → mismo apagado (cubre la muerte del padre).
- Antes de salir se hace flush de protocolo y stderr y se llama a `System.exit(0)`,
  que termina la JVM aunque un mod haya dejado hilos no daemon abiertos.

### Classpath de mods

`BridgeLauncher` añade los jars de modos al `URLClassLoader` hijo en
`addToClassPath`, igual que en la prueba aislada de la Tarea 2. El bridge pasa
`--mods` mediante la propiedad `fabric.modsFolder` para que Loader escanee
`<instancia>/fabric-mods` sin tocar el classpath de la JVM.

## 4. Compilación y pruebas ejecutadas

```sh
python3 tools/fetch_jvm_libs.py
python3 tools/build_bridge.py
python3 tools/build_example_mod.py
python3 tools/test_bridge.py
```

`python3 tools/test_bridge.py` recompila el bridge y el mod de ejemplo, compila los
tres fixtures y ejecuta 4 pruebas de integración; resultado:

```text
=== test_stdout_protocol_only
PASS test_stdout_protocol_only
=== test_shutdown_exits_with_lingering_thread
PASS test_shutdown_exits_with_lingering_thread
=== test_stdin_eof_exits_with_lingering_thread
PASS test_stdin_eof_exits_with_lingering_thread
=== test_entrypoint_exception_reports_error_without_ok
PASS test_entrypoint_exception_reports_error_without_ok
All 4 bridge tests passed.
```

Cobertura de los requisitos:

1. **stdout solo protocolo**: se cargan el mod de ejemplo y el fixture `noisy`, que
   imprime en `System.out` en su inicializador estático y en `onInitialize`.
   - Todas las líneas de stdout son objetos JSON con `type`.
   - `NOISY_STDOUT` no aparece en stdout y sí en stderr.
   - Se emiten `hello`, `mod_discovered` de ambos mods, `entrypoint_begin`/`ok`
     y `ready` con `mods: 2`.
   - El mensaje SLF4J del mod de ejemplo aparece literalmente en stderr con el
     prefijo `@@FERROLOOM_LOG@@`.
2. **apagado con hilos abiertos**: el fixture `lingering` arranca un hilo no daemon
   infinito en `onInitialize`.
   - Con `{"type":"shutdown"}` la JVM sale con código 0 en menos de 5 s.
   - Cerrando stdin (EOF) la JVM sale con código 0 en menos de 5 s.
3. **excepción en `onInitialize`**: el fixture `throwing` lanza
   `IllegalStateException("boom from throwing mod")`.
   - Se recibe `error` con `code = "ENTRYPOINT_FAILED"`, `mod = "ferroloom-throwing"`,
     `stage = "main"`, clase `ThrowingMod` y el mensaje con `boom from throwing mod`.
   - No hay ningún `entrypoint_ok` ni `ready`.
   - El stderr contiene el mensaje y el stack trace.

Prueba manual con el mod de ejemplo (`sleep 2` antes de enviar `shutdown`):

stdout (solo protocolo):

```json
{"type":"hello","protocol":1,"bridge":"0.1.0","java":"25.0.5.1","fabricLoader":"0.20.1"}
{"type":"mod_discovered","id":"ferroloom-example","version":"1.0.0","name":"FerroLoom Example","entrypoints":{"main":["dev.ferroloom.example.FerroLoomExample"]}}
{"type":"entrypoint_begin","mod":"ferroloom-example","stage":"main","class":"dev.ferroloom.example.FerroLoomExample"}
{"type":"entrypoint_ok","mod":"ferroloom-example","stage":"main","class":"dev.ferroloom.example.FerroLoomExample"}
{"type":"ready","mods":1}
```

stderr:

```text
@@FERROLOOM_LOG@@ INFO  FabricLoader - Loading 5 mods:
	- fabricloader 0.20.1
	   \-- mixinextras 0.5.5
	- ferroloom-example 1.0.0
	- java 25
	- minecraft 26.3
@@FERROLOOM_LOG@@ INFO  ferroloom-example - FerroLoom example mod initialized (onInitialize)
ferroloom-bridge: shutting down (requested)
```

## 5. Límites de esta tarea

- No hay supervisor Rust ni integración con Horizon todavía (Tarea 4); el mensaje
  aún no se ha verificado en `latest.log` del juego (Tarea 5).
- Sin clases de Minecraft, sin remapeo y sin Mixin; solo se ejecuta el entrypoint
  `main` (`ModInitializer`).
- Si `onInitialize` falla, el bridge no emite `ready` y permanece a la espera de
  `shutdown`/EOF; el supervisor de la Tarea 4 deberá cerrarlo tras registrar el error.
