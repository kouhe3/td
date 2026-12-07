// (Unofficial) Rust side of the `to_do_completion` lane; the oracle is
// `tools/fixtures/to_do_completion_probe.cpp` over the real
// `td/telegram/ToDoCompletion.hpp` `store`/`parse` templates.
//
// Build: cargo build --release --target x86_64-pc-windows-gnu --bin to_do_completion_probe
// Run:   rust/target/x86_64-pc-windows-gnu/release/to_do_completion_probe.exe <script.txt>
//
// Same script language and same stdout bytes as the C++ probe.
//
// Commands:
//   st <id> <completed-by-int64> <date>
//   p <wire-hex>
//
// Output (one line per command):
//   st len=<n> bytes=<hex>
//   p ok=<0|1> errpos=<n> left=<n> id=<n> dialog=<0|1> completed_by=<int64> date=<n> restore=<hex>
//
// `<completed-by-int64>` is the raw `DialogId` value; `store` derives the flag
// from it (`dialog = !(0 < id <= MAX_USER_ID)`).

#[allow(dead_code)]
#[path = "../script_tokens.rs"]
mod script_tokens;

#[allow(dead_code)]
#[path = "../tl_binary.rs"]
mod tl_binary;

#[allow(dead_code)]
#[path = "../telegram_message_entity_wire.rs"]
mod telegram_message_entity_wire;

#[allow(dead_code)]
#[path = "../telegram_to_do_completion_wire.rs"]
mod telegram_to_do_completion_wire;

use script_tokens::{split_tokens, trim_line};
use telegram_to_do_completion_wire::{is_completed_by_dialog, ToDoCompletionWire};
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

fn main() {
    let args: Vec<String> = std::env::args().collect();
    if args.len() != 2 {
        eprintln!("usage: to_do_completion_probe <script.txt>");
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
                let value = ToDoCompletionWire {
                    id: parse_i32(tokens[1]),
                    completed_by: parse_i64(tokens[2]),
                    date: parse_i32(tokens[3]),
                };
                let mut writer = TlWriter::new();
                value.store(&mut writer);
                let bytes = writer.into_bytes();
                println!("st len={} bytes={}", bytes.len(), hex_bytes(&bytes));
            }
            b"p" => {
                let raw = decode_hex(tokens[1]);
                let mut reader = TlReader::new(&raw);
                let value = ToDoCompletionWire::parse(&mut reader);
                reader.fetch_end();
                let mut writer = TlWriter::new();
                value.store(&mut writer);
                let restore = writer.into_bytes();
                let error_pos = match reader.error_pos() {
                    Some(pos) => pos as i64,
                    None => -1,
                };
                println!(
                    "p ok={} errpos={} left={} id={} dialog={} completed_by={} date={} restore={}",
                    reader.ok() as u8,
                    error_pos,
                    reader.left_len(),
                    value.id,
                    is_completed_by_dialog(value.completed_by) as u8,
                    value.completed_by,
                    value.date,
                    hex_bytes(&restore)
                );
            }
            other => {
                eprintln!("unknown command {}", String::from_utf8_lossy(other));
                std::process::exit(2);
            }
        }
    }
}