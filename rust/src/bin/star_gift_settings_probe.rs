// (Unofficial) Rust side of the `star_gift_settings` lane; the oracle is
// `tools/fixtures/star_gift_settings_probe.cpp` over the real
// `td/telegram/StarGiftSettings.hpp` `store`/`parse` templates, including the
// nested `DisallowedGiftsSettings.hpp` word.
//
// Build: cargo build --release --target x86_64-pc-windows-gnu --bin star_gift_settings_probe
// Run:   rust/target/x86_64-pc-windows-gnu/release/star_gift_settings_probe.exe <script.txt>
//
// Same script language and same stdout bytes as the C++ probe.
//
// Commands:
//   st <display 0|1> <unlimited> <limited> <unique> <premium> <channels>
//   p <wire-hex>
//
// Output (one line per command):
//   st len=<n> bytes=<hex>
//   p ok=<0|1> errpos=<n> left=<n> display=<0|1> d0=<0|1> d1=<0|1> d2=<0|1> d3=<0|1> d4=<0|1> restore=<hex>

#[allow(dead_code)]
#[path = "../script_tokens.rs"]
mod script_tokens;

#[allow(dead_code)]
#[path = "../tl_binary.rs"]
mod tl_binary;

#[allow(dead_code)]
#[path = "../telegram_disallowed_gifts_settings_wire.rs"]
mod telegram_disallowed_gifts_settings_wire;

#[allow(dead_code)]
#[path = "../telegram_star_gift_settings_wire.rs"]
mod telegram_star_gift_settings_wire;

use script_tokens::{split_tokens, trim_line};
use telegram_disallowed_gifts_settings_wire::DisallowedGiftsSettingsWire;
use telegram_star_gift_settings_wire::StarGiftSettingsWire;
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

fn build_settings(tokens: &[&[u8]]) -> StarGiftSettingsWire {
    if tokens.len() != 7 {
        eprintln!("st wants 6 arguments");
        std::process::exit(2);
    }
    let mut disallow = [false; 5];
    for (index, value) in disallow.iter_mut().enumerate() {
        *value = tokens[index + 2] == b"1";
    }
    StarGiftSettingsWire {
        display_gifts_button: tokens[1] == b"1",
        disallowed_gifts: DisallowedGiftsSettingsWire { disallow },
    }
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    if args.len() != 2 {
        eprintln!("usage: star_gift_settings_probe <script.txt>");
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
                let value = build_settings(&tokens);
                let mut writer = TlWriter::new();
                value.store(&mut writer);
                let bytes = writer.into_bytes();
                println!("st len={} bytes={}", bytes.len(), hex_bytes(&bytes));
            }
            b"p" => {
                if tokens.len() != 2 {
                    eprintln!("p wants a wire");
                    std::process::exit(2);
                }
                let raw = decode_hex(tokens[1]);
                let mut reader = TlReader::new(&raw);
                let value = StarGiftSettingsWire::parse(&mut reader);
                reader.fetch_end();
                let mut writer = TlWriter::new();
                value.store(&mut writer);
                let restore = writer.into_bytes();
                let error_pos = match reader.error_pos() {
                    Some(pos) => pos as i64,
                    None => -1,
                };
                let d = value.disallowed_gifts.disallow;
                println!(
                    "p ok={} errpos={} left={} display={} d0={} d1={} d2={} d3={} d4={} restore={}",
                    reader.ok() as u8,
                    error_pos,
                    reader.left_len(),
                    value.display_gifts_button as u8,
                    d[0] as u8,
                    d[1] as u8,
                    d[2] as u8,
                    d[3] as u8,
                    d[4] as u8,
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