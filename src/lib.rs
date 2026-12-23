//! FerroLoom native Horizon mod: launches and supervises the Java Fabric bridge.
//!
//! `Hooks::register` resolves configuration and starts a background supervisor thread,
//! returning immediately without waiting for the bridge to become ready. Logs from the
//! bridge are kept in a bounded buffer and flushed to Horizon's `latest.log` from
//! server hooks via `ServerHost::messages().console_log`. Errors are also written to
//! stderr immediately so they survive if no world is ever opened.

pub mod bridge;
pub mod config;
pub mod ipc;

#[cfg(test)]
mod bridge_full_flow_tests;

use std::sync::{Arc, OnceLock};
use std::time::Duration;

use mod_api::{
    self, ConsoleLevel, Hooks, RegistrationContext, ServerHost, ServerStartedEvent,
    ServerStartingEvent, ServerStoppingEvent, ServerTickEvent,
};

use crate::bridge::{BridgeRuntime, DEFAULT_SHUTDOWN_TIMEOUT};
use crate::ipc::LogLevel;

pub const MOD_ID: &str = "ferroloom";
const SHUTDOWN_WAIT_GRACE: Duration = Duration::from_secs(1);

#[derive(Default)]
pub struct FerroLoom {
    runtime: OnceLock<Arc<BridgeRuntime>>,
}

impl FerroLoom {
    fn flush_logs(&self, host: &mut dyn ServerHost) {
        let Some(runtime) = self.runtime.get() else {
            return;
        };
        for entry in runtime.drain_logs() {
            let level = match entry.level {
                LogLevel::Info => ConsoleLevel::Info,
                LogLevel::Warn => ConsoleLevel::Warn,
                LogLevel::Error => ConsoleLevel::Error,
            };
            let _ = host.messages().console_log(MOD_ID, level, &entry.line);
        }
    }

    fn start_with_result(
        &self,
        config: Result<config::Config, config::ConfigError>,
        shutdown_timeout: Duration,
    ) {
        if self.runtime.get().is_some() {
            return;
        }
        let runtime = Arc::new(BridgeRuntime::new());
        if self.runtime.set(runtime.clone()).is_err() {
            return;
        }

        match config {
            Ok(config) => {
                if let Err(error) =
                    bridge::spawn_supervisor(config, runtime.clone(), shutdown_timeout)
                {
                    runtime.fail(format!("failed to spawn bridge supervisor thread: {error}"));
                }
            }
            Err(error) => runtime.fail(format!("configuration error: {error}")),
        }
    }
}

impl Drop for FerroLoom {
    fn drop(&mut self) {
        if let Some(runtime) = self.runtime.get() {
            runtime.request_shutdown();
            let _ = runtime.wait_for_finished(DEFAULT_SHUTDOWN_TIMEOUT + SHUTDOWN_WAIT_GRACE);
        }
    }
}

#[mod_api::horizon_mod]
impl Hooks for FerroLoom {
    fn register(&self, _registrar: &mut dyn mod_api::Registrar, context: &RegistrationContext) {
        let config = config::resolve(context);
        self.start_with_result(config, DEFAULT_SHUTDOWN_TIMEOUT);
    }

    fn server_starting(&self, host: &mut dyn ServerHost, _event: &mut ServerStartingEvent) {
        self.flush_logs(host);
    }

    fn server_started(&self, host: &mut dyn ServerHost, _event: &mut ServerStartedEvent) {
        self.flush_logs(host);
    }

    fn server_tick(&self, host: &mut dyn ServerHost, _event: &mut ServerTickEvent<'_>) {
        self.flush_logs(host);
    }

    fn server_stopping(&self, host: &mut dyn ServerHost, _event: &mut ServerStoppingEvent) {
        self.flush_logs(host);
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::bridge::BridgeState;
    use std::path::{Path, PathBuf};
    use std::sync::atomic::{AtomicU64, Ordering};

    static NEXT_ID: AtomicU64 = AtomicU64::new(0);

    struct TempDir(PathBuf);

    impl TempDir {
        fn new(label: &str) -> Self {
            let id = NEXT_ID.fetch_add(1, Ordering::Relaxed);
            let path = std::env::temp_dir().join(format!(
                "ferroloom-lib-test-{}-{label}-{id}",
                std::process::id()
            ));
            std::fs::create_dir_all(&path).expect("create temp dir");
            Self(path)
        }

        fn path(&self) -> &Path {
            &self.0
        }
    }

    impl Drop for TempDir {
        fn drop(&mut self) {
            let _ = std::fs::remove_dir_all(&self.0);
        }
    }

    #[test]
    fn config_error_is_buffered_as_failed_without_panicking() {
        let mod_state = FerroLoom::default();
        mod_state.start_with_result(
            Err(config::ConfigError::JavaNotFound {
                detail: "missing java".to_owned(),
            }),
            Duration::from_millis(100),
        );
        let runtime = mod_state.runtime.get().expect("runtime installed");
        assert!(runtime.wait_for_finished(Duration::from_millis(500)));
        assert_eq!(runtime.state(), BridgeState::Failed);
        let logs = runtime.drain_logs();
        assert!(logs.iter().any(|entry| {
            entry.level == LogLevel::Error
                && entry.line.contains("configuration error")
                && entry.line.contains("missing java")
        }));
    }

    #[cfg(unix)]
    #[test]
    fn start_returns_before_the_bridge_is_ready() {
        use std::os::unix::fs::PermissionsExt;

        let temp = TempDir::new("nonblocking");
        let bridge_dir = temp.path().join("ferroloom").join("bridge");
        std::fs::create_dir_all(&bridge_dir).unwrap();
        std::fs::write(bridge_dir.join("ferroloom-bridge.jar"), b"").unwrap();
        let java = temp.path().join("java");
        let java_tmp = temp.path().join("java.tmp");
        std::fs::write(&java_tmp, b"#!/bin/sh\nIFS= read -r line\nexit 0\n").unwrap();
        let mut permissions = std::fs::metadata(&java_tmp).unwrap().permissions();
        permissions.set_mode(0o755);
        std::fs::set_permissions(&java_tmp, permissions).unwrap();
        std::fs::rename(&java_tmp, &java).unwrap();

        let mod_state = FerroLoom::default();
        let start = std::time::Instant::now();
        mod_state.start_with_result(
            Ok(config::Config {
                instance_dir: temp.path().to_path_buf(),
                mods_dir: temp.path().join("fabric-mods"),
                bridge_dir,
                java,
            }),
            Duration::from_millis(200),
        );
        assert!(start.elapsed() < Duration::from_millis(500));

        let runtime = mod_state.runtime.get().expect("runtime installed");
        assert_eq!(runtime.state(), BridgeState::Starting);
        runtime.request_shutdown();
        assert!(runtime.wait_for_finished(Duration::from_secs(3)));
        assert_eq!(runtime.state(), BridgeState::Stopped);
    }
}
