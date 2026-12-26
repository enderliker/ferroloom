# Novedades de FerroLoom

Todos los cambios relevantes de FerroLoom se registran en este archivo.

## [0.2.0] - 2026-12-26

FerroLoom 0.2.0 es la versión para **Minecraft 26.4.1** con Horizon `0342a42`
(`nightly-2026-12-25-0342a42`, commit
`0342a42bd8279d6d5ba4b06ef6f3271b797f5667`). El mod nativo, el bridge, el análisis y
el generador están fijados a 26.4.1; **0.2.0 ya no soporta Minecraft 26.3**.

### Añadido

- **Contexto de jugador en comandos Fabric** (protocolo NDJSON v6): las peticiones
  `command_request` incluyen el nivel de permiso efectivo de la fuente y, si hay un
  jugador efectivo, su UUID, nombre y nivel de permiso propio; además incluyen
  `minecraft:play_time` en ticks solo cuando el host puede proporcionarla (si no,
  omiten `playTimeTicks` y los comandos que lean esa estadística reciben
  `UNSUPPORTED_CONTEXT`). El bridge construye un `CommandSourceStack` con
  `PermissionSet` real y un `ContextPlayer`/`ContextStatsCounter` mínimos; el
  analizador reconoce este subconjunto.
- **Plantillas de bloques variantes vanilla**: `DoorBlock`, `FenceBlock`,
  `FenceGateBlock`, `StairBlock`, `SlabBlock` y `WallBlock` se generan usando la
  plantilla vanilla equivalente (`BlockSetType`/`WoodType` cuando aplica), con
  subclases neutras de plantilla y `BlockItem` admitidas. `Item` propio solo admite
  sobrescribir `use(Level, Player, InteractionHand)`.
- **`forceSolidOn` heredado de la plantilla**: se acepta cuando la plantilla vanilla
  elegida ya activa esa propiedad en el pin `0342a42` (muros, vallas, puertas de valla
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

- **Minecraft 26.4.1 con Horizon `0342a42`**: `horizon-mod.toml`, SDK de Cargo,
  `tools/install_linux.sh`, CI y release actualizados a
  `nightly-2026-12-25-0342a42`; Fabric API fijada a `0.170.1+26.4.1` (SHA-256
  `f12968c58ba86ada3840f3cab59db7e695974498b7aa85f7b8c759201a1f977b`); Fabric Loader
  sigue en `0.20.1` y Java en 25.
- **Adaptador de APIs reales**: sonidos de bloque mediante `BlockSoundSet`/
  `BlockSoundSets` (mismo conjunto del bloque vanilla, nunca se sustituye el sonido en
  silencio; `noSound` o conjuntos no representables se omiten con aviso), plantilla de
  puerta por identidad de `BlockSetType`, constructor de 8 argumentos de `ServerLevel`
  en `JavaItemContext` y fallback explícito para el registro data-driven
  `DISPENSE_BEHAVIOR`.
- **Generador y sincronización**: `GENERATION_VERSION = 4` regenera los `.hmod`
  anteriores; el analizador acepta `BlockItemId` y admite los objetivos 26.4.1; el
  generador rechaza bloques con `noSound` sin inventar un sonido.
- **Instalador (`tools/install_linux.sh`)**: pin `0342a42`/26.4.1, prefijo nativo
  `native-0342a42-*`, aviso previo a `horizon-launcher prepare` indicando que puede
  descargar de Mojang recursos de Minecraft 26.4.1, y nueva opción `--no-launch` para
  instalar y verificar sin abrir ventana imprimiendo cómo exportar
  `FERROLOOM_GAME_CLASSPATH` (desde un classpath y unos artefactos propios de la
  instancia) y el comando `horizon-launcher play`.
- **Versión 0.2.0** en `horizon-mod.toml`, `Cargo.toml`/`Cargo.lock`,
  `BRIDGE_VERSION`, script de instalación y documentación.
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
- README, `PLAN.md`, `docs/development.md` y `THIRD_PARTY_NOTICES.md` actualizados
  para 26.4.1, con los resultados de pruebas con ventana y headless separados.

### Corregido

- `tools/install_linux.sh` comprueba `.installed` directamente en lugar de barrer todas
  las versiones instaladas con `versions --installed`, evitando fallos y descargas
  inesperadas durante la instalación.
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
  `Retry-After` hasta el tope de espera de 60 s por intento.
- `tools/sync_content_mods.py` convierte los fallos de preparación del generador
  (por ejemplo, falta de la metadata local de Minecraft 26.4.1) en errores de ese mod
  en vez de un `SystemExit` global: un paquete obsoleto se desactiva sin borrarse y
  una sincronización posterior puede regenerarlo y reactivarlo. La nueva opción
  `--fail-on-error` devuelve código 1 tras procesar todos los mods si alguno falló.
- `tools/install_linux.sh` usa `--fail-on-error` al sincronizar contenido, de modo que
  un fallo de sincronización aborta la instalación en vez de imprimir un comando de
  juego como si estuviera completa.
- `tools/install_linux.sh` guarda el classpath de juego y los artefactos de
  `build/real-api-mod/` (adaptador y módulos de Fabric API) dentro de
  `<game-dir>/ferroloom/` y `--no-launch` imprime la ruta propia de la instancia, de
  modo que un rebuild posterior del checkout compartido no altera el arranque
  diferido.

### Pruebas

- Suite completa: 18 scripts `tools/test_*.py` con clases/recursos de 26.4.1, 47 tests
  Rust, `cargo fmt`, `clippy`, `cargo horizon-mod check/build/check <hmod>` con
  `cargo-horizon-mod` del pin `0342a42`.
- Juego headless 26.4.1 en instancia temporal nueva: bridge, `/floom hello`, recetas de
  Craft Infested Blocks y 5 bloques variantes de New Slabs (colocación, rotura, drop);
  la fixture de variantes verifica losa simple y doble. Mundo temporal creado en 26.3
  actualizado sin perder bloques colocados.
- **Con ventana en 26.4.1** en la instancia nueva `ferroloom-264`: puente, `/floom`,
  Craft Infested Blocks, New Slabs, Stairs & Walls y `ferroloom_content` (rubí,
  mineral y varita).
- Instalador probado en entorno aislado con `--no-launch` y aviso de descarga de
  Minecraft verificado antes de `prepare`. La rama `--headless` del instalador no se
  ejecutó en esta ronda; la verificación headless se hizo con el cliente nativo
  directo y la fixture de variantes.

### Notas de compatibilidad y actualización

- Los bridges v2–v5 siguen recibiendo `command_request` sin contexto; el bridge 0.2.0
  anuncia protocolo 6.
- **Copia tus mundos antes de actualizar.** Un mundo temporal creado en 26.3 abrió con
  0.2.0/26.4.1 conservando bloques colocados (`ferroloom_content:ruby_ore`,
  `newwalls:calcite_slab` y `minecraft:oak_planks`), pero los mundos reales pueden
  tener contenido o mods no probados: haz una copia de seguridad de la instancia o de
  `saves/` antes de abrirla con 0.2.0. Los paquetes `.hmod` generados con reglas
  anteriores se regeneran (`GENERATION_VERSION = 4`). Si alguno falla al regenerarse,
  el sincronizador desactiva su línea de `horizon-mods.txt`, conserva el `.hmod`
  anterior en disco y sigue con los demás mods (el comando manual termina con código
  0 y muestra un aviso): revisa el aviso y resuelve los paquetes fallidos antes de
  abrir un mundo que dependa de ellos.
- **Mods de versiones anteriores sin versión compatible con 26.4.1** (no probados en
  juego 26.4.1): Compressed Blocks (`1.0.4` solo declara 26.4 y el generador lo
  rechaza por `version: "unspecified"`; `1.0.3` es de 26.3), Unobtainable Blocks
  `1.4.0+mc26.3`, Stacked Blocks `26.09.15-26.3-fabric`, Simple Playtime Command
  `1.1.0+mc26.3` y MoreBricks `2.0.0+26.3`. Log Cleaner tampoco declara 26.4.1 y no
  se reprobó.
- Solo se probaron con 26.4.1 Craft Infested Blocks `1.0.0` (Modrinth `1.0.0+mod`) y
  New Slabs, Stairs & Walls `2.0.23` (Modrinth `2.0.23+fabric-26.4`), además de los
  ejemplos del repo (`ferroloom-example` y `ferroloom_content`). Los resultados de
  26.3 de los mods anteriores quedan en `PLAN.md` como históricos.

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
