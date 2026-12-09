// (Unofficial) Rust side of the `group_call_message_limits` lane; the oracle is
// `tools/fixtures/group_call_message_limits_probe.cpp` over the real
// `td/telegram/GroupCallMessageLimit.hpp` `store`/`parse` templates.
//
// Build: cargo build --release --target x86_64-pc-windows-gnu --bin group_call_message_limits_probe
// Run:   rust/target/x86_64-pc-windows-gnu/release/group_call_message_limits_probe.exe <script.txt>
//
// Same script language and same stdout bytes as the C++ probe.
//
// Commands:
//   st <star int64> <pin int32> <text int32> <emoji int32> <c1 int32> <c2 int32> <cbg int32>
//   sl <limits>
//   p <wire-hex>       one limit
//   pl <wire-hex>      the limits container
//
// `<limits>` is `-` (empty vector) or comma-separated `star/pin/text/emoji/c1/c2/cbg`.
//
// Output (one line per command):
//   st len=<n> bytes=<hex>
//   sl len=<n> bytes=<hex>
//   p ok=<0|1> errpos=<n> left=<n> star=<n> pin=<n> text=<n> emoji=<n> c1=<n> c2=<n> cbg=<n> restore=<hex>
//   pl ok=<0|1> errpos=<n> left=<n> n=<count> restore=<hex>

#[allow(dead_code)]
#[path = "../script_tokens.rs"]
mod script_tokens;

#[allow(dead_code)]
#[path = "../tl_binary.rs"]
mod tl_binary;

#[allow(dead_code)]
#[path = "../telegram_group_call_message_limits_wire.rs"]
mod telegram_group_call_message_limits_wire;

use script_tokens::{split_tokens, trim_line};
use telegram_group_call_message_limits_wire::{
    GroupCallMessageLimitWire, GroupCallMessageLimitsWire,
};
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

fn build_limit(spec: &[u8]) -> GroupCallMessageLimitWire {
    let parts: Vec<&[u8]> = spec.split(|c| *c == b'/').collect();
    if parts.len() != 7 {
        eprintln!("a limit wants 7 slash-separated fields");
        std::process::exit(2);
    }
    GroupCallMessageLimitWire {
        star_count: parse_i64(parts[0]),
        pin_duration: parse_i32(parts[1]),
        max_text_length: parse_i32(parts[2]),
        max_emoji_count: parse_i32(parts[3]),
        color1: parse_i32(parts[4]),
        color2: parse_i32(parts[5]),
        color_bg: parse_i32(parts[6]),
    }
}

fn build_limits(token: &[u8]) -> GroupCallMessageLimitsWire {
    if token == b"-" {
        return GroupCallMessageLimitsWire::default();
    }
    GroupCallMessageLimitsWire {
        limits: token.split(|c| *c == b',').map(build_limit).collect(),
    }
}

fn print_parsed(reader: &mut TlReader) {
    let value = GroupCallMessageLimitWire::parse(reader);
    reader.fetch_end();
    let error_pos = match reader.error_pos() {
        Some(pos) => pos as i64,
        None => -1,
    };
    let mut writer = TlWriter::new();
    value.store(&mut writer);
    let restore = writer.into_bytes();
    println!(
        "p ok={} errpos={} left={} star={} pin={} text={} emoji={} c1={} c2={} cbg={} restore={}",
        reader.ok() as u8,
        error_pos,
        reader.left_len(),
        value.star_count,
        value.pin_duration,
        value.max_text_length,
        value.max_emoji_count,
        value.color1,
        value.color2,
        value.color_bg,
        hex_bytes(&restore)
    );
}

fn print_limits_parsed(reader: &mut TlReader) {
    let value = GroupCallMessageLimitsWire::parse(reader);
    reader.fetch_end();
    let error_pos = match reader.error_pos() {
        Some(pos) => pos as i64,
        None => -1,
    };
    let mut writer = TlWriter::new();
    value.store(&mut writer);
    let restore = writer.into_bytes();
    println!(
        "pl ok={} errpos={} left={} n={} restore={}",
        reader.ok() as u8,
        error_pos,
        reader.left_len(),
        value.limits.len(),
        hex_bytes(&restore)
    );
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    if args.len() != 2 {
        eprintln!("usage: group_call_message_limits_probe <script.txt>");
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
                if tokens.len() != 8 {
                    eprintln!("st wants 7 arguments");
                    std::process::exit(2);
                }
                let value = GroupCallMessageLimitWire {
                    star_count: parse_i64(tokens[1]),
                    pin_duration: parse_i32(tokens[2]),
                    max_text_length: parse_i32(tokens[3]),
                    max_emoji_count: parse_i32(tokens[4]),
                    color1: parse_i32(tokens[5]),
                    color2: parse_i32(tokens[6]),
                    color_bg: parse_i32(tokens[7]),
                };
                let mut writer = TlWriter::new();
                value.store(&mut writer);
                let bytes = writer.into_bytes();
                println!("st len={} bytes={}", bytes.len(), hex_bytes(&bytes));
            }
            b"sl" => {
                if tokens.len() != 2 {
                    eprintln!("sl wants 1 argument");
                    std::process::exit(2);
                }
                let mut writer = TlWriter::new();
                build_limits(tokens[1]).store(&mut writer);
                let bytes = writer.into_bytes();
                println!("sl len={} bytes={}", bytes.len(), hex_bytes(&bytes));
            }
            b"p" => {
                if tokens.len() != 2 {
                    eprintln!("p wants a wire");
                    std::process::exit(2);
                }
                let raw = decode_hex(tokens[1]);
                let mut reader = TlReader::new(&raw);
                print_parsed(&mut reader);
            }
            b"pl" => {
                if tokens.len() != 2 {
                    eprintln!("pl wants a wire");
                    std::process::exit(2);
                }
                let raw = decode_hex(tokens[1]);
                let mut reader = TlReader::new(&raw);
                print_limits_parsed(&mut reader);
            }
            other => {
                eprintln!("unknown command {}", String::from_utf8_lossy(other));
                std::process::exit(2);
            }
        }
    }
}