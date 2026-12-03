// (Unofficial) Rust side of the `transcription_info` lane; the oracle is
// `tools/fixtures/transcription_info_probe.cpp` over the real
// `td/telegram/TranscriptionInfo.hpp` templates.
//
// Build: cargo build --release --target x86_64-pc-windows-gnu --bin transcription_info_probe
// Run:   rust/target/x86_64-pc-windows-gnu/release/transcription_info_probe.exe <script.txt>
//        transcription_info_probe --check store_empty | --check parse_zero
//
// Same script language and same stdout bytes as the C++ probe.

#[allow(dead_code)]
#[path = "../script_tokens.rs"]
mod script_tokens;

#[allow(dead_code)]
#[path = "../tl_binary.rs"]
mod tl_binary;

#[allow(dead_code)]
#[path = "../telegram_transcription_info.rs"]
mod telegram_transcription_info;

use script_tokens::{split_tokens, trim_line};
use telegram_transcription_info::TranscriptionInfo;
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

fn build(tokens: &[&[u8]]) -> TranscriptionInfo {
    assert!(tokens.len() == 3, "st wants 2 arguments");
    TranscriptionInfo { is_transcribed: true, transcription_id: parse_i64(tokens[1]), text: decode_hex(tokens[2]) }
}

fn main() {
    std::panic::set_hook(Box::new(|info| {
        eprintln!("{info}");
        std::process::exit(3);
    }));
    let args: Vec<String> = std::env::args().collect();
    if args.len() == 3 && args[1] == "--check" {
        match args[2].as_str() {
            "store_empty" => {
                let info = TranscriptionInfo::default();
                println!("before");
                let mut writer = TlWriter::new();
                info.store(&mut writer);
                // Surviving the store means the CHECK did not fire.
                eprintln!("check store_empty survived");
                return;
            }
            "parse_zero" => {
                let raw = decode_hex(b"000000000000000000000000");
                let mut reader = TlReader::new(&raw);
                println!("before");
                let info = TranscriptionInfo::parse(&mut reader);
                // Surviving the parse means the CHECK did not fire.
                eprintln!("check parse_zero survived, id={}", info.transcription_id);
                return;
            }
            other => {
                eprintln!("unknown check case {other}");
                std::process::exit(2);
            }
        }
    }
    if args.len() != 2 {
        eprintln!("usage: transcription_info_probe <script.txt> | --check <case>");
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
                let info = build(&tokens);
                let mut writer = TlWriter::new();
                info.store(&mut writer);
                let bytes = writer.into_bytes();
                println!("st len={} bytes={}", bytes.len(), hex_bytes(&bytes));
            }
            b"p" => {
                let raw = decode_hex(tokens[1]);
                let mut reader = TlReader::new(&raw);
                let info = TranscriptionInfo::parse(&mut reader);
                reader.fetch_end();
                let mut writer = TlWriter::new();
                info.store(&mut writer);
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