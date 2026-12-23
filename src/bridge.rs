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
use crate::ipc::{self, CommandResponse, Event, LogLevel};

pub const DEFAULT_SHUTDOWN_TIMEOUT: Duration = Duration::from_secs(5);
pub const COMMAND_TIMEOUT: Duration = Duration::from_secs(5);
pub const MAX_IN_FLIGHT_COMMANDS: usize = 32;
pub const MAX_COMMAND_DELIVERIES_PER_TICK: usize = 32;
const COMMAND_DELIVERIES_MAX: usize = 64;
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

    /// Marks the start of a new world/server session; pending command replies from an
    /// earlier world are discarded and ids continue increasing (never reused).
    pub fn begin_server_session(&self) {
        let mut commands = lock(&self.commands);
        commands.session = commands.session.wrapping_add(1);
        commands.session_open = true;
        commands.pending.clear();
        commands.deliveries.clear();
    }

    /// Marks the world/server session closed and drops every pending or undelivered reply.
    pub fn end_server_session(&self) {
        let mut commands = lock(&self.commands);
        commands.session_open = false;
        commands.pending.clear();
        commands.deliveries.clear();
    }

    /// Checks whether a new command can be sent without waiting or detaching a reply handle.
    pub fn command_acceptance(&self) -> Result<(), CommandSubmitError> {
        if self.state() != BridgeState::Ready {
            return Err(CommandSubmitError::Unavailable);
        }
        if self.protocol() < ipc::PROTOCOL_VERSION {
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
        if self.state() != BridgeState::Ready {
            return Err(CommandSubmitError::Unavailable);
        }
        if self.protocol() < ipc::PROTOCOL_VERSION {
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
        let line = ipc::encode_command_request(id, command, args);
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
    fn spawn_fake_protocol_bridge(
        temp: &TempDir,
        label: &str,
        body: &str,
    ) -> (Arc<BridgeRuntime>, JoinHandle<()>) {
        let bridge_dir = temp.path().join("bridge");
        std::fs::create_dir_all(&bridge_dir).unwrap();
        std::fs::write(bridge_dir.join("ferroloom-bridge.jar"), b"").unwrap();
        let java = temp.path().join(format!("java-{label}"));
        let script = format!(
            "#!/bin/sh\nprintf '%s\\n' '{{\"type\":\"hello\",\"protocol\":2,\"bridge\":\"fake\",\"java\":\"25\",\"fabricLoader\":\"0.20.1\"}}' '{{\"type\":\"ready\",\"mods\":0}}'\n{body}\n"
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
}
