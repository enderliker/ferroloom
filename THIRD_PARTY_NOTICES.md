# Avisos de terceros de FerroLoom

FerroLoom se distribuye bajo la licencia **GPL-3.0-only** (ver [`LICENSE`](LICENSE)).
Este archivo recoge las dependencias usadas para construir y ejecutar FerroLoom y la
comprobación de compatibilidad con esa licencia. Los textos completos de las licencias
de terceros están en [`LICENSES/`](LICENSES/).

Nada de Minecraft, ni jars de Fabric API/Loader, ni mods Fabric de terceros se
distribuye en este repositorio: los jars se descargan aparte con versión y SHA-256
fijados, o los aporta la instalación local del usuario.

## Compatibilidad con GPL-3.0-only

Todas las dependencias de terceros usan licencias permisivas o LGPL-3.0-or-later,
compatibles con GPL-3.0-only:

- **MIT**, **Apache-2.0** (incluida `Apache-2.0 WITH LLVM-exception`),
  **BSD-2-Clause**, **BSD-3-Clause**, **Zlib**, **Unlicense**,
  **Unicode-3.0** y **Unicode-DFS-2016** son licencias permisivas compatibles con
  GPLv3; sus avisos de copyright y licencia se conservan en este archivo y en
  `LICENSES/`.
- **LGPL-3.0-or-later** (crates del SDK de Horizon) es compatible con GPLv3: la
  licencia LGPLv3 permite combinar la biblioteca con código GPLv3. No se modifica
  el SDK; el código fuente de FerroLoom y `Cargo.lock` permiten reconstruir el mod
  enlazando la misma biblioteca.
- Las licencias de los mods Fabric **probados** (CC0-1.0 y MIT) también son
  compatibles, pero esos mods no forman parte de FerroLoom ni se redistribuyen.

## Dependencias Rust del mod nativo

Se enlazan estáticamente en el `.hmod` nativo y se fijan en `Cargo.lock`. Las
licencias son las declaradas por cada crate en `cargo metadata`; las de Horizon
proceden del SDK fijado (`0342a42bd8279d6d5ba4b06ef6f3271b797f5667`).

| Crate | Versión | Licencia | Origen |
|---|---|---|---|
| bitflags | 2.13.2 | MIT OR Apache-2.0 | https://github.com/bitflags/bitflags |
| bytemuck | 1.25.2 | Zlib OR Apache-2.0 OR MIT | https://github.com/Lokathor/bytemuck |
| bytemuck_derive | 1.12.1 | Zlib OR Apache-2.0 OR MIT | https://github.com/Lokathor/bytemuck |
| cfg-if | 1.0.5 | MIT OR Apache-2.0 | https://github.com/rust-lang/cfg-if |
| errno | 0.3.15 | MIT OR Apache-2.0 | https://github.com/lambda-fairy/rust-errno |
| getrandom | 0.2.17 | MIT OR Apache-2.0 | https://github.com/rust-random/getrandom |
| glam | 0.30.10 | MIT OR Apache-2.0 | https://github.com/bitshifter/glam-rs |
| horizon-core | 0.1.0 | LGPL-3.0-or-later | https://github.com/horizon-rust/horizon (SDK) |
| horizon-mod-api | 0.1.0 | LGPL-3.0-or-later | https://github.com/horizon-rust/horizon (SDK) |
| horizon-mod-api-macros | 0.1.0 | LGPL-3.0-or-later | https://github.com/horizon-rust/horizon (SDK) |
| horizon-mod-runtime | 0.1.0 | LGPL-3.0-or-later | https://github.com/horizon-rust/horizon (SDK) |
| horizon-mod-vocab | 0.1.0 | LGPL-3.0-or-later | https://github.com/horizon-rust/horizon (SDK) |
| horizon-simd | 0.1.0 | LGPL-3.0-or-later | https://github.com/horizon-rust/horizon (SDK) |
| itoa | 1.0.19 | MIT OR Apache-2.0 | https://github.com/dtolnay/itoa |
| libc | 0.2.192 | MIT OR Apache-2.0 | https://github.com/rust-lang/libc |
| libm | 0.2.16 | MIT | https://github.com/rust-lang/compiler-builtins |
| linux-raw-sys | 0.12.1 | Apache-2.0 WITH LLVM-exception OR Apache-2.0 OR MIT | https://github.com/sunfishcode/linux-raw-sys |
| log | 0.4.35 | MIT OR Apache-2.0 | https://github.com/rust-lang/log |
| lz4_flex | 0.14.2 | MIT | https://github.com/pseitz/lz4_flex |
| memchr | 2.8.4 | Unlicense OR MIT | https://github.com/BurntSushi/memchr |
| phf | 0.11.3 | MIT | https://github.com/rust-phf/rust-phf |
| phf_codegen | 0.11.3 | MIT | https://github.com/rust-phf/rust-phf |
| phf_generator | 0.11.3 | MIT | https://github.com/rust-phf/rust-phf |
| phf_shared | 0.11.3 | MIT | https://github.com/rust-phf/rust-phf |
| ppv-lite86 | 0.2.21 | MIT OR Apache-2.0 | https://github.com/cryptocorrosion/cryptocorrosion |
| proc-macro2 | 1.0.107 | MIT OR Apache-2.0 | https://github.com/dtolnay/proc-macro2 |
| quote | 1.0.47 | MIT OR Apache-2.0 | https://github.com/dtolnay/quote |
| rand | 0.8.8 | MIT OR Apache-2.0 | https://github.com/rust-random/rand |
| rand_chacha | 0.3.1 | MIT OR Apache-2.0 | https://github.com/rust-random/rand |
| rand_core | 0.6.4 | MIT OR Apache-2.0 | https://github.com/rust-random/rand |
| rustix | 1.1.7 | Apache-2.0 WITH LLVM-exception OR Apache-2.0 OR MIT | https://github.com/bytecodealliance/rustix |
| serde | 1.0.230 | MIT OR Apache-2.0 | https://github.com/serde-rs/serde |
| serde_core | 1.0.230 | MIT OR Apache-2.0 | https://github.com/serde-rs/serde |
| serde_derive | 1.0.230 | MIT OR Apache-2.0 | https://github.com/serde-rs/serde |
| serde_json | 1.0.157 | MIT OR Apache-2.0 | https://github.com/serde-rs/json |
| siphasher | 1.0.5 | MIT OR Apache-2.0 | https://github.com/jedisct1/rust-siphash |
| syn | 2.0.119 | MIT OR Apache-2.0 | https://github.com/dtolnay/syn |
| syn | 3.0.10 | MIT OR Apache-2.0 | https://github.com/dtolnay/syn |
| unicode-ident | 1.0.27 | (MIT OR Apache-2.0) AND Unicode-3.0 | https://github.com/dtolnay/unicode-ident |
| unicode_names2 | 2.0.0 | (MIT OR Apache-2.0) AND Unicode-DFS-2016 | https://github.com/progval/unicode_names2 |
| unicode_names2_generator | 2.0.0 | MIT OR Apache-2.0 | https://github.com/progval/unicode_names2 |
| wasi | 0.11.1+wasi-snapshot-preview1 | Apache-2.0 WITH LLVM-exception OR Apache-2.0 OR MIT | https://github.com/bytecodealliance/wasi |
| windows-link | 0.101.0 | MIT OR Apache-2.0 | https://github.com/microsoft/windows-rs |
| windows-link | 0.2.1 | MIT OR Apache-2.0 | https://github.com/microsoft/windows-rs |
| windows-sys | 0.101.0 | MIT OR Apache-2.0 | https://github.com/microsoft/windows-rs |
| windows-sys | 0.61.2 | MIT OR Apache-2.0 | https://github.com/microsoft/windows-rs |
| zerocopy | 0.8.66 | BSD-2-Clause OR Apache-2.0 OR MIT | https://github.com/google/zerocopy |
| zerocopy-derive | 0.8.66 | BSD-2-Clause OR Apache-2.0 OR MIT | https://github.com/google/zerocopy |
| zmij | 1.0.23 | MIT | https://github.com/dtolnay/zmij |

### Plantilla y SDK de Horizon

- **Horizon** (`horizon-mod-api` y crates del SDK): LGPL-3.0-or-later,
  Copyright (c) 2026 Ludovic Marie y los colaboradores de Horizon; texto en
  `LICENSES/LGPL-3.0.txt`. Commit fijado:
  `0342a42bd8279d6d5ba4b06ef6f3271b797f5667`.
- **horizon-mod-template**: MIT, Copyright (c) 2026 Horizon contributors; usado como
  base estructural del mod nativo. Texto en `LICENSES/MIT.txt`.
- **Traslados/compilación de módulos de juego de Horizon**: los artefactos generados
  por el SDK durante `cargo horizon-mod` / `native-build` no se versionan.

## Runtime Java descargado por `tools/fetch_jvm_libs.py`

No se versionan; el script descarga URLs concretas y verifica su SHA-256 antes de
usarlos. Todos los jars se usan sin modificar.

| Componente | Versión | Licencia | Autor / origen |
|---|---|---|---|
| Fabric Loader | 0.20.1 | Apache-2.0 | FabricMC — https://github.com/FabricMC/fabric-loader |
| Fabric API | 0.170.1+26.4.1 | Apache-2.0 | FabricMC — https://github.com/FabricMC/fabric |
| ASM (`asm`, `asm-analysis`, `asm-commons`, `asm-tree`, `asm-util`) | 9.10.1 | BSD-3-Clause | INRIA / OW2 — https://asm.ow2.io |
| SLF4J API | 2.0.16 | MIT | QOS.ch — https://www.slf4j.org |
| Gson | 2.14.0 | Apache-2.0 | Google — https://github.com/google/gson |
| Log4j API, Log4j Core y Log4j SLF4J2 Impl | 2.24.3 | Apache-2.0 | Apache Software Foundation — https://logging.apache.org/log4j/2.x/ |

Textos de licencia: `LICENSES/Apache-2.0.txt`, `LICENSES/BSD-3-Clause-ASM.txt`
y `LICENSES/MIT.txt`. El aviso de Log4j Core incluido en su jar dice:

```text
Apache Log4j Core
Copyright 1999-2012 Apache Software Foundation

This product includes software developed at
The Apache Software Foundation (http://www.apache.org/).
```

## Herramientas externas no distribuidas

- **Minecraft: Java Edition 26.4.1**: software propietario de Mojang/Microsoft. No se
  distribuye; FerroLoom lee las clases/librerías de la instalación local del usuario
  para construir el adaptador y ejecutar el bridge.
- **JDK 25** (probado con Temurin 25.0.5.1), **Python 3.10+**, **Rust/rustup** y
  **Horizon launcher** (`0342a42`): herramientas del sistema, no se incluyen en el
  repositorio.

## Mods Fabric de terceros probados (no distribuidos)

Estos jars se probaron en instancias temporales y solo se referencian en la
documentación; no están en el repositorio ni en el historial de git.

| Mod | Versión | Licencia | Resultado con FerroLoom |
|---|---|---|---|
| Compressed Blocks | 1.0.3 (26.3); 1.0.4 solo 26.4 | CC0-1.0 | 26.3: ítems y recetas funcionan; 26.4.1: sin versión declarada; 1.0.4 rechazado por `version: unspecified` |
| Craft Infested Blocks | 1.0.0 (Modrinth 1.0.0+mod; también declara 26.4.1) | MIT | 26.4.1: con ventana en `ferroloom-264`; en headless: 7 recetas y advancements, `/recipe give` desbloquea |
| Simple Playtime Command | 1.1.0+mc26.3 | MIT | Sin versión 26.4.1; 26.3: headless `/playtime` funciona con contexto de jugador |
| Unobtainable Blocks | 1.4.0+mc26.3 | MIT | Sin versión 26.4.1; 26.3: 7 `BlockItem` de bloques vanilla colocan |
| Stacked Blocks | 26.09.15-26.3-fabric | MIT | Sin versión 26.4.1; 26.3: parcial (dos archivos del namespace `minecraft` omitidos) |
| New Slabs, Stairs & Walls | 2.0.23 (Modrinth 2.0.23+fabric-26.4) | MIT | 26.4.1: con ventana en `ferroloom-264`; en headless: parcial (entrypoints client/server), 5 bloques variantes colocados/rotos con drops, 66 bloques generados |
| MoreBricks | 2.0.0+26.3 | MIT | Sin versión 26.4.1; 26.3: parcial, 12 bloques y 45 recetas |
