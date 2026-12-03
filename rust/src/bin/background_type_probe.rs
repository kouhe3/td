// (Unofficial) Rust side of the `background_type` lane; the oracle is
// `tools/fixtures/background_type_probe.cpp` over the real
// `td/telegram/BackgroundType.hpp` templates.
//
// Build: cargo build --release --target x86_64-pc-windows-gnu --bin background_type_probe
// Run:   rust/target/x86_64-pc-windows-gnu/release/background_type_probe.exe <script.txt>
//
// Same script language and same stdout bytes as the C++ probe. There is no
// `--check` case: `store`/`parse` have no CHECK path.

#[allow(dead_code)]
#[path = "../script_tokens.rs"]
mod script_tokens;

#[allow(dead_code)]
#[path = "../tl_binary.rs"]
mod tl_binary;

#[allow(dead_code)]
#[path = "../telegram_background_type.rs"]
mod telegram_background_type;

use script_tokens::{split_tokens, trim_line};
use telegram_background_type::{BackgroundFill, BackgroundType};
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

fn build(tokens: &[&[u8]]) -> BackgroundType {
    assert!(tokens.len() == 11, "st wants 10 arguments");
    BackgroundType {
        type_: parse_i32(tokens[1]),
        is_blurred: parse_i32(tokens[2]) != 0,
        is_moving: parse_i32(tokens[3]) != 0,
        intensity: parse_i32(tokens[4]),
        fill: BackgroundFill {
            top_color: parse_i32(tokens[5]),
            bottom_color: parse_i32(tokens[6]),
            rotation_angle: parse_i32(tokens[7]),
            third_color: parse_i32(tokens[8]),
            fourth_color: parse_i32(tokens[9]),
        },
        theme_name: decode_hex(tokens[10]),
    }
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    if args.len() != 2 {
        eprintln!("usage: background_type_probe <script.txt>");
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
                let background = build(&tokens);
                let mut writer = TlWriter::new();
                background.store(&mut writer);
                let bytes = writer.into_bytes();
                println!("st len={} bytes={}", bytes.len(), hex_bytes(&bytes));
            }
            b"p" => {
                let raw = decode_hex(tokens[1]);
                let mut reader = TlReader::new(&raw);
                let background = BackgroundType::parse(&mut reader);
                reader.fetch_end();
                let mut writer = TlWriter::new();
                background.store(&mut writer);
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
            other => {
                eprintln!("unknown command {}", String::from_utf8_lossy(other));
                std::process::exit(2);
            }
        }
    }
}