# Novedades de FerroLoom

Todos los cambios relevantes de FerroLoom se registran en este archivo.

## [Unreleased]

### Cambiado

- **Minecraft 26.4.1 con Horizon `0342a42`** (`nightly-2026-12-25-0342a42`, commit
  `0342a42bd8279d6d5ba4b06ef6f3271b797f5667`): `horizon-mod.toml`, SDK de Cargo y
  workflows actualizados; Fabric API fijada a `0.170.1+26.4.1` (SHA-256
  `f12968c58ba86ada3840f3cab59db7e695974498b7aa85f7b8c759201a1f977b`); Fabric Loader
  sigue en `0.20.1` y Java en 25.
- **Adaptador de APIs reales**: sonidos de bloque mediante `BlockSoundSet`/
  `BlockSoundSets` (mismo conjunto del bloque vanilla, nunca se sustituye el sonido en
  silencio; `noSound` o conjuntos no representables se omiten con aviso), plantilla de
  puerta por identidad de `BlockSetType`, constructor de 8 argumentos de `ServerLevel`
  en `JavaItemContext` y fallback explícito para el registro data-driven
  `DISPENSE_BEHAVIOR`.
- **Generador y sincronización**: `GENERATION_VERSION = 4` regenera los `.hmod`
  anteriores; el analizador acepta `BlockItemId` y el generador rechaza bloques con
  `noSound` sin inventar un sonido; la fixture de variantes cubre losa simple/doble en
  mundo headless 26.4.1.
- **Instalador (`tools/install_linux.sh`)**: pin `0342a42`/26.4.1, prefijo nativo
  `native-0342a42-*`, aviso previo a `horizon-launcher prepare` indicando que puede
  descargar de Mojang recursos de Minecraft 26.4.1, y nueva opción `--no-launch` para
  instalar y verificar sin abrir ventana imprimiendo el comando de arranque con
  `FERROLOOM_GAME_CLASSPATH`.

### Corregido

- `tools/install_linux.sh` comprueba `.installed` directamente en lugar de barrer todas
  las versiones instaladas con `versions --installed`, evitando fallos durante la
  instalación (commit aparte `547fc89`).

### Pruebas

- Suiten completa: 16 scripts `tools/test_*.py` con clases/recursos de 26.4.1, 47 tests
  Rust, `cargo fmt`, `clippy`, `cargo horizon-mod check/build/check <hmod>` con
  `cargo-horizon-mod` del pin `0342a42`.
- Juego headless 26.4.1 en instancia temporal nueva: bridge, `/floom hello`, recetas de
  Craft Infested Blocks y 5 bloques variantes de New Slabs (colocación, rotura, drop);
  mundo temporal creado en 26.3 actualizado sin perder bloques colocados.
- Instalador probado en entorno aislado con `--no-launch` y aviso de descarga de
  Minecraft verificado antes de `prepare`. **No se ejecutó la ruta con ventana ni la
  rama `--headless` del instalador.** Resultados y comandos para probar con ventana en
  `PLAN.md` §36 y `README.md`.

### Notas de compatibilidad

- La versión pública sigue siendo `0.2.0`; no se creó release, etiqueta ni push.
- Mods probados con versión 26.4.1: Craft Infested Blocks `1.0.0` (Modrinth
  `1.0.0+mod`) y New Slabs, Stairs & Walls `2.0.23` (Modrinth `2.0.23+fabric-26.4`).
  Compressed Blocks (`1.0.4` solo 26.4 y rechazado
  por `version: unspecified`), Unobtainable Blocks, Stacked Blocks, Simple Playtime
  Command y MoreBricks no tienen versión 26.4.1 y no se probaron en 26.4.1.

## [0.2.0] - 2026-12-26

Versión sin funciones nuevas respecto a `master` en el momento de la release: recoge
el contexto de jugador en comandos y las variantes de bloque vanilla ya integrados en
0.2, actualiza la documentación y prepara los manifiestos.

### Añadido

- **Contexto de jugador en comandos Fabric** (protocolo NDJSON v6): las peticiones
  `command_request` incluyen el nivel de permiso efectivo de la fuente y, si hay un
  jugador efectivo, su UUID, nombre, nivel de permiso propio y `minecraft:play_time`
  en ticks. El bridge construye un `CommandSourceStack` con `PermissionSet` real y un
  `ContextPlayer`/`ContextStatsCounter` mínimos; el analizador reconoce este
  subconjunto y Simple Playtime Command 1.1.0+mc26.3 pasa a `compatible`.
- **Plantillas de bloques variantes vanilla**: `DoorBlock`, `FenceBlock`,
  `FenceGateBlock`, `StairBlock`, `SlabBlock` y `WallBlock` se generan usando la
  plantilla vanilla equivalente (`BlockSetType`/`WoodType` cuando aplica), con
  subclases neutras de plantilla y `BlockItem` admitidas. `Item` propio solo admite
  sobrescribir `use(Level, Player, InteractionHand)`.
- **`forceSolidOn` heredado de la plantilla**: se acepta cuando la plantilla vanilla
  elegida ya activa esa propiedad en el pin `c666da0` (muros, vallas, puertas de valla
  y `minecraft:oak_fence`); `forceSolidOff` y los casos sin coincidencia se rechazan.
- **Normalización de loot tables legacy** antes de instalar: `condition` → `type`,
  `functions` → `modifier`, `function` → `type`, `block_state_property` →
  `minecraft:match_block` con `blocks`/`state`, `match_tool`/silk touch y referencias
  con nombre resueltas desde `item_modifier`. Las condiciones, funciones o entradas no
  soportadas se rechazan con un error explícito en generador y analizador en vez de
  perder drops en silencio.
- Pruebas nuevas para contexto de comandos, variantes de bloque, loot tables legacy,
  `forceSolidOn`, descarga de librerías JVM con reintentos/backoff y análisis estático.

### Cambiado

- **Versión 0.2.0** en `horizon-mod.toml`, `Cargo.toml`/`Cargo.lock`,
  `BRIDGE_VERSION`, script de instalación y documentación.
- `tools/sync_content_mods.py` usa `GENERATION_VERSION = 3`: los paquetes generados
  con reglas anteriores se regeneran antes de confiar en ellos; un reemplazo fallido
  conserva el paquete, estado y línea de activación anteriores.
- El análisis de `fabric.mod.json` tolera los saltos de línea literales que acepta
  Fabric Loader (`tools/fabric_json.py`), sin relajar la validación de recursos.
- El analizador deja de marcar como bloqueos falsos positivos confirmados
  (`PushReaction`, `RecipeType`, `Abilities`, `Ingredient`, clases vanilla de
  plantilla/estados y entidades usadas solo en firmas) y rechaza subclases de
  bloque/ítem con métodos sobrescritos no representables.
- El namespace de convención `c` solo se copia en `data/c/tags/**`; no se declara en
  el manifiesto Horizon y el resto de recursos/contenido en `c` se rechaza.
- La búsqueda de plantilla de escalera usa solo bloques vanilla y las pestañas
  creativas resuelven `Block.asItem()` para los `BlockItem` registrados.
- README actualizado para 0.2: mods probados separando lo comprobado con ventana de lo
  comprobado sin ventana, alcance y límites; `docs/development.md` y
  `THIRD_PARTY_NOTICES.md` puestos al día.

### Corregido

- `tools/install_linux.sh` instala `ferroloom.hmod` en `horizon-native-mods/` de la
  instancia, activa `mod.ferroloom:true` en `horizon-mods.txt` y compila la versión
  nativa con `horizon-launcher native-build --instance`, de modo que
  `horizon-launcher play` elige la versión nativa con FerroLoom en vez de volver a la
  versión base sin el mod. El script comprueba que el mod nativo ha quedado activo y
  falla con un mensaje claro si no es así.
- Documentación: el README ya no usa `horizon-launcher logs --instance` (esa opción
  no existe); indica leer `<game-dir>/logs/latest.log` para una instancia propia.
- `ContextPlayer.getId()` y los handles de jugador/estadísticas retenidos tras la
  invocación fallan con `UNSUPPORTED_CONTEXT` en vez de leer datos de otra petición.
- Las respuestas de comandos concurrentes se reutilizan por id en
  `tools/test_command_context.py` sin perder respuestas fuera de orden.
- El descargador de librerías JVM reintenta fallos transitorios 429/5xx respetando
  `Retry-After`.

### Notas de compatibilidad

- Los bridges v2–v5 siguen recibiendo `command_request` sin contexto; el bridge 0.2.0
  anuncia protocolo 6.
- Se mantiene el pin de Horizon `nightly-2026-12-20-c666da0` (Minecraft 26.3, commit
  `c666da0`), Fabric Loader 0.20.1 y Fabric API 0.170.0+26.3.

## [0.1.0] - 2026-12-24

Primera versión empaquetada. Incluye el mod nativo Rust que supervisa una JVM separada,
el bridge Java con Fabric Loader 0.20.1 sin Knot ni Mixin, el mod Fabric de ejemplo,
análisis estático (`tools/analyze_mod.py`), generación y sincronización de contenido
Horizon (`tools/sync_content_mods.py`), API Java de comandos y eventos, ejecución
limitada de `Item.use`, access wideners de acceso, ítems, bloques sencillos, recetas,
comandos sin contexto real, sonidos de bloque de 26.3, pestañas creativas propias,
`fabric-resource-loader-v0`/`v1`, script de instalación Linux, licencia GPL-3.0-only y
workflows de CI/release en borrador.

[0.2.0]: https://github.com/enderliker/ferroloom/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/enderliker/ferroloom/releases/tag/v0.1.0
