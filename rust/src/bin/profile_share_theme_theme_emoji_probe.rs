// (Unofficial) Rust side of the `profile_share_theme_theme_emoji` lane; the
// oracle is `tools/fixtures/profile_share_theme_theme_emoji_probe.cpp` over the
// real `td/telegram/ProfileShareTheme.hpp` `ThemeEmoji` templates.
//
// Build: cargo build --release --target x86_64-pc-windows-gnu --bin profile_share_theme_theme_emoji_probe
// Run:   rust/target/x86_64-pc-windows-gnu/release/profile_share_theme_theme_emoji_probe.exe <script.txt>
//
// Same script language and same stdout bytes as the C++ probe.
//
// Commands:
//   st <emoji|-|""> <custom-emoji-id int64>
//   p <wire-hex>
//
// Output (one line per command):
//   st len=<n> bytes=<hex>
//   p ok=<0|1> errpos=<n> left=<n> emoji=<text|""> id=<int64> restore=<hex>

#[allow(dead_code)]
#[path = "../script_tokens.rs"]
mod script_tokens;

#[allow(dead_code)]
#[path = "../tl_binary.rs"]
mod tl_binary;

#[allow(dead_code)]
#[path = "../telegram_profile_share_theme_theme_emoji_wire.rs"]
mod telegram_profile_share_theme_theme_emoji_wire;

use script_tokens::{split_tokens, trim_line};
use telegram_profile_share_theme_theme_emoji_wire::ThemeEmojiWire;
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

fn token_string(token: &[u8]) -> Vec<u8> {
    if token == b"\"\"" {
        Vec::new()
    } else {
        token.to_vec()
    }
}

fn render_str(value: &[u8]) -> String {
    if value.is_empty() {
        return String::from("\"\"");
    }
    const DIGITS: &[u8; 16] = b"0123456789abcdef";
    let mut out = String::new();
    for &byte in value {
        if (32..127).contains(&byte) && byte != b',' && byte != b'"' && byte != b'\\' {
            out.push(byte as char);
        } else {
            out.push('\\');
            out.push('x');
            out.push(DIGITS[(byte >> 4) as usize] as char);
            out.push(DIGITS[(byte & 15) as usize] as char);
        }
    }
    out
}

fn build_emoji(tokens: &[&[u8]]) -> ThemeEmojiWire {
    if tokens.len() != 3 {
        eprintln!("st wants 2 arguments");
        std::process::exit(2);
    }
    ThemeEmojiWire {
        emoji: if tokens[1] == b"-" { Vec::new() } else { token_string(tokens[1]) },
        custom_emoji_id: parse_i64(tokens[2]),
    }
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    if args.len() != 2 {
        eprintln!("usage: profile_share_theme_theme_emoji_probe <script.txt>");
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
                let value = build_emoji(&tokens);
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
                let value = ThemeEmojiWire::parse(&mut reader);
                reader.fetch_end();
                let mut writer = TlWriter::new();
                value.store(&mut writer);
                let restore = writer.into_bytes();
                let error_pos = match reader.error_pos() {
                    Some(pos) => pos as i64,
                    None => -1,
                };
                println!(
                    "p ok={} errpos={} left={} emoji={} id={} restore={}",
                    reader.ok() as u8,
                    error_pos,
                    reader.left_len(),
                    render_str(&value.emoji),
                    value.custom_emoji_id,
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