//! Integration test: full FerroLoom bridge flow with the example Fabric mod.

use std::fs;
use std::path::{Path, PathBuf};
use std::sync::Arc;
use std::sync::atomic::{AtomicU64, Ordering};
use std::time::{Duration, Instant};

use crate::bridge::{
    BridgeRuntime, BridgeState, DEFAULT_SHUTDOWN_TIMEOUT, LogEntry, spawn_supervisor,
};
use crate::config::Env;
use crate::ipc::{LogLevel, PlayerEventKind};

static NEXT_ID: AtomicU64 = AtomicU64::new(0);

struct TempDir(PathBuf);

impl TempDir {
    fn new(label: &str) -> Self {
        let id = NEXT_ID.fetch_add(1, Ordering::Relaxed);
        let path = std::env::temp_dir().join(format!(
            "ferroloom-full-flow-{}-{label}-{id}",
            std::process::id()
        ));
        fs::create_dir_all(&path).expect("create temp dir");
        Self(path)
    }

    fn path(&self) -> &Path {
        &self.0
    }
}

impl Drop for TempDir {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

fn install_bridge_fixture(instance: &Path) {
    let root = PathBuf::from(env!("CARGO_MANIFEST_DIR"));
    let bridge_jar = root
        .join("build")
        .join("bridge")
        .join("ferroloom-bridge.jar");
    let runtime_dir = root.join("runtime");
    let example_jar = root
        .join("examples")
        .join("fabric-mod")
        .join("build")
        .join("ferroloom-example.jar");

    assert!(
        bridge_jar.is_file(),
        "missing {}; run `python3 tools/fetch_jvm_libs.py` and `python3 tools/build_bridge.py`",
        bridge_jar.display()
    );
    assert!(
        runtime_dir.is_dir(),
        "missing {}; run `python3 tools/fetch_jvm_libs.py`",
        runtime_dir.display()
    );
    assert!(
        example_jar.is_file(),
        "missing {}; run `python3 tools/build_example_mod.py`",
        example_jar.display()
    );

    let bridge_dir = instance.join("ferroloom").join("bridge");
    let mods_dir = instance.join("fabric-mods");
    fs::create_dir_all(&bridge_dir).expect("create bridge dir");
    fs::create_dir_all(&mods_dir).expect("create mods dir");

    fs::copy(&bridge_jar, bridge_dir.join("ferroloom-bridge.jar")).expect("copy bridge jar");
    for entry in fs::read_dir(&runtime_dir).expect("read runtime dir") {
        let path = entry.expect("runtime entry").path();
        if path.extension().and_then(|ext| ext.to_str()) == Some("jar") {
            let file_name = path.file_name().expect("jar name");
            fs::copy(&path, bridge_dir.join(file_name)).expect("copy runtime jar");
        }
    }
    fs::copy(&example_jar, mods_dir.join("ferroloom-example.jar")).expect("copy example mod");
}

#[test]
fn full_flow_with_example_mod_logs_and_shuts_down_cleanly() {
    let temp = TempDir::new("example");
    let instance = temp.path().join("instance");
    install_bridge_fixture(&instance);

    let env = Env {
        fabric_mods: None,
        bridge_dir: None,
        java: None,
        java_home: std::env::var_os("JAVA_HOME"),
        path: std::env::var_os("PATH"),
    };
    let config = env
        .resolve(&instance)
        .expect("resolve configuration and java");

    let runtime = Arc::new(BridgeRuntime::new());
    let handle = spawn_supervisor(config, runtime.clone(), DEFAULT_SHUTDOWN_TIMEOUT)
        .expect("spawn supervisor");

    let deadline = Instant::now() + Duration::from_secs(20);
    let mut logs: Vec<LogEntry> = Vec::new();
    let mut ready = false;
    let mut saw_mod_message = false;
    while Instant::now() < deadline {
        logs.extend(runtime.drain_logs());
        ready |= runtime.is_ready();
        saw_mod_message |= logs.iter().any(|entry| {
            entry.line == "ferroloom-example: FerroLoom example mod initialized (onInitialize)"
        });
        if ready && saw_mod_message {
            break;
        }
        if matches!(runtime.state(), BridgeState::Failed | BridgeState::Stopped) {
            break;
        }
        std::thread::sleep(Duration::from_millis(20));
    }

    if !(ready && saw_mod_message) {
        runtime.request_shutdown();
        let _ = runtime.wait_for_finished(Duration::from_secs(7));
        let _ = handle.join();
        logs.extend(runtime.drain_logs());
        panic!(
            "bridge did not reach ready + example log (state={:?}, ready={ready}, saw_message={saw_mod_message}); logs={logs:#?}",
            runtime.state()
        );
    }

    assert_eq!(runtime.state(), BridgeState::Ready);
    runtime.request_shutdown();
    assert!(
        runtime.wait_for_finished(Duration::from_secs(7)),
        "supervisor did not finish after shutdown"
    );
    handle.join().expect("join supervisor");
    logs.extend(runtime.drain_logs());

    assert_eq!(runtime.state(), BridgeState::Stopped);
    assert!(logs.iter().any(|entry| {
        entry.level == LogLevel::Info
            && entry
                .line
                .contains("mod discovered: ferroloom-example 1.0.0")
    }));
    assert!(logs.iter().any(|entry| {
        entry.line
            .contains("entrypoint begin: ferroloom-example stage=main class=dev.ferroloom.example.FerroLoomExample")
    }));
    assert!(logs.iter().any(|entry| {
        entry.line
            .contains("entrypoint ok: ferroloom-example stage=main class=dev.ferroloom.example.FerroLoomExample")
    }));
    assert!(
        logs.iter()
            .any(|entry| entry.line.contains("bridge ready (mods=1)"))
    );
    assert!(logs.iter().any(|entry| {
        entry.level == LogLevel::Info
            && entry.line == "ferroloom-example: FerroLoom example mod initialized (onInitialize)"
    }));
    assert!(
        !logs.iter().any(|entry| entry.level == LogLevel::Error),
        "unexpected error logs: {logs:#?}"
    );
}

#[test]
fn full_flow_command_round_trip_with_example_mod() {
    let temp = TempDir::new("command");
    let instance = temp.path().join("instance");
    install_bridge_fixture(&instance);

    let env = Env {
        fabric_mods: None,
        bridge_dir: None,
        java: None,
        java_home: std::env::var_os("JAVA_HOME"),
        path: std::env::var_os("PATH"),
    };
    let config = env
        .resolve(&instance)
        .expect("resolve configuration and java");

    let runtime = Arc::new(BridgeRuntime::new());
    let handle = spawn_supervisor(config, runtime.clone(), DEFAULT_SHUTDOWN_TIMEOUT)
        .expect("spawn supervisor");
    assert!(
        runtime.wait_for_ready(Duration::from_secs(15)),
        "bridge did not become ready; logs={:#?}",
        runtime.drain_logs()
    );
    runtime.begin_server_session();
    let id = runtime
        .submit_command(
            mod_api::CommandReplyHandle::new(1),
            "floom hello",
            &["Ender".to_owned()],
        )
        .expect("submit command");

    let deadline = Instant::now() + Duration::from_secs(10);
    let mut delivery = None;
    while Instant::now() < deadline {
        let mut ready = runtime.drain_command_work(Instant::now(), 32);
        if let Some(first) = ready.drain(..).next() {
            delivery = Some(first);
            break;
        }
        if matches!(runtime.state(), BridgeState::Failed | BridgeState::Stopped) {
            break;
        }
        std::thread::sleep(Duration::from_millis(20));
    }
    let delivery = match delivery {
        Some(delivery) => delivery,
        None => {
            runtime.request_shutdown();
            let _ = runtime.wait_for_finished(Duration::from_secs(7));
            let logs = runtime.drain_logs();
            let _ = handle.join();
            panic!(
                "no command delivery for id={id}; state={:?}; logs={logs:#?}",
                runtime.state()
            );
        }
    };
    assert_eq!(delivery.text, "Hello, Ender!");

    runtime.request_shutdown();
    assert!(runtime.wait_for_finished(Duration::from_secs(7)));
    handle.join().expect("join supervisor");
    assert_eq!(runtime.state(), BridgeState::Stopped);
    let logs = runtime.drain_logs();
    assert!(
        !logs.iter().any(|entry| entry.level == LogLevel::Error),
        "unexpected error logs: {logs:#?}"
    );
}

#[test]
fn full_flow_player_join_event_before_ready_with_example_mod() {
    let temp = TempDir::new("event");
    let instance = temp.path().join("instance");
    install_bridge_fixture(&instance);

    let env = Env {
        fabric_mods: None,
        bridge_dir: None,
        java: None,
        java_home: std::env::var_os("JAVA_HOME"),
        path: std::env::var_os("PATH"),
    };
    let config = env
        .resolve(&instance)
        .expect("resolve configuration and java");

    let runtime = Arc::new(BridgeRuntime::new());
    let handle = spawn_supervisor(config, runtime.clone(), DEFAULT_SHUTDOWN_TIMEOUT)
        .expect("spawn supervisor");
    runtime.begin_server_session();
    assert_eq!(
        runtime.state(),
        BridgeState::Starting,
        "bridge should not be ready immediately after spawn"
    );
    let uuid = 0x069a79f4_44e9_4726_a5be_fca90e38aaf5_u128;
    runtime
        .submit_player_event(PlayerEventKind::Join, uuid, "Ender")
        .expect("queue player join before ready");

    let deadline = Instant::now() + Duration::from_secs(15);
    let mut delivery = None;
    while Instant::now() < deadline {
        let mut ready = runtime.drain_event_work(Instant::now(), 32);
        if let Some(first) = ready.drain(..).next() {
            delivery = Some(first);
            break;
        }
        if matches!(runtime.state(), BridgeState::Failed | BridgeState::Stopped) {
            break;
        }
        std::thread::sleep(Duration::from_millis(20));
    }
    let delivery = match delivery {
        Some(delivery) => delivery,
        None => {
            runtime.request_shutdown();
            let _ = runtime.wait_for_finished(Duration::from_secs(7));
            let logs = runtime.drain_logs();
            let _ = handle.join();
            panic!(
                "no event delivery; state={:?}; logs={logs:#?}",
                runtime.state()
            );
        }
    };
    assert_eq!(delivery.kind, PlayerEventKind::Join);
    assert_eq!(delivery.player_uuid, uuid);
    assert_eq!(delivery.text, "Welcome, Ender!");

    runtime.request_shutdown();
    assert!(runtime.wait_for_finished(Duration::from_secs(7)));
    handle.join().expect("join supervisor");
    assert_eq!(runtime.state(), BridgeState::Stopped);
    let logs = runtime.drain_logs();
    assert!(logs.iter().any(|entry| {
        entry
            .line
            .contains("ferroloom-example: Player Ender joined (session 1)")
    }));
    assert!(
        !logs.iter().any(|entry| entry.level == LogLevel::Error),
        "unexpected error logs: {logs:#?}"
    );
}
