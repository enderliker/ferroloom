//! JVM bridge supervisor: process lifecycle, concurrent pipe readers, bounded logs,
//! protocol event handling and shutdown with a timeout.

use std::collections::{HashMap, VecDeque};
use std::ffi::OsStr;
use std::io::{BufRead, BufReader, Read, Write};
use std::path::{Path, PathBuf};
use std::process::{ChildStdin, Command, ExitStatus, Stdio};
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::mpsc::{self, Receiver, RecvTimeoutError, Sender};
use std::sync::{Arc, Condvar, Mutex, MutexGuard};
use std::thread::{self, JoinHandle};
use std::time::{Duration, Instant};

use mod_api::CommandReplyHandle;

use crate::config::Config;
use crate::ipc::{
    self, CommandResponse, Event, EventResponse, ItemAction, ItemUseResponse, LogLevel,
    PlayerEventKind,
};

pub const DEFAULT_SHUTDOWN_TIMEOUT: Duration = Duration::from_secs(5);
pub const COMMAND_TIMEOUT: Duration = Duration::from_secs(5);
pub const EVENT_TIMEOUT: Duration = Duration::from_secs(5);
pub const ITEM_USE_TIMEOUT: Duration = Duration::from_secs(5);
pub const MAX_IN_FLIGHT_COMMANDS: usize = 32;
pub const MAX_COMMAND_DELIVERIES_PER_TICK: usize = 32;
pub const MAX_IN_FLIGHT_EVENTS: usize = 32;
pub const MAX_EVENT_DELIVERIES_PER_TICK: usize = 32;
pub const MAX_IN_FLIGHT_ITEM_USES: usize = 32;
pub const MAX_ITEM_USE_DELIVERIES_PER_TICK: usize = 32;
const COMMAND_DELIVERIES_MAX: usize = 64;
const EVENT_DELIVERIES_MAX: usize = 64;
const ITEM_USE_DELIVERIES_MAX: usize = 64;
const PRE_READY_EVENTS_MAX: usize = 64;
const OUTBOUND_MAX_LINES: usize = 64;
const BUFFER_MAX_LINES: usize = 1024;
const BUFFER_MAX_BYTES: usize = 256 * 1024;
const SINGLE_LINE_MAX_BYTES: usize = 4096;
const POLL_INTERVAL: Duration = Duration::from_millis(20);

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct CommandDelivery {
    pub handle: CommandReplyHandle,
    pub text: String,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum CommandSubmitError {
    Unavailable,
    UnsupportedProtocol,
    NoSession,
    Busy,
}

impl CommandSubmitError {
    pub fn user_message(self) -> &'static str {
        match self {
            Self::Unavailable | Self::NoSession => "[FerroLoom] no disponible",
            Self::UnsupportedProtocol => "[FerroLoom] no disponible (bridge incompatible)",
            Self::Busy => "[FerroLoom] ocupado: demasiadas peticiones en curso",
        }
    }
}

#[derive(Debug)]
struct PendingRequest {
    handle: CommandReplyHandle,
    deadline: Instant,
    session: u64,
}

struct CommandState {
    next_id: u64,
    session: u64,
    session_open: bool,
    pending: HashMap<u64, PendingRequest>,
    deliveries: VecDeque<CommandDelivery>,
}

impl CommandState {
    fn new() -> Self {
        Self {
            next_id: 1,
            session: 0,
            session_open: false,
            pending: HashMap::new(),
            deliveries: VecDeque::new(),
        }
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct EventDelivery {
    pub kind: PlayerEventKind,
    pub player_session: u64,
    pub player_uuid: u128,
    pub text: String,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum EventSubmitError {
    Unavailable,
    UnsupportedProtocol,
    NoSession,
    Busy,
}

#[derive(Debug, Clone)]
struct QueuedEvent {
    id: u64,
    kind: PlayerEventKind,
    player_session: u64,
    uuid: u128,
    name: String,
}

#[derive(Debug)]
struct PendingEvent {
    kind: PlayerEventKind,
    player_session: u64,
    uuid: u128,
    deadline: Instant,
    world_session: u64,
}

#[derive(Debug, Clone, Copy)]
struct PlayerSessionRecord {
    id: u64,
    active: bool,
}

struct EventState {
    next_id: u64,
    next_player_session: u64,
    world_session: u64,
    session_open: bool,
    pre_ready: VecDeque<QueuedEvent>,
    pre_ready_dropped: u64,
    pending: HashMap<u64, PendingEvent>,
    deliveries: VecDeque<EventDelivery>,
    player_sessions: HashMap<u128, PlayerSessionRecord>,
    unsupported_warned: bool,
}

impl EventState {
    fn new() -> Self {
        Self {
            next_id: 1,
            next_player_session: 1,
            world_session: 0,
            session_open: false,
            pre_ready: VecDeque::new(),
            pre_ready_dropped: 0,
            pending: HashMap::new(),
            deliveries: VecDeque::new(),
            player_sessions: HashMap::new(),
            unsupported_warned: false,
        }
    }

    fn next_id(&mut self) -> u64 {
        next_nonzero(&mut self.next_id)
    }

    fn next_player_session(&mut self) -> u64 {
        next_nonzero(&mut self.next_player_session)
    }

    fn note_player_event(&mut self, kind: PlayerEventKind, uuid: u128) -> u64 {
        match kind {
            PlayerEventKind::Join => {
                let id = self.next_player_session();
                self.player_sessions
                    .insert(uuid, PlayerSessionRecord { id, active: true });
                id
            }
            PlayerEventKind::Leave => {
                if let Some(record) = self.player_sessions.get_mut(&uuid) {
                    record.active = false;
                    record.id
                } else {
                    let id = self.next_player_session();
                    self.player_sessions
                        .insert(uuid, PlayerSessionRecord { id, active: false });
                    id
                }
            }
        }
    }
}

fn next_nonzero(counter: &mut u64) -> u64 {
    let value = *counter;
    *counter = counter.wrapping_add(1);
    if *counter == 0 {
        *counter = 1;
    }
    value
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ItemUseDelivery {
    pub player_uuid: u128,
    pub player_session: u64,
    pub messages: Vec<String>,
    pub actions: Vec<ItemAction>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ItemUseSubmitError {
    Unavailable,
    UnsupportedProtocol,
    NoSession,
    Busy,
    NotSupported,
}

#[derive(Debug)]
struct PendingItemUse {
    item: String,
    uuid: u128,
    player_session: u64,
    deadline: Instant,
    world_session: u64,
}

struct ItemUseState {
    next_id: u64,
    session: u64,
    session_open: bool,
    pending: HashMap<u64, PendingItemUse>,
    deliveries: VecDeque<ItemUseDelivery>,
}

impl ItemUseState {
    fn new() -> Self {
        Self {
            next_id: 1,
            session: 0,
            session_open: false,
            pending: HashMap::new(),
            deliveries: VecDeque::new(),
        }
    }

    fn next_id(&mut self) -> u64 {
        next_nonzero(&mut self.next_id)
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct LogEntry {
    pub level: LogLevel,
    pub line: String,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum BridgeState {
    Starting,
    Ready,
    Failed,
    Stopped,
}

struct LogBuffer {
    entries: VecDeque<LogEntry>,
    max_lines: usize,
    max_bytes: usize,
    bytes: usize,
    dropped: u64,
}

impl LogBuffer {
    fn new(max_lines: usize, max_bytes: usize) -> Self {
        Self {
            entries: VecDeque::new(),
            max_lines,
            max_bytes,
            bytes: 0,
            dropped: 0,
        }
    }

    fn push(&mut self, level: LogLevel, line: String) {
        let max_single = self.max_bytes.min(SINGLE_LINE_MAX_BYTES);
        let line = truncate_utf8(&line, max_single);
        let bytes = line.len();

        self.entries.push_back(LogEntry { level, line });
        self.bytes += bytes;

        while self.entries.len() > self.max_lines || self.bytes > self.max_bytes {
            let Some(oldest) = self.entries.pop_front() else {
                break;
            };
            self.bytes -= oldest.line.len();
            self.dropped += 1;
        }
    }

    fn drain(&mut self) -> Vec<LogEntry> {
        let mut drained = Vec::with_capacity(self.entries.len() + 1);
        if self.dropped > 0 {
            drained.push(LogEntry {
                level: LogLevel::Warn,
                line: format!(
                    "log buffer overflow: {} older line(s) dropped",
                    self.dropped
                ),
            });
            self.dropped = 0;
        }
        drained.extend(self.entries.drain(..));
        self.bytes = 0;
        drained
    }

    #[cfg(test)]
    fn len(&self) -> usize {
        self.entries.len()
    }
}

fn truncate_utf8(text: &str, max_bytes: usize) -> String {
    if text.len() <= max_bytes {
        return text.to_owned();
    }
    if max_bytes < 3 {
        return String::new();
    }
    let mut end = max_bytes - 3;
    while end > 0 && !text.is_char_boundary(end) {
        end -= 1;
    }
    format!("{}...", &text[..end])
}

struct FabricCommandState {
    names: Vec<String>,
    refresh_pending: bool,
    session_open: bool,
}

impl FabricCommandState {
    fn new() -> Self {
        Self {
            names: Vec::new(),
            refresh_pending: false,
            session_open: false,
        }
    }
}

#[derive(Default)]
struct OutboundState {
    queue: VecDeque<String>,
    shutdown: bool,
    closed: bool,
}

struct ProcessControl {
    stdin: Mutex<Option<ChildStdin>>,
    outbound: Mutex<OutboundState>,
    wake: Condvar,
}

impl ProcessControl {
    fn new(stdin: ChildStdin) -> Self {
        Self {
            stdin: Mutex::new(Some(stdin)),
            outbound: Mutex::new(OutboundState::default()),
            wake: Condvar::new(),
        }
    }

    fn start_writer(self: &Arc<Self>) -> std::io::Result<JoinHandle<()>> {
        let control = Arc::clone(self);
        thread::Builder::new()
            .name("ferroloom-writer".to_owned())
            .spawn(move || writer_loop(control))
    }

    fn can_enqueue(&self) -> bool {
        let outbound = lock(&self.outbound);
        !outbound.shutdown && !outbound.closed && outbound.queue.len() < OUTBOUND_MAX_LINES
    }

    fn try_enqueue_request(&self, line: String) -> Result<(), ()> {
        let mut outbound = lock(&self.outbound);
        if outbound.shutdown || outbound.closed || outbound.queue.len() >= OUTBOUND_MAX_LINES {
            return Err(());
        }
        outbound.queue.push_back(line);
        self.wake.notify_one();
        Ok(())
    }

    fn send_shutdown(&self) {
        let mut outbound = lock(&self.outbound);
        if outbound.shutdown {
            return;
        }
        outbound.shutdown = true;
        outbound.queue.clear();
        self.wake.notify_one();
    }

    fn close_stdin(&self) {
        let mut outbound = lock(&self.outbound);
        outbound.closed = true;
        outbound.queue.clear();
        self.wake.notify_one();
    }
}

fn writer_loop(control: Arc<ProcessControl>) {
    enum Action {
        Write(String),
        Shutdown,
        Exit,
    }
    let mut shutdown_sent = false;
    loop {
        let action = {
            let mut outbound = lock(&control.outbound);
            loop {
                if outbound.shutdown {
                    if shutdown_sent {
                        break Action::Exit;
                    }
                    shutdown_sent = true;
                    break Action::Shutdown;
                }
                if outbound.closed {
                    break Action::Exit;
                }
                if let Some(line) = outbound.queue.pop_front() {
                    break Action::Write(line);
                }
                outbound = control
                    .wake
                    .wait(outbound)
                    .unwrap_or_else(|poisoned| poisoned.into_inner());
            }
        };

        match action {
            Action::Write(line) => {
                let mut guard = lock(&control.stdin);
                let write_failed = match guard.as_mut() {
                    Some(stdin) => stdin
                        .write_all(line.as_bytes())
                        .and_then(|_| stdin.write_all(b"\n"))
                        .and_then(|_| stdin.flush())
                        .is_err(),
                    None => false,
                };
                if write_failed {
                    guard.take();
                }
            }
            Action::Shutdown => {
                let mut guard = lock(&control.stdin);
                if let Some(mut stdin) = guard.take() {
                    let _ = stdin.write_all(ipc::SHUTDOWN_COMMAND.as_bytes());
                    let _ = stdin.flush();
                    // `stdin` is dropped here, closing the pipe and delivering EOF too.
                }
            }
            Action::Exit => {
                let mut guard = lock(&control.stdin);
                guard.take();
                return;
            }
        }
    }
}

/// Shared state between the native hooks and the supervisor thread.
pub struct BridgeRuntime {
    logs: Mutex<LogBuffer>,
    state: Mutex<BridgeState>,
    state_changed: Condvar,
    shutdown_requested: AtomicBool,
    protocol: AtomicU64,
    commands: Mutex<CommandState>,
    events: Mutex<EventState>,
    fabric_commands: Mutex<FabricCommandState>,
    item_behaviors: Mutex<Vec<String>>,
    item_uses: Mutex<ItemUseState>,
    control: Mutex<Option<Arc<ProcessControl>>>,
}

impl Default for BridgeRuntime {
    fn default() -> Self {
        Self::new()
    }
}

impl BridgeRuntime {
    pub fn new() -> Self {
        Self {
            logs: Mutex::new(LogBuffer::new(BUFFER_MAX_LINES, BUFFER_MAX_BYTES)),
            state: Mutex::new(BridgeState::Starting),
            state_changed: Condvar::new(),
            shutdown_requested: AtomicBool::new(false),
            protocol: AtomicU64::new(0),
            commands: Mutex::new(CommandState::new()),
            events: Mutex::new(EventState::new()),
            fabric_commands: Mutex::new(FabricCommandState::new()),
            item_behaviors: Mutex::new(Vec::new()),
            item_uses: Mutex::new(ItemUseState::new()),
            control: Mutex::new(None),
        }
    }

    /// Adds a log line to the bounded buffer. Errors are also written to stderr
    /// immediately so they are not lost if no world is ever opened.
    pub fn push_log(&self, level: LogLevel, line: impl Into<String>) {
        let line = line.into();
        if level == LogLevel::Error {
            eprintln!("[ferroloom] ERROR {line}");
        }
        lock(&self.logs).push(level, line);
    }

    /// Drains buffered log lines for forwarding to `host.messages().console_log`.
    pub fn drain_logs(&self) -> Vec<LogEntry> {
        lock(&self.logs).drain()
    }

    pub fn state(&self) -> BridgeState {
        *lock(&self.state)
    }

    pub fn is_ready(&self) -> bool {
        self.state() == BridgeState::Ready
    }

    pub fn is_finished(&self) -> bool {
        matches!(self.state(), BridgeState::Failed | BridgeState::Stopped)
    }

    /// Marks the runtime as failed without a running JVM.
    pub fn fail(&self, line: impl Into<String>) {
        self.push_log(LogLevel::Error, line);
        self.set_state(BridgeState::Failed);
    }

    /// Waits until the supervisor finishes or the timeout expires.
    pub fn wait_for_finished(&self, timeout: Duration) -> bool {
        self.wait_for_state(timeout, |state| {
            matches!(state, BridgeState::Failed | BridgeState::Stopped)
        })
    }

    /// Waits until the bridge reports ready or finishes early.
    pub fn wait_for_ready(&self, timeout: Duration) -> bool {
        let deadline = Instant::now() + timeout;
        let mut state = lock(&self.state);
        loop {
            match *state {
                BridgeState::Ready => return true,
                BridgeState::Failed | BridgeState::Stopped => return false,
                BridgeState::Starting => {}
            }
            let now = Instant::now();
            if now >= deadline {
                return false;
            }
            let (next, _) = match self.state_changed.wait_timeout(state, deadline - now) {
                Ok(result) => result,
                Err(poisoned) => poisoned.into_inner(),
            };
            state = next;
        }
    }

    fn wait_for_state(&self, timeout: Duration, predicate: impl Fn(BridgeState) -> bool) -> bool {
        let deadline = Instant::now() + timeout;
        let mut state = lock(&self.state);
        loop {
            if predicate(*state) {
                return true;
            }
            let now = Instant::now();
            if now >= deadline {
                return false;
            }
            let (next, _) = match self.state_changed.wait_timeout(state, deadline - now) {
                Ok(result) => result,
                Err(poisoned) => poisoned.into_inner(),
            };
            state = next;
        }
    }

    fn set_state(&self, new_state: BridgeState) {
        let mut state = lock(&self.state);
        if *state != new_state {
            *state = new_state;
            self.state_changed.notify_all();
        }
    }

    /// Requests a clean shutdown of the bridge JVM (writes `shutdown` and closes stdin).
    pub fn request_shutdown(&self) {
        self.shutdown_requested.store(true, Ordering::SeqCst);
        let control = lock(&self.control).clone();
        if let Some(control) = control {
            control.send_shutdown();
        }
    }

    fn shutdown_requested(&self) -> bool {
        self.shutdown_requested.load(Ordering::SeqCst)
    }

    fn install_control(&self, control: Arc<ProcessControl>) {
        *lock(&self.control) = Some(control.clone());
        if self.shutdown_requested() {
            control.send_shutdown();
        }
    }

    fn set_protocol(&self, version: u64) {
        self.protocol.store(version, Ordering::SeqCst);
    }

    fn protocol(&self) -> u64 {
        self.protocol.load(Ordering::SeqCst)
    }

    /// Marks the start of a new world/server session; pending command/event replies from
    /// an earlier world are discarded and ids continue increasing (never reused).
    pub fn begin_server_session(&self) {
        {
            let mut commands = lock(&self.commands);
            commands.session = commands.session.wrapping_add(1);
            commands.session_open = true;
            commands.pending.clear();
            commands.deliveries.clear();
        }
        {
            let mut fabric = lock(&self.fabric_commands);
            fabric.session_open = true;
        }
        {
            let mut item_uses = lock(&self.item_uses);
            item_uses.session = item_uses.session.wrapping_add(1);
            item_uses.session_open = true;
            item_uses.pending.clear();
            item_uses.deliveries.clear();
        }
        let mut events = lock(&self.events);
        events.world_session = events.world_session.wrapping_add(1);
        events.session_open = true;
        events.pending.clear();
        events.deliveries.clear();
        events.pre_ready.clear();
        events.pre_ready_dropped = 0;
        events.player_sessions.clear();
        events.unsupported_warned = false;
    }

    /// Marks the world/server session closed and drops every pending or undelivered reply.
    pub fn end_server_session(&self) {
        {
            let mut commands = lock(&self.commands);
            commands.session_open = false;
            commands.pending.clear();
            commands.deliveries.clear();
        }
        {
            let mut fabric = lock(&self.fabric_commands);
            fabric.session_open = false;
            fabric.refresh_pending = false;
        }
        {
            let mut item_uses = lock(&self.item_uses);
            item_uses.session_open = false;
            item_uses.pending.clear();
            item_uses.deliveries.clear();
        }
        let mut events = lock(&self.events);
        events.session_open = false;
        events.pending.clear();
        events.deliveries.clear();
        events.pre_ready.clear();
        events.pre_ready_dropped = 0;
        events.player_sessions.clear();
    }

    /// Stores the root command literals announced by Fabric command registration
    /// callbacks. Only safe single-word lowercase command names are accepted.
    pub fn handle_fabric_commands(&self, commands: Vec<String>) {
        let mut accepted = Vec::new();
        let mut rejected = 0usize;
        for raw in commands {
            let (name, _) = ipc::normalize_reply_text(&raw, ipc::MAX_FABRIC_COMMAND_NAME_BYTES);
            if !ipc::validate_fabric_command_name(&name) || name == "floom" {
                rejected += 1;
                continue;
            }
            if !accepted.contains(&name) {
                accepted.push(name);
            }
        }
        let mut state = lock(&self.fabric_commands);
        let changed = state.names != accepted;
        if changed {
            state.names = accepted;
            if state.session_open {
                state.refresh_pending = true;
            }
        }
        let names = state.names.clone();
        drop(state);
        self.push_log(
            LogLevel::Info,
            format!(
                "fabric commands registered: {} ({} rejected)",
                if names.is_empty() {
                    "(none)".to_owned()
                } else {
                    names.join(", ")
                },
                rejected
            ),
        );
    }

    /// Snapshot of Fabric command names for `register_commands`.
    pub fn fabric_command_names(&self) -> Vec<String> {
        lock(&self.fabric_commands).names.clone()
    }

    pub fn is_fabric_command(&self, name: &str) -> bool {
        lock(&self.fabric_commands)
            .names
            .iter()
            .any(|candidate| candidate == name)
    }

    /// Returns true once per new command list when the bridge is ready and a world is
    /// open; the server tick calls `host.commands().refresh_commands()` in that case.
    pub fn take_fabric_commands_refresh(&self) -> bool {
        if !self.is_ready() {
            return false;
        }
        let mut state = lock(&self.fabric_commands);
        if state.session_open && state.refresh_pending {
            state.refresh_pending = false;
            true
        } else {
            false
        }
    }

    /// Stores the item IDs whose Java Item.use override can be invoked by the bridge.
    pub fn handle_fabric_item_behaviors(&self, items: Vec<String>) {
        let mut accepted = Vec::new();
        let mut rejected = 0usize;
        for raw in items {
            let id = raw.trim().to_owned();
            if !ipc::validate_item_id(&id) {
                rejected += 1;
                continue;
            }
            if !accepted.contains(&id) {
                accepted.push(id);
            }
        }
        *lock(&self.item_behaviors) = accepted.clone();
        self.push_log(
            LogLevel::Info,
            format!(
                "fabric item behaviors registered: {} ({} rejected)",
                if accepted.is_empty() {
                    "(none)".to_owned()
                } else {
                    accepted.join(", ")
                },
                rejected
            ),
        );
    }

    pub fn has_item_behavior(&self, item: &str) -> bool {
        lock(&self.item_behaviors)
            .iter()
            .any(|candidate| candidate == item)
    }

    /// The active join session of an online player, if any.
    pub fn current_player_session(&self, uuid: u128) -> Option<u64> {
        let events = lock(&self.events);
        events
            .player_sessions
            .get(&uuid)
            .filter(|record| record.active)
            .map(|record| record.id)
    }

    pub fn is_player_session_active(&self, uuid: u128, session: u64) -> bool {
        self.current_player_session(uuid) == Some(session)
    }

    pub fn item_use_acceptance(&self, item: &str) -> Result<(), ItemUseSubmitError> {
        if self.state() != BridgeState::Ready {
            return Err(ItemUseSubmitError::Unavailable);
        }
        if self.protocol() < ipc::ITEM_USE_PROTOCOL_VERSION {
            return Err(ItemUseSubmitError::UnsupportedProtocol);
        }
        if !self.has_item_behavior(item) {
            return Err(ItemUseSubmitError::NotSupported);
        }
        let item_uses = lock(&self.item_uses);
        if !item_uses.session_open {
            return Err(ItemUseSubmitError::NoSession);
        }
        if item_uses.pending.len() >= MAX_IN_FLIGHT_ITEM_USES
            || item_uses.deliveries.len() >= ITEM_USE_DELIVERIES_MAX
        {
            return Err(ItemUseSubmitError::Busy);
        }
        let control = lock(&self.control).clone();
        match control {
            Some(control) if control.can_enqueue() => Ok(()),
            Some(_) => Err(ItemUseSubmitError::Busy),
            None => Err(ItemUseSubmitError::Unavailable),
        }
    }

    /// Enqueues a Java Item.use request without waiting for the reply.
    pub fn submit_item_use(
        &self,
        item: &str,
        hand: &str,
        uuid: u128,
        name: &str,
        player_pos: [i32; 3],
        player_session: u64,
    ) -> Result<u64, ItemUseSubmitError> {
        if self.state() != BridgeState::Ready {
            return Err(ItemUseSubmitError::Unavailable);
        }
        if self.protocol() < ipc::ITEM_USE_PROTOCOL_VERSION {
            return Err(ItemUseSubmitError::UnsupportedProtocol);
        }
        if !ipc::validate_item_id(item) || !matches!(hand, "main" | "off") {
            return Err(ItemUseSubmitError::NotSupported);
        }
        if !self.has_item_behavior(item) {
            return Err(ItemUseSubmitError::NotSupported);
        }
        if !self.is_player_session_active(uuid, player_session) {
            return Err(ItemUseSubmitError::NoSession);
        }
        let control = lock(&self.control)
            .clone()
            .ok_or(ItemUseSubmitError::Unavailable)?;
        let name = ipc::normalize_reply_text(name, ipc::MAX_PLAYER_NAME_BYTES).0;
        let name = if name.is_empty() {
            "Player".to_owned()
        } else {
            name
        };
        let mut item_uses = lock(&self.item_uses);
        if !item_uses.session_open {
            return Err(ItemUseSubmitError::NoSession);
        }
        if item_uses.pending.len() >= MAX_IN_FLIGHT_ITEM_USES
            || item_uses.deliveries.len() >= ITEM_USE_DELIVERIES_MAX
        {
            return Err(ItemUseSubmitError::Busy);
        }
        let id = item_uses.next_id();
        let session = item_uses.session;
        let line = ipc::encode_item_use_request(
            id,
            item,
            hand,
            &ipc::format_uuid(uuid),
            &name,
            player_pos,
        );
        item_uses.pending.insert(
            id,
            PendingItemUse {
                item: item.to_owned(),
                uuid,
                player_session,
                deadline: Instant::now() + ITEM_USE_TIMEOUT,
                world_session: session,
            },
        );
        if control.try_enqueue_request(line).is_err() {
            item_uses.pending.remove(&id);
            return Err(ItemUseSubmitError::Busy);
        }
        Ok(id)
    }

    fn handle_item_use_response(&self, response: ItemUseResponse) {
        let id = response.id();
        let mut warning: Option<String> = None;
        let mut item_uses = lock(&self.item_uses);
        let Some(pending) = item_uses.pending.remove(&id) else {
            drop(item_uses);
            self.push_log(
                LogLevel::Info,
                format!("item use response ignored: id={id} (late or unknown)"),
            );
            return;
        };
        if !item_uses.session_open || pending.world_session != item_uses.session {
            drop(item_uses);
            self.push_log(
                LogLevel::Info,
                format!("item use response ignored: id={id} (session closed)"),
            );
            return;
        }
        if !self.is_player_session_active(pending.uuid, pending.player_session) {
            drop(item_uses);
            self.push_log(
                LogLevel::Info,
                format!("item use response ignored: id={id} (stale player session)"),
            );
            return;
        }
        match response {
            ItemUseResponse::Ok {
                result,
                messages,
                actions,
                ..
            } => {
                let (result, _) = ipc::normalize_reply_text(&result, 64);
                self.push_log(
                    LogLevel::Info,
                    format!(
                        "item use ok: id={id} item={} result={} messages={} actions={}",
                        pending.item,
                        if result.is_empty() {
                            "unknown"
                        } else {
                            &result
                        },
                        messages.len(),
                        actions.len()
                    ),
                );
                let mut delivered_messages = Vec::new();
                for raw in messages {
                    let (text, was_truncated) =
                        ipc::normalize_reply_text(&raw, ipc::MAX_REPLY_BYTES);
                    if was_truncated {
                        warning = Some(format!(
                            "item use response id={id} truncated to fit chat limit"
                        ));
                    }
                    if !text.is_empty() {
                        delivered_messages.push(text);
                    }
                }
                if !delivered_messages.is_empty() || !actions.is_empty() {
                    if item_uses.deliveries.len() >= ITEM_USE_DELIVERIES_MAX {
                        warning = Some(format!("item use delivery queue full; dropping id={id}"));
                    } else {
                        item_uses.deliveries.push_back(ItemUseDelivery {
                            player_uuid: pending.uuid,
                            player_session: pending.player_session,
                            messages: delivered_messages,
                            actions,
                        });
                    }
                }
            }
            ItemUseResponse::Error { code, message, .. } => {
                let (code, _) = ipc::normalize_reply_text(&code, 64);
                let (message, _) = ipc::normalize_reply_text(&message, ipc::MAX_ERROR_BYTES);
                let code = if code.is_empty() {
                    "ERROR".to_owned()
                } else {
                    code
                };
                let line = if message.is_empty() {
                    format!("[FerroLoom] uso de ítem falló ({code})")
                } else {
                    format!("[FerroLoom] uso de ítem falló ({code}): {message}")
                };
                self.push_log(
                    LogLevel::Warn,
                    format!(
                        "item use error: id={id} item={} code={code}: {message}",
                        pending.item
                    ),
                );
                if item_uses.deliveries.len() < ITEM_USE_DELIVERIES_MAX {
                    item_uses.deliveries.push_back(ItemUseDelivery {
                        player_uuid: pending.uuid,
                        player_session: pending.player_session,
                        messages: vec![line],
                        actions: Vec::new(),
                    });
                } else {
                    warning = Some(format!("item use delivery queue full; dropping id={id}"));
                }
            }
        }
        drop(item_uses);
        if let Some(warning) = warning {
            self.push_log(LogLevel::Warn, warning);
        }
    }

    /// Moves expired item uses to error deliveries and returns up to `max` player messages.
    pub fn drain_item_use_work(&self, now: Instant, max: usize) -> Vec<ItemUseDelivery> {
        let mut item_uses = lock(&self.item_uses);
        if !item_uses.session_open {
            item_uses.pending.clear();
            item_uses.deliveries.clear();
            return Vec::new();
        }
        let expired: Vec<u64> = item_uses
            .pending
            .iter()
            .filter(|(_, pending)| pending.deadline <= now)
            .map(|(id, _)| *id)
            .collect();
        let mut timeouts = Vec::with_capacity(expired.len());
        for id in expired {
            if let Some(pending) = item_uses.pending.remove(&id) {
                timeouts.push(format!("item use timed out: id={id} item={}", pending.item));
                if item_uses.deliveries.len() < ITEM_USE_DELIVERIES_MAX {
                    item_uses.deliveries.push_back(ItemUseDelivery {
                        player_uuid: pending.uuid,
                        player_session: pending.player_session,
                        messages: vec![
                            "[FerroLoom] el uso de ítem no respondió a tiempo".to_owned(),
                        ],
                        actions: Vec::new(),
                    });
                }
            }
        }
        let mut out = Vec::new();
        let mut stale = 0usize;
        while out.len() < max {
            let Some(delivery) = item_uses.deliveries.pop_front() else {
                break;
            };
            if self.is_player_session_active(delivery.player_uuid, delivery.player_session) {
                out.push(delivery);
            } else {
                stale += 1;
            }
        }
        drop(item_uses);
        for line in timeouts {
            self.push_log(LogLevel::Warn, line);
        }
        if stale > 0 {
            self.push_log(
                LogLevel::Info,
                format!("item use delivery discarded: {stale} stale player session(s)"),
            );
        }
        out
    }

    fn fail_pending_item_uses(&self) {
        let mut item_uses = lock(&self.item_uses);
        let pending = item_uses.pending.len();
        item_uses.pending.clear();
        item_uses.deliveries.clear();
        item_uses.session_open = false;
        drop(item_uses);
        if pending > 0 {
            self.push_log(
                LogLevel::Warn,
                format!("item uses discarded on bridge exit: {pending} pending"),
            );
        }
    }

    /// Checks whether a new command can be sent without waiting or detaching a reply handle.
    pub fn command_acceptance(&self) -> Result<(), CommandSubmitError> {
        if self.state() != BridgeState::Ready {
            return Err(CommandSubmitError::Unavailable);
        }
        if self.protocol() < ipc::COMMAND_PROTOCOL_VERSION {
            return Err(CommandSubmitError::UnsupportedProtocol);
        }
        let commands = lock(&self.commands);
        if !commands.session_open {
            return Err(CommandSubmitError::NoSession);
        }
        if commands.pending.len() >= MAX_IN_FLIGHT_COMMANDS
            || commands.deliveries.len() >= COMMAND_DELIVERIES_MAX
        {
            return Err(CommandSubmitError::Busy);
        }
        let control = lock(&self.control).clone();
        match control {
            Some(control) if control.can_enqueue() => Ok(()),
            Some(_) => Err(CommandSubmitError::Busy),
            None => Err(CommandSubmitError::Unavailable),
        }
    }

    /// Enqueues a command request for the Java bridge and records the reply handle under a
    /// monotonically increasing request id. Never performs pipe I/O on the calling thread.
    pub fn submit_command(
        &self,
        handle: CommandReplyHandle,
        command: &str,
        args: &[String],
    ) -> Result<u64, CommandSubmitError> {
        self.submit_command_inner(handle, command, args, None)
    }

    /// Enqueues a command with optional player/source context. A bridge older than
    /// protocol 6 receives the legacy request without context.
    pub fn submit_command_with_context(
        &self,
        handle: CommandReplyHandle,
        command: &str,
        args: &[String],
        context: Option<&ipc::CommandContext>,
    ) -> Result<u64, CommandSubmitError> {
        self.submit_command_inner(handle, command, args, context)
    }

    fn submit_command_inner(
        &self,
        handle: CommandReplyHandle,
        command: &str,
        args: &[String],
        context: Option<&ipc::CommandContext>,
    ) -> Result<u64, CommandSubmitError> {
        if self.state() != BridgeState::Ready {
            return Err(CommandSubmitError::Unavailable);
        }
        if self.protocol() < ipc::COMMAND_PROTOCOL_VERSION {
            return Err(CommandSubmitError::UnsupportedProtocol);
        }
        let control = lock(&self.control)
            .clone()
            .ok_or(CommandSubmitError::Unavailable)?;
        let mut commands = lock(&self.commands);
        if !commands.session_open {
            return Err(CommandSubmitError::NoSession);
        }
        if commands.pending.len() >= MAX_IN_FLIGHT_COMMANDS
            || commands.deliveries.len() >= COMMAND_DELIVERIES_MAX
        {
            return Err(CommandSubmitError::Busy);
        }
        let id = commands.next_id;
        commands.next_id = commands.next_id.wrapping_add(1);
        if commands.next_id == 0 {
            commands.next_id = 1;
        }
        let session = commands.session;
        let context = if self.protocol() >= ipc::COMMAND_CONTEXT_PROTOCOL_VERSION {
            context
        } else {
            None
        };
        let line = ipc::encode_command_request(id, command, args, context);
        commands.pending.insert(
            id,
            PendingRequest {
                handle,
                deadline: Instant::now() + COMMAND_TIMEOUT,
                session,
            },
        );
        if control.try_enqueue_request(line).is_err() {
            commands.pending.remove(&id);
            return Err(CommandSubmitError::Busy);
        }
        Ok(id)
    }

    /// Records a player join/leave and queues it for Java. Never blocks the server:
    /// before ready it goes into a bounded FIFO backlog; after ready it goes to the
    /// outbound writer queue. Player entry sessions are assigned monotonically here.
    pub fn submit_player_event(
        &self,
        kind: PlayerEventKind,
        uuid: u128,
        name: &str,
    ) -> Result<u64, EventSubmitError> {
        let state = self.state();
        let protocol = self.protocol();
        let control = lock(&self.control).clone();
        let name = ipc::normalize_reply_text(name, ipc::MAX_PLAYER_NAME_BYTES).0;
        let mut overflow_notice = None;
        let mut warning = None;
        let result = {
            let mut events = lock(&self.events);
            if !events.session_open {
                Err(EventSubmitError::NoSession)
            } else if matches!(state, BridgeState::Failed | BridgeState::Stopped) {
                Err(EventSubmitError::Unavailable)
            } else if state == BridgeState::Ready && protocol < ipc::EVENT_PROTOCOL_VERSION {
                if !events.unsupported_warned {
                    events.unsupported_warned = true;
                    warning = Some(
                        "bridge protocol does not support player events; events will be dropped"
                            .to_owned(),
                    );
                }
                Err(EventSubmitError::UnsupportedProtocol)
            } else {
                let id = events.next_id();
                let player_session = events.note_player_event(kind, uuid);
                let queued = QueuedEvent {
                    id,
                    kind,
                    player_session,
                    uuid,
                    name,
                };
                if state != BridgeState::Ready {
                    if events.pre_ready.len() >= PRE_READY_EVENTS_MAX {
                        events.pre_ready.pop_front();
                        events.pre_ready_dropped += 1;
                        overflow_notice = Some(events.pre_ready_dropped);
                    }
                    events.pre_ready.push_back(queued);
                    Ok(id)
                } else if events.pending.len() >= MAX_IN_FLIGHT_EVENTS
                    || events.deliveries.len() >= EVENT_DELIVERIES_MAX
                {
                    Err(EventSubmitError::Busy)
                } else if let Some(control) = control {
                    let line = ipc::encode_event_request(
                        id,
                        kind,
                        player_session,
                        &ipc::format_uuid(uuid),
                        &queued.name,
                    );
                    let world_session = events.world_session;
                    events.pending.insert(
                        id,
                        PendingEvent {
                            kind,
                            player_session,
                            uuid,
                            deadline: Instant::now() + EVENT_TIMEOUT,
                            world_session,
                        },
                    );
                    if control.try_enqueue_request(line).is_err() {
                        events.pending.remove(&id);
                        Err(EventSubmitError::Busy)
                    } else {
                        Ok(id)
                    }
                } else {
                    Err(EventSubmitError::Unavailable)
                }
            }
        };
        if let Some(count) = overflow_notice {
            self.push_log(
                LogLevel::Warn,
                format!("player event queue before ready full: {count} event(s) dropped"),
            );
        }
        if let Some(warning) = warning {
            self.push_log(LogLevel::Warn, warning);
        }
        result
    }

    /// Flushes the pre-ready player-event backlog in order once the bridge is ready
    /// and speaks protocol >= 3. Called on the supervisor thread, never blocks on Java.
    pub fn flush_pre_ready_events(&self) {
        let protocol = self.protocol();
        let control = lock(&self.control).clone();
        let mut warning = None;
        let mut events = lock(&self.events);
        if !events.session_open {
            events.pre_ready.clear();
            return;
        }
        if protocol < ipc::EVENT_PROTOCOL_VERSION {
            let queued = events.pre_ready.len();
            events.pre_ready.clear();
            if !events.unsupported_warned && queued > 0 {
                events.unsupported_warned = true;
                warning = Some(format!(
                    "bridge protocol does not support player events; {queued} queued event(s) dropped"
                ));
            }
            drop(events);
            if let Some(warning) = warning {
                self.push_log(LogLevel::Warn, warning);
            }
            return;
        }
        let Some(control) = control else {
            events.pre_ready.clear();
            return;
        };
        let world_session = events.world_session;
        let mut dropped = 0usize;
        while let Some(queued) = events.pre_ready.pop_front() {
            if events.pending.len() >= MAX_IN_FLIGHT_EVENTS
                || events.deliveries.len() >= EVENT_DELIVERIES_MAX
            {
                dropped += 1;
                continue;
            }
            let line = ipc::encode_event_request(
                queued.id,
                queued.kind,
                queued.player_session,
                &ipc::format_uuid(queued.uuid),
                &queued.name,
            );
            events.pending.insert(
                queued.id,
                PendingEvent {
                    kind: queued.kind,
                    player_session: queued.player_session,
                    uuid: queued.uuid,
                    deadline: Instant::now() + EVENT_TIMEOUT,
                    world_session,
                },
            );
            if control.try_enqueue_request(line).is_err() {
                events.pending.remove(&queued.id);
                dropped += 1;
            }
        }
        if dropped > 0 {
            warning = Some(format!(
                "player event backlog: {dropped} event(s) dropped while flushing before ready"
            ));
        }
        drop(events);
        if let Some(warning) = warning {
            self.push_log(LogLevel::Warn, warning);
        }
    }

    fn handle_event_response(&self, response: EventResponse) {
        let id = response.id();
        let mut warning: Option<String> = None;
        let mut events = lock(&self.events);
        let Some(pending) = events.pending.remove(&id) else {
            drop(events);
            self.push_log(
                LogLevel::Info,
                format!("player event response ignored: id={id} (late or unknown)"),
            );
            return;
        };
        if !events.session_open || pending.world_session != events.world_session {
            drop(events);
            self.push_log(
                LogLevel::Info,
                format!("player event response ignored: id={id} (session closed)"),
            );
            return;
        }
        let current = match events.player_sessions.get(&pending.uuid) {
            Some(record) => {
                record.id == pending.player_session
                    && record.active == (pending.kind == PlayerEventKind::Join)
            }
            None => false,
        };
        if !current {
            let kind = pending.kind;
            let player_session = pending.player_session;
            drop(events);
            self.push_log(
                LogLevel::Info,
                format!(
                    "player event response ignored: id={id} event={} playerSession={player_session} (stale session)",
                    kind.label()
                ),
            );
            return;
        }
        match response {
            EventResponse::Ok { messages, .. } => {
                for raw in messages {
                    let (text, was_truncated) =
                        ipc::normalize_reply_text(&raw, ipc::MAX_REPLY_BYTES);
                    if was_truncated {
                        warning = Some(format!(
                            "player event response id={id} truncated to fit chat limit"
                        ));
                    }
                    if text.is_empty() {
                        continue;
                    }
                    if events.deliveries.len() >= EVENT_DELIVERIES_MAX {
                        warning = Some(format!(
                            "player event delivery queue full; dropping id={id}"
                        ));
                        break;
                    }
                    events.deliveries.push_back(EventDelivery {
                        kind: pending.kind,
                        player_session: pending.player_session,
                        player_uuid: pending.uuid,
                        text,
                    });
                }
            }
            EventResponse::Error { code, message, .. } => {
                let (code, _) = ipc::normalize_reply_text(&code, 64);
                let (message, _) = ipc::normalize_reply_text(&message, ipc::MAX_ERROR_BYTES);
                let code = if code.is_empty() {
                    "ERROR".to_owned()
                } else {
                    code
                };
                warning = Some(if message.is_empty() {
                    format!(
                        "player event handler error: id={id} event={} code={code}",
                        pending.kind.label()
                    )
                } else {
                    format!(
                        "player event handler error: id={id} event={} code={code}: {message}",
                        pending.kind.label()
                    )
                });
            }
        }
        drop(events);
        if let Some(warning) = warning {
            self.push_log(LogLevel::Warn, warning);
        }
    }

    /// Moves expired events out of pending and returns up to `max` deliveries for the
    /// server thread. Events have no chat error path: timeouts only log a warning.
    pub fn drain_event_work(&self, now: Instant, max: usize) -> Vec<EventDelivery> {
        let mut events = lock(&self.events);
        if !events.session_open {
            events.pending.clear();
            events.deliveries.clear();
            return Vec::new();
        }
        let expired: Vec<u64> = events
            .pending
            .iter()
            .filter(|(_, pending)| pending.deadline <= now)
            .map(|(id, _)| *id)
            .collect();
        let mut timeouts = Vec::with_capacity(expired.len());
        for id in expired {
            if let Some(pending) = events.pending.remove(&id) {
                timeouts.push(format!(
                    "player event timed out: id={id} event={} playerSession={}",
                    pending.kind.label(),
                    pending.player_session
                ));
            }
        }
        let mut out = Vec::new();
        let mut stale = 0usize;
        while out.len() < max {
            let Some(delivery) = events.deliveries.pop_front() else {
                break;
            };
            let current = match events.player_sessions.get(&delivery.player_uuid) {
                Some(record) => {
                    record.id == delivery.player_session
                        && record.active == (delivery.kind == PlayerEventKind::Join)
                }
                None => false,
            };
            if current {
                out.push(delivery);
            } else {
                stale += 1;
            }
        }
        drop(events);
        for line in timeouts {
            self.push_log(LogLevel::Warn, line);
        }
        if stale > 0 {
            self.push_log(
                LogLevel::Info,
                format!("player event delivery discarded: {stale} stale session(s)"),
            );
        }
        out
    }

    /// Drops pending/backlogged events when the bridge JVM exits or fails.
    fn fail_pending_events(&self) {
        let mut events = lock(&self.events);
        let pending = events.pending.len();
        let backlog = events.pre_ready.len();
        events.pending.clear();
        events.deliveries.clear();
        events.pre_ready.clear();
        events.player_sessions.clear();
        events.session_open = false;
        drop(events);
        if pending > 0 || backlog > 0 {
            self.push_log(
                LogLevel::Warn,
                format!(
                    "player events discarded on bridge exit: {pending} pending, {backlog} before ready"
                ),
            );
        }
    }

    fn handle_command_response(&self, response: CommandResponse) {
        let id = response.id();
        let mut warning: Option<String> = None;
        let mut commands = lock(&self.commands);
        let Some(pending) = commands.pending.remove(&id) else {
            drop(commands);
            self.push_log(
                LogLevel::Info,
                format!("command response ignored: id={id} (late or unknown)"),
            );
            return;
        };
        if !commands.session_open || pending.session != commands.session {
            drop(commands);
            self.push_log(
                LogLevel::Info,
                format!("command response ignored: id={id} (session closed)"),
            );
            return;
        }
        let text = match response {
            CommandResponse::Ok {
                text, truncated, ..
            } => {
                let (normalized, was_truncated) =
                    ipc::normalize_reply_text(&text, ipc::MAX_REPLY_BYTES);
                if truncated || was_truncated {
                    warning = Some(format!(
                        "command response id={id} truncated to fit chat limit"
                    ));
                }
                if normalized.is_empty() {
                    "[FerroLoom] Error en el mod Java (EMPTY_REPLY): respuesta vacía".to_owned()
                } else {
                    normalized
                }
            }
            CommandResponse::Error { code, message, .. } => {
                let (code, _) = ipc::normalize_reply_text(&code, 64);
                let (message, _) = ipc::normalize_reply_text(&message, ipc::MAX_ERROR_BYTES);
                let code = if code.is_empty() {
                    "ERROR".to_owned()
                } else {
                    code
                };
                if code == "BUSY" {
                    if message.is_empty() {
                        "[FerroLoom] ocupado".to_owned()
                    } else {
                        format!("[FerroLoom] ocupado: {message}")
                    }
                } else if code == "NOT_READY" {
                    "[FerroLoom] no disponible: el mod Java aún no está listo".to_owned()
                } else if message.is_empty() {
                    format!("[FerroLoom] Error en el mod Java ({code})")
                } else {
                    format!("[FerroLoom] Error en el mod Java ({code}): {message}")
                }
            }
        };
        if commands.deliveries.len() < COMMAND_DELIVERIES_MAX {
            commands.deliveries.push_back(CommandDelivery {
                handle: pending.handle,
                text,
            });
        } else {
            warning = Some(format!("command delivery queue full; dropping id={id}"));
        }
        drop(commands);
        if let Some(warning) = warning {
            self.push_log(LogLevel::Warn, warning);
        }
    }

    /// Moves expired pending requests to error deliveries and returns up to `max`
    /// deliveries for the server thread to send with `reply_later`. Never blocks.
    pub fn drain_command_work(&self, now: Instant, max: usize) -> Vec<CommandDelivery> {
        let mut commands = lock(&self.commands);
        if !commands.session_open {
            commands.pending.clear();
            commands.deliveries.clear();
            return Vec::new();
        }
        let expired: Vec<u64> = commands
            .pending
            .iter()
            .filter(|(_, pending)| pending.deadline <= now)
            .map(|(id, _)| *id)
            .collect();
        for id in expired {
            if let Some(pending) = commands.pending.remove(&id)
                && commands.deliveries.len() < COMMAND_DELIVERIES_MAX
            {
                commands.deliveries.push_back(CommandDelivery {
                    handle: pending.handle,
                    text: "[FerroLoom] El mod Java no respondió a tiempo".to_owned(),
                });
            }
        }
        let mut out = Vec::new();
        while out.len() < max {
            let Some(delivery) = commands.deliveries.pop_front() else {
                break;
            };
            out.push(delivery);
        }
        out
    }

    /// Fails every pending request, for example when the bridge JVM exits unexpectedly.
    fn fail_pending_commands(&self, text: &str) {
        let mut commands = lock(&self.commands);
        if !commands.session_open {
            commands.pending.clear();
            commands.deliveries.clear();
            return;
        }
        let pending: Vec<PendingRequest> =
            commands.pending.drain().map(|(_, entry)| entry).collect();
        for request in pending {
            if commands.deliveries.len() < COMMAND_DELIVERIES_MAX {
                commands.deliveries.push_back(CommandDelivery {
                    handle: request.handle,
                    text: text.to_owned(),
                });
            }
        }
    }
}

fn lock<T>(mutex: &Mutex<T>) -> MutexGuard<'_, T> {
    mutex
        .lock()
        .unwrap_or_else(|poisoned| poisoned.into_inner())
}

#[derive(Debug, Clone, Copy)]
enum StreamName {
    Stdout,
    Stderr,
}

impl StreamName {
    fn as_str(self) -> &'static str {
        match self {
            Self::Stdout => "stdout",
            Self::Stderr => "stderr",
        }
    }

    fn thread_name(self) -> &'static str {
        match self {
            Self::Stdout => "ferroloom-stdout",
            Self::Stderr => "ferroloom-stderr",
        }
    }
}

enum BridgeMessage {
    StdoutLine(String),
    StderrLine(String),
    StdoutEof,
    StderrEof,
    StreamError(StreamName, String),
}

#[derive(Default)]
struct ProtocolState {
    ready: bool,
    had_error: bool,
}

/// Spawns the supervisor thread and returns immediately.
pub fn spawn_supervisor(
    config: Config,
    runtime: Arc<BridgeRuntime>,
    shutdown_timeout: Duration,
) -> std::io::Result<JoinHandle<()>> {
    thread::Builder::new()
        .name("ferroloom-supervisor".to_owned())
        .spawn(move || run_supervisor(config, runtime, shutdown_timeout))
}

/// Runs the supervisor loop on the current thread.
pub fn run_supervisor(config: Config, runtime: Arc<BridgeRuntime>, shutdown_timeout: Duration) {
    if runtime.shutdown_requested() {
        runtime.push_log(
            LogLevel::Info,
            "bridge start skipped: shutdown already requested".to_owned(),
        );
        runtime.set_state(BridgeState::Stopped);
        return;
    }

    if !config.java.is_file() {
        runtime.fail(format!(
            "Java executable not found: {}",
            config.java.display()
        ));
        return;
    }

    let classpath = match bridge_classpath(&config.bridge_dir) {
        Ok(paths) => match std::env::join_paths(&paths) {
            Ok(joined) => joined,
            Err(error) => {
                runtime.fail(format!("invalid bridge classpath: {error}"));
                return;
            }
        },
        Err(error) => {
            runtime.fail(error);
            return;
        }
    };

    let mut command = Command::new(&config.java);
    command
        .arg("-cp")
        .arg(classpath)
        .arg("dev.ferroloom.bridge.Main")
        .arg("--mods")
        .arg(&config.mods_dir)
        .arg("--game-dir")
        .arg(&config.instance_dir)
        .arg("--side")
        .arg("client")
        .current_dir(&config.instance_dir)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());

    #[cfg(test)]
    let spawn_guard = crate::test_support::lock_script_spawn();
    let mut child = match command.spawn() {
        Ok(child) => child,
        Err(error) => {
            runtime.fail(format!(
                "failed to launch Java bridge ({}): {error}",
                config.java.display()
            ));
            return;
        }
    };
    #[cfg(test)]
    drop(spawn_guard);

    let (Some(stdin), Some(stdout), Some(stderr)) =
        (child.stdin.take(), child.stdout.take(), child.stderr.take())
    else {
        let _ = child.kill();
        let _ = child.wait();
        runtime.fail("failed to capture bridge pipes".to_owned());
        return;
    };

    let control = Arc::new(ProcessControl::new(stdin));
    let writer_handle = match control.start_writer() {
        Ok(handle) => handle,
        Err(error) => {
            let _ = child.kill();
            let _ = child.wait();
            runtime.fail(format!("failed to spawn bridge writer thread: {error}"));
            return;
        }
    };
    runtime.install_control(control.clone());

    let (tx, rx) = mpsc::channel();
    let stdout_handle = match spawn_reader(stdout, StreamName::Stdout, tx.clone()) {
        Ok(handle) => handle,
        Err(error) => {
            drop(tx);
            runtime.fail(format!("failed to spawn bridge stdout reader: {error}"));
            let _ = child.kill();
            let _ = child.wait();
            control.close_stdin();
            let _ = writer_handle.join();
            return;
        }
    };
    let stderr_handle = match spawn_reader(stderr, StreamName::Stderr, tx.clone()) {
        Ok(handle) => handle,
        Err(error) => {
            drop(tx);
            runtime.fail(format!("failed to spawn bridge stderr reader: {error}"));
            let _ = child.kill();
            let _ = child.wait();
            control.close_stdin();
            let _ = stdout_handle.join();
            let _ = writer_handle.join();
            return;
        }
    };
    drop(tx);

    supervise_child(
        &mut child,
        &rx,
        control,
        writer_handle,
        &runtime,
        shutdown_timeout,
        [stdout_handle, stderr_handle],
    );
}

fn supervise_child(
    child: &mut std::process::Child,
    rx: &Receiver<BridgeMessage>,
    control: Arc<ProcessControl>,
    writer: JoinHandle<()>,
    runtime: &BridgeRuntime,
    shutdown_timeout: Duration,
    readers: [JoinHandle<()>; 2],
) {
    let mut stdout_eof = false;
    let mut stderr_eof = false;
    let mut disconnected = false;
    let mut child_status: Option<ExitStatus> = None;
    let mut shutdown_deadline: Option<Instant> = None;
    let mut killed_by_timeout = false;
    let mut protocol = ProtocolState::default();

    loop {
        match rx.recv_timeout(POLL_INTERVAL) {
            Ok(message) => handle_message(
                message,
                runtime,
                &mut protocol,
                &mut stdout_eof,
                &mut stderr_eof,
            ),
            Err(RecvTimeoutError::Timeout) => {}
            Err(RecvTimeoutError::Disconnected) => disconnected = true,
        }

        if runtime.shutdown_requested() && shutdown_deadline.is_none() && child_status.is_none() {
            shutdown_deadline = Some(Instant::now() + shutdown_timeout);
        }

        if child_status.is_none() {
            match child.try_wait() {
                Ok(Some(status)) => child_status = Some(status),
                Ok(None) => {}
                Err(error) => {
                    protocol.had_error = true;
                    runtime.push_log(
                        LogLevel::Error,
                        format!("failed to poll bridge process: {error}"),
                    );
                }
            }
        }

        if let Some(deadline) = shutdown_deadline
            && child_status.is_none()
            && Instant::now() >= deadline
        {
            runtime.push_log(
                LogLevel::Error,
                format!(
                    "bridge did not exit within {} ms after shutdown; killing process",
                    shutdown_timeout.as_millis()
                ),
            );
            if let Err(error) = child.kill() {
                runtime.push_log(
                    LogLevel::Error,
                    format!("failed to kill bridge process: {error}"),
                );
            }
            match child.wait() {
                Ok(status) => child_status = Some(status),
                Err(error) => {
                    runtime.push_log(
                        LogLevel::Error,
                        format!("failed to wait for bridge process: {error}"),
                    );
                }
            }
            killed_by_timeout = true;
            protocol.had_error = true;
            shutdown_deadline = None;
        }

        if child_status.is_some() && (disconnected || (stdout_eof && stderr_eof)) {
            break;
        }
    }

    for reader in readers {
        let _ = reader.join();
    }
    while let Ok(message) = rx.try_recv() {
        handle_message(
            message,
            runtime,
            &mut protocol,
            &mut stdout_eof,
            &mut stderr_eof,
        );
    }
    control.close_stdin();
    let _ = writer.join();
    runtime.fail_pending_commands("[FerroLoom] El bridge Java se cerró antes de responder");
    runtime.fail_pending_events();
    runtime.fail_pending_item_uses();

    let status_text = match child_status {
        Some(status) => describe_status(&status),
        None => "unknown status".to_owned(),
    };
    let status_success = child_status.as_ref().is_some_and(ExitStatus::success);

    if killed_by_timeout {
        // The kill error is already logged above.
    } else if !status_success {
        protocol.had_error = true;
        runtime.push_log(
            LogLevel::Error,
            format!("bridge exited unexpectedly: {status_text}"),
        );
    } else {
        runtime.push_log(LogLevel::Info, format!("bridge exited ({status_text})"));
    }

    if !protocol.ready {
        if protocol.had_error {
            // An earlier error (for example ENTRYPOINT_FAILED) is already logged.
        } else if runtime.shutdown_requested() {
            runtime.push_log(
                LogLevel::Info,
                "bridge stopped before reporting ready".to_owned(),
            );
        } else {
            protocol.had_error = true;
            runtime.push_log(
                LogLevel::Error,
                "bridge exited before reporting ready".to_owned(),
            );
        }
    }

    let final_state = if protocol.had_error {
        BridgeState::Failed
    } else {
        BridgeState::Stopped
    };
    runtime.set_state(final_state);
}

fn describe_status(status: &ExitStatus) -> String {
    match status.code() {
        Some(code) => format!("exit code {code}"),
        None => status.to_string(),
    }
}

enum LineRead {
    Eof,
    Line,
    TooLong,
}

fn read_bounded_line<R: Read>(
    reader: &mut BufReader<R>,
    max_bytes: usize,
    buffer: &mut Vec<u8>,
) -> std::io::Result<LineRead> {
    buffer.clear();
    loop {
        let available = reader.fill_buf()?;
        if available.is_empty() {
            return Ok(if buffer.is_empty() {
                LineRead::Eof
            } else {
                LineRead::Line
            });
        }
        if let Some(position) = available.iter().position(|&byte| byte == b'\n') {
            if buffer.len().saturating_add(position) > max_bytes {
                reader.consume(position + 1);
                return Ok(LineRead::TooLong);
            }
            buffer.extend_from_slice(&available[..position]);
            reader.consume(position + 1);
            return Ok(LineRead::Line);
        }
        let length = available.len();
        if buffer.len().saturating_add(length) > max_bytes {
            reader.consume(length);
            loop {
                let available = reader.fill_buf()?;
                if available.is_empty() {
                    return Ok(LineRead::TooLong);
                }
                if let Some(position) = available.iter().position(|&byte| byte == b'\n') {
                    reader.consume(position + 1);
                    return Ok(LineRead::TooLong);
                }
                let length = available.len();
                reader.consume(length);
            }
        }
        buffer.extend_from_slice(available);
        reader.consume(length);
    }
}

fn spawn_reader<R: Read + Send + 'static>(
    reader: R,
    stream: StreamName,
    tx: Sender<BridgeMessage>,
) -> std::io::Result<JoinHandle<()>> {
    thread::Builder::new()
        .name(stream.thread_name().to_owned())
        .spawn(move || {
            let mut reader = BufReader::new(reader);
            let mut buffer = Vec::new();
            loop {
                match read_bounded_line(&mut reader, ipc::MAX_PROTOCOL_LINE_BYTES, &mut buffer) {
                    Ok(LineRead::Eof) => break,
                    Ok(LineRead::Line) => {
                        while matches!(buffer.last(), Some(b'\r')) {
                            buffer.pop();
                        }
                        let line = String::from_utf8_lossy(&buffer).into_owned();
                        let message = match stream {
                            StreamName::Stdout => BridgeMessage::StdoutLine(line),
                            StreamName::Stderr => BridgeMessage::StderrLine(line),
                        };
                        if tx.send(message).is_err() {
                            return;
                        }
                    }
                    Ok(LineRead::TooLong) => {
                        let _ = tx.send(BridgeMessage::StreamError(
                            stream,
                            format!("line exceeds {} bytes", ipc::MAX_PROTOCOL_LINE_BYTES),
                        ));
                        break;
                    }
                    Err(error) => {
                        let _ = tx.send(BridgeMessage::StreamError(stream, error.to_string()));
                        break;
                    }
                }
            }
            let _ = tx.send(match stream {
                StreamName::Stdout => BridgeMessage::StdoutEof,
                StreamName::Stderr => BridgeMessage::StderrEof,
            });
        })
}

fn handle_message(
    message: BridgeMessage,
    runtime: &BridgeRuntime,
    protocol: &mut ProtocolState,
    stdout_eof: &mut bool,
    stderr_eof: &mut bool,
) {
    match message {
        BridgeMessage::StdoutLine(line) => handle_protocol_line(&line, runtime, protocol),
        BridgeMessage::StderrLine(line) => handle_stderr_line(&line, runtime),
        BridgeMessage::StdoutEof => *stdout_eof = true,
        BridgeMessage::StderrEof => *stderr_eof = true,
        BridgeMessage::StreamError(stream, error) => {
            protocol.had_error = true;
            runtime.push_log(
                LogLevel::Error,
                format!("bridge {} reader failed: {error}", stream.as_str()),
            );
            runtime.request_shutdown();
        }
    }
}

fn handle_protocol_line(line: &str, runtime: &BridgeRuntime, protocol: &mut ProtocolState) {
    let line = line.trim();
    if line.is_empty() {
        return;
    }
    match ipc::parse_event(line) {
        Ok(event) => match event {
            Event::Hello {
                protocol: version,
                bridge,
                java,
                fabric_loader,
            } => {
                runtime.set_protocol(version);
                runtime.push_log(
                    LogLevel::Info,
                    format!(
                        "bridge hello: protocol={version} bridge={bridge} java={java} fabricLoader={fabric_loader}"
                    ),
                );
            }
            Event::ModDiscovered { id, version, name } => runtime.push_log(
                LogLevel::Info,
                format!("mod discovered: {id} {version} ({name})"),
            ),
            Event::EntrypointBegin {
                mod_id,
                stage,
                class,
            } => runtime.push_log(
                LogLevel::Info,
                format!("entrypoint begin: {mod_id} stage={stage} class={class}"),
            ),
            Event::EntrypointOk {
                mod_id,
                stage,
                class,
            } => runtime.push_log(
                LogLevel::Info,
                format!("entrypoint ok: {mod_id} stage={stage} class={class}"),
            ),
            Event::Ready { mods } => {
                protocol.ready = true;
                if !protocol.had_error {
                    runtime.set_state(BridgeState::Ready);
                }
                runtime.push_log(LogLevel::Info, format!("bridge ready (mods={mods})"));
                if !protocol.had_error {
                    runtime.flush_pre_ready_events();
                }
            }
            Event::Error {
                code,
                message,
                mod_id,
                stage,
                class,
            } => {
                protocol.had_error = true;
                let mut details = String::new();
                if let Some(mod_id) = mod_id {
                    details.push_str(&format!(" mod={mod_id}"));
                }
                if let Some(stage) = stage {
                    details.push_str(&format!(" stage={stage}"));
                }
                if let Some(class) = class {
                    details.push_str(&format!(" class={class}"));
                }
                runtime.push_log(
                    LogLevel::Error,
                    format!("bridge error: code={code} message={message}{details}"),
                );
                runtime.request_shutdown();
            }
            Event::CommandResponse(response) => runtime.handle_command_response(response),
            Event::EventResponse(response) => runtime.handle_event_response(response),
            Event::ItemUseResponse(response) => runtime.handle_item_use_response(response),
            Event::FabricItemBehaviors { items } => {
                if runtime.protocol() >= ipc::ITEM_USE_PROTOCOL_VERSION {
                    runtime.handle_fabric_item_behaviors(items);
                } else {
                    runtime.push_log(
                        LogLevel::Warn,
                        "bridge protocol does not support Fabric item behaviors; ignoring event"
                            .to_owned(),
                    );
                }
            }
            Event::FabricCommands { commands } => {
                if runtime.protocol() >= ipc::FABRIC_COMMAND_PROTOCOL_VERSION {
                    runtime.handle_fabric_commands(commands);
                } else {
                    runtime.push_log(
                        LogLevel::Warn,
                        "bridge protocol does not support Fabric commands; ignoring fabric_commands"
                            .to_owned(),
                    );
                }
            }
            Event::Unknown { kind } => {
                runtime.push_log(LogLevel::Info, format!("bridge event: {kind}"));
            }
        },
        Err(error) => {
            protocol.had_error = true;
            runtime.push_log(
                LogLevel::Error,
                format!("invalid protocol line from bridge: {error}: {line}"),
            );
            runtime.request_shutdown();
        }
    }
}

fn handle_stderr_line(line: &str, runtime: &BridgeRuntime) {
    if line.is_empty() {
        return;
    }
    if let Some(parsed) = ipc::parse_log_line(line) {
        let text = if parsed.logger.is_empty() {
            parsed.message
        } else {
            format!("{}: {}", parsed.logger, parsed.message)
        };
        runtime.push_log(parsed.level, text);
    } else {
        runtime.push_log(LogLevel::Info, format!("bridge: {line}"));
    }
}

fn bridge_classpath(bridge_dir: &Path) -> Result<Vec<PathBuf>, String> {
    if !bridge_dir.is_dir() {
        return Err(format!(
            "bridge runtime directory not found: {}",
            bridge_dir.display()
        ));
    }

    let entries = std::fs::read_dir(bridge_dir).map_err(|error| {
        format!(
            "cannot read bridge runtime directory {}: {error}",
            bridge_dir.display()
        )
    })?;
    let mut jars = Vec::new();
    for entry in entries {
        let entry = entry.map_err(|error| {
            format!(
                "cannot read bridge runtime directory {}: {error}",
                bridge_dir.display()
            )
        })?;
        let path = entry.path();
        let is_jar = path
            .extension()
            .and_then(OsStr::to_str)
            .is_some_and(|extension| extension.eq_ignore_ascii_case("jar"));
        if is_jar && path.is_file() {
            jars.push(path);
        }
    }
    jars.sort();

    let bridge_jar = bridge_dir.join("ferroloom-bridge.jar");
    if !bridge_jar.is_file() {
        return Err(format!("bridge jar not found: {}", bridge_jar.display()));
    }
    jars.retain(|path| path != &bridge_jar);
    let mut classpath = Vec::with_capacity(jars.len() + 1);
    classpath.push(bridge_jar);
    classpath.extend(jars);
    Ok(classpath)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::atomic::AtomicU64;

    static NEXT_ID: AtomicU64 = AtomicU64::new(0);

    struct TempDir(PathBuf);

    impl TempDir {
        fn new(label: &str) -> Self {
            let id = NEXT_ID.fetch_add(1, Ordering::Relaxed);
            let path = std::env::temp_dir().join(format!(
                "ferroloom-bridge-test-{}-{label}-{id}",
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

    fn write_script(path: &Path, content: &str) {
        // Write to a temporary file and rename after closing it, so a process
        // spawned concurrently by another test cannot inherit a writable fd for
        // the script and fail with ETXTBSY when executing it.
        let _guard = crate::test_support::lock_script_spawn();
        let temporary = path.with_extension("tmp");
        std::fs::write(&temporary, content).expect("write script");
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            let mut permissions = std::fs::metadata(&temporary).unwrap().permissions();
            permissions.set_mode(0o755);
            std::fs::set_permissions(&temporary, permissions).unwrap();
        }
        std::fs::rename(&temporary, path).expect("install script");
    }

    fn fake_config(temp: &TempDir, java: PathBuf, bridge_dir: PathBuf) -> Config {
        let instance_dir = temp.path().join("instance");
        std::fs::create_dir_all(&instance_dir).expect("create instance dir");
        Config {
            instance_dir,
            mods_dir: temp.path().join("mods"),
            bridge_dir,
            java,
        }
    }

    #[test]
    fn protocol_line_reader_rejects_oversized_lines_and_recovers() {
        let data = b"12345\nnext\n";
        let mut reader = BufReader::new(&data[..]);
        let mut buffer = Vec::new();
        assert!(matches!(
            read_bounded_line(&mut reader, 4, &mut buffer).unwrap(),
            LineRead::TooLong
        ));
        assert!(matches!(
            read_bounded_line(&mut reader, 4, &mut buffer).unwrap(),
            LineRead::Line
        ));
        assert_eq!(buffer, b"next");
    }

    #[test]
    fn log_buffer_is_bounded_and_reports_dropped_lines() {
        let mut buffer = LogBuffer::new(3, 1024);
        for index in 0..5 {
            buffer.push(LogLevel::Info, format!("line {index}"));
        }
        assert_eq!(buffer.len(), 3);
        let drained = buffer.drain();
        assert_eq!(drained.len(), 4);
        assert_eq!(drained[0].level, LogLevel::Warn);
        assert!(drained[0].line.contains("2 older line(s) dropped"));
        assert_eq!(drained[1].line, "line 2");
        assert_eq!(drained[2].line, "line 3");
        assert_eq!(drained[3].line, "line 4");
        assert!(buffer.drain().is_empty());
    }

    #[test]
    fn missing_java_records_error_without_spawning() {
        let temp = TempDir::new("missing-java");
        let bridge_dir = temp.path().join("bridge");
        std::fs::create_dir_all(&bridge_dir).unwrap();
        std::fs::write(bridge_dir.join("ferroloom-bridge.jar"), b"").unwrap();
        let config = fake_config(&temp, temp.path().join("no-java"), bridge_dir);
        let runtime = Arc::new(BridgeRuntime::new());
        run_supervisor(config, runtime.clone(), Duration::from_millis(200));

        assert_eq!(runtime.state(), BridgeState::Failed);
        let logs = runtime.drain_logs();
        assert!(logs.iter().any(|entry| {
            entry.level == LogLevel::Error && entry.line.contains("Java executable not found")
        }));
    }

    #[test]
    fn missing_bridge_records_error_without_spawning() {
        let temp = TempDir::new("missing-bridge");
        let java = temp.path().join("java");
        write_script(&java, "#!/bin/sh\nexit 0\n");
        let config = fake_config(&temp, java, temp.path().join("no-bridge"));
        let runtime = Arc::new(BridgeRuntime::new());
        run_supervisor(config, runtime.clone(), Duration::from_millis(200));

        assert_eq!(runtime.state(), BridgeState::Failed);
        let logs = runtime.drain_logs();
        assert!(logs.iter().any(|entry| {
            entry.level == LogLevel::Error
                && entry.line.contains("bridge runtime directory not found")
        }));
    }

    #[cfg(unix)]
    #[test]
    fn supervised_jvm_runs_with_instance_dir_as_cwd() {
        let temp = TempDir::new("cwd");
        let bridge_dir = temp.path().join("bridge");
        std::fs::create_dir_all(&bridge_dir).unwrap();
        std::fs::write(bridge_dir.join("ferroloom-bridge.jar"), b"").unwrap();
        let java = temp.path().join("java");
        write_script(
            &java,
            "#!/bin/sh\nmkdir -p logs\npwd > logs/captured-cwd\nexit 0\n",
        );
        let config = fake_config(&temp, java, bridge_dir);
        let instance_dir = config.instance_dir.clone();
        let runtime = Arc::new(BridgeRuntime::new());
        run_supervisor(config, runtime.clone(), Duration::from_millis(200));

        let capture = instance_dir.join("logs").join("captured-cwd");
        let actual = std::fs::read_to_string(&capture)
            .expect("relative logs path must resolve under instance_dir");
        assert_eq!(
            std::fs::canonicalize(actual.trim()).unwrap(),
            std::fs::canonicalize(&instance_dir).unwrap()
        );
        let _ = runtime.drain_logs();
    }

    #[cfg(unix)]
    #[test]
    fn failed_jvm_is_reported_and_game_side_survives() {
        let temp = TempDir::new("failed-jvm");
        let bridge_dir = temp.path().join("bridge");
        std::fs::create_dir_all(&bridge_dir).unwrap();
        std::fs::write(bridge_dir.join("ferroloom-bridge.jar"), b"").unwrap();
        let java = temp.path().join("java");
        write_script(&java, "#!/bin/sh\necho 'fake java failed' >&2\nexit 7\n");
        let config = fake_config(&temp, java, bridge_dir);
        let runtime = Arc::new(BridgeRuntime::new());
        run_supervisor(config, runtime.clone(), Duration::from_millis(200));

        assert_eq!(runtime.state(), BridgeState::Failed);
        let logs = runtime.drain_logs();
        assert!(
            logs.iter()
                .any(|entry| entry.line.contains("fake java failed"))
        );
        assert!(logs.iter().any(|entry| {
            entry.level == LogLevel::Error
                && entry.line.contains("bridge exited unexpectedly")
                && entry.line.contains("exit code 7")
        }));
    }

    #[cfg(unix)]
    #[test]
    fn shutdown_timeout_kills_a_hung_jvm() {
        let temp = TempDir::new("shutdown-timeout");
        let bridge_dir = temp.path().join("bridge");
        std::fs::create_dir_all(&bridge_dir).unwrap();
        std::fs::write(bridge_dir.join("ferroloom-bridge.jar"), b"").unwrap();
        let pid_file = temp.path().join("fake-java.pid");
        let java = temp.path().join("java");
        write_script(
            &java,
            &format!(
                "#!/bin/sh\necho $$ > '{}'\nexec sleep 30\n",
                pid_file.display()
            ),
        );
        let config = fake_config(&temp, java, bridge_dir);
        let runtime = Arc::new(BridgeRuntime::new());
        let handle = spawn_supervisor(config, runtime.clone(), Duration::from_millis(250))
            .expect("spawn supervisor");

        // Give the fake JVM time to start and write its PID.
        let start = Instant::now();
        while !pid_file.is_file() && start.elapsed() < Duration::from_secs(3) {
            thread::sleep(Duration::from_millis(10));
        }
        assert!(pid_file.is_file(), "fake JVM did not start");

        runtime.request_shutdown();
        assert!(
            runtime.wait_for_finished(Duration::from_secs(5)),
            "supervisor did not finish after timeout"
        );
        handle.join().expect("supervisor thread");

        assert_eq!(runtime.state(), BridgeState::Failed);
        let logs = runtime.drain_logs();
        assert!(logs.iter().any(|entry| {
            entry.level == LogLevel::Error
                && entry
                    .line
                    .contains("did not exit within 250 ms after shutdown")
                && entry.line.contains("killing process")
        }));

        let pid = std::fs::read_to_string(&pid_file).unwrap();
        let pid = pid.trim();
        #[cfg(target_os = "linux")]
        assert!(
            !Path::new(&format!("/proc/{pid}")).exists(),
            "hung JVM process {pid} is still alive"
        );
    }

    #[cfg(unix)]
    fn spawn_fake_protocol_bridge_with_protocol(
        temp: &TempDir,
        label: &str,
        protocol: u64,
        body: &str,
    ) -> (Arc<BridgeRuntime>, JoinHandle<()>) {
        let bridge_dir = temp.path().join("bridge");
        std::fs::create_dir_all(&bridge_dir).unwrap();
        std::fs::write(bridge_dir.join("ferroloom-bridge.jar"), b"").unwrap();
        let java = temp.path().join(format!("java-{label}"));
        let script = format!(
            "#!/bin/sh\nprintf '%s\\n' '{{\"type\":\"hello\",\"protocol\":{protocol},\"bridge\":\"fake\",\"java\":\"25\",\"fabricLoader\":\"0.20.1\"}}' '{{\"type\":\"ready\",\"mods\":0}}'\n{body}\n"
        );
        write_script(&java, &script);
        let config = fake_config(temp, java, bridge_dir);
        let runtime = Arc::new(BridgeRuntime::new());
        let handle = spawn_supervisor(config, runtime.clone(), Duration::from_millis(250))
            .expect("spawn fake bridge");
        assert!(runtime.wait_for_ready(Duration::from_secs(3)));
        (runtime, handle)
    }

    #[cfg(unix)]
    fn spawn_fake_protocol_bridge(
        temp: &TempDir,
        label: &str,
        body: &str,
    ) -> (Arc<BridgeRuntime>, JoinHandle<()>) {
        spawn_fake_protocol_bridge_with_protocol(temp, label, 2, body)
    }

    #[cfg(unix)]
    fn finish_fake_bridge(runtime: &Arc<BridgeRuntime>, handle: JoinHandle<()>) {
        runtime.request_shutdown();
        assert!(runtime.wait_for_finished(Duration::from_secs(3)));
        handle.join().expect("fake bridge supervisor");
    }

    const READ_UNTIL_SHUTDOWN: &str =
        "while IFS= read -r line; do\n  case \"$line\" in *'\"shutdown\"'*) exit 0;; esac\ndone\n";

    #[cfg(unix)]
    #[test]
    fn command_id_is_kept_until_ready_then_times_out_and_ignores_late_reply() {
        let temp = TempDir::new("command-timeout");
        let (runtime, handle) = spawn_fake_protocol_bridge(&temp, "timeout", READ_UNTIL_SHUTDOWN);
        runtime.begin_server_session();
        let handle_id = CommandReplyHandle::new(1);
        let id = runtime
            .submit_command(handle_id, "floom hello", &["Ender".to_owned()])
            .expect("submit command");
        assert_eq!(id, 1);
        assert!(runtime.drain_command_work(Instant::now(), 32).is_empty());

        let deliveries = runtime.drain_command_work(Instant::now() + Duration::from_secs(10), 32);
        assert_eq!(deliveries.len(), 1);
        assert!(deliveries[0].text.contains("no respondió a tiempo"));

        runtime.handle_command_response(CommandResponse::Ok {
            id,
            text: "late reply".to_owned(),
            truncated: false,
        });
        assert!(runtime.drain_command_work(Instant::now(), 32).is_empty());
        assert!(
            runtime
                .drain_logs()
                .iter()
                .any(|entry| entry.line.contains("command response ignored"))
        );
        finish_fake_bridge(&runtime, handle);
    }

    #[cfg(unix)]
    #[test]
    fn jvm_crash_fails_pending_commands_with_chat_error() {
        let temp = TempDir::new("command-crash");
        let (runtime, handle) = spawn_fake_protocol_bridge(
            &temp,
            "crash",
            "IFS= read -r line\ncase \"$line\" in *'\"shutdown\"'*) exit 0;; *) exit 7;; esac\n",
        );
        runtime.begin_server_session();
        let id = runtime
            .submit_command(
                CommandReplyHandle::new(2),
                "floom hello",
                &["Ender".to_owned()],
            )
            .expect("submit command");
        assert_eq!(id, 1);
        assert!(runtime.wait_for_finished(Duration::from_secs(3)));
        handle.join().expect("supervisor thread");

        assert_eq!(runtime.state(), BridgeState::Failed);
        let deliveries = runtime.drain_command_work(Instant::now(), 32);
        assert_eq!(deliveries.len(), 1);
        assert!(deliveries[0].text.contains("se cerró antes de responder"));
        let logs = runtime.drain_logs();
        assert!(logs.iter().any(|entry| {
            entry.level == LogLevel::Error
                && entry.line.contains("bridge exited unexpectedly")
                && entry.line.contains("exit code 7")
        }));
    }

    #[cfg(unix)]
    #[test]
    fn command_errors_map_to_user_messages_and_replies_are_truncated() {
        let temp = TempDir::new("command-errors");
        let (runtime, handle) = spawn_fake_protocol_bridge(&temp, "errors", READ_UNTIL_SHUTDOWN);
        runtime.begin_server_session();
        let id = runtime
            .submit_command(CommandReplyHandle::new(3), "floom fail", &[])
            .expect("submit fail");
        runtime.handle_command_response(CommandResponse::Error {
            id,
            code: "HANDLER_FAILED".to_owned(),
            message: "IllegalStateException: boom".to_owned(),
        });
        let deliveries = runtime.drain_command_work(Instant::now(), 32);
        assert_eq!(deliveries.len(), 1);
        assert!(deliveries[0].text.contains("HANDLER_FAILED"));
        assert!(deliveries[0].text.contains("boom"));

        let id = runtime
            .submit_command(CommandReplyHandle::new(4), "floom hello", &[])
            .expect("submit busy");
        runtime.handle_command_response(CommandResponse::Error {
            id,
            code: "BUSY".to_owned(),
            message: "handler pool and queue are full".to_owned(),
        });
        let deliveries = runtime.drain_command_work(Instant::now(), 32);
        assert_eq!(deliveries.len(), 1);
        assert!(deliveries[0].text.contains("ocupado"));

        let id = runtime
            .submit_command(CommandReplyHandle::new(5), "floom hello", &[])
            .expect("submit long");
        runtime.handle_command_response(CommandResponse::Ok {
            id,
            text: "x".repeat(5000),
            truncated: false,
        });
        let deliveries = runtime.drain_command_work(Instant::now(), 32);
        assert_eq!(deliveries.len(), 1);
        assert_eq!(deliveries[0].text.len(), ipc::MAX_REPLY_BYTES);
        assert!(deliveries[0].text.ends_with("..."));
        assert!(
            runtime
                .drain_logs()
                .iter()
                .any(|entry| entry.line.contains("truncated"))
        );
        finish_fake_bridge(&runtime, handle);
    }

    #[cfg(unix)]
    #[test]
    fn closing_world_discards_pending_and_never_reuses_ids() {
        let temp = TempDir::new("command-session");
        let (runtime, handle) = spawn_fake_protocol_bridge(&temp, "session", READ_UNTIL_SHUTDOWN);
        runtime.begin_server_session();
        let first = runtime
            .submit_command(CommandReplyHandle::new(6), "floom hello", &[])
            .expect("submit first");
        runtime.end_server_session();
        assert!(
            runtime
                .drain_command_work(Instant::now() + Duration::from_secs(10), 32)
                .is_empty()
        );
        runtime.handle_command_response(CommandResponse::Ok {
            id: first,
            text: "old world".to_owned(),
            truncated: false,
        });
        assert!(runtime.drain_command_work(Instant::now(), 32).is_empty());

        runtime.begin_server_session();
        let second = runtime
            .submit_command(CommandReplyHandle::new(7), "floom hello", &[])
            .expect("submit second");
        assert!(second > first, "ids must not be reused between worlds");
        runtime.handle_command_response(CommandResponse::Ok {
            id: first,
            text: "stale after new world".to_owned(),
            truncated: false,
        });
        assert!(runtime.drain_command_work(Instant::now(), 32).is_empty());
        runtime.handle_command_response(CommandResponse::Ok {
            id: second,
            text: "Hello, Ender!".to_owned(),
            truncated: false,
        });
        let deliveries = runtime.drain_command_work(Instant::now(), 32);
        assert_eq!(deliveries.len(), 1);
        assert_eq!(deliveries[0].text, "Hello, Ender!");
        finish_fake_bridge(&runtime, handle);
    }

    #[cfg(unix)]
    fn spawn_capturing_command_bridge(
        temp: &TempDir,
        label: &str,
        protocol: u64,
        capture: &Path,
    ) -> (Arc<BridgeRuntime>, JoinHandle<()>) {
        let bridge_dir = temp.path().join("bridge");
        std::fs::create_dir_all(&bridge_dir).unwrap();
        std::fs::write(bridge_dir.join("ferroloom-bridge.jar"), b"").unwrap();
        let java = temp.path().join(format!("java-{label}"));
        let script = format!(
            "#!/bin/sh\nprintf '%s\\n' '{{\"type\":\"hello\",\"protocol\":{protocol},\"bridge\":\"fake\",\"java\":\"25\",\"fabricLoader\":\"0.20.1\"}}' '{{\"type\":\"ready\",\"mods\":0}}'\nwhile IFS= read -r line; do\n  printf '%s\\n' \"$line\" >> '{}'\n  case \"$line\" in *'\"shutdown\"'*) exit 0;; esac\ndone\n",
            capture.display()
        );
        write_script(&java, &script);
        let config = fake_config(temp, java, bridge_dir);
        let runtime = Arc::new(BridgeRuntime::new());
        let handle = spawn_supervisor(config, runtime.clone(), Duration::from_millis(250))
            .expect("spawn capturing fake bridge");
        assert!(runtime.wait_for_ready(Duration::from_secs(3)));
        (runtime, handle)
    }

    #[cfg(unix)]
    #[test]
    fn command_context_is_sent_on_v6_and_omitted_for_older_protocols() {
        let temp = TempDir::new("command-context-v6");
        let capture = temp.path().join("captured-v6.jsonl");
        std::fs::write(&capture, "").unwrap();
        let (runtime, handle) = spawn_capturing_command_bridge(&temp, "context-v6", 6, &capture);
        runtime.begin_server_session();
        let context = ipc::CommandContext {
            source_permission_level: 0,
            player: Some(ipc::CommandPlayerContext {
                uuid: 0x069a79f4_44e9_4726_a5be_fca90e38aaf5,
                name: "Ender".to_owned(),
                permission_level: 4,
                play_time_ticks: Some(1234),
            }),
        };
        runtime
            .submit_command_with_context(
                CommandReplyHandle::new(10),
                "playtime",
                &[],
                Some(&context),
            )
            .expect("submit context command");
        let deadline = Instant::now() + Duration::from_secs(3);
        let contents = loop {
            let text = std::fs::read_to_string(&capture).unwrap();
            if !text.is_empty() || Instant::now() >= deadline {
                break text;
            }
            thread::sleep(Duration::from_millis(20));
        };
        assert_eq!(contents.lines().count(), 1, "unexpected input: {contents}");
        assert!(
            contents.contains(r#""sourcePermissionLevel":0"#),
            "{contents}"
        );
        assert!(
            contents.contains(r#""player":{"uuid":"069a79f4-44e9-4726-a5be-fca90e38aaf5","name":"Ender","permissionLevel":4,"playTimeTicks":1234}"#),
            "{contents}"
        );
        finish_fake_bridge(&runtime, handle);

        let temp = TempDir::new("command-context-v5");
        let capture = temp.path().join("captured-v5.jsonl");
        std::fs::write(&capture, "").unwrap();
        let (runtime, handle) = spawn_capturing_command_bridge(&temp, "context-v5", 5, &capture);
        runtime.begin_server_session();
        runtime
            .submit_command_with_context(
                CommandReplyHandle::new(11),
                "playtime",
                &[],
                Some(&context),
            )
            .expect("submit legacy command");
        let deadline = Instant::now() + Duration::from_secs(3);
        let contents = loop {
            let text = std::fs::read_to_string(&capture).unwrap();
            if !text.is_empty() || Instant::now() >= deadline {
                break text;
            }
            thread::sleep(Duration::from_millis(20));
        };
        assert_eq!(contents.lines().count(), 1, "unexpected input: {contents}");
        assert!(!contents.contains("sourcePermissionLevel"), "{contents}");
        assert!(!contents.contains("\"player\""), "{contents}");
        finish_fake_bridge(&runtime, handle);
    }

    #[test]
    fn fabric_commands_are_validated_and_refresh_waits_for_ready_and_session() {
        let runtime = BridgeRuntime::new();
        runtime.handle_fabric_commands(vec![
            "saludo".to_owned(),
            "Bad Name".to_owned(),
            "floom".to_owned(),
            "saludo".to_owned(),
        ]);
        assert_eq!(runtime.fabric_command_names(), vec!["saludo".to_owned()]);
        assert!(runtime.is_fabric_command("saludo"));
        assert!(!runtime.is_fabric_command("floom"));
        assert!(!runtime.is_fabric_command("Saludo"));

        runtime.begin_server_session();
        assert!(
            !runtime.take_fabric_commands_refresh(),
            "must wait for bridge ready"
        );
        runtime.set_state(BridgeState::Ready);
        assert!(
            !runtime.take_fabric_commands_refresh(),
            "no refresh is pending when names arrived before the world opened"
        );

        runtime.handle_fabric_commands(vec!["saludo".to_owned(), "otro".to_owned()]);
        assert!(runtime.take_fabric_commands_refresh());
        assert!(!runtime.take_fabric_commands_refresh());
        assert_eq!(
            runtime.fabric_command_names(),
            vec!["saludo".to_owned(), "otro".to_owned()]
        );

        runtime.handle_fabric_commands(vec!["tercero".to_owned()]);
        runtime.end_server_session();
        assert!(!runtime.take_fabric_commands_refresh());
        runtime.begin_server_session();
        assert!(!runtime.take_fabric_commands_refresh());
        assert_eq!(runtime.fabric_command_names(), vec!["tercero".to_owned()]);
    }

    #[cfg(unix)]
    #[test]
    fn item_use_is_non_blocking_queued_and_delivered_to_the_clicking_player() {
        let temp = TempDir::new("item-use");
        let (runtime, handle) =
            spawn_fake_protocol_bridge_with_protocol(&temp, "item-use", 5, READ_UNTIL_SHUTDOWN);
        runtime.handle_fabric_item_behaviors(vec![
            "ferroloom_content:ruby_wand".to_owned(),
            "Bad Item".to_owned(),
            "ferroloom_content:ruby_wand".to_owned(),
        ]);
        assert!(runtime.has_item_behavior("ferroloom_content:ruby_wand"));
        assert!(!runtime.has_item_behavior("Bad Item"));

        runtime.begin_server_session();
        let uuid = 0x069a79f4_44e9_4726_a5be_fca90e38aaf5;
        runtime
            .submit_player_event(PlayerEventKind::Join, uuid, "Ender")
            .expect("join player");
        let player_session = runtime
            .current_player_session(uuid)
            .expect("player session");
        let started = Instant::now();
        let id = runtime
            .submit_item_use(
                "ferroloom_content:ruby_wand",
                "main",
                uuid,
                "Ender",
                [10, 64, 20],
                player_session,
            )
            .expect("submit item use");
        assert!(
            started.elapsed() < Duration::from_secs(1),
            "item use submission blocked"
        );
        assert_eq!(id, 1);

        let action = ItemAction::GiveItem {
            item: "ferroloom_content:ruby".to_owned(),
            count: 1,
        };
        runtime.handle_item_use_response(ItemUseResponse::Ok {
            id,
            result: "success".to_owned(),
            messages: vec!["La varita de rubí brilla para Ender".to_owned()],
            actions: vec![action.clone()],
        });
        let deliveries = runtime.drain_item_use_work(Instant::now(), 32);
        assert_eq!(deliveries.len(), 1);
        assert_eq!(deliveries[0].player_uuid, uuid);
        assert_eq!(deliveries[0].player_session, player_session);
        assert_eq!(
            deliveries[0].messages,
            vec!["La varita de rubí brilla para Ender".to_owned()]
        );
        assert_eq!(deliveries[0].actions, vec![action]);

        let id = runtime
            .submit_item_use(
                "ferroloom_content:ruby_wand",
                "off",
                uuid,
                "Ender",
                [10, 64, 20],
                player_session,
            )
            .expect("submit unsupported item use");
        runtime.handle_item_use_response(ItemUseResponse::Error {
            id,
            code: "UNSUPPORTED_CONTEXT".to_owned(),
            message: "level.getBlockState() is not supported".to_owned(),
        });
        let deliveries = runtime.drain_item_use_work(Instant::now(), 32);
        assert_eq!(deliveries.len(), 1);
        assert_eq!(deliveries[0].player_uuid, uuid);
        assert!(deliveries[0].messages[0].contains("UNSUPPORTED_CONTEXT"));
        assert!(deliveries[0].messages[0].contains("level.getBlockState"));
        assert!(deliveries[0].actions.is_empty());
        let logs = runtime.drain_logs();
        assert!(logs.iter().any(|entry| {
            entry.line.contains("item use error")
                && entry.line.contains("UNSUPPORTED_CONTEXT")
                && entry.line.contains("level.getBlockState")
        }));

        assert_eq!(
            runtime.submit_item_use(
                "minecraft:stick",
                "main",
                uuid,
                "Ender",
                [10, 64, 20],
                player_session,
            ),
            Err(ItemUseSubmitError::NotSupported)
        );
        finish_fake_bridge(&runtime, handle);
    }

    #[cfg(unix)]
    #[test]
    fn item_use_timeout_and_world_close_discard_pending_requests() {
        let temp = TempDir::new("item-use-session");
        let (runtime, handle) = spawn_fake_protocol_bridge_with_protocol(
            &temp,
            "item-use-session",
            5,
            READ_UNTIL_SHUTDOWN,
        );
        runtime.handle_fabric_item_behaviors(vec!["ferroloom_content:ruby_wand".to_owned()]);
        runtime.begin_server_session();
        let uuid = 1;
        runtime
            .submit_player_event(PlayerEventKind::Join, uuid, "Ender")
            .expect("join player");
        let player_session = runtime
            .current_player_session(uuid)
            .expect("player session");
        let first = runtime
            .submit_item_use(
                "ferroloom_content:ruby_wand",
                "main",
                uuid,
                "Ender",
                [0, 64, 0],
                player_session,
            )
            .expect("submit first");
        let deliveries = runtime.drain_item_use_work(Instant::now() + Duration::from_secs(10), 32);
        assert_eq!(deliveries.len(), 1);
        assert!(deliveries[0].messages[0].contains("no respondió a tiempo"));

        let pending = runtime
            .submit_item_use(
                "ferroloom_content:ruby_wand",
                "main",
                uuid,
                "Ender",
                [0, 64, 0],
                player_session,
            )
            .expect("submit pending");
        // Leave and rejoin with the same UUID: the old response must be discarded.
        runtime
            .submit_player_event(PlayerEventKind::Leave, uuid, "Ender")
            .expect("leave player");
        runtime
            .submit_player_event(PlayerEventKind::Join, uuid, "Ender")
            .expect("rejoin player");
        runtime.handle_item_use_response(ItemUseResponse::Ok {
            id: pending,
            result: "success".to_owned(),
            messages: vec!["stale".to_owned()],
            actions: Vec::new(),
        });
        assert!(runtime.drain_item_use_work(Instant::now(), 32).is_empty());
        assert!(
            runtime
                .drain_logs()
                .iter()
                .any(|entry| { entry.line.contains("stale player session") })
        );

        runtime.end_server_session();
        assert!(runtime.drain_item_use_work(Instant::now(), 32).is_empty());
        runtime.begin_server_session();
        runtime
            .submit_player_event(PlayerEventKind::Join, uuid, "Ender")
            .expect("join player in next world");
        let next_session = runtime.current_player_session(uuid).expect("next session");
        let next = runtime
            .submit_item_use(
                "ferroloom_content:ruby_wand",
                "main",
                uuid,
                "Ender",
                [0, 64, 0],
                next_session,
            )
            .expect("submit next");
        assert!(next > first, "item-use ids must not be reused");
        finish_fake_bridge(&runtime, handle);
    }

    #[test]
    fn item_use_acceptance_waits_for_ready_protocol_behaviors_and_session() {
        let runtime = BridgeRuntime::new();
        assert_eq!(
            runtime.item_use_acceptance("ferroloom_content:ruby_wand"),
            Err(ItemUseSubmitError::Unavailable)
        );
        runtime.set_state(BridgeState::Ready);
        assert_eq!(
            runtime.item_use_acceptance("ferroloom_content:ruby_wand"),
            Err(ItemUseSubmitError::UnsupportedProtocol)
        );
        runtime.set_protocol(ipc::ITEM_USE_PROTOCOL_VERSION);
        assert_eq!(
            runtime.item_use_acceptance("ferroloom_content:ruby_wand"),
            Err(ItemUseSubmitError::NotSupported)
        );
        runtime.handle_fabric_item_behaviors(vec!["ferroloom_content:ruby_wand".to_owned()]);
        assert_eq!(
            runtime.item_use_acceptance("ferroloom_content:ruby_wand"),
            Err(ItemUseSubmitError::NoSession)
        );
        runtime.begin_server_session();
        assert_eq!(
            runtime.item_use_acceptance("ferroloom_content:ruby_wand"),
            Err(ItemUseSubmitError::Unavailable),
            "without a bridge process the request cannot be queued"
        );
    }

    #[test]
    fn command_acceptance_is_unavailable_without_ready_bridge_or_session() {
        let runtime = BridgeRuntime::new();
        assert_eq!(
            runtime.command_acceptance(),
            Err(CommandSubmitError::Unavailable)
        );
        runtime.begin_server_session();
        assert_eq!(
            runtime.submit_command(
                CommandReplyHandle::new(8),
                "floom hello",
                &["Ender".to_owned()]
            ),
            Err(CommandSubmitError::Unavailable)
        );
    }
    #[cfg(unix)]
    #[test]
    fn pre_ready_player_events_are_flushed_in_order_once_after_ready() {
        let temp = TempDir::new("pre-ready-events");
        let bridge_dir = temp.path().join("bridge");
        std::fs::create_dir_all(&bridge_dir).unwrap();
        std::fs::write(bridge_dir.join("ferroloom-bridge.jar"), b"").unwrap();
        let gate = temp.path().join("ready.gate");
        let events_file = temp.path().join("events.jsonl");
        std::fs::write(&events_file, "").unwrap();
        let java = temp.path().join("java-pre-ready");
        let script = format!(
            "#!/bin/sh\nprintf '%s\\n' '{{\"type\":\"hello\",\"protocol\":3,\"bridge\":\"fake\",\"java\":\"25\",\"fabricLoader\":\"0.20.1\"}}'\nwhile [ ! -f '{}' ]; do sleep 0.02; done\nprintf '%s\\n' '{{\"type\":\"ready\",\"mods\":0}}'\nwhile IFS= read -r line; do\n  printf '%s\\n' \"$line\" >> '{}'\n  case \"$line\" in *'\"shutdown\"'*) exit 0;; esac\ndone\n",
            gate.display(),
            events_file.display()
        );
        write_script(&java, &script);
        let config = fake_config(&temp, java, bridge_dir);
        let runtime = Arc::new(BridgeRuntime::new());
        let handle = spawn_supervisor(config, runtime.clone(), Duration::from_millis(250))
            .expect("spawn gated fake bridge");

        runtime.begin_server_session();
        assert_eq!(runtime.state(), BridgeState::Starting);
        let uuid = 0x069a79f4_44e9_4726_a5be_fca90e38aaf5;
        let join_id = runtime
            .submit_player_event(PlayerEventKind::Join, uuid, "Ender")
            .expect("queue join before ready");
        let leave_id = runtime
            .submit_player_event(PlayerEventKind::Leave, uuid, "Ender")
            .expect("queue leave before ready");
        assert_eq!((join_id, leave_id), (1, 2));
        assert_eq!(std::fs::read_to_string(&events_file).unwrap(), "");

        std::fs::write(&gate, "go").unwrap();
        assert!(runtime.wait_for_ready(Duration::from_secs(3)));
        let deadline = Instant::now() + Duration::from_secs(3);
        let contents = loop {
            let text = std::fs::read_to_string(&events_file).unwrap();
            if text.lines().count() >= 2 || Instant::now() >= deadline {
                break text;
            }
            thread::sleep(Duration::from_millis(20));
        };
        let lines: Vec<&str> = contents.lines().collect();
        assert_eq!(lines.len(), 2, "unexpected event lines: {contents}");
        assert!(
            lines[0].contains(
                r#""type":"event_request","id":1,"event":"player_join","playerSession":1"#
            ),
            "{}",
            lines[0]
        );
        assert!(
            lines[0].contains(r#""uuid":"069a79f4-44e9-4726-a5be-fca90e38aaf5""#),
            "{}",
            lines[0]
        );
        assert!(
            lines[1].contains(
                r#""type":"event_request","id":2,"event":"player_leave","playerSession":1"#
            ),
            "{}",
            lines[1]
        );
        thread::sleep(Duration::from_millis(100));
        assert_eq!(
            std::fs::read_to_string(&events_file)
                .unwrap()
                .lines()
                .count(),
            2
        );

        finish_fake_bridge(&runtime, handle);
    }

    #[test]
    fn pre_ready_event_queue_overflow_logs_dropped_count() {
        let runtime = BridgeRuntime::new();
        runtime.begin_server_session();
        let started = Instant::now();
        for index in 0..(PRE_READY_EVENTS_MAX + 3) {
            let id = runtime
                .submit_player_event(PlayerEventKind::Join, index as u128 + 1, "Player")
                .expect("queue event");
            assert_eq!(id, index as u64 + 1);
        }
        assert!(
            started.elapsed() < Duration::from_secs(1),
            "queueing pre-ready events blocked"
        );
        let logs = runtime.drain_logs();
        let overflow: Vec<&LogEntry> = logs
            .iter()
            .filter(|entry| entry.line.contains("player event queue before ready full"))
            .collect();
        assert_eq!(overflow.len(), 3);
        assert!(
            overflow
                .iter()
                .any(|entry| entry.line.contains("3 event(s) dropped"))
        );
        runtime.end_server_session();
    }

    #[cfg(unix)]
    #[test]
    fn rapid_leave_and_rejoin_discards_old_session_responses() {
        let temp = TempDir::new("rejoin");
        let bridge_dir = temp.path().join("bridge");
        std::fs::create_dir_all(&bridge_dir).unwrap();
        std::fs::write(bridge_dir.join("ferroloom-bridge.jar"), b"").unwrap();
        let events_file = temp.path().join("events.jsonl");
        std::fs::write(&events_file, "").unwrap();
        let java = temp.path().join("java-rejoin");
        let script = format!(
            "#!/bin/sh\nprintf '%s\\n' '{{\"type\":\"hello\",\"protocol\":3,\"bridge\":\"fake\",\"java\":\"25\",\"fabricLoader\":\"0.20.1\"}}' '{{\"type\":\"ready\",\"mods\":0}}'\nwhile IFS= read -r line; do\n  printf '%s\\n' \"$line\" >> '{}'\n  case \"$line\" in *'\"shutdown\"'*) exit 0;; esac\ndone\n",
            events_file.display()
        );
        write_script(&java, &script);
        let config = fake_config(&temp, java, bridge_dir);
        let runtime = Arc::new(BridgeRuntime::new());
        let handle = spawn_supervisor(config, runtime.clone(), Duration::from_millis(250))
            .expect("spawn fake bridge");
        assert!(runtime.wait_for_ready(Duration::from_secs(3)));
        runtime.begin_server_session();
        let uuid = 0x069a79f4_44e9_4726_a5be_fca90e38aaf5;
        let join1 = runtime
            .submit_player_event(PlayerEventKind::Join, uuid, "Ender")
            .unwrap();
        let leave1 = runtime
            .submit_player_event(PlayerEventKind::Leave, uuid, "Ender")
            .unwrap();
        let join2 = runtime
            .submit_player_event(PlayerEventKind::Join, uuid, "Ender")
            .unwrap();
        let deadline = Instant::now() + Duration::from_secs(3);
        let contents = loop {
            let text = std::fs::read_to_string(&events_file).unwrap();
            if text.lines().count() >= 3 || Instant::now() >= deadline {
                break text;
            }
            thread::sleep(Duration::from_millis(20));
        };
        let lines: Vec<&str> = contents.lines().collect();
        assert_eq!(lines.len(), 3, "{contents}");
        assert!(
            lines[0].contains(r#""event":"player_join","playerSession":1"#),
            "{}",
            lines[0]
        );
        assert!(
            lines[1].contains(r#""event":"player_leave","playerSession":1"#),
            "{}",
            lines[1]
        );
        assert!(
            lines[2].contains(r#""event":"player_join","playerSession":2"#),
            "{}",
            lines[2]
        );

        runtime.handle_event_response(EventResponse::Ok {
            id: join1,
            messages: vec!["stale join".to_owned()],
        });
        assert!(runtime.drain_event_work(Instant::now(), 32).is_empty());
        runtime.handle_event_response(EventResponse::Ok {
            id: leave1,
            messages: vec!["stale leave".to_owned()],
        });
        assert!(runtime.drain_event_work(Instant::now(), 32).is_empty());
        let logs = runtime.drain_logs();
        assert!(
            logs.iter()
                .filter(|entry| entry.line.contains("stale session"))
                .count()
                >= 2,
            "expected stale session discards: {logs:#?}"
        );

        runtime.handle_event_response(EventResponse::Ok {
            id: join2,
            messages: vec!["fresh join".to_owned()],
        });
        let deliveries = runtime.drain_event_work(Instant::now(), 32);
        assert_eq!(deliveries.len(), 1);
        assert_eq!(deliveries[0].kind, PlayerEventKind::Join);
        assert_eq!(deliveries[0].player_uuid, uuid);
        assert_eq!(deliveries[0].text, "fresh join");

        let leave2 = runtime
            .submit_player_event(PlayerEventKind::Leave, uuid, "Ender")
            .unwrap();
        runtime.handle_event_response(EventResponse::Ok {
            id: leave2,
            messages: vec!["fresh leave".to_owned()],
        });
        let deliveries = runtime.drain_event_work(Instant::now(), 32);
        assert_eq!(deliveries.len(), 1);
        assert_eq!(deliveries[0].kind, PlayerEventKind::Leave);
        assert_eq!(deliveries[0].text, "fresh leave");

        // Also discard an already-queued delivery if the player leaves and rejoins
        // before server_tick drains it.
        let join3 = runtime
            .submit_player_event(PlayerEventKind::Join, uuid, "Ender")
            .unwrap();
        runtime.handle_event_response(EventResponse::Ok {
            id: join3,
            messages: vec!["queued stale join".to_owned()],
        });
        runtime
            .submit_player_event(PlayerEventKind::Leave, uuid, "Ender")
            .unwrap();
        runtime
            .submit_player_event(PlayerEventKind::Join, uuid, "Ender")
            .unwrap();
        assert!(runtime.drain_event_work(Instant::now(), 32).is_empty());
        let logs = runtime.drain_logs();
        assert!(
            logs.iter()
                .any(|entry| entry.line.contains("stale session(s)")),
            "expected stale delivery discard: {logs:#?}"
        );
        finish_fake_bridge(&runtime, handle);
    }

    #[cfg(unix)]
    #[test]
    fn closing_world_discards_pending_events_and_ignores_old_responses() {
        let temp = TempDir::new("event-session");
        let (runtime, handle) = spawn_fake_protocol_bridge_with_protocol(
            &temp,
            "event-session",
            3,
            READ_UNTIL_SHUTDOWN,
        );
        runtime.begin_server_session();
        let uuid = 0x069a79f4_44e9_4726_a5be_fca90e38aaf5;
        let first = runtime
            .submit_player_event(PlayerEventKind::Join, uuid, "Ender")
            .unwrap();
        runtime.end_server_session();
        runtime.handle_event_response(EventResponse::Ok {
            id: first,
            messages: vec!["old world".to_owned()],
        });
        assert!(runtime.drain_event_work(Instant::now(), 32).is_empty());

        runtime.begin_server_session();
        let second = runtime
            .submit_player_event(PlayerEventKind::Join, uuid, "Ender")
            .unwrap();
        assert!(
            second > first,
            "event ids must not be reused between worlds"
        );
        runtime.handle_event_response(EventResponse::Ok {
            id: first,
            messages: vec!["stale after new world".to_owned()],
        });
        assert!(runtime.drain_event_work(Instant::now(), 32).is_empty());
        runtime.handle_event_response(EventResponse::Ok {
            id: second,
            messages: vec!["Welcome again".to_owned()],
        });
        let deliveries = runtime.drain_event_work(Instant::now(), 32);
        assert_eq!(deliveries.len(), 1);
        assert_eq!(deliveries[0].text, "Welcome again");
        let logs = runtime.drain_logs();
        assert!(
            logs.iter()
                .any(|entry| entry.line.contains("player event response ignored")),
            "expected ignored old-world response: {logs:#?}"
        );
        finish_fake_bridge(&runtime, handle);
    }

    #[cfg(unix)]
    #[test]
    fn event_response_timeout_logs_and_ignores_late_reply() {
        let temp = TempDir::new("event-timeout");
        let (runtime, handle) = spawn_fake_protocol_bridge_with_protocol(
            &temp,
            "event-timeout",
            3,
            READ_UNTIL_SHUTDOWN,
        );
        runtime.begin_server_session();
        let id = runtime
            .submit_player_event(
                PlayerEventKind::Join,
                0x069a79f4_44e9_4726_a5be_fca90e38aaf5,
                "Ender",
            )
            .unwrap();
        assert!(runtime.drain_event_work(Instant::now(), 32).is_empty());
        assert!(
            runtime
                .drain_event_work(Instant::now() + Duration::from_secs(10), 32)
                .is_empty()
        );
        runtime.handle_event_response(EventResponse::Ok {
            id,
            messages: vec!["late".to_owned()],
        });
        assert!(runtime.drain_event_work(Instant::now(), 32).is_empty());
        let logs = runtime.drain_logs();
        assert!(
            logs.iter()
                .any(|entry| entry.line.contains("player event timed out"))
        );
        assert!(
            logs.iter()
                .any(|entry| entry.line.contains("player event response ignored"))
        );
        finish_fake_bridge(&runtime, handle);
    }
}
