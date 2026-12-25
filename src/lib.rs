//! FerroLoom native Horizon mod: launches and supervises the Java Fabric bridge.
//!
//! `Hooks::register` resolves configuration and starts a background supervisor thread,
//! returning immediately without waiting for the bridge to become ready. Logs from the
//! bridge are kept in a bounded buffer and flushed to Horizon's `latest.log` from
//! server hooks via `ServerHost::messages().console_log`. Errors are also written to
//! stderr immediately so they survive if no world is ever opened.

pub mod actions;
pub mod bridge;
pub mod config;
pub mod ipc;

#[cfg(test)]
mod bridge_full_flow_tests;

#[cfg(test)]
pub(crate) mod test_support {
    use std::sync::{Mutex, MutexGuard};

    // Serialises creating executable test scripts and spawning test processes:
    // a child forked while another test has the script's temporary fd open can
    // inherit that fd and make a later exec fail with ETXTBSY.
    static SCRIPT_SPAWN_LOCK: Mutex<()> = Mutex::new(());

    pub(crate) fn lock_script_spawn() -> MutexGuard<'static, ()> {
        SCRIPT_SPAWN_LOCK
            .lock()
            .unwrap_or_else(|poisoned| poisoned.into_inner())
    }
}

use std::sync::{Arc, OnceLock};
use std::time::{Duration, Instant};

use mod_api::{
    self, Command, CommandArgumentValue, CommandSource, ConsoleLevel, Flow, Hand, Hooks, HostSide,
    InteractionResult, PlayerLoggedInEvent, PlayerLoggedOutEvent, RegisterCommandsEvent,
    RegistrationContext, RightClickItemEvent, RunModCommandEvent, ServerHost, ServerStartedEvent,
    ServerStartingEvent, ServerStoppedEvent, ServerStoppingEvent, ServerTickEvent, StatType, Text,
};

use crate::bridge::{
    BridgeRuntime, DEFAULT_SHUTDOWN_TIMEOUT, EventSubmitError, ItemUseSubmitError,
    MAX_COMMAND_DELIVERIES_PER_TICK, MAX_EVENT_DELIVERIES_PER_TICK,
    MAX_ITEM_USE_DELIVERIES_PER_TICK,
};
use crate::ipc::{CommandContext, CommandPlayerContext, LogLevel, PlayerEventKind};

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

    fn drain_command_deliveries(&self, host: &mut dyn ServerHost) {
        let Some(runtime) = self.runtime.get() else {
            return;
        };
        for delivery in runtime.drain_command_work(Instant::now(), MAX_COMMAND_DELIVERIES_PER_TICK)
        {
            if let Err(refusal) = host
                .commands()
                .reply_later(delivery.handle, Text::literal(delivery.text))
            {
                runtime.push_log(
                    LogLevel::Warn,
                    format!("command reply not delivered: {refusal:?}"),
                );
            }
        }
    }

    fn drain_event_deliveries(&self, host: &mut dyn ServerHost) {
        let Some(runtime) = self.runtime.get() else {
            return;
        };
        for delivery in runtime.drain_event_work(Instant::now(), MAX_EVENT_DELIVERIES_PER_TICK) {
            match delivery.kind {
                PlayerEventKind::Join => {
                    let Some(player) = host.player(delivery.player_uuid) else {
                        runtime.push_log(
                            LogLevel::Info,
                            format!(
                                "player join message discarded: player {} is no longer online",
                                delivery.player_uuid
                            ),
                        );
                        continue;
                    };
                    match player.tell(host, Text::literal(delivery.text)) {
                        Ok(true) => {}
                        Ok(false) => runtime.push_log(
                            LogLevel::Info,
                            format!(
                                "player join message not delivered: player {} is no longer online",
                                delivery.player_uuid
                            ),
                        ),
                        Err(refusal) => runtime.push_log(
                            LogLevel::Warn,
                            format!("player join message failed: {refusal:?}"),
                        ),
                    }
                }
                PlayerEventKind::Leave => {
                    if let Err(refusal) = host.messages().broadcast(Text::literal(delivery.text)) {
                        runtime.push_log(
                            LogLevel::Warn,
                            format!("player leave message failed: {refusal:?}"),
                        );
                    }
                }
            }
        }
    }

    fn drain_item_use_deliveries(&self, host: &mut dyn ServerHost) {
        let Some(runtime) = self.runtime.get() else {
            return;
        };
        let tell = |host: &mut dyn ServerHost,
                    runtime: &BridgeRuntime,
                    uuid: u128,
                    text: String| {
            let Some(player) = host.player(uuid) else {
                runtime.push_log(
                    LogLevel::Info,
                    format!("item use message discarded: player {uuid} is no longer online"),
                );
                return;
            };
            match player.tell(host, Text::literal(text)) {
                Ok(true) => {}
                Ok(false) => runtime.push_log(
                    LogLevel::Info,
                    format!("item use message not delivered: player {uuid} is no longer online"),
                ),
                Err(refusal) => runtime.push_log(
                    LogLevel::Warn,
                    format!("item use message failed: {refusal:?}"),
                ),
            }
        };
        for delivery in
            runtime.drain_item_use_work(Instant::now(), MAX_ITEM_USE_DELIVERIES_PER_TICK)
        {
            if !runtime.is_player_session_active(delivery.player_uuid, delivery.player_session) {
                runtime.push_log(
                    LogLevel::Info,
                    format!(
                        "item use delivery discarded: player {} changed session",
                        delivery.player_uuid
                    ),
                );
                continue;
            }
            let Some(player) = host.player(delivery.player_uuid) else {
                runtime.push_log(
                    LogLevel::Info,
                    format!(
                        "item use delivery discarded: player {} is no longer online",
                        delivery.player_uuid
                    ),
                );
                continue;
            };
            if !delivery.actions.is_empty() {
                let Some(level) = player.level(host) else {
                    runtime.push_log(
                        LogLevel::Warn,
                        format!(
                            "item use actions rejected for {}: player level unavailable",
                            delivery.player_uuid
                        ),
                    );
                    tell(
                        host,
                        runtime,
                        delivery.player_uuid,
                        "[FerroLoom] acciones del ítem rechazadas: nivel no disponible".to_owned(),
                    );
                    continue;
                };
                if let Err(reason) =
                    crate::actions::apply_actions(host, player, level, &delivery.actions)
                {
                    runtime.push_log(
                        LogLevel::Warn,
                        format!(
                            "item use actions rejected for {}: {reason}",
                            delivery.player_uuid
                        ),
                    );
                    tell(
                        host,
                        runtime,
                        delivery.player_uuid,
                        format!("[FerroLoom] acciones del ítem rechazadas: {reason}"),
                    );
                    continue;
                }
            }
            for message in delivery.messages {
                tell(host, runtime, delivery.player_uuid, message);
            }
        }
    }

    fn handle_right_click_item(
        &self,
        host: HostSide<'_>,
        event: &mut RightClickItemEvent<'_>,
    ) -> Flow {
        let Some(runtime) = self.runtime.get() else {
            return Flow::Continue;
        };
        match host {
            HostSide::Client(client_host) => {
                let item = event.click.stack.item().id(client_host);
                if runtime.has_item_behavior(&item) {
                    // Stop client prediction; the server run performs the Java behavior.
                    *event.cancellation_result = InteractionResult::Consume;
                    Flow::Cancel
                } else {
                    Flow::Continue
                }
            }
            HostSide::Server(server_host) => {
                let item = event.click.stack.item().id(server_host);
                if !runtime.has_item_behavior(&item) {
                    return Flow::Continue;
                }
                let uuid = event.click.player;
                let Some(player_session) = runtime.current_player_session(uuid) else {
                    runtime.push_log(
                        LogLevel::Warn,
                        format!("item use for {item} not dispatched: player session unavailable"),
                    );
                    return Flow::Continue;
                };
                let name = server_host
                    .player(uuid)
                    .and_then(|player| player.name(server_host))
                    .unwrap_or_else(|| "Player".to_owned());
                let hand = match event.click.hand {
                    Hand::Main => "main",
                    Hand::Off => "off",
                };
                let pos = event.click.pos;
                match runtime.submit_item_use(&item, hand, uuid, &name, pos, player_session) {
                    Ok(_) => {
                        // The native hook must answer synchronously; Java's Item.use runs
                        // asynchronously and its messages are delivered on a later tick.
                        *event.cancellation_result = InteractionResult::SuccessServer;
                        Flow::Cancel
                    }
                    Err(error) => {
                        if matches!(
                            error,
                            ItemUseSubmitError::Unavailable
                                | ItemUseSubmitError::Busy
                                | ItemUseSubmitError::NoSession
                        ) {
                            runtime.push_log(
                                LogLevel::Warn,
                                format!("item use for {item} not dispatched: {error:?}"),
                            );
                        }
                        Flow::Continue
                    }
                }
            }
        }
    }

    fn submit_player_event(&self, kind: PlayerEventKind, uuid: u128, name: &str) {
        let Some(runtime) = self.runtime.get() else {
            return;
        };
        if let Err(error) = runtime.submit_player_event(kind, uuid, name) {
            match error {
                EventSubmitError::Busy => runtime.push_log(
                    LogLevel::Warn,
                    format!("player {} event for {name} dropped: busy", kind.label()),
                ),
                EventSubmitError::UnsupportedProtocol
                | EventSubmitError::Unavailable
                | EventSubmitError::NoSession => {}
            }
        }
    }

    fn build_command_context(
        host: &mut dyn ServerHost,
        event: &RunModCommandEvent<'_>,
    ) -> CommandContext {
        let source_permission_level = event.source.permission().level();
        let player = event.command.player().and_then(|player| {
            let name = player.name(host)?;
            let name = ipc::normalize_reply_text(&name, ipc::MAX_PLAYER_NAME_BYTES).0;
            if name.is_empty() {
                return None;
            }
            let permission_level = player.permission_level(host)?;
            if permission_level > 4 {
                return None;
            }
            let play_time_ticks = player
                .stat(host, StatType::Custom, "minecraft:play_time")
                .filter(|ticks| *ticks >= 0);
            Some(CommandPlayerContext {
                uuid: player.uuid(),
                name,
                permission_level,
                play_time_ticks,
            })
        });
        CommandContext {
            source_permission_level,
            player,
        }
    }

    fn handle_command(&self, host: &mut dyn ServerHost, event: &RunModCommandEvent<'_>) -> Flow {
        let Some(first_literal) = event.command.literals.first().map(String::as_str) else {
            return Flow::Continue;
        };
        if first_literal != "floom" {
            let Some(runtime) = self.runtime.get() else {
                return Flow::Continue;
            };
            if !runtime.is_fabric_command(first_literal) {
                return Flow::Continue;
            }
            let fail = |host: &mut dyn ServerHost, message: &str| {
                let _ = host.commands().failure(Text::literal(message.to_owned()));
                Flow::Cancel
            };
            if let Err(error) = runtime.command_acceptance() {
                return fail(host, error.user_message());
            }
            let command = first_literal.to_owned();
            if let Err(error) = ipc::validate_command_request(&command, &[]) {
                return fail(host, &format!("[FerroLoom] {error}"));
            }
            let context = Self::build_command_context(host, event);
            if !ipc::validate_command_context(&context) {
                return fail(host, "[FerroLoom] contexto de comando inválido");
            }
            let Some(handle) = host.commands().detach_reply() else {
                return fail(host, "[FerroLoom] no disponible");
            };
            return match runtime.submit_command_with_context(handle, &command, &[], Some(&context))
            {
                Ok(_) => Flow::Cancel,
                Err(error) => fail(host, error.user_message()),
            };
        }
        let fail = |host: &mut dyn ServerHost, message: &str| {
            let _ = host.commands().failure(Text::literal(message.to_owned()));
            Flow::Cancel
        };

        if !matches!(event.source, CommandSource::Player { .. }) {
            return fail(host, "[FerroLoom] solo disponible para jugadores");
        }
        let Some(runtime) = self.runtime.get() else {
            return fail(host, "[FerroLoom] no disponible");
        };
        if let Err(error) = runtime.command_acceptance() {
            return fail(host, error.user_message());
        }
        let Some(CommandArgumentValue::String(name)) = event.command.argument("name") else {
            return fail(host, "[FerroLoom] uso: /floom <nombre> [argumentos]");
        };
        let mut args = Vec::new();
        if let Some(argument) = event.command.argument("args") {
            match argument {
                CommandArgumentValue::String(text) => args.push(text.clone()),
                _ => return fail(host, "[FerroLoom] argumento inválido"),
            }
        }
        let command = format!("floom {name}");
        if let Err(error) = ipc::validate_command_request(&command, &args) {
            return fail(host, &format!("[FerroLoom] {error}"));
        }

        let Some(handle) = host.commands().detach_reply() else {
            return fail(host, "[FerroLoom] no disponible");
        };
        match runtime.submit_command(handle, &command, &args) {
            Ok(_) => Flow::Cancel,
            Err(error) => fail(host, error.user_message()),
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

    fn register_commands(&self, _host: &mut dyn ServerHost, event: &mut RegisterCommandsEvent<'_>) {
        // Registered independently of the Java bridge state: the server can ask for the
        // command tree before Java is ready (or on /reload after a failure).
        event.commands.push(Command::new("floom <name:word>"));
        event
            .commands
            .push(Command::new("floom <name:word> <args:text>"));
        if let Some(runtime) = self.runtime.get() {
            for name in runtime.fabric_command_names() {
                event.commands.push(Command::new(&name));
            }
        }
    }

    fn run_mod_command(
        &self,
        host: &mut dyn ServerHost,
        event: &mut RunModCommandEvent<'_>,
    ) -> Flow {
        self.handle_command(host, event)
    }

    fn player_logged_in(&self, _host: &mut dyn ServerHost, event: &mut PlayerLoggedInEvent<'_>) {
        self.submit_player_event(PlayerEventKind::Join, event.player, event.name);
    }

    fn player_logged_out(&self, _host: &mut dyn ServerHost, event: &mut PlayerLoggedOutEvent<'_>) {
        self.submit_player_event(PlayerEventKind::Leave, event.player, event.name);
    }

    fn right_click_item(&self, host: HostSide<'_>, event: &mut RightClickItemEvent<'_>) -> Flow {
        self.handle_right_click_item(host, event)
    }

    fn server_starting(&self, host: &mut dyn ServerHost, _event: &mut ServerStartingEvent) {
        if let Some(runtime) = self.runtime.get() {
            runtime.begin_server_session();
        }
        self.flush_logs(host);
    }

    fn server_started(&self, host: &mut dyn ServerHost, _event: &mut ServerStartedEvent) {
        self.flush_logs(host);
    }

    fn server_tick(&self, host: &mut dyn ServerHost, _event: &mut ServerTickEvent<'_>) {
        if let Some(runtime) = self.runtime.get()
            && runtime.take_fabric_commands_refresh()
        {
            host.commands().refresh_commands();
            runtime.push_log(
                LogLevel::Info,
                "requested command tree refresh for Fabric commands".to_owned(),
            );
        }
        self.flush_logs(host);
        self.drain_command_deliveries(host);
        self.drain_event_deliveries(host);
        self.drain_item_use_deliveries(host);
        self.flush_logs(host);
    }

    fn server_stopping(&self, host: &mut dyn ServerHost, _event: &mut ServerStoppingEvent) {
        if let Some(runtime) = self.runtime.get() {
            runtime.end_server_session();
        }
        self.flush_logs(host);
    }

    fn server_stopped(&self, host: &mut dyn ServerHost, _event: &mut ServerStoppedEvent) {
        if let Some(runtime) = self.runtime.get() {
            runtime.end_server_session();
        }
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
        let _guard = crate::test_support::lock_script_spawn();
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
