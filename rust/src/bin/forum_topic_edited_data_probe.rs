// (Unofficial) Rust side of the `forum_topic_edited_data` lane; the oracle is
// `tools/fixtures/forum_topic_edited_data_probe.cpp` over the real
// `td/telegram/ForumTopicEditedData.hpp` templates.
//
// Build: cargo build --release --target x86_64-pc-windows-gnu --bin forum_topic_edited_data_probe
// Run:   rust/target/x86_64-pc-windows-gnu/release/forum_topic_edited_data_probe.exe <script.txt>
//
// Same script language and same stdout bytes as the C++ probe. No `--check`
// case: `store`/`parse` have no CHECK path.

#[allow(dead_code)]
#[path = "../script_tokens.rs"]
mod script_tokens;

#[allow(dead_code)]
#[path = "../tl_binary.rs"]
mod tl_binary;

#[allow(dead_code)]
#[path = "../telegram_forum_topic_edited_data.rs"]
mod telegram_forum_topic_edited_data;

use script_tokens::{split_tokens, trim_line};
use telegram_forum_topic_edited_data::ForumTopicEditedData;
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

fn build(tokens: &[&[u8]]) -> ForumTopicEditedData {
    assert!(tokens.len() == 8, "st wants 7 arguments");
    ForumTopicEditedData {
        title: decode_hex(tokens[6]),
        icon_custom_emoji_id: parse_i64(tokens[7]),
        edit_icon_custom_emoji_id: parse_i32(tokens[1]) != 0,
        edit_is_closed: parse_i32(tokens[2]) != 0,
        is_closed: parse_i32(tokens[3]) != 0,
        edit_is_hidden: parse_i32(tokens[4]) != 0,
        is_hidden: parse_i32(tokens[5]) != 0,
    }
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    if args.len() != 2 {
        eprintln!("usage: forum_topic_edited_data_probe <script.txt>");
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
                let data = build(&tokens);
                let mut writer = TlWriter::new();
                data.store(&mut writer);
                let bytes = writer.into_bytes();
                println!("st len={} bytes={}", bytes.len(), hex_bytes(&bytes));
            }
            b"p" => {
                let raw = decode_hex(tokens[1]);
                let mut reader = TlReader::new(&raw);
                let data = ForumTopicEditedData::parse(&mut reader);
                reader.fetch_end();
                let mut writer = TlWriter::new();
                data.store(&mut writer);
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