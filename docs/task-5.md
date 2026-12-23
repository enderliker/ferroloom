# Tarea 5 — README, verificación en clon limpio y cierre del primer hito

Fecha: 2026-12-23

Objetivo: cerrar el primer hito con un `README.md` que permita compilar, instalar y
probar FerroLoom desde cero, seguirlo en un clon limpio, corregir lo que falle y dejar
las limitaciones actuales en `PLAN.md`. No se añadieron funciones ni se cambió el pin
de Horizon.

## 1. README

`README.md` describe:

- Requisitos (Linux, Rust/rustup con toolchain `1.99.1`, `cargo-horizon-mod` del pin
  `c666da0`, JDK 25, Python 3.10+, Horizon launcher, red para descargas iniciales).
- Compilación y pruebas sin abrir el juego (`cargo horizon-mod check`,
  `fetch_jvm_libs.py`, `build_bridge.py`, `build_example_mod.py`, `test_bridge.py`,
  `cargo test`, lints y `cargo horizon-mod build/check`).
- Instalación con `horizon-launcher native-build .` y
  `tools/install_dev.py --instance-dir <game-dir>`, y prueba en el juego con
  `horizon-launcher play` o headless.
- Alcance, limitaciones actuales y estructura del repositorio.

## 2. Clon limpio

Se clonó el repo en `<clon-limpio>` (con el `README.md` de
esta tarea copiado al clon) sin `runtime/`, `build/`, `target/`, `.horizon/` ni los
checkouts de referencia del workspace (`horizon/`, `fabric-loader/`, etc.).

Pasos seguidos, en el orden del README:

| Paso | Resultado |
|---|---|
| `cargo horizon-mod check` | exit 0; descargó/verificó el SDK en `.horizon/sdk/`; `FerroLoom uses 132 items of the API ... Made for c666da0. Nightly compatibility: portable.` |
| `python3 tools/fetch_jvm_libs.py` | exit 0; 10 jars descargados con SHA-256 verificado |
| `python3 tools/build_bridge.py` | exit 0; `build/bridge/ferroloom-bridge.jar` |
| `python3 tools/build_example_mod.py` | exit 0; `examples/fabric-mod/build/ferroloom-example.jar` |
| `python3 tools/test_bridge.py` | exit 0; `All 4 bridge tests passed.` |
| `cargo test` | primera ejecución: 16 ok, 1 fallo (ver §3); tras la corrección: `17 passed` |
| `cargo fmt -- --check` | exit 0 |
| `cargo clippy --all-targets -- -D warnings` | exit 0 |
| `cargo horizon-mod build` | exit 0; `Built ./target/horizon-mod/ferroloom.hmod` **directamente en la raíz del clon, sin staging** |
| `cargo horizon-mod check target/horizon-mod/ferroloom.hmod` | exit 0; `ferroloom 0.1.0 (native-mod ... for 26.3)`, 30497 bytes, SHA-256 `a3c4836849f23adbcb8821acde9101d0797c665a8a0bd79260797b35db7f903f` |
| `horizon-launcher native-build . --instance horizon --version nightly-2026-12-20-c666da0 --trust-native-code --verbose` | exit 0; `native-c666da0-1958103b1dd3 built and selected for its instance` |
| `python3 tools/install_dev.py --instance-dir <run>/game` | exit 0; bridge + ejemplo instalados |
| `horizon-client ... --headless --world T5Clean --test-terrain --frames 900 --timeout-seconds 25` | mundo abierto; mensaje de `onInitialize` en `player/logs/latest.log` |

El `.hmod` del clon limpio tiene otro SHA-256 que el de la Tarea 4
(`0a5f3d42...`) porque el empaquetado incluye el código fuente y en esta tarea se
ajustaron helpers de tests; no cambió ninguna función del mod ni el pin.

En el clon limpio `cargo horizon-mod` funciona directamente porque no existen los
checkouts de referencia ignorados que sí están en la raíz del workspace de desarrollo.

## 3. Fallo encontrado y corregido

La primera ejecución de `cargo test` en el clon limpio falló en
`bridge::tests::shutdown_timeout_kills_a_hung_jvm`:

```text
[ferroloom] ERROR failed to launch Java bridge (.../java): Text file busy (os error 26)
...
fake JVM did not start
```

Causa: los tests corren en paralelo; un test escribía un script ejecutable con
`std::fs::write` mientras otro hilo lanzaba un proceso. En Linux el proceso hijo podía
heredar el descriptor de escritura del script y el `exec` fallaba con `ETXTBSY`.

Corrección (solo helpers de test): escribir el script en un fichero temporal, cerrarlo,
darle permisos y renombrarlo atómicamente al nombre final
(`src/bridge.rs` y `src/lib.rs`). No se cambió lógica de producción. Tras el cambio,
`cargo test` pasó 3 veces seguidas en el repo y en el clon limpio (`17 passed`).

## 4. Verificación en el juego del clon limpio

Con `native-c666da0-1958103b1dd3`, `tools/install_dev.py` y el mundo nuevo `T5Clean`,
`/tmp/ferroloom/ferroloom-t5-cleangame/player/logs/latest.log` contiene:

```text
[02:30:24] [Server thread/INFO]: [ferroloom] bridge hello: protocol=1 bridge=0.1.0 java=25.0.5.1 fabricLoader=0.20.1
[02:30:24] [Server thread/INFO]: [ferroloom] FabricLoader: Loading 5 mods:
[02:30:24] [Server thread/INFO]: [ferroloom] bridge:  - ferroloom-example 1.0.0
...
[02:30:24] [Server thread/INFO]: [ferroloom] mod discovered: ferroloom-example 1.0.0 (FerroLoom Example)
[02:30:24] [Server thread/INFO]: [ferroloom] entrypoint begin: ferroloom-example stage=main class=dev.ferroloom.example.FerroLoomExample
[02:30:24] [Server thread/INFO]: [ferroloom] ferroloom-example: FerroLoom example mod initialized (onInitialize)
[02:30:24] [Server thread/INFO]: [ferroloom] entrypoint ok: ferroloom-example stage=main class=dev.ferroloom.example.FerroLoomExample
[02:30:24] [Server thread/INFO]: [ferroloom] bridge ready (mods=1)
```

Crash report: `Native Mods: ferroloom 0.1.0, horizon_inventory 0.1.0`. Tras el
timeout headless no quedó ningún proceso `dev.ferroloom.bridge.Main`.
