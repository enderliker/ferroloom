# Tarea 2 — Prueba aislada de Fabric Loader sin Knot

Fecha: 2026-12-23

Objetivo (gate): comprobar **fuera del juego** que las APIs internas de Fabric Loader
0.20.1 permiten descubrir y validar un `fabric.mod.json`, resolver dependencias y
ejecutar el entrypoint `main` (`ModInitializer.onInitialize`) con un launcher propio,
**sin Knot y sin Mixin**, antes de empezar el bridge Java.

Resultado: **gate superado**. No fue necesario recurrir a alternativas.

La prueba se hizo fuera del repo, en `/tmp/ferroloom/ferroloom-t2/`, igual que las
sondas de la Tarea 1. No se empezó el bridge ni se añadió código de producción.

## 1. Insumos fijados

- JDK: OpenJDK 25.0.5.1 Temurin (`/usr/lib/jvm/java-25-temurin`), `javac` 25.0.5.1.
- `fabric-loader-0.20.1.jar` desde `https://maven.fabricmc.net/net/fabricmc/fabric-loader/0.20.1/`:

  ```text
  d0c5a082e07410aaff9de7ab196aa6b4236002870f9ba3ad5c1260fcce5110ad  fabric-loader-0.20.1.jar
  ```

- Dependencias declaradas en el `fabric-installer.json` del jar (descargadas para las
  pruebas; el classpath mínimo viable fue solo ASM):
  - `org.ow2.asm:asm:9.10.1`
  - `org.ow2.asm:asm-analysis:9.10.1`
  - `org.ow2.asm:asm-commons:9.10.1`
  - `org.ow2.asm:asm-tree:9.10.1`
  - `org.ow2.asm:asm-util:9.10.1`
  - `net.fabricmc:sponge-mixin:0.17.5+mixin.0.8.7` (descargado pero **no** usado en
    la ejecución buena; ver §4)
  - `io.github.llamalad7:mixinextras-fabric:0.5.5` (el jar de Loader ya lo trae anidado)
- Mod de ejemplo mínimo (jar propio con `fabric.mod.json` y una clase que implementa
  `net.fabricmc.api.ModInitializer`):

  ```json
  {
    "schemaVersion": 1,
    "id": "ferroloom-example",
    "version": "1.0.0",
    "name": "FerroLoom Example",
    "environment": "client",
    "entrypoints": {
      "main": ["dev.ferroloom.example.ExampleMod"]
    },
    "depends": {
      "fabricloader": ">=0.20.1",
      "minecraft": "*",
      "java": ">=21"
    }
  }
  ```

  ```java
  public final class ExampleMod implements ModInitializer {
      @Override
      public void onInitialize() {
          System.err.println("FerroLoom example mod initialized (onInitialize)");
      }
  }
  ```

## 2. APIs internas usadas

El código de la prueba son cuatro clases Java pequeñas compiladas solo contra
`fabric-loader-0.20.1.jar`:

1. **`SpikeLogHandler implements LogHandler`** — vuelca los logs de Loader a stderr con
   prefijo `@@FERROLOOM_LOG@@ <nivel> <categoría> - <mensaje>`. Se instala con:

   ```java
   Log.init(new SpikeLogHandler());
   Log.configureBuiltin(false, false);
   ```

   (`Log.configureBuiltin(false, false)` evita el handler integrado y el replay.)

2. **`SpikeGameProvider implements GameProvider`** — proveedor mínimo sin Minecraft:
   - `getGameId()` = `"minecraft"`, versión `"26.3"` (la de Horizon).
   - `getBuiltinMods()` devuelve un `BuiltinMod` con `BuiltinModMetadata.Builder(...)`.
     Loader añade por su cuenta el mod incorporado `java` (en
     `ModDiscoverer.discoverMods`).
   - `getLaunchDirectory()` = directorio de juego de la prueba.
   - Resto de métodos sin lógica (`locateGame`/`initialize` vacíos, sin transforms ni
     `GameTransformer`).
   - `canOpenErrorGui()` = `false` (headless).

3. **`SpikeLauncher extends FabricLauncherBase`** — launcher propio sin Knot:
   - El constructor de `FabricLauncherBase` registra la instancia con
     `setLauncher(this)` y la prueba llama a `setProperties(new HashMap<>())`.
   - `getEnvironmentType()` devuelve `EnvType.CLIENT`.
   - `getTargetClassLoader()` devuelve un `URLClassLoader` hijo (`ModClassLoader`) cuyo
     parent es el classloader de la prueba; `addToClassPath(Path, ...)` añade URLs a ese
     hijo. Fabric Loader llama a `addToClassPath` al resolver los mods.
   - `loadIntoTarget(name)` = `Class.forName(name, true, target)`;
     `getClassByteArray`/`getResourceAsStream`/`getManifest` leen del hijo;
     `getClassPath()` devuelve el classpath de la JVM.
   - No hay `Knot`, ni `KnotClassDelegate`, ni `FabricMixinBootstrap`, ni `Mixin`.

4. **`SpikeMain`** — secuencia de arranque:

   ```java
   Log.init(new SpikeLogHandler());
   Log.configureBuiltin(false, false);

   SpikeGameProvider provider = new SpikeGameProvider(gameDir);
   SpikeLauncher launcher = new SpikeLauncher(EnvType.CLIENT, provider);
   Thread.currentThread().setContextClassLoader(launcher.getTargetClassLoader());

   FabricLoaderImpl loader = FabricLoaderImpl.INSTANCE;
   loader.setGameProvider(provider);
   provider.initialize(launcher);
   loader.load();
   loader.freeze();

   loader.invokeEntrypoints("main", ModInitializer.class, ModInitializer::onInitialize);
   ```

Hallazgos útiles para el bridge:

- **Descubrimiento**: `FabricLoaderImpl.setup()` añade
  `DirectoryModCandidateFinder(getModsDirectory0(), ...)`, que escanea
  `<gameDir>/mods` por defecto. La propiedad de sistema `fabric.modsFolder` cambia la
  carpeta (útil para apuntar a `<instancia>/fabric-mods`), y `fabric.addMods` permite
  añadir rutas sueltas. No hace falta meter los jars en el classpath de la JVM.
- **Entorno**: sin `-Dfabric.development`, Loader corre en modo producción
  (`remapRegularMods = false`), suficiente para un mod que solo usa APIs estables como
  `net.fabricmc.api.ModInitializer`. La prueba no carga clases de Minecraft ni remapea
  mods que las referencien (fuera del alcance de este hito).
- **Entrypoints**: `invokeEntrypoints("main", ModInitializer.class, ...)` carga las
  clases desde el classloader objetivo y ejecuta `onInitialize()`. El entrypoint
  `client` se podría invocar igual con `ClientModInitializer`.
- **Caché**: Loader crea `<gameDir>/.fabric/processedMods/` (aquí solo copió el jar
  anidado de MixinExtras).

## 3. Compilación y ejecución

```sh
cd /tmp/ferroloom/ferroloom-t2
mkdir -p build/spike build/example
javac -cp fabric-loader-0.20.1.jar -d build/spike $(find spike/src -name '*.java')
javac -cp fabric-loader-0.20.1.jar -d build/example $(find example/src -name '*.java')
cp example/resources/fabric.mod.json build/example/
mkdir -p run/mods
jar cf run/mods/ferroloom-example.jar -C build/example .

ASM="libs/asm-9.10.1.jar:libs/asm-analysis-9.10.1.jar:libs/asm-commons-9.10.1.jar:libs/asm-tree-9.10.1.jar:libs/asm-util-9.10.1.jar"
java -cp "build/spike:fabric-loader-0.20.1.jar:$ASM" \
  dev.ferroloom.spike.SpikeMain run
```

Salida estándar vacía; stderr (exit 0):

```text
@@FERROLOOM_LOG@@ INFO FabricLoader - Loading 5 mods:
	- fabricloader 0.20.1
	   \-- mixinextras 0.5.5
	- ferroloom-example 1.0.0
	- java 25
	- minecraft 26.3
@@FERROLOOM_SPIKE@@ discovered mods:
@@FERROLOOM_SPIKE@@   fabricloader 0.20.1
@@FERROLOOM_SPIKE@@   ferroloom-example 1.0.0
@@FERROLOOM_SPIKE@@   java 25
@@FERROLOOM_SPIKE@@   minecraft 26.3
@@FERROLOOM_SPIKE@@   mixinextras 0.5.5
FerroLoom example mod initialized (onInitialize)
@@FERROLOOM_SPIKE@@ main entrypoints done
```

`mixinextras 0.5.5` aparece como mod anidado porque `fabric-loader-0.20.1.jar` lo
incluye en `META-INF/jars/` y lo declara en su `fabric.mod.json`; es solo metadatos,
no inicializa Mixin. `java 25` lo añade Loader como mod incorporado.

## 4. Verificación de que no se carga Knot ni Mixin

- La ejecución anterior usa solo `fabric-loader-0.20.1.jar` + los cinco jars de ASM:
  **sin** `sponge-mixin` en el classpath. Exit 0 y `onInitialize` ejecutado.
- Ejecución con `-verbose:class`:
  - clases `org.spongepowered.*` cargadas: **0**
  - clases `net.fabricmc.loader.impl.launch.knot.*` cargadas: **0**
  - el mensaje del mod y el resto de la salida fueron idénticos.

## 5. Validación negativa de `fabric.mod.json`

Dos jars malos en `mods/` para comprobar que Loader valida de verdad:

1. `fabric.mod.json` sin `id` → exit 1:

   ```text
   net.fabricmc.loader.impl.FormattedException: net.fabricmc.loader.impl.discovery.ModResolutionException: Mod discovery failed!
   Caused by: net.fabricmc.loader.impl.metadata.ParseMetadataException$MissingField:
   Error reading fabric.mod.json file for mod at .../neg-badjson/mods/bad.jar: Missing required field "id".
   ```

2. Dependencia inexistente (`"ferroloom-missing": ">=1.0.0"`) → exit 1:

   ```text
   @@FERROLOOM_LOG@@ WARN FabricLoader/Resolution - Mod resolution failed
   @@FERROLOOM_LOG@@ INFO FabricLoader/Resolution - Reason: [HARD_DEP ferroloom-example 1.0.0 {depends ferroloom-missing @ [>=1.0.0]}]
   ...
   net.fabricmc.loader.impl.FormattedException: Some of your mods are incompatible with the game or each other!
   A potential solution has been determined, this may resolve your problem:
   	 - Install ferroloom-missing, version 1.0.0 or later.
   ```

Conclusión para el bridge: `FabricLoaderImpl.load()` lanza `FormattedException`
(con causa `ModResolutionException`/`ParseMetadataException`) ante validación o
resolución fallidas, y los detalles llegan por el `LogHandler`; el bridge podrá
mapearlo a un evento `error` con `code = "MOD_RESOLUTION"`.

## 6. Limitaciones de la prueba

- Es una prueba aislada: no hay clases de Minecraft, ni Mixin, ni remapeo de mods, ni
  SLF4J/Log4j2 del bridge, ni protocolo NDJSON, ni supervisión desde Rust.
- El `LogHandler` con prefijo `@@FERROLOOM_LOG@@` es de la sonda; el bridge definirá su
  propio handler/formato.
- La prueba se ejecutó fuera del repo; el código no se versiona. Los comandos y la
  secuencia exacta quedan documentados aquí.
