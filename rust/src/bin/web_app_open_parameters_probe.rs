// (Unofficial) Rust side of the `web_app_open_parameters` lane; the oracle is
// `tools/fixtures/web_app_open_parameters_probe.cpp` over the real
// `td/telegram/WebAppOpenParameters.cpp` and `td/telegram/misc.cpp`.
//
// Build: cargo build --release --target x86_64-pc-windows-gnu --bin web_app_open_parameters_probe
// Run:   rust/target/x86_64-pc-windows-gnu/release/web_app_open_parameters_probe.exe <script.txt>
//
// Rules this side reproduces (docs/facts.md F406):
//   * a null parameter object leaves `is_compact()`, `is_full_screen()` false and
//     the name empty;
//   * the mode is a three-way switch: `Compact` sets compact, `FullSize` sets
//     neither, `FullScreen` sets full screen;
//   * `clean_input_string`: invalid UTF-8 clears the whole name; bytes `0..=9`
//     and `11..=32` become a space (a newline is kept); `\r` is dropped;
//     U+2028..U+202E and U+0333/U+033F/U+030A are dropped; everything else is
//     kept; the result is truncated to 35000 bytes on a UTF-8 boundary.

use std::io::Write;

#[allow(dead_code)]
#[path = "../script_tokens.rs"]
mod script_tokens;

use script_tokens::{split_tokens, trim_line};

const LENGTH_LIMIT: usize = 35000;

fn is_utf8_first_code_unit(byte: u8) -> bool {
    byte & 0xC0 != 0x80
}

/// `td::check_utf8`: strict validation of the whole buffer.
fn is_valid_utf8(bytes: &[u8]) -> bool {
    std::str::from_utf8(bytes).is_ok()
}

/// `td::clean_input_string`; `None` means the caller clears the string.
fn clean_input_string(bytes: &[u8]) -> Option<Vec<u8>> {
    if !is_valid_utf8(bytes) {
        return None;
    }
    let mut result = Vec::with_capacity(bytes.len());
    let mut pos = 0;
    while pos < bytes.len() {
        let byte = bytes[pos];
        match byte {
            b'\r' => {}
            0..=9 | 11..=12 | 14..=32 => result.push(b' '),
            _ => {
                // remove U+2028..U+202E
                if byte == 0xe2 && pos + 2 < bytes.len() && bytes[pos + 1] == 0x80 {
                    let next = bytes[pos + 2];
                    if (0xa8..=0xae).contains(&next) {
                        pos += 2;
                        pos += 1;
                        continue;
                    }
                }
                // remove U+0333 / U+033F / U+030A
                if byte == 0xcc && pos + 1 < bytes.len() {
                    let next = bytes[pos + 1];
                    if next == 0xb3 || next == 0xbf || next == 0x8a {
                        pos += 1;
                        pos += 1;
                        continue;
                    }
                }
                result.push(byte);
            }
        }
        pos += 1;
        if result.len() >= LENGTH_LIMIT - 3 && is_utf8_first_code_unit(*result.last().unwrap()) {
            while result.len() < LENGTH_LIMIT && pos < bytes.len() && !is_utf8_first_code_unit(bytes[pos]) {
                result.push(bytes[pos]);
                pos += 1;
            }
            break;
        }
    }
    Some(result)
}

fn to_hex(bytes: &[u8]) -> String {
    if bytes.is_empty() {
        return "-".to_string();
    }
    let mut text = String::with_capacity(bytes.len() * 2);
    for byte in bytes {
        text.push_str(&format!("{:02x}", byte));
    }
    text
}

fn from_hex(token: &[u8]) -> Vec<u8> {
    if token == b"-" {
        return Vec::new();
    }
    let digit = |c: u8| -> u8 {
        if c.is_ascii_digit() {
            c - b'0'
        } else if (b'a'..=b'f').contains(&c) {
            c - b'a' + 10
        } else {
            c - b'A' + 10
        }
    };
    let mut bytes = Vec::with_capacity(token.len() / 2);
    let mut index = 0;
    while index + 1 < token.len() {
        bytes.push(digit(token[index]) * 16 + digit(token[index + 1]));
        index += 2;
    }
    bytes
}

/// What this side has to answer for one parameter object.
struct WebAppOpenParameters {
    application_name: Vec<u8>,
    is_compact: bool,
    is_full_screen: bool,
}

impl WebAppOpenParameters {
    fn new(mode: &[u8], name: &[u8]) -> WebAppOpenParameters {
        let mut parameters = WebAppOpenParameters {
            application_name: Vec::new(),
            is_compact: false,
            is_full_screen: false,
        };
        match mode {
            b"-" => {}
            b"compact" => parameters.is_compact = true,
            b"fullsize" => {}
            b"fullscreen" => parameters.is_full_screen = true,
            other => {
                eprintln!("bad mode {}", String::from_utf8_lossy(other));
                std::process::exit(2);
            }
        }
        if let Some(cleaned) = clean_input_string(name) {
            parameters.application_name = cleaned;
        }
        parameters
    }

    fn mode_name(&self) -> &'static str {
        if self.is_full_screen {
            "fullscreen"
        } else if self.is_compact {
            "compact"
        } else {
            "plain"
        }
    }
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    let mut out = std::io::stdout();
    if args.len() != 2 {
        eprintln!("usage: web_app_open_parameters_probe <script.txt>");
        std::process::exit(2);
    }

    let script = std::fs::read(&args[1]).expect("cannot read script");
    for raw_line in script.split(|c| *c == b'\n') {
        let line = trim_line(raw_line);
        if line.is_empty() || line[0] == b'#' {
            continue;
        }
        let tokens = split_tokens(line);
        match tokens[0] {
            b"params" => {
                let parameters = WebAppOpenParameters::new(tokens[1], &from_hex(tokens[2]));
                let _ = writeln!(
                    out,
                    "params mode={} compact={} full={} name={}",
                    parameters.mode_name(),
                    parameters.is_compact as u8,
                    parameters.is_full_screen as u8,
                    to_hex(&parameters.application_name)
                );
            }
            b"null" => {
                let parameters = WebAppOpenParameters::new(b"-", b"");
                let _ = writeln!(
                    out,
                    "null mode={} compact={} full={} name={}",
                    parameters.mode_name(),
                    parameters.is_compact as u8,
                    parameters.is_full_screen as u8,
                    to_hex(&parameters.application_name)
                );
            }
            other => {
                eprintln!("unknown command {}", String::from_utf8_lossy(other));
                std::process::exit(2);
            }
        }
    }
}