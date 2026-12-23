//! NDJSON protocol parsing and stderr log-line parsing for the FerroLoom bridge.

use std::collections::BTreeMap;
use std::fmt;

/// Prefix used by the bridge for log records relayed to Rust.
pub const LOG_PREFIX: &str = "@@FERROLOOM_LOG@@";
/// Command written to the bridge's stdin to request a clean shutdown.
pub const SHUTDOWN_COMMAND: &str = "{\"type\":\"shutdown\"}\n";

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

fn number_field(object: &BTreeMap<String, Json>, key: &str) -> Result<u64, ParseError> {
    match object.get(key) {
        Some(Json::Number(value)) => value
            .parse::<u64>()
            .map_err(|_| ParseError::new(format!("field {key:?} is not an unsigned integer"))),
        Some(_) => Err(ParseError::new(format!("field {key:?} is not a number"))),
        None => Err(ParseError::new(format!("missing field {key:?}"))),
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
