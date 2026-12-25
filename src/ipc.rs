//! NDJSON protocol parsing and stderr log-line parsing for the FerroLoom bridge.

use std::collections::BTreeMap;
use std::fmt;

/// Prefix used by the bridge for log records relayed to Rust.
pub const LOG_PREFIX: &str = "@@FERROLOOM_LOG@@";
/// Command written to the bridge's stdin to request a clean shutdown.
pub const SHUTDOWN_COMMAND: &str = "{\"type\":\"shutdown\"}\n";

/// Protocol version that added command requests and responses.
pub const COMMAND_PROTOCOL_VERSION: u64 = 2;
/// Protocol version that adds player join/leave events.
pub const EVENT_PROTOCOL_VERSION: u64 = 3;
/// Protocol version that adds Fabric command registration announcements.
pub const FABRIC_COMMAND_PROTOCOL_VERSION: u64 = 4;
/// Protocol version that adds Java item behaviors and item-use requests.
pub const ITEM_USE_PROTOCOL_VERSION: u64 = 5;
/// Protocol version that adds command context (source permission and optional player data).
pub const COMMAND_CONTEXT_PROTOCOL_VERSION: u64 = 6;
/// Current bridge protocol version (commands + events + Fabric commands + item use + command context).
pub const PROTOCOL_VERSION: u64 = 6;
pub const MAX_COMMAND_BYTES: usize = 128;
pub const MAX_ARGS_BYTES: usize = 1024;
pub const MAX_ARGS_COUNT: usize = 32;
pub const MAX_PROTOCOL_LINE_BYTES: usize = 16 * 1024;
pub const MAX_REPLY_BYTES: usize = 4096;
pub const MAX_ERROR_BYTES: usize = 512;
pub const MAX_PLAYER_NAME_BYTES: usize = 64;
pub const MAX_FABRIC_COMMAND_NAME_BYTES: usize = 64;
pub const MAX_ITEM_ID_BYTES: usize = 128;

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum CommandResponse {
    Ok {
        id: u64,
        text: String,
        truncated: bool,
    },
    Error {
        id: u64,
        code: String,
        message: String,
    },
}

impl CommandResponse {
    pub fn id(&self) -> u64 {
        match self {
            Self::Ok { id, .. } | Self::Error { id, .. } => *id,
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum PlayerEventKind {
    Join,
    Leave,
}

impl PlayerEventKind {
    pub fn wire_name(self) -> &'static str {
        match self {
            Self::Join => "player_join",
            Self::Leave => "player_leave",
        }
    }

    pub fn label(self) -> &'static str {
        match self {
            Self::Join => "join",
            Self::Leave => "leave",
        }
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum EventResponse {
    Ok {
        id: u64,
        messages: Vec<String>,
    },
    Error {
        id: u64,
        code: String,
        message: String,
    },
}

impl EventResponse {
    pub fn id(&self) -> u64 {
        match self {
            Self::Ok { id, .. } | Self::Error { id, .. } => *id,
        }
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum ItemAction {
    GiveItem {
        item: String,
        count: i64,
    },
    RemoveItem {
        item: String,
        count: i64,
    },
    PlaceBlock {
        state: String,
        pos: [i64; 3],
        flags: i64,
    },
    Cooldown {
        item: Option<String>,
        group: Option<String>,
        ticks: i64,
    },
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum ItemUseResponse {
    Ok {
        id: u64,
        result: String,
        messages: Vec<String>,
        actions: Vec<ItemAction>,
    },
    Error {
        id: u64,
        code: String,
        message: String,
    },
}

impl ItemUseResponse {
    pub fn id(&self) -> u64 {
        match self {
            Self::Ok { id, .. } | Self::Error { id, .. } => *id,
        }
    }
}

/// Formats a player UUID (`u128` from the Horizon SDK) as canonical hyphenated UUID.
pub fn format_uuid(value: u128) -> String {
    let bytes = value.to_be_bytes();
    let hex: String = bytes.iter().map(|byte| format!("{byte:02x}")).collect();
    format!(
        "{}-{}-{}-{}-{}",
        &hex[0..8],
        &hex[8..12],
        &hex[12..16],
        &hex[16..20],
        &hex[20..32]
    )
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum RequestError {
    InvalidCommand,
    CommandTooLong { max: usize },
    ArgsTooLong { max: usize },
    TooManyArgs { max: usize },
    ControlCharacter,
}

impl fmt::Display for RequestError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::InvalidCommand => f.write_str(
                "nombre de comando inválido (palabras en minúsculas separadas por espacios)",
            ),
            Self::CommandTooLong { max } => {
                write!(f, "comando demasiado largo (máx. {max} bytes UTF-8)")
            }
            Self::ArgsTooLong { max } => {
                write!(f, "argumentos demasiado largos (máx. {max} bytes UTF-8)")
            }
            Self::TooManyArgs { max } => write!(f, "demasiados argumentos (máx. {max})"),
            Self::ControlCharacter => {
                f.write_str("el comando o sus argumentos contienen caracteres de control")
            }
        }
    }
}

impl std::error::Error for RequestError {}

/// Validates the command path and string arguments before sending them to Java.
pub fn validate_command_request(command: &str, args: &[String]) -> Result<(), RequestError> {
    if command.is_empty()
        || command.len() > MAX_COMMAND_BYTES
        || command.chars().any(char::is_control)
        || command.split(' ').any(|word| {
            word.is_empty()
                || !word.bytes().all(|byte| {
                    byte.is_ascii_lowercase()
                        || byte.is_ascii_digit()
                        || byte == b'_'
                        || byte == b'-'
                })
        })
    {
        return Err(if command.len() > MAX_COMMAND_BYTES {
            RequestError::CommandTooLong {
                max: MAX_COMMAND_BYTES,
            }
        } else {
            RequestError::InvalidCommand
        });
    }
    if args.len() > MAX_ARGS_COUNT {
        return Err(RequestError::TooManyArgs {
            max: MAX_ARGS_COUNT,
        });
    }
    let mut total = 0usize;
    for arg in args {
        if arg.chars().any(char::is_control) {
            return Err(RequestError::ControlCharacter);
        }
        total = total.saturating_add(arg.len());
        if total > MAX_ARGS_BYTES {
            return Err(RequestError::ArgsTooLong {
                max: MAX_ARGS_BYTES,
            });
        }
    }
    Ok(())
}

/// Encodes one `event_request` NDJSON line (without the trailing newline).
pub fn encode_event_request(
    id: u64,
    kind: PlayerEventKind,
    player_session: u64,
    uuid: &str,
    name: &str,
) -> String {
    let mut out = String::new();
    out.push_str("{\"type\":\"event_request\",\"id\":");
    out.push_str(&id.to_string());
    out.push_str(",\"event\":");
    push_json_string(&mut out, kind.wire_name());
    out.push_str(",\"playerSession\":");
    out.push_str(&player_session.to_string());
    out.push_str(",\"player\":{\"uuid\":");
    push_json_string(&mut out, uuid);
    out.push_str(",\"name\":");
    push_json_string(&mut out, name);
    out.push_str("}}");
    out
}

/// Encodes one `item_use_request` NDJSON line (without the trailing newline).
pub fn encode_item_use_request(
    id: u64,
    item: &str,
    hand: &str,
    uuid: &str,
    name: &str,
    player_pos: [i32; 3],
) -> String {
    let mut out = String::new();
    out.push_str("{\"type\":\"item_use_request\",\"id\":");
    out.push_str(&id.to_string());
    out.push_str(",\"item\":");
    push_json_string(&mut out, item);
    out.push_str(",\"hand\":");
    push_json_string(&mut out, hand);
    out.push_str(",\"pos\":[");
    out.push_str(&player_pos[0].to_string());
    out.push(',');
    out.push_str(&player_pos[1].to_string());
    out.push(',');
    out.push_str(&player_pos[2].to_string());
    out.push_str("],\"player\":{\"uuid\":");
    push_json_string(&mut out, uuid);
    out.push_str(",\"name\":");
    push_json_string(&mut out, name);
    out.push_str("}}");
    out
}

/// Returns whether a namespaced Minecraft item id is safe to forward to Java.
pub fn validate_item_id(item: &str) -> bool {
    if item.is_empty() || item.len() > MAX_ITEM_ID_BYTES {
        return false;
    }
    let Some((namespace, path)) = item.split_once(':') else {
        return false;
    };
    if namespace.is_empty() || path.is_empty() || path.contains(':') {
        return false;
    }
    namespace.bytes().all(|byte| {
        byte.is_ascii_lowercase() || byte.is_ascii_digit() || matches!(byte, b'_' | b'-' | b'.')
    }) && path.bytes().all(|byte| {
        byte.is_ascii_lowercase()
            || byte.is_ascii_digit()
            || matches!(byte, b'_' | b'-' | b'.' | b'/')
    })
}

/// Player data captured when a command runs as a real Horizon player.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct CommandPlayerContext {
    pub uuid: u128,
    pub name: String,
    pub permission_level: u8,
    pub play_time_ticks: Option<i32>,
}

/// Context attached to a command request: the command source's effective permission
/// level and, when the command executes as a real player, that player's snapshot.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct CommandContext {
    pub source_permission_level: u8,
    pub player: Option<CommandPlayerContext>,
}

/// Returns whether the command context fits the protocol limits and Java adapter.
pub fn validate_command_context(context: &CommandContext) -> bool {
    if context.source_permission_level > 4 {
        return false;
    }
    let Some(player) = &context.player else {
        return true;
    };
    player.permission_level <= 4
        && !player.name.is_empty()
        && player.name.len() <= MAX_PLAYER_NAME_BYTES
        && !player.name.chars().any(char::is_control)
        && player.play_time_ticks.is_none_or(|ticks| ticks >= 0)
}

/// Encodes one `command_request` NDJSON line (without the trailing newline).
pub fn encode_command_request(
    id: u64,
    command: &str,
    args: &[String],
    context: Option<&CommandContext>,
) -> String {
    let mut out = String::new();
    out.push_str("{\"type\":\"command_request\",\"id\":");
    out.push_str(&id.to_string());
    out.push_str(",\"command\":");
    push_json_string(&mut out, command);
    out.push_str(",\"args\":[");
    for (index, arg) in args.iter().enumerate() {
        if index > 0 {
            out.push(',');
        }
        push_json_string(&mut out, arg);
    }
    out.push(']');
    if let Some(context) = context {
        out.push_str(",\"sourcePermissionLevel\":");
        out.push_str(&context.source_permission_level.to_string());
        if let Some(player) = &context.player {
            out.push_str(",\"player\":{\"uuid\":");
            push_json_string(&mut out, &format_uuid(player.uuid));
            out.push_str(",\"name\":");
            push_json_string(&mut out, &player.name);
            out.push_str(",\"permissionLevel\":");
            out.push_str(&player.permission_level.to_string());
            if let Some(ticks) = player.play_time_ticks {
                out.push_str(",\"playTimeTicks\":");
                out.push_str(&ticks.to_string());
            }
            out.push('}');
        }
    }
    out.push('}');
    out
}

/// Returns whether a root command literal announced by the bridge can be registered
/// safely in Horizon's command tree.
pub fn validate_fabric_command_name(name: &str) -> bool {
    !name.is_empty()
        && name.len() <= MAX_FABRIC_COMMAND_NAME_BYTES
        && name.bytes().all(|byte| {
            byte.is_ascii_lowercase() || byte.is_ascii_digit() || byte == b'_' || byte == b'-'
        })
}

fn push_json_string(out: &mut String, value: &str) {
    out.push('"');
    for ch in value.chars() {
        match ch {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\u{0008}' => out.push_str("\\b"),
            '\u{000c}' => out.push_str("\\f"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            c if c.is_control() => {
                out.push_str(&format!("\\u{:04x}", c as u32));
            }
            c => out.push(c),
        }
    }
    out.push('"');
}

/// Replaces control characters with spaces, trims, and truncates to `max_bytes` UTF-8
/// bytes at a character boundary, appending `...` when truncated.
pub fn normalize_reply_text(text: &str, max_bytes: usize) -> (String, bool) {
    let replaced: String = text
        .chars()
        .map(|ch| if ch.is_control() { ' ' } else { ch })
        .collect();
    let trimmed = replaced.trim();
    if trimmed.len() <= max_bytes {
        return (trimmed.to_owned(), false);
    }
    let budget = max_bytes.saturating_sub(3);
    let mut end = budget.min(trimmed.len());
    while end > 0 && !trimmed.is_char_boundary(end) {
        end -= 1;
    }
    let mut out = String::with_capacity(end + 3);
    out.push_str(&trimmed[..end]);
    out.push_str("...");
    (out, true)
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum LogLevel {
    Info,
    Warn,
    Error,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ParsedLogLine {
    pub level: LogLevel,
    pub logger: String,
    pub message: String,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Event {
    Hello {
        protocol: u64,
        bridge: String,
        java: String,
        fabric_loader: String,
    },
    ModDiscovered {
        id: String,
        version: String,
        name: String,
    },
    EntrypointBegin {
        mod_id: String,
        stage: String,
        class: String,
    },
    EntrypointOk {
        mod_id: String,
        stage: String,
        class: String,
    },
    Ready {
        mods: u64,
    },
    Error {
        code: String,
        message: String,
        mod_id: Option<String>,
        stage: Option<String>,
        class: Option<String>,
    },
    CommandResponse(CommandResponse),
    EventResponse(EventResponse),
    FabricCommands {
        commands: Vec<String>,
    },
    FabricItemBehaviors {
        items: Vec<String>,
    },
    ItemUseResponse(ItemUseResponse),
    Unknown {
        kind: String,
    },
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ParseError(String);

impl ParseError {
    fn new(message: impl Into<String>) -> Self {
        Self(message.into())
    }
}

impl fmt::Display for ParseError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(&self.0)
    }
}

impl std::error::Error for ParseError {}

/// Parses one NDJSON line emitted by the Java bridge on stdout.
pub fn parse_event(line: &str) -> Result<Event, ParseError> {
    let value = parse_document(line)?;
    let Json::Object(object) = value else {
        return Err(ParseError::new("top-level JSON value is not an object"));
    };

    let kind = string_field(&object, "type")?;
    let event = match kind.as_str() {
        "hello" => Event::Hello {
            protocol: number_field(&object, "protocol")?,
            bridge: string_field(&object, "bridge")?,
            java: string_field(&object, "java")?,
            fabric_loader: string_field(&object, "fabricLoader")?,
        },
        "mod_discovered" => Event::ModDiscovered {
            id: string_field(&object, "id")?,
            version: string_field(&object, "version")?,
            name: string_field(&object, "name")?,
        },
        "entrypoint_begin" => Event::EntrypointBegin {
            mod_id: string_field(&object, "mod")?,
            stage: string_field(&object, "stage")?,
            class: string_field(&object, "class")?,
        },
        "entrypoint_ok" => Event::EntrypointOk {
            mod_id: string_field(&object, "mod")?,
            stage: string_field(&object, "stage")?,
            class: string_field(&object, "class")?,
        },
        "ready" => Event::Ready {
            mods: number_field(&object, "mods")?,
        },
        "error" => Event::Error {
            code: string_field(&object, "code")?,
            message: string_field(&object, "message")?,
            mod_id: optional_string_field(&object, "mod")?,
            stage: optional_string_field(&object, "stage")?,
            class: optional_string_field(&object, "class")?,
        },
        "command_response" => {
            let id = number_field(&object, "id")?;
            if id == 0 {
                return Err(ParseError::new("field \"id\" must be positive"));
            }
            match string_field(&object, "status")?.as_str() {
                "ok" => Event::CommandResponse(CommandResponse::Ok {
                    id,
                    text: string_field(&object, "text")?,
                    truncated: optional_bool_field(&object, "truncated")?.unwrap_or(false),
                }),
                "error" => Event::CommandResponse(CommandResponse::Error {
                    id,
                    code: string_field(&object, "code")?,
                    message: string_field(&object, "message")?,
                }),
                other => {
                    return Err(ParseError::new(format!(
                        "unknown command_response status {other:?}"
                    )));
                }
            }
        }
        "event_response" => {
            let id = number_field(&object, "id")?;
            if id == 0 {
                return Err(ParseError::new("field \"id\" must be positive"));
            }
            match string_field(&object, "status")?.as_str() {
                "ok" => Event::EventResponse(EventResponse::Ok {
                    id,
                    messages: string_array_field(&object, "messages")?,
                }),
                "error" => Event::EventResponse(EventResponse::Error {
                    id,
                    code: string_field(&object, "code")?,
                    message: string_field(&object, "message")?,
                }),
                other => {
                    return Err(ParseError::new(format!(
                        "unknown event_response status {other:?}"
                    )));
                }
            }
        }
        "fabric_commands" => Event::FabricCommands {
            commands: string_array_field(&object, "commands")?,
        },
        "fabric_item_behaviors" => Event::FabricItemBehaviors {
            items: string_array_field(&object, "items")?,
        },
        "item_use_response" => {
            let id = number_field(&object, "id")?;
            if id == 0 {
                return Err(ParseError::new("field \"id\" must be positive"));
            }
            match string_field(&object, "status")?.as_str() {
                "ok" => Event::ItemUseResponse(ItemUseResponse::Ok {
                    id,
                    result: string_field(&object, "result")?,
                    messages: string_array_field(&object, "messages")?,
                    actions: item_actions_field(&object, "actions")?,
                }),
                "error" => Event::ItemUseResponse(ItemUseResponse::Error {
                    id,
                    code: string_field(&object, "code")?,
                    message: string_field(&object, "message")?,
                }),
                other => {
                    return Err(ParseError::new(format!(
                        "unknown item_use_response status {other:?}"
                    )));
                }
            }
        }
        other => Event::Unknown {
            kind: other.to_owned(),
        },
    };
    Ok(event)
}

/// Parses one stderr line carrying the `@@FERROLOOM_LOG@@` prefix.
///
/// Returns `None` for lines without the prefix (plain bridge diagnostics).
pub fn parse_log_line(line: &str) -> Option<ParsedLogLine> {
    let rest = line.strip_prefix(LOG_PREFIX)?;
    let rest = rest.trim_start();
    let split_at = rest.find(|c: char| c.is_whitespace()).unwrap_or(rest.len());
    let level_token = &rest[..split_at];
    let rest = rest[split_at..].trim_start();

    let (logger, message) = match rest.split_once(" - ") {
        Some((logger, message)) => (logger.trim().to_owned(), message.to_owned()),
        None => (String::new(), rest.to_owned()),
    };
    let level = match level_token {
        "ERROR" => LogLevel::Error,
        "WARN" => LogLevel::Warn,
        _ => LogLevel::Info,
    };

    Some(ParsedLogLine {
        level,
        logger,
        message,
    })
}

fn string_field(object: &BTreeMap<String, Json>, key: &str) -> Result<String, ParseError> {
    match object.get(key) {
        Some(Json::String(value)) => Ok(value.clone()),
        Some(_) => Err(ParseError::new(format!("field {key:?} is not a string"))),
        None => Err(ParseError::new(format!("missing field {key:?}"))),
    }
}

fn optional_string_field(
    object: &BTreeMap<String, Json>,
    key: &str,
) -> Result<Option<String>, ParseError> {
    match object.get(key) {
        None | Some(Json::Null) => Ok(None),
        Some(Json::String(value)) => Ok(Some(value.clone())),
        Some(_) => Err(ParseError::new(format!("field {key:?} is not a string"))),
    }
}

fn string_array_field(
    object: &BTreeMap<String, Json>,
    key: &str,
) -> Result<Vec<String>, ParseError> {
    match object.get(key) {
        Some(Json::Array(values)) => values
            .iter()
            .map(|value| match value {
                Json::String(text) => Ok(text.clone()),
                _ => Err(ParseError::new(format!(
                    "field {key:?} must contain only strings"
                ))),
            })
            .collect(),
        Some(_) => Err(ParseError::new(format!("field {key:?} is not an array"))),
        None => Err(ParseError::new(format!("missing field {key:?}"))),
    }
}

fn item_actions_field(
    object: &BTreeMap<String, Json>,
    key: &str,
) -> Result<Vec<ItemAction>, ParseError> {
    let Some(Json::Array(values)) = object.get(key) else {
        return Err(ParseError::new(format!("field {key:?} must be an array")));
    };
    let mut actions = Vec::with_capacity(values.len());
    for value in values {
        let Json::Object(action) = value else {
            return Err(ParseError::new("item action must be an object"));
        };
        actions.push(match string_field(action, "kind")?.as_str() {
            "give_item" => ItemAction::GiveItem {
                item: string_field(action, "item")?,
                count: integer_field(action, "count")?,
            },
            "remove_item" => ItemAction::RemoveItem {
                item: string_field(action, "item")?,
                count: integer_field(action, "count")?,
            },
            "place_block" => ItemAction::PlaceBlock {
                state: string_field(action, "state")?,
                pos: int3_field(action, "pos")?,
                flags: integer_field(action, "flags")?,
            },
            "cooldown" => ItemAction::Cooldown {
                item: optional_string_field(action, "item")?,
                group: optional_string_field(action, "group")?,
                ticks: integer_field(action, "ticks")?,
            },
            other => {
                return Err(ParseError::new(format!(
                    "unknown item action kind {other:?}"
                )));
            }
        });
    }
    Ok(actions)
}

fn integer_field(object: &BTreeMap<String, Json>, key: &str) -> Result<i64, ParseError> {
    match object.get(key) {
        Some(Json::Number(value)) => value
            .parse::<i64>()
            .map_err(|_| ParseError::new(format!("field {key:?} is not an integer"))),
        Some(_) => Err(ParseError::new(format!("field {key:?} is not a number"))),
        None => Err(ParseError::new(format!("missing field {key:?}"))),
    }
}

fn int3_field(object: &BTreeMap<String, Json>, key: &str) -> Result<[i64; 3], ParseError> {
    let Some(Json::Array(values)) = object.get(key) else {
        return Err(ParseError::new(format!(
            "field {key:?} must be an array of 3 integers"
        )));
    };
    if values.len() != 3 {
        return Err(ParseError::new(format!(
            "field {key:?} must be an array of 3 integers"
        )));
    }
    let mut out = [0i64; 3];
    for (index, value) in values.iter().enumerate() {
        let Json::Number(number) = value else {
            return Err(ParseError::new(format!(
                "field {key:?} must contain only numbers"
            )));
        };
        out[index] = number
            .parse::<i64>()
            .map_err(|_| ParseError::new(format!("field {key:?} has a non-integer")))?;
    }
    Ok(out)
}

fn number_field(object: &BTreeMap<String, Json>, key: &str) -> Result<u64, ParseError> {
    match object.get(key) {
        Some(Json::Number(value)) => value
            .parse::<u64>()
            .map_err(|_| ParseError::new(format!("field {key:?} is not an unsigned integer"))),
        Some(_) => Err(ParseError::new(format!("field {key:?} is not a number"))),
        None => Err(ParseError::new(format!("missing field {key:?}"))),
    }
}

fn optional_bool_field(
    object: &BTreeMap<String, Json>,
    key: &str,
) -> Result<Option<bool>, ParseError> {
    match object.get(key) {
        None | Some(Json::Null) => Ok(None),
        Some(Json::Bool(value)) => Ok(Some(*value)),
        Some(_) => Err(ParseError::new(format!("field {key:?} is not a boolean"))),
    }
}

#[derive(Debug, Clone, PartialEq)]
enum Json {
    Null,
    Bool(bool),
    Number(String),
    String(String),
    Array(Vec<Json>),
    Object(BTreeMap<String, Json>),
}

fn parse_document(input: &str) -> Result<Json, ParseError> {
    let mut parser = Parser::new(input);
    parser.skip_whitespace();
    let value = parser.parse_value()?;
    parser.skip_whitespace();
    if parser.pos != input.len() {
        return Err(parser.error("trailing characters after JSON value"));
    }
    Ok(value)
}

struct Parser<'a> {
    input: &'a str,
    pos: usize,
}

impl<'a> Parser<'a> {
    fn new(input: &'a str) -> Self {
        Self { input, pos: 0 }
    }

    fn remaining(&self) -> &'a str {
        &self.input[self.pos..]
    }

    fn peek(&self) -> Option<u8> {
        self.input.as_bytes().get(self.pos).copied()
    }

    fn error(&self, message: &str) -> ParseError {
        ParseError::new(format!("{message} at byte {}", self.pos))
    }

    fn skip_whitespace(&mut self) {
        while matches!(self.peek(), Some(b' ' | b'\t' | b'\r' | b'\n')) {
            self.pos += 1;
        }
    }

    fn parse_value(&mut self) -> Result<Json, ParseError> {
        self.skip_whitespace();
        match self.peek() {
            Some(b'{') => self.parse_object(),
            Some(b'[') => self.parse_array(),
            Some(b'"') => self.parse_string().map(Json::String),
            Some(b't') => {
                self.expect_literal("true")?;
                Ok(Json::Bool(true))
            }
            Some(b'f') => {
                self.expect_literal("false")?;
                Ok(Json::Bool(false))
            }
            Some(b'n') => {
                self.expect_literal("null")?;
                Ok(Json::Null)
            }
            Some(b'-' | b'0'..=b'9') => self.parse_number(),
            Some(_) => Err(self.error("unexpected character")),
            None => Err(self.error("unexpected end of input")),
        }
    }

    fn expect_literal(&mut self, literal: &str) -> Result<(), ParseError> {
        if self.remaining().starts_with(literal) {
            self.pos += literal.len();
            Ok(())
        } else {
            Err(self.error("invalid literal"))
        }
    }

    fn parse_object(&mut self) -> Result<Json, ParseError> {
        self.pos += 1; // '{'
        let mut object = BTreeMap::new();
        self.skip_whitespace();
        if self.peek() == Some(b'}') {
            self.pos += 1;
            return Ok(Json::Object(object));
        }

        loop {
            self.skip_whitespace();
            let key = self.parse_string()?;
            self.skip_whitespace();
            if self.peek() != Some(b':') {
                return Err(self.error("expected ':'"));
            }
            self.pos += 1;
            let value = self.parse_value()?;
            object.insert(key, value);
            self.skip_whitespace();
            match self.peek() {
                Some(b',') => self.pos += 1,
                Some(b'}') => {
                    self.pos += 1;
                    return Ok(Json::Object(object));
                }
                _ => return Err(self.error("expected ',' or '}'")),
            }
        }
    }

    fn parse_array(&mut self) -> Result<Json, ParseError> {
        self.pos += 1; // '['
        let mut values = Vec::new();
        self.skip_whitespace();
        if self.peek() == Some(b']') {
            self.pos += 1;
            return Ok(Json::Array(values));
        }

        loop {
            values.push(self.parse_value()?);
            self.skip_whitespace();
            match self.peek() {
                Some(b',') => self.pos += 1,
                Some(b']') => {
                    self.pos += 1;
                    return Ok(Json::Array(values));
                }
                _ => return Err(self.error("expected ',' or ']'")),
            }
        }
    }

    fn parse_string(&mut self) -> Result<String, ParseError> {
        if self.peek() != Some(b'"') {
            return Err(self.error("expected string"));
        }
        self.pos += 1;
        let mut out = String::new();

        loop {
            let Some(byte) = self.peek() else {
                return Err(self.error("unterminated string"));
            };
            if byte == b'"' {
                self.pos += 1;
                return Ok(out);
            }
            if byte == b'\\' {
                self.pos += 1;
                let Some(escape) = self.peek() else {
                    return Err(self.error("unterminated escape"));
                };
                self.pos += 1;
                match escape {
                    b'"' => out.push('"'),
                    b'\\' => out.push('\\'),
                    b'/' => out.push('/'),
                    b'b' => out.push('\u{0008}'),
                    b'f' => out.push('\u{000c}'),
                    b'n' => out.push('\n'),
                    b'r' => out.push('\r'),
                    b't' => out.push('\t'),
                    b'u' => {
                        let code = self.parse_hex4()?;
                        if (0xD800..=0xDBFF).contains(&code) {
                            if self.remaining().starts_with("\\u") {
                                self.pos += 2;
                                let low = self.parse_hex4()?;
                                if (0xDC00..=0xDFFF).contains(&low) {
                                    let combined = 0x10000
                                        + (((code as u32) - 0xD800) << 10)
                                        + ((low as u32) - 0xDC00);
                                    out.push(char::from_u32(combined).unwrap_or('\u{FFFD}'));
                                } else {
                                    out.push('\u{FFFD}');
                                }
                            } else {
                                out.push('\u{FFFD}');
                            }
                        } else {
                            out.push(char::from_u32(code as u32).unwrap_or('\u{FFFD}'));
                        }
                    }
                    _ => return Err(self.error("invalid escape")),
                }
                continue;
            }
            if byte < 0x20 {
                return Err(self.error("control character in string"));
            }
            let Some(ch) = self.remaining().chars().next() else {
                return Err(self.error("unterminated string"));
            };
            out.push(ch);
            self.pos += ch.len_utf8();
        }
    }

    fn parse_hex4(&mut self) -> Result<u16, ParseError> {
        if self.pos + 4 > self.input.len() {
            return Err(self.error("incomplete unicode escape"));
        }
        let slice = &self.input[self.pos..self.pos + 4];
        if !slice.as_bytes().iter().all(|byte| byte.is_ascii_hexdigit()) {
            return Err(self.error("invalid unicode escape"));
        }
        let value =
            u16::from_str_radix(slice, 16).map_err(|_| self.error("invalid unicode escape"))?;
        self.pos += 4;
        Ok(value)
    }

    fn parse_number(&mut self) -> Result<Json, ParseError> {
        let start = self.pos;
        if self.peek() == Some(b'-') {
            self.pos += 1;
        }
        let integer_start = self.pos;
        while matches!(self.peek(), Some(b'0'..=b'9')) {
            self.pos += 1;
        }
        if self.pos == integer_start {
            return Err(self.error("invalid number"));
        }
        if self.peek() == Some(b'.') {
            self.pos += 1;
            let fraction_start = self.pos;
            while matches!(self.peek(), Some(b'0'..=b'9')) {
                self.pos += 1;
            }
            if self.pos == fraction_start {
                return Err(self.error("invalid number fraction"));
            }
        }
        if matches!(self.peek(), Some(b'e' | b'E')) {
            self.pos += 1;
            if matches!(self.peek(), Some(b'+' | b'-')) {
                self.pos += 1;
            }
            let exponent_start = self.pos;
            while matches!(self.peek(), Some(b'0'..=b'9')) {
                self.pos += 1;
            }
            if self.pos == exponent_start {
                return Err(self.error("invalid number exponent"));
            }
        }
        Ok(Json::Number(self.input[start..self.pos].to_owned()))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parses_all_known_events() {
        assert_eq!(
            parse_event(
                r#"{"type":"hello","protocol":1,"bridge":"0.1.0","java":"25.0.5","fabricLoader":"0.20.1"}"#
            )
            .unwrap(),
            Event::Hello {
                protocol: 1,
                bridge: "0.1.0".to_owned(),
                java: "25.0.5".to_owned(),
                fabric_loader: "0.20.1".to_owned(),
            }
        );
        assert_eq!(
            parse_event(
                r#"{"type":"mod_discovered","id":"ferroloom-example","version":"1.0.0","name":"FerroLoom Example","entrypoints":{"main":["dev.ferroloom.example.FerroLoomExample"]}}"#
            )
            .unwrap(),
            Event::ModDiscovered {
                id: "ferroloom-example".to_owned(),
                version: "1.0.0".to_owned(),
                name: "FerroLoom Example".to_owned(),
            }
        );
        assert_eq!(
            parse_event(
                r#"{"type":"entrypoint_begin","mod":"ferroloom-example","stage":"main","class":"dev.ferroloom.example.FerroLoomExample"}"#
            )
            .unwrap(),
            Event::EntrypointBegin {
                mod_id: "ferroloom-example".to_owned(),
                stage: "main".to_owned(),
                class: "dev.ferroloom.example.FerroLoomExample".to_owned(),
            }
        );
        assert_eq!(
            parse_event(
                r#"{"type":"entrypoint_ok","mod":"ferroloom-example","stage":"main","class":"dev.ferroloom.example.FerroLoomExample"}"#
            )
            .unwrap(),
            Event::EntrypointOk {
                mod_id: "ferroloom-example".to_owned(),
                stage: "main".to_owned(),
                class: "dev.ferroloom.example.FerroLoomExample".to_owned(),
            }
        );
        assert_eq!(
            parse_event(r#"{"type":"ready","mods":1}"#).unwrap(),
            Event::Ready { mods: 1 }
        );
        assert_eq!(
            parse_event(
                r#"{"type":"error","code":"ENTRYPOINT_FAILED","message":"boom \"quoted\"\nline","mod":"m","stage":"main","class":"C"}"#
            )
            .unwrap(),
            Event::Error {
                code: "ENTRYPOINT_FAILED".to_owned(),
                message: "boom \"quoted\"\nline".to_owned(),
                mod_id: Some("m".to_owned()),
                stage: Some("main".to_owned()),
                class: Some("C".to_owned()),
            }
        );
        assert_eq!(
            parse_event(r#"{"type":"fabric_commands","commands":["saludo","floom_test"]}"#)
                .unwrap(),
            Event::FabricCommands {
                commands: vec!["saludo".to_owned(), "floom_test".to_owned()],
            }
        );
        assert_eq!(
            parse_event(
                r#"{"type":"fabric_item_behaviors","items":["ferroloom_content:ruby_wand"]}"#
            )
            .unwrap(),
            Event::FabricItemBehaviors {
                items: vec!["ferroloom_content:ruby_wand".to_owned()],
            }
        );
        assert_eq!(
            parse_event(
                r#"{"type":"item_use_response","id":9,"status":"ok","result":"success","messages":["La varita brilla"],"actions":[{"kind":"give_item","item":"minecraft:dirt","count":2},{"kind":"remove_item","item":"minecraft:stone","count":1},{"kind":"place_block","state":"minecraft:gold_block","pos":[11,64,20],"flags":3},{"kind":"cooldown","item":"ferroloom_content:ruby_wand","ticks":40}]}"#
            )
            .unwrap(),
            Event::ItemUseResponse(ItemUseResponse::Ok {
                id: 9,
                result: "success".to_owned(),
                messages: vec!["La varita brilla".to_owned()],
                actions: vec![
                    ItemAction::GiveItem {
                        item: "minecraft:dirt".to_owned(),
                        count: 2,
                    },
                    ItemAction::RemoveItem {
                        item: "minecraft:stone".to_owned(),
                        count: 1,
                    },
                    ItemAction::PlaceBlock {
                        state: "minecraft:gold_block".to_owned(),
                        pos: [11, 64, 20],
                        flags: 3,
                    },
                    ItemAction::Cooldown {
                        item: Some("ferroloom_content:ruby_wand".to_owned()),
                        group: None,
                        ticks: 40,
                    },
                ],
            })
        );
        assert_eq!(
            parse_event(
                r#"{"type":"item_use_response","id":10,"status":"error","code":"UNSUPPORTED_CONTEXT","message":"level.getBlockState is not supported"}"#
            )
            .unwrap(),
            Event::ItemUseResponse(ItemUseResponse::Error {
                id: 10,
                code: "UNSUPPORTED_CONTEXT".to_owned(),
                message: "level.getBlockState is not supported".to_owned(),
            })
        );
        assert_eq!(
            parse_event(r#"{"type":"future_event","x":true}"#).unwrap(),
            Event::Unknown {
                kind: "future_event".to_owned()
            }
        );
    }

    #[test]
    fn rejects_malformed_or_incomplete_events() {
        assert!(parse_event("not json").is_err());
        assert!(parse_event("[]").is_err());
        assert!(parse_event(r#"{"type":"ready"}"#).is_err());
        assert!(parse_event(r#"{"type":"ready","mods":"1"}"#).is_err());
        assert!(parse_event(r#"{"type":"ready","mods":1} trailing"#).is_err());
    }

    #[test]
    fn parses_command_responses() {
        assert_eq!(
            parse_event(
                r#"{"type":"command_response","id":42,"status":"ok","text":"Hello, Ender!","truncated":false}"#
            )
            .unwrap(),
            Event::CommandResponse(CommandResponse::Ok {
                id: 42,
                text: "Hello, Ender!".to_owned(),
                truncated: false,
            })
        );
        assert_eq!(
            parse_event(
                r#"{"type":"command_response","id":7,"status":"error","code":"HANDLER_FAILED","message":"boom"}"#
            )
            .unwrap(),
            Event::CommandResponse(CommandResponse::Error {
                id: 7,
                code: "HANDLER_FAILED".to_owned(),
                message: "boom".to_owned(),
            })
        );
        assert!(
            parse_event(r#"{"type":"command_response","id":0,"status":"ok","text":"x"}"#).is_err()
        );
        assert!(parse_event(r#"{"type":"command_response","id":1,"status":"ok"}"#).is_err());
        assert!(
            parse_event(r#"{"type":"command_response","id":1,"status":"maybe","text":"x"}"#)
                .is_err()
        );
        assert!(
            parse_event(
                r#"{"type":"command_response","id":1,"status":"ok","text":"x","truncated":"no"}"#
            )
            .is_err()
        );
    }

    #[test]
    fn validates_and_encodes_command_requests() {
        let args = vec!["Ender".to_owned()];
        validate_command_request("floom hello", &args).unwrap();
        assert_eq!(
            encode_command_request(42, "floom hello", &args, None),
            r#"{"type":"command_request","id":42,"command":"floom hello","args":["Ender"]}"#
        );
        assert_eq!(
            encode_command_request(1, "floom hello", &["a\"b\\c\n".to_owned()], None),
            r#"{"type":"command_request","id":1,"command":"floom hello","args":["a\"b\\c\n"]}"#
        );

        assert!(matches!(
            validate_command_request("floom Hello", &[]),
            Err(RequestError::InvalidCommand)
        ));
        assert!(matches!(
            validate_command_request("floom  hello", &[]),
            Err(RequestError::InvalidCommand)
        ));
        assert!(matches!(
            validate_command_request(&"a".repeat(MAX_COMMAND_BYTES + 1), &[]),
            Err(RequestError::CommandTooLong { .. })
        ));
        assert!(matches!(
            validate_command_request("floom hello", &["x".repeat(MAX_ARGS_BYTES + 1)]),
            Err(RequestError::ArgsTooLong { .. })
        ));
        assert!(matches!(
            validate_command_request("floom hello", &vec!["".to_owned(); MAX_ARGS_COUNT + 1]),
            Err(RequestError::TooManyArgs { .. })
        ));
        assert!(matches!(
            validate_command_request("floom hello", &["a\nb".to_owned()]),
            Err(RequestError::ControlCharacter)
        ));
    }

    #[test]
    fn encodes_and_validates_command_context() {
        let context = CommandContext {
            source_permission_level: 0,
            player: Some(CommandPlayerContext {
                uuid: 0x069a79f4_44e9_4726_a5be_fca90e38aaf5,
                name: "Ender".to_owned(),
                permission_level: 4,
                play_time_ticks: Some(1234),
            }),
        };
        assert!(validate_command_context(&context));
        assert_eq!(
            encode_command_request(42, "playtime", &[], Some(&context)),
            r#"{"type":"command_request","id":42,"command":"playtime","args":[],"sourcePermissionLevel":0,"player":{"uuid":"069a79f4-44e9-4726-a5be-fca90e38aaf5","name":"Ender","permissionLevel":4,"playTimeTicks":1234}}"#
        );

        let no_player = CommandContext {
            source_permission_level: 4,
            player: None,
        };
        assert!(validate_command_context(&no_player));
        assert_eq!(
            encode_command_request(7, "playtime", &[], Some(&no_player)),
            r#"{"type":"command_request","id":7,"command":"playtime","args":[],"sourcePermissionLevel":4}"#
        );

        let mut missing_stat = context.clone();
        missing_stat.player.as_mut().unwrap().play_time_ticks = None;
        assert!(validate_command_context(&missing_stat));
        assert_eq!(
            encode_command_request(8, "playtime", &[], Some(&missing_stat)),
            r#"{"type":"command_request","id":8,"command":"playtime","args":[],"sourcePermissionLevel":0,"player":{"uuid":"069a79f4-44e9-4726-a5be-fca90e38aaf5","name":"Ender","permissionLevel":4}}"#
        );

        let mut invalid = context.clone();
        invalid.source_permission_level = 5;
        assert!(!validate_command_context(&invalid));
        let mut invalid = context.clone();
        invalid.player.as_mut().unwrap().permission_level = 5;
        assert!(!validate_command_context(&invalid));
        let mut invalid = context.clone();
        invalid.player.as_mut().unwrap().play_time_ticks = Some(-1);
        assert!(!validate_command_context(&invalid));
        let mut invalid = context.clone();
        invalid.player.as_mut().unwrap().name = String::new();
        assert!(!validate_command_context(&invalid));
        let mut invalid = context.clone();
        invalid.player.as_mut().unwrap().name = "a\nb".to_owned();
        assert!(!validate_command_context(&invalid));
        let mut invalid = context;
        invalid.player.as_mut().unwrap().name = "x".repeat(MAX_PLAYER_NAME_BYTES + 1);
        assert!(!validate_command_context(&invalid));
    }

    #[test]
    fn normalizes_and_truncates_reply_text() {
        assert_eq!(
            normalize_reply_text("  a\nb\tc  ", MAX_REPLY_BYTES),
            ("a b c".to_owned(), false)
        );
        let (text, truncated) = normalize_reply_text(&"é".repeat(MAX_REPLY_BYTES), MAX_REPLY_BYTES);
        assert!(truncated);
        assert!(text.len() <= MAX_REPLY_BYTES);
        assert!(text.ends_with("..."));
        assert!(text.is_char_boundary(text.len()));
        let (long, truncated) = normalize_reply_text(&"x".repeat(5000), MAX_REPLY_BYTES);
        assert!(truncated);
        assert_eq!(long.len(), MAX_REPLY_BYTES);
        assert_eq!(long, format!("{}...", "x".repeat(MAX_REPLY_BYTES - 3)));
    }

    #[test]
    fn formats_uuids_and_encodes_event_requests() {
        assert_eq!(
            format_uuid(0x069a79f4_44e9_4726_a5be_fca90e38aaf5),
            "069a79f4-44e9-4726-a5be-fca90e38aaf5"
        );
        assert_eq!(
            encode_event_request(
                7,
                PlayerEventKind::Join,
                3,
                "069a79f4-44e9-4726-a5be-fca90e38aaf5",
                "Ender"
            ),
            r#"{"type":"event_request","id":7,"event":"player_join","playerSession":3,"player":{"uuid":"069a79f4-44e9-4726-a5be-fca90e38aaf5","name":"Ender"}}"#
        );
    }

    #[test]
    fn validates_and_encodes_item_use_requests() {
        assert_eq!(
            encode_item_use_request(
                5,
                "ferroloom_content:ruby_wand",
                "main",
                "069a79f4-44e9-4726-a5be-fca90e38aaf5",
                "Ender",
                [10, 64, -20],
            ),
            r#"{"type":"item_use_request","id":5,"item":"ferroloom_content:ruby_wand","hand":"main","pos":[10,64,-20],"player":{"uuid":"069a79f4-44e9-4726-a5be-fca90e38aaf5","name":"Ender"}}"#
        );
        assert!(validate_item_id("ferroloom_content:ruby_wand"));
        assert!(validate_item_id("a:b/c.d-e"));
        assert!(!validate_item_id(""));
        assert!(!validate_item_id("ruby_wand"));
        assert!(!validate_item_id("Ferro:Wand"));
        assert!(!validate_item_id("a:b:c"));
        assert!(!validate_item_id(":wand"));
        assert!(!validate_item_id("mod:"));
        assert!(!validate_item_id(&format!(
            "a:{}",
            "x".repeat(MAX_ITEM_ID_BYTES)
        )));
        assert!(parse_event(r#"{"type":"fabric_item_behaviors","items":"wand"}"#).is_err());
        assert!(
            parse_event(
                r#"{"type":"item_use_response","id":0,"status":"ok","result":"success","messages":[],"actions":[]}"#
            )
            .is_err()
        );
        assert!(
            parse_event(
                r#"{"type":"item_use_response","id":1,"status":"ok","messages":[],"actions":[]}"#
            )
            .is_err()
        );
        assert!(
            parse_event(
                r#"{"type":"item_use_response","id":1,"status":"ok","result":"success","messages":[],"actions":[{"kind":"give_item","item":"minecraft:dirt","count":"two"}]}"#
            )
            .is_err()
        );
        assert!(
            parse_event(
                r#"{"type":"item_use_response","id":1,"status":"ok","result":"success","messages":[],"actions":[{"kind":"place_block","state":"minecraft:stone","pos":[1,2],"flags":3}]}"#
            )
            .is_err()
        );
    }

    #[test]
    fn parses_event_responses() {
        assert_eq!(
            parse_event(
                r#"{"type":"event_response","id":15,"status":"ok","messages":["Welcome, Ender!","Second"]}"#
            )
            .unwrap(),
            Event::EventResponse(EventResponse::Ok {
                id: 15,
                messages: vec!["Welcome, Ender!".to_owned(), "Second".to_owned()],
            })
        );
        assert_eq!(
            parse_event(r#"{"type":"event_response","id":16,"status":"ok","messages":[]}"#)
                .unwrap(),
            Event::EventResponse(EventResponse::Ok {
                id: 16,
                messages: Vec::new(),
            })
        );
        assert_eq!(
            parse_event(
                r#"{"type":"event_response","id":17,"status":"error","code":"BUSY","message":"full"}"#
            )
            .unwrap(),
            Event::EventResponse(EventResponse::Error {
                id: 17,
                code: "BUSY".to_owned(),
                message: "full".to_owned(),
            })
        );
        assert!(
            parse_event(r#"{"type":"event_response","id":0,"status":"ok","messages":[]}"#).is_err()
        );
        assert!(
            parse_event(r#"{"type":"event_response","id":1,"status":"ok","messages":[1]}"#)
                .is_err()
        );
        assert!(parse_event(r#"{"type":"event_response","id":1,"status":"ok"}"#).is_err());
        assert!(parse_event(r#"{"type":"fabric_commands","commands":"saludo"}"#).is_err());
        assert!(parse_event(r#"{"type":"fabric_commands","commands":[1]}"#).is_err());
    }

    #[test]
    fn validates_fabric_command_names() {
        assert!(validate_fabric_command_name("saludo"));
        assert!(validate_fabric_command_name("floom_test-2"));
        assert!(!validate_fabric_command_name(""));
        assert!(!validate_fabric_command_name("Saludo"));
        assert!(!validate_fabric_command_name("saludo ahora"));
        assert!(!validate_fabric_command_name(
            "saludo
"
        ));
        assert!(!validate_fabric_command_name(
            &"a".repeat(MAX_FABRIC_COMMAND_NAME_BYTES + 1)
        ));
    }

    #[test]
    fn parses_prefixed_log_lines() {
        let parsed = parse_log_line(
            "@@FERROLOOM_LOG@@ INFO  ferroloom-example - FerroLoom example mod initialized (onInitialize)",
        )
        .expect("prefixed line");
        assert_eq!(parsed.level, LogLevel::Info);
        assert_eq!(parsed.logger, "ferroloom-example");
        assert_eq!(
            parsed.message,
            "FerroLoom example mod initialized (onInitialize)"
        );

        let warn =
            parse_log_line("@@FERROLOOM_LOG@@ WARN FabricLoader/Resolution - a - b").unwrap();
        assert_eq!(warn.level, LogLevel::Warn);
        assert_eq!(warn.logger, "FabricLoader/Resolution");
        assert_eq!(warn.message, "a - b");

        assert!(parse_log_line("ferroloom-bridge: shutting down (requested)").is_none());
    }
}
