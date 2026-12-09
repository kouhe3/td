// (Unofficial) Rust side of the `ai_compose_style` lane; the oracle is
// `tools/fixtures/ai_compose_style_probe.cpp` over the real
// `td/telegram/AiComposeStyle.hpp` `store`/`parse` templates.
//
// Build: cargo build --release --target x86_64-pc-windows-gnu --bin ai_compose_style_probe
// Run:   rust/target/x86_64-pc-windows-gnu/release/ai_compose_style_probe.exe <script.txt>
//
// Same script language and same stdout bytes as the C++ probe.
//
// Commands:
//   st <tone-type int32> <name> <tone-id int64> <access-hash int64> <lang> <emojify 0|1> <proofread 0|1>
//   p <wire-hex>
//
// `<name>`/`<lang>` are plain text or `hex-<bytes>`; `-` is the empty string.
//
// Output (one line per command):
//   st len=<n> bytes=<hex>
//   p ok=<0|1> errpos=<n> left=<n> tone=<n> name=<hex> id=<n> access=<n> lang=<hex> emojify=<0|1> proofread=<0|1> empty=<0|1> restore=<hex>

#[allow(dead_code)]
#[path = "../script_tokens.rs"]
mod script_tokens;

#[allow(dead_code)]
#[path = "../tl_binary.rs"]
mod tl_binary;

#[allow(dead_code)]
#[path = "../telegram_ai_compose_style_wire.rs"]
mod telegram_ai_compose_style_wire;

use script_tokens::{parse_name, split_tokens, trim_line};
use telegram_ai_compose_style_wire::AiComposeStyleWire;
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

fn print_parsed(reader: &mut TlReader) {
    let value = AiComposeStyleWire::parse(reader);
    reader.fetch_end();
    let error_pos = match reader.error_pos() {
        Some(pos) => pos as i64,
        None => -1,
    };
    let mut writer = TlWriter::new();
    value.store(&mut writer);
    let restore = writer.into_bytes();
    println!(
        "p ok={} errpos={} left={} tone={} name={} id={} access={} lang={} emojify={} proofread={} empty={} restore={}",
        reader.ok() as u8,
        error_pos,
        reader.left_len(),
        value.tone_type,
        hex_bytes(&value.tone_name),
        value.tone_id,
        value.tone_access_hash,
        hex_bytes(&value.to_language_code),
        value.emojify as u8,
        value.proofread as u8,
        value.is_empty() as u8,
        hex_bytes(&restore)
    );
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    if args.len() != 2 {
        eprintln!("usage: ai_compose_style_probe <script.txt>");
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
                let value = AiComposeStyleWire {
                    tone_type: parse_i32(tokens[1]),
                    tone_name: parse_name(tokens[2]),
                    tone_id: parse_i64(tokens[3]),
                    tone_access_hash: parse_i64(tokens[4]),
                    to_language_code: parse_name(tokens[5]),
                    emojify: tokens[6] == b"1",
                    proofread: tokens[7] == b"1",
                };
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
                print_parsed(&mut reader);
            }
            other => {
                eprintln!("unknown command {}", String::from_utf8_lossy(other));
                std::process::exit(2);
            }
        }
    }
}