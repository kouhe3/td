// (Unofficial) Rust side of the `age_verification_parameters` lane; the oracle
// is `tools/fixtures/age_verification_parameters_probe.cpp` over the real
// `td/telegram/AgeVerificationParameters.hpp` `store`/`parse` templates.
//
// Build: cargo build --release --target x86_64-pc-windows-gnu --bin age_verification_parameters_probe
// Run:   rust/target/x86_64-pc-windows-gnu/release/age_verification_parameters_probe.exe <script.txt>
//
// Same script language and same stdout bytes as the C++ probe.
//
// Commands:
//   st <need_verification 0|1> <bot_username-hex> <country-hex> <min_age>
//   p <wire-hex>
//
// Output (one line per command):
//   st len=<n> bytes=<hex>
//   p ok=<0|1> errpos=<n> left=<n> need=<0|1> bot=<hex|null> country=<hex|null>
//     min_age=<n> restore=<hex>

#[allow(dead_code)]
#[path = "../script_tokens.rs"]
mod script_tokens;

#[allow(dead_code)]
#[path = "../tl_binary.rs"]
mod tl_binary;

#[allow(dead_code)]
#[path = "../telegram_age_verification_parameters_wire.rs"]
mod telegram_age_verification_parameters_wire;

use script_tokens::{split_tokens, trim_line};
use telegram_age_verification_parameters_wire::AgeVerificationParametersWire;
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

fn render_text(bytes: &[u8]) -> String {
    if bytes.is_empty() {
        "-".to_string()
    } else {
        hex_bytes(bytes)
    }
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    if args.len() != 2 {
        eprintln!("usage: age_verification_parameters_probe <script.txt>");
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
                let value = AgeVerificationParametersWire {
                    need_verification: tokens[1] == b"1",
                    bot_username: decode_hex(tokens[2]),
                    country: decode_hex(tokens[3]),
                    min_age: parse_i32(tokens[4]),
                };
                let mut writer = TlWriter::new();
                value.store(&mut writer);
                let bytes = writer.into_bytes();
                println!("st len={} bytes={}", bytes.len(), hex_bytes(&bytes));
            }
            b"p" => {
                let raw = decode_hex(tokens[1]);
                let mut reader = TlReader::new(&raw);
                let value = AgeVerificationParametersWire::parse(&mut reader);
                reader.fetch_end();
                let mut writer = TlWriter::new();
                value.store(&mut writer);
                let restore = writer.into_bytes();
                let error_pos = match reader.error_pos() {
                    Some(pos) => pos as i64,
                    None => -1,
                };
                println!(
                    "p ok={} errpos={} left={} need={} bot={} country={} min_age={} restore={}",
                    reader.ok() as u8,
                    error_pos,
                    reader.left_len(),
                    value.need_verification as u8,
                    render_text(&value.bot_username),
                    render_text(&value.country),
                    value.min_age,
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