// (Unofficial) Rust side of the `message_origin` lane; the oracle is
// `tools/fixtures/message_origin_probe.cpp` over the real
// `td/telegram/MessageOrigin.hpp` templates.
//
// Build: cargo build --release --target x86_64-pc-windows-gnu --bin message_origin_probe
// Run:   rust/target/x86_64-pc-windows-gnu/release/message_origin_probe.exe <script.txt>
//
// Same script language and same stdout bytes as the C++ probe. `--check <case>`
// runs one parse that must abort: the assert in `parse_with_version` is the
// port of the C++ `CHECK(sender_dialog_id is a channel)`.
//
// `panic = "abort"` (workspace profile) turns that assert into `__fastfail`,
// which hands the process to Windows Error Reporting — it keeps the stdout
// pipe open for seconds and can stall the harness. The hook below exits with
// code 3 instead, which is what the C++ `abort()` reports: same observable,
// nothing on stdout, non-zero exit.

#[allow(dead_code)]
#[path = "../script_tokens.rs"]
mod script_tokens;

#[allow(dead_code)]
#[path = "../tl_binary.rs"]
mod tl_binary;

#[allow(dead_code)]
#[path = "../telegram_dialog_id.rs"]
mod telegram_dialog_id;

#[allow(dead_code)]
#[path = "../telegram_message_id.rs"]
mod telegram_message_id;

#[allow(dead_code)]
#[path = "../telegram_message_origin.rs"]
mod telegram_message_origin;

use script_tokens::{split_tokens, trim_line};
use telegram_message_origin::{MessageOrigin, CURRENT_VERSION};
use tl_binary::{TlReader, TlWriter};

fn hex_bytes(bytes: &[u8]) -> String {
    const DIGITS: &[u8; 16] = b"0123456789abcdef";
    let mut out = String::with_capacity(bytes.len() * 2);
    for byte in bytes {
        out.push(DIGITS[(byte >> 4) as usize] as char);
        out.push(DIGITS[(byte & 15) as usize] as char);
    }
    out
}

fn decode_hex(token: &[u8]) -> Vec<u8> {
    if token == b"-" {
        return Vec::new();
    }
    if token.len() % 2 != 0 {
        eprintln!("odd-length hex token");
        std::process::exit(2);
    }
    let mut out = Vec::with_capacity(token.len() / 2);
    for pair in token.chunks(2) {
        let text = std::str::from_utf8(pair).unwrap();
        out.push(u8::from_str_radix(text, 16).unwrap_or_else(|_| {
            eprintln!("bad hex digit");
            std::process::exit(2);
        }));
    }
    out
}

fn parse_i64(token: &[u8]) -> i64 {
    std::str::from_utf8(token)
        .unwrap_or_else(|_| panic!("bad integer token"))
        .parse()
        .unwrap_or_else(|_| panic!("bad integer token"))
}

fn parse_i32(token: &[u8]) -> i32 {
    parse_i64(token) as i32
}

fn build(tokens: &[&[u8]]) -> MessageOrigin {
    assert!(tokens.len() == 6, "st wants 5 arguments");
    MessageOrigin {
        sender_user_id: parse_i64(tokens[1]),
        sender_dialog_id: parse_i64(tokens[2]),
        message_id: parse_i64(tokens[3]),
        author_signature: decode_hex(tokens[4]),
        sender_name: decode_hex(tokens[5]),
    }
}

fn parse_and_print(raw: &[u8], version: i32) {
    let mut reader = TlReader::new(raw);
    let origin = MessageOrigin::parse_with_version(&mut reader, version);
    reader.fetch_end();
    let mut writer = TlWriter::new();
    origin.store(&mut writer);
    let restore = writer.into_bytes();
    let error_pos = match reader.error_pos() {
        Some(pos) => pos as i64,
        None => -1,
    };
    println!(
        "p ok={} errpos={} left={} restore={}",
        reader.ok() as u8,
        error_pos,
        reader.left_len(),
        hex_bytes(&restore)
    );
}

/// The `--check` wires: every dialog id here is not a channel, or the `int64`
/// read fails, which yields `0` and fails the same check.
fn check_wire(case_name: &str) -> Option<&'static [u8]> {
    let hex: &[u8] = match case_name {
        "dialog_chat" => b"02000000fbffffffffffffff",
        "dialog_user" => b"020000000500000000000000",
        // `ZERO_SECRET_CHAT_ID` itself is a channel by the monoforum range, so
        // the secret-chat case steps one below it.
        "dialog_secret" => b"02000000ffdfb5562efeffff",
        "dialog_zero_channel" => b"0200000000f05a2b17ffffff",
        "dialog_none" => b"02000000ffbf6bad5cfcffff",
        "dialog_truncated" => b"02000000",
        _ => return None,
    };
    Some(hex)
}

fn main() {
    std::panic::set_hook(Box::new(|info| {
        eprintln!("{info}");
        std::process::exit(3);
    }));
    let args: Vec<String> = std::env::args().collect();
    if args.len() == 3 && args[1] == "--check" {
        let wire = match check_wire(&args[2]) {
            Some(wire) => decode_hex(wire),
            None => {
                eprintln!("unknown check case {}", args[2]);
                std::process::exit(2);
            }
        };
        let mut reader = TlReader::new(&wire);
        let _origin = MessageOrigin::parse_with_version(&mut reader, CURRENT_VERSION);
        reader.fetch_end();
        // Surviving the parse means the CHECK did not fire.
        eprintln!("check {} survived", args[2]);
        return;
    }
    if args.len() != 2 {
        eprintln!("usage: message_origin_probe <script.txt> | --check <case>");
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
            b"st" => {
                let origin = build(&tokens);
                let mut writer = TlWriter::new();
                origin.store(&mut writer);
                let bytes = writer.into_bytes();
                println!("st len={} bytes={}", bytes.len(), hex_bytes(&bytes));
            }
            b"p" => parse_and_print(&decode_hex(tokens[1]), CURRENT_VERSION),
            b"pv" => parse_and_print(&decode_hex(tokens[2]), parse_i32(tokens[1])),
            other => {
                eprintln!("unknown command {}", String::from_utf8_lossy(other));
                std::process::exit(2);
            }
        }
    }
}