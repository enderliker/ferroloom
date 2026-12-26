# FerroLoom 0.2.0

FerroLoom permite usar algunos mods de Fabric dentro de [Horizon](https://github.com/horizon-rust/horizon):
por ejemplo, mods que añaden ítems, bloques sencillos o variantes de bloque vanilla,
recetas y comandos. Es un proyecto **experimental y muy limitado**: la mayoría de los
mods de Fabric todavía no funcionarán; solo se soporta un subconjunto pequeño (ver
«Versión 0.2: alcance y límites»).

FerroLoom no es un proyecto oficial y no está afiliado, patrocinado ni aprobado por
Mojang, Microsoft, Horizon ni Fabric.

FerroLoom ejecuta mods Fabric dentro de Horizon mediante una **JVM separada**
supervisada por un mod nativo en Rust. Un bridge Java embebe Fabric Loader 0.20.1
**sin Knot y sin Mixin**: descubre los jars de una carpeta de mods, valida su
`fabric.mod.json`, ejecuta el entrypoint `main` (`ModInitializer.onInitialize`) y
reenvía los logs al `latest.log` de Horizon.

> [!WARNING]
> **Sin sandbox de seguridad.** Ni FerroLoom (mod nativo Rust y bridge JVM) ni los mods
> Fabric que cargues están aislados: corren como un proceso local con tus permisos de
> usuario y pueden leer/escribir archivos de tu cuenta, acceder a la red y ejecutar
> código arbitrario. Instala solo mods y builds de Horizon de los que te fíes. Horizon
> muestra además su propio aviso de confianza la primera vez que compila un mod nativo
> (`--trust-native-code`).

## Qué incluye

- Mod nativo Horizon `ferroloom` (`horizon-mod.toml`, `src/`) para la versión fijada de
  Horizon `nightly-2026-12-25-0342a42` (Minecraft 26.4.1, pin `0342a42`).
- Bridge Java (`bridge/`) con Fabric Loader 0.20.1 sin Knot/Mixin, API Java
  `dev.ferroloom.api` para comandos y eventos de entrada/salida, ejecución limitada de
  `Item.use` para ítems Fabric y **contexto de jugador limitado en comandos Fabric**
  (identidad, permisos y estadística `minecraft:play_time` cuando está disponible).
- Mod Fabric de ejemplo (`examples/fabric-mod/`): `/floom hello <nombre>` y saludo al
  entrar al mundo.
- Generación y sincronización de contenido Horizon a partir de mods Fabric
  (`tools/sync_content_mods.py`) y análisis estático previo
  (`tools/analyze_mod.py <jar>`). Incluye ítems, bloques sencillos, plantillas de
  variantes de bloque vanilla (puerta, valla, puerta de valla, escalera, losa y muro),
  recetas, normalización de loot tables legacy, sonidos de 26.4.1 y pestañas creativas
  propias.
- Script de instalación y arranque para una instancia nueva en Linux
  (`tools/install_linux.sh`).

## Requisitos

Probado en **Linux x86_64** con:

- **Horizon launcher** (`horizon-launcher` en `PATH`) y la versión
  `nightly-2026-12-25-0342a42` instalada. El script intenta instalarla si falta y
  prepara sus recursos; para jugar con ventana hace falta una cuenta de Microsoft con
  Minecraft: Java Edition iniciada en Horizon.
- **JDK 25** (`java`, `javac` y `jar` en `PATH` o `JAVA_HOME`; probado con Temurin
  25.0.5.1). Se puede forzar un ejecutable concreto con `FERROLOOM_JAVA=/ruta/a/java`.
- **Python 3.10+** (solo biblioteca estándar).
- **Rust/rustup** con el toolchain `1.99.1` y **`cargo-horizon-mod`** del commit de
  Horizon fijado:
  ```sh
  rustup toolchain install 1.99.1 --profile minimal
  cargo install --locked --git https://github.com/horizon-rust/horizon \
    --rev 0342a42bd8279d6d5ba4b06ef6f3271b797f5667 cargo-horizon-mod
  ```
- **Minecraft 26.4.1 local** en una instalación de PrismLauncher/MultiMC o accesible por
  variables de entorno, para construir el adaptador de APIs reales que usa el bridge.
  Por defecto se busca `~/.local/share/PrismLauncher`; se puede indicar otra ruta con
  `FERROLOOM_MINECRAFT_VERSION_JSON`, `FERROLOOM_MINECRAFT_LIBRARIES`,
  `FERROLOOM_MINECRAFT_JAR` o `FERROLOOM_MINECRAFT_CLASSPATH` (ver
  `tools/build_real_api_mod.py`). El script también acepta `FERROLOOM_MINECRAFT_DIR`
  para pasarlo a `horizon-launcher prepare --minecraft`.
- **Git** y **red** la primera vez: se descargan el SDK de Horizon, los jars Java
  fijados por SHA-256 (`runtime/`) y dependencias de compilación.

## Instalación rápida en Linux

Desde una carpeta cualquiera:

```sh
git clone https://github.com/enderliker/ferroloom.git
cd ferroloom
./tools/install_linux.sh
```

El script:

1. Comprueba las herramientas y la versión de Horizon, y prepara los recursos de
   Minecraft 26.4.1 si faltan. Antes de llamar a `horizon-launcher prepare` avisa de
   que puede leer la instalación local de Minecraft 26.4.1 o descargar de Mojang el jar
   de servidor y/o archivos de Minecraft 26.4.1 si no los encuentra.
2. Crea una **instancia nueva** (por defecto `ferroloom`) fijada a
   `nightly-2026-12-25-0342a42`. **Se niega a continuar si ya existe una instancia
   con ese nombre o id**, para no tocar mundos existentes.
3. Descarga/verifica las dependencias Java y compila el bridge, el adaptador y el mod de
   ejemplo.
4. Copia el runtime Java y el mod de ejemplo a la instancia, sincroniza el contenido de
   `fabric-mods/` a `horizon-mods/` y se detiene si algún mod falla o no se puede
   generar, y guarda en `<game-dir>/ferroloom/` el classpath y los artefactos Java
   propios de la instancia.
5. Empaqueta `ferroloom.hmod`, lo instala en `horizon-native-mods/` de la instancia,
   activa `mod.ferroloom:true` en `horizon-mods.txt` y compila la versión nativa con el
   launcher. Si el mod nativo no queda activo, el script se detiene con un error claro
   en vez de arrancar la versión base sin FerroLoom.
6. Arranca Horizon con `horizon-launcher play --instance <instancia>` y las variables
   necesarias (`FERROLOOM_GAME_CLASSPATH`), salvo con `--headless` o `--no-launch`.

En la verificación de 0.2.0 para 26.4.1 se ejecutó
`./tools/install_linux.sh --instance fl-264-nolaunch --world FL264 --mods-dir ... --no-launch`
con launcher home, `HORIZON_HOME` y `XDG_*` aislados: creó la instancia nueva,
sincronizó los mods 26.4.1, compiló e instaló `native-0342a42-...` y terminó **sin
abrir la ventana**. El arranque headless con el cliente nativo se verificó aparte en
un mundo nuevo (ver «Mods probados»). Después se probó **con ventana** en una instancia
nueva `ferroloom-264` (26.4.1): puente, `/floom`, Craft Infested Blocks, New Slabs,
Stairs & Walls y `ferroloom_content` (rubí, mineral y varita).

Opciones:

```sh
./tools/install_linux.sh --instance mi-instancia --world MiMundo
./tools/install_linux.sh --instance mi-instancia --mods-dir /ruta/a/mods-fabric
./tools/install_linux.sh --instance prueba --headless
./tools/install_linux.sh --instance prueba --world MiMundo --no-launch
```

- `--instance NOMBRE`: nombre de la instancia nueva (por defecto `ferroloom`).
- `--world MUNDO`: abre o crea ese mundo al arrancar.
- `--mods-dir CARPETA`: copia los `.jar` de esa carpeta a `fabric-mods/` antes de
  sincronizar el contenido.
- `--headless`: prueba sin ventana con `horizon-client --headless` y un mundo nuevo
  (`--world` o `FerroLoomTest`); comprueba que `logs/latest.log` contiene
  `[ferroloom] bridge ready` y devuelve 0 si la instalación y el arranque funcionaron.
  El cliente headless con `--timeout-seconds` sale con código 1 y genera crash report
  por una limitación conocida (ver «Límites»).
- `--no-launch`: instala y verifica todo (incluida la compilación nativa) pero no abre
  la ventana; imprime cómo exportar `FERROLOOM_GAME_CLASSPATH` y el comando
  `horizon-launcher play` para probar después.

En la consola del juego, los comandos del mod de ejemplo son:

```text
/floom hello Ender        -> Hello, Ender!
```

Al entrar al mundo aparece `Welcome, <jugador>!`. Si instalaste
`ferroloom_content` (mod de ejemplo de contenido), `/give @s ferroloom_content:ruby 1`
y la varita `ferroloom_content:ruby_wand` también están disponibles.

## Probar con ventana en una instancia nueva

La ruta con ventana está verificada en `ferroloom-264` (26.4.1) con el puente,
`/floom`, Craft Infested Blocks, New Slabs, Stairs & Walls y `ferroloom_content`.
Para repetirla, usa otra **instancia nueva** (el script se niega a reutilizar una
existente):

```sh
cd /ruta/a/ferroloom

# Opción A: instalar y abrir la ventana directamente.
# Cambia mi-instancia-264 por un nombre de instancia que no exista ya.
# --mods-dir es opcional; si omites, se prueba solo el mod de ejemplo.
./tools/install_linux.sh --instance mi-instancia-264 --world Mundo264 \
  --mods-dir /tmp/opencode/fl-26.4.1/mods-2641

# Opción B: instalar sin abrir ventana y arrancar después.
./tools/install_linux.sh --instance mi-instancia-264 --world Mundo264 \
  --mods-dir /tmp/opencode/fl-26.4.1/mods-2641 --no-launch
# Usa la línea `export FERROLOOM_GAME_CLASSPATH=...` que imprime el script; apunta
# al classpath propio de la instancia (`<game-dir>/ferroloom/game-classpath.txt`).
horizon-launcher play --instance mi-instancia-264 --world Mundo264
```

`/tmp/opencode/fl-26.4.1/mods-2641` contiene los dos jars 26.4.1 probados (Craft
Infested Blocks y New Slabs); si no está en tu máquina, pasa tu propia carpeta con
`--mods-dir` o instala un mundo con solo los ejemplos del repo. Para añadir
`ferroloom_content`, compila el mod de ejemplo con `python3 tools/build_content_mod.py`,
copia `examples/content-mod/build/ferroloom-content.jar` a `fabric-mods/` de la
instancia y ejecuta
`python3 tools/sync_content_mods.py --instance-dir <game-dir>` antes de abrirla (el
script de instalación no lo copia por defecto). En el mundo nuevo, comprueba en la
consola del juego:

```text
/floom hello Ender
/recipe give @s craft_infested_blocks:infested_stone   (si está instalado Craft Infested Blocks)
/give @s newwalls:calcite_slab 1                       (si está instalado New Slabs, Stairs & Walls)
```

## Añadir mods Fabric

Copia los jars a `<game-dir>/fabric-mods/` de la instancia (o pásalos con
`--mods-dir` al crear la instancia). El directorio de juego se ve con:

```sh
horizon-launcher instance list
```

Antes de abrir el juego, analiza el jar si quieres ver su compatibilidad estática
(sin ejecutar código del mod) y sincroniza su contenido:

```sh
python3 tools/analyze_mod.py /ruta/al/mod.jar
python3 tools/sync_content_mods.py --instance-dir <game-dir>
export FERROLOOM_GAME_CLASSPATH="$(cat <game-dir>/ferroloom/game-classpath.txt)"
horizon-launcher play --instance <instancia>
```

El classpath de la instancia lo crea `tools/install_linux.sh` al instalar. En un clone
de desarrollo manual puedes usar `build/real-api-mod/game-classpath.txt`, pero para
una instancia ya instalada es mejor el archivo propio de la instancia porque no cambia
si reconstruyes el checkout compartido.

`analyze_mod.py` devuelve `compatible`, `parcial` o `no compatible` con sus motivos
(códigos de salida 0, 1 y 2; 3 si el jar no se puede leer). Es un veredicto estático:
no garantiza que `onInitialize` termine bien en ejecución.

La sincronización genera, valida, instala en `horizon-mods/` y activa en `horizon-mods.txt`
solo lo que FerroLoom ha generado, conservando la versión anterior si un mod falla y
retirando solo lo gestionado cuando quitas el jar. Si un paquete generado con reglas
anteriores falla al regenerarse, conserva el archivo en disco para diagnóstico pero lo
desactiva y avisa; el instalador se detiene ante cualquier mod fallido. Los mods sin
contenido Horizon se marcan como `skipped`; los que solo añaden comandos/eventos Java se
ejecutan en el bridge. Lo que no se pueda representar se rechaza con un aviso en vez de
instalar un paquete parcial. Si actualizas desde 0.1.0, la sincronización detecta los
paquetes generados con reglas anteriores (`GENERATION_VERSION = 4`) y los regenera.

## Mods probados con 0.2.0 (Minecraft 26.4.1)

Resultados registrados en [`PLAN.md`](PLAN.md) (secciones 25–32, 35 y 36). Los jars de
terceros **no** están en este repositorio ni se redistribuyen.

- **Probados con ventana en 26.4.1** en la instancia nueva `ferroloom-264`: puente,
  `/floom`, Craft Infested Blocks, New Slabs, Stairs & Walls y `ferroloom_content`
  (rubí, mineral y varita). Es una prueba manual de esas funciones; la matriz completa
  de variantes y los chequeos automáticos se hicieron en headless.
- **Probados en headless con 26.4.1** en instancias temporales aisladas: Craft Infested
  Blocks `1.0.0` (versión Modrinth `1.0.0+mod`) y New Slabs, Stairs & Walls `2.0.23`
  (versión Modrinth `2.0.23+fabric-26.4`), las dos publicaciones que declaran 26.4.1,
  además de `ferroloom-example`, `ferroloom_content` y la actualización de un mundo
  temporal creado en 26.3 con bloques colocados.
- **Sin versión para 26.4.1** (mods de versiones anteriores, no probados en 26.4.1):
  Compressed Blocks (`1.0.4` solo está etiquetada para 26.4; además su jar declara
  `version: unspecified` y el generador lo rechaza), Unobtainable Blocks
  `1.4.0+mc26.3`, Stacked Blocks `26.09.15-26.3-fabric`, Simple Playtime Command
  `1.1.0+mc26.3` y MoreBricks `2.0.0+26.3`. Sus resultados de 26.3 (secciones 25–32
  de `PLAN.md`) son históricos y no se presentan como soporte de 26.4.1.
- **Histórico 26.3** (no repetido en 26.4.1): los mods de contenido de 0.1.0
  (Compressed Blocks 1.0.3, Craft Infested Blocks 1.0.0, Unobtainable Blocks
  1.4.0+mc26.3, Stacked Blocks 26.09.15-26.3-fabric) y Simple Playtime Command
  1.1.0+mc26.3; New Slabs 2.0.23 y MoreBricks 2.0.0+26.3 se probaron en headless con
  26.3.

| Mod | Versión con 26.4.1 | Licencia | Analizador 0.2.0 | Resultado real en 26.4.1 |
|---|---|---|---|---|
| Craft Infested Blocks | `1.0.0` (Modrinth `1.0.0+mod`; también declara 26.4.1) | MIT | `compatible` | **Funciona con ventana** en `ferroloom-264`; en headless: 7 recetas y 7 advancements, `/recipe give @s craft_infested_blocks:infested_stone` desbloquea la receta; también en el mundo actualizado desde 26.3 |
| New Slabs, Stairs & Walls | `2.0.23` (Modrinth `2.0.23+fabric-26.4`) | MIT | `parcial` (entrypoints client/server no ejecutados; 0 bloqueos de contenido) | **Funciona con ventana** en `ferroloom-264`; en headless: 66 bloques, 275 recetas/advancements y 66 loot tables generados, y se probaron calcite slab, stairs, wall y cracked nether brick fence/gate con colocación, `[/execute if block]`, rotura y drop correctos. Las 66 variantes y 13 losas dobles completas solo se probaron en 26.3; en 26.4.1 la fixture de variantes (`test_block_variants.py`) verifica en headless losa simple (1 drop) y losa doble (2 drops) |
| Mods de ejemplo (`ferroloom-example`, `ferroloom_content`) | fuente del repo | GPL-3.0-only | — | **Con ventana** en `ferroloom-264`: `/floom` y `ferroloom_content` (rubí, mineral y varita). En headless: entrypoints, `Welcome, <jugador>!`, `/floom hello Ender` → `Hello, Ender!`, `ferroloom_content` generado y mundo 26.3→26.4.1 con `ruby_ore` colocado que sigue abriendo y conserva los bloques |
| Compressed Blocks | Sin versión 26.4.1 (`1.0.4` solo 26.4) | CC0-1.0 | — | No probado en juego 26.4.1; `1.0.4` rechazado por `version: unspecified` en el manifiesto generado |
| Unobtainable Blocks | Sin versión 26.4.1 | MIT | — | Última `1.4.0+mc26.3`; resultados 26.3 históricos |
| Stacked Blocks | Sin versión 26.4.1 | MIT | — | Última `26.09.15-26.3-fabric`; resultados 26.3 históricos |
| Simple Playtime Command | Sin versión 26.4.1 | MIT | — | Última `1.1.0+mc26.3`; resultados 26.3 históricos |
| MoreBricks | Sin versión 26.4.1 | MIT | — | Última `2.0.0+26.3`; resultados 26.3 históricos |

## Versión 0.2: alcance y límites

La versión 0.2 es un puente de contenido deliberadamente acotado para mods Fabric de
Minecraft 26.4.1 dentro de Horizon (`0342a42`, Fabric Loader 0.20.1, Fabric API
0.170.1+26.4.1). El scope público de 0.2 es:

### Incluido

- **Ítems**: ítems simples registrados en `BuiltInRegistries.ITEM` con la clase base
  `net.minecraft.world.item.Item` (sin subclase propia salvo sobrescribir
  `use(Level, Player, InteractionHand)`), con `max_stack_size` y `rarity` observados.
  Se copian sus recursos propios (`assets/<ns>/items`, modelos, texturas, `lang`) y su
  receta. Los `BlockItem` de bloques sencillos del propio mod se generan junto al
  bloque; los `BlockItem` sin subclase de bloques vanilla se declaran con su bloque
  (`block`) y lo colocan. Se admiten subclases neutras de `BlockItem`. Los eventos
  `CreativeModeTabEvents` se observan para validar referencias y los ítems se colocan
  en una pestaña creativa propia del mod; las pestañas propias registradas en
  `BuiltInRegistries.CREATIVE_MODE_TAB` se capturan con título, icono y elementos. No
  se editan pestañas vanilla.
- **Bloques sencillos**: `net.minecraft.world.level.block.Block` directo, sin
  subclase con comportamiento, sin block entity, sin propiedades de estado y con
  `BlockItem` normal del mismo id. Se extraen dureza, resistencia a explosiones,
  herramienta requerida, luz, fricción, color de mapa, sonido (conjunto de sonido
  `BlockSoundSet` de 26.4.1 mapeado a un bloque vanilla con el mismo conjunto; si no hay
  bloque vanilla equivalente o el bloque usa `noSound`, se omite con aviso explícito,
  sin sustituir el sonido en silencio), reacción a pistones, oclusión,
  reemplazabilidad, ignición por lava y ticks aleatorios. Los recursos (`blockstates`,
  modelos, texturas, `lang`, loot table y tags) deben venir en el jar.
- **Variantes de bloque vanilla**: `DoorBlock` (plantilla vanilla de puerta elegida por
  su `BlockSetType`, p. ej. `DEFAULT_WOOD` → `minecraft:oak_door`; si no hay puerta
  vanilla equivalente se omite con aviso), `FenceBlock` (`minecraft:oak_fence`),
  `FenceGateBlock` (`minecraft:<WoodType>_fence_gate`), `StairBlock` (escalera vanilla
  del mismo bloque base o `minecraft:oak_stairs`), `SlabBlock` (`minecraft:oak_slab`)
  y `WallBlock` (`minecraft:cobblestone_wall`). Se admiten subclases neutras de esas
  plantillas solo si no declaran métodos ni interfaces propias. `forceSolidOn` se
  acepta solo si la plantilla vanilla elegida ya lo activa en el pin `0342a42`
  (muros, vallas, puertas de valla y `minecraft:oak_fence`); `forceSolidOff` y
  `forceSolidOn` sin coincidencia se rechazan.
- **Loot tables**: se normalizan las formas legacy antes de copiarlas
  (`condition` → `type`, `functions` → `modifier`, `function` → `type`,
  `minecraft:block_state_property` → `minecraft:match_block` con `blocks`/`state`,
  `match_tool`/silk touch y modificadores con nombre resueltos desde los
  `item_modifier` copiados). Cualquier condición, función o tipo de entrada que
  Horizon no evalúe se rechaza con un error explícito en generador y analizador:
  nunca se instala un bloque cuyos drops puedan perderse o cambiar en silencio.
- **Recetas**: recetas de data pack vanilla (`minecraft:*`, por ejemplo
  `minecraft:crafting_shaped`/`shapeless`) en el namespace del mod. Se copian
  `assets/<ns>/**` y `data/<ns>/**` de los namespaces propios, tags de
  `data/minecraft/tags/**` y `data/c/tags/**`. Se validan JSON y referencias a
  contenido omitido antes de empaquetar; una referencia rota rechaza el paquete.
- **Comandos**: callback `CommandRegistrationCallback` de Fabric API/Brigadier en el
  entrypoint `main`, y la API propia `FerroLoomCommands` (`/floom ...`). Las raíces
  registradas se anuncian a Horizon y se ejecutan desde el juego. En 0.2, los comandos
  Fabric reciben un **contexto de jugador limitado**: nivel de permiso efectivo de la
  fuente (para `requires()`), UUID y nombre del jugador efectivo, su nivel de permiso
  propio y la estadística `minecraft:play_time` en ticks cuando el host puede
  proporcionarla (si no, se omite `playTimeTicks` y leerla da `UNSUPPORTED_CONTEXT`).
  Con `execute as` la fuente y el jugador efectivo se distinguen correctamente. Sin
  jugador (consola) el comando recibe el error estándar de jugador ausente; nunca se
  inventa un `ServerPlayer`.
  `/floom` conserva su comprobación de jugador y su petición sin contexto.
- **Comportamiento `Item.use` limitado (experimental)**: para ítems anunciados por el
  puente se ejecuta su `Item.use` Java real y se traducen solo las acciones diferidas
  ya soportadas (dar/quitar ítems, colocar un bloque y cooldown) y los mensajes al
  jugador que hizo clic. Cualquier lectura real de jugador/mundo no modelada devuelve
  `UNSUPPORTED_CONTEXT`; no hay otros hooks de comportamiento.
- **Fabric API parcial**: `fabric-api` se satisface y se exponen
  `fabric-resource-loader-v0` (3.3.37) y `v1` (3.1.9) cargando los assets/data
  representables del jar; el runtime fija Fabric API `0.170.1+26.4.1`.
- **Sincronización y análisis previo**: `tools/sync_content_mods.py` y
  `tools/analyze_mod.py` descritos arriba; la versión de manifiesto se normaliza a
  semver (por ejemplo `26.09.15-26.4-fabric` → `26.9.15-26.4-fabric`). El analizador
  tolera en `fabric.mod.json` los saltos de línea literales que acepta Fabric Loader,
  reconoce el subconjunto de contexto de comandos y las variantes de bloque, y valida
  las loot tables legacy con las mismas reglas que el generador.

### Límites claros (fuera de 0.2)

- **Solo entrypoint `main`** (`net.fabricmc.api.ModInitializer`). No se ejecutan
  `client`/`server`/`preLaunch`, entrypoints con language adapters (Kotlin, etc.) ni
  Mod Menu/datagen. Un mod con `client`/`server` queda como `parcial` en el análisis;
  sin `main` o con `preLaunch` no es compatible.
- **Sin Mixin/MixinExtras y sin transformación general de clases**. Se aplican solo
  access wideners/class tweakers de *acceso* de Fabric API y de los mods usando Fabric
  Loader, sin modificar el jar de Minecraft en disco. Directivas como
  `inject-interface`, `extend-enum` o `mixin` no se aplican y el análisis las marca
  como bloqueo.
- **Fabric API incompleta**: solo se modelan los eventos/APIs usados por el puente
  (`CommandRegistrationCallback` con el contexto limitado descrito,
  `CreativeModeTabEvents`, registro de ítems/bloques/pestañas propias,
  `FerroLoomCommands` y `fabric-resource-loader-v0`/`v1`). El resto de submódulos de
  Fabric API no se exponen como ids separados: un `depends` de, por ejemplo,
  `fabric-networking-api-v1` falla en la resolución y el análisis lo marca como
  `no compatible`. Los reload listeners de resource loader no se ejecutan fuera de
  Minecraft (el análisis lo marca como `parcial`).
- **Sin clases propias de bloque/ítem con comportamiento ni contenido no
  representable**: subclases de `Item` con otro comportamiento (salvo `use`), subclases
  de `Block` o de plantillas de bloque con métodos o interfaces propias, `BlockItem`
  con subclase con comportamiento, bloques con estados
  propios o block entities, entidades, menús/pantallas, pociones/efectos, fluidos,
  tipos/serializers de receta propios, networking, generación de mundo/dimensiones y
  renderizado cliente no se portan. El generador rechaza cualquier registro no
  representable o contenido omitido en vez de instalar un paquete parcial. Las
  propiedades de `Item.Properties` distintas de `max_stack_size`/`rarity`/descripción
  de bloque (comida, componentes, durabilidad, herramientas, etc.) no se conservan.
  Mods como Macaw's Doors o Macaw's Fences and Walls quedan fuera por sus clases de
  bloque propias (persianas, puertas dobles, vallas con daño, etc.) y BetterEnd/
  BetterNether por Mixin, dependencias y assets no permisivos.
- **Recursos limitados a namespaces propios**: se ignoran `assets/minecraft/**` y
  `data/minecraft/**` fuera de `tags/**`; los namespaces e ids deben cumplir
  `[a-z0-9_]{1,64}`. El namespace `c` solo se acepta en `data/c/tags/**` (no se declara
  en el manifiesto). Tampoco se cargan jars anidados ni librerías nativas.
- **Contexto de comandos limitado**: solo identidad (UUID/nombre), niveles de permiso
  vanilla de la fuente y del jugador, y la estadística `minecraft:play_time` cuando
  está disponible. No se modelan mundo, servidor, inventario, posición, dimensión,
  otras estadísticas, recetas, advancements, datos persistentes ni efectos laterales de
  comandos; los accesos no modelados fallan con `UNSUPPORTED_CONTEXT` (o el error
  estándar del mod si no hay jugador) sin tumbar el bridge ni inventar valores. Los
  handles de jugador/estadísticas retenidos tras terminar la invocación también fallan con
  `UNSUPPORTED_CONTEXT`. Los nodos de permiso tipados propios de Horizon no se pueden
  representar en Java (`PermissionSet` solo cubre los niveles de permiso vanilla).
- **Sin servidor dedicado**: 0.2 es lado cliente sobre el servidor integrado.
- **Sin sandbox de seguridad**: la JVM del bridge es un proceso local normal con acceso
  a ficheros y red, y los mods Fabric se ejecutan dentro de ella con los mismos
  permisos.
- **Logs y cliente headless**: los logs se acumulan en un buffer acotado (1024 líneas /
  256 KiB) y se vuelcan a `latest.log` cuando existe un `ServerHost` (apertura de
  mundo). El cliente headless con `--timeout-seconds` no cierra limpiamente (genera
  crash report y sale con código 1); la apertura del mundo y el volcado de logs sí
  funcionan. Las pruebas de mods de 0.2.0 con `--headless` usaron el arnés de comandos
  del cliente sin ventana; no se observó renderizado visual.
- **Distribución**: el `.hmod` solo contiene el mod nativo Rust y no va firmado; el
  runtime Java y los mods Fabric se instalan aparte en el directorio de juego. Los
  `.hmod` y árboles generados van a `build/`, `target/` o a la instancia y no se
  versionan.

## Solución de problemas

- **Ver el log**: para una instancia propia abre `<game-dir>/logs/latest.log` (el
  `home` de la instancia sale en `horizon-launcher instance list --json`). Deben
  aparecer líneas `[ferroloom]` como `mod discovered`, `entrypoint ok` y `bridge ready`.
  `horizon-launcher logs --lines 100` solo lee el log de la instancia por defecto
  (`~/.local/share/horizon`) y no acepta `--instance`; para una instancia propia lee su
  fichero directamente (o `horizon-launcher logs --launcher --lines 100` para el log
  del launcher).
- **Java**: si el bridge no encuentra Java, define `FERROLOOM_JAVA=/ruta/a/java`.
- **Rutas de mods/runtime**: para desarrollo se pueden sobrescribir
  `FERROLOOM_BRIDGE_DIR`, `FERROLOOM_FABRIC_MODS` y `FERROLOOM_JAVA`; en uso normal no
  hace falta.
- **Minecraft local**: si el adaptador no encuentra Minecraft 26.4.1, revisa las
  variables `FERROLOOM_MINECRAFT_*` indicadas en «Requisitos».
- **Copia tus mundos antes de actualizar**: 0.2.0 es para Minecraft 26.4.1 y ya no para
  26.3. Un mundo temporal creado en 26.3 abrió conservando bloques colocados, pero haz
  una copia de seguridad de la instancia o de `saves/` antes de abrir tus mundos reales.
- **Actualizar desde 0.1.0 (26.3) o una build previa de 0.2.0 para 26.3**: copia el
  runtime nuevo (`tools/install_dev.py`), vuelve a compilar/instalar el mod nativo y
  ejecuta `tools/sync_content_mods.py`; con `GENERATION_VERSION = 4` los paquetes
  generados con reglas anteriores se regeneran y el mundo existente debe seguir abriendo
  (probado con un mundo 26.3 que conserva `ferroloom_content:ruby_ore` y
  `newwalls:calcite_slab`). Repasa también qué mods de antes no tienen versión 26.4.1
  en «Mods probados».

## Desarrollo, pruebas y licencia

Instrucciones de compilación, ejecución de la suite de tests, instalación manual,
verificación headless y estructura del repositorio: [`docs/development.md`](docs/development.md).
Novedades por versión: [`CHANGELOG.md`](CHANGELOG.md). Arquitectura, decisiones y
verificaciones detalladas: [`PLAN.md`](PLAN.md) y [`docs/`](docs/).

FerroLoom se distribuye bajo **GPL-3.0-only**: ver [`LICENSE`](LICENSE). Incluye el
permiso adicional de la sección 7 de GNU GPLv3 para enlazar o combinar FerroLoom con
Minecraft: Java Edition (al final de [`LICENSE`](LICENSE)); ese permiso no concede
derechos sobre Minecraft y no obliga a incluir el código fuente de Minecraft en una
forma no fuente de la combinación. Las dependencias de terceros, sus licencias y la
comprobación de compatibilidad están en [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md)
y [`LICENSES/`](LICENSES/).
