// (Unofficial) Rust side of the `emoji_group_list` lane; the oracle is
// `tools/fixtures/emoji_group_list_probe.cpp` over the real
// `td/telegram/EmojiGroup.hpp` templates.
//
// Build: cargo build --release --target x86_64-pc-windows-gnu --bin emoji_group_list_probe
// Run:   rust/target/x86_64-pc-windows-gnu/release/emoji_group_list_probe.exe <script.txt>
//
// Same script language and same stdout bytes as the C++ probe. No `--check`
// case: nothing here has a CHECK path.

#[allow(dead_code)]
#[path = "../script_tokens.rs"]
mod script_tokens;

#[allow(dead_code)]
#[path = "../tl_binary.rs"]
mod tl_binary;

#[allow(dead_code)]
#[path = "../telegram_emoji_group_list.rs"]
mod telegram_emoji_group_list;

use script_tokens::{split_tokens, trim_line};
use telegram_emoji_group_list::{EmojiGroup, EmojiGroupList};
use tl_binary::{TlReader, TlWriter};

/// `td::Version::Next - 1` on this base.
const CURRENT_VERSION: i32 = 62;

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

fn build(tokens: &[&[u8]]) -> EmojiGroupList {
    assert!(tokens.len() >= 4, "st wants at least 3 arguments");
    let mut list = EmojiGroupList {
        used_language_codes: decode_hex(tokens[1]),
        hash: parse_i64(tokens[2]) as i32,
        emoji_groups: Vec::new(),
    };
    let count = parse_i64(tokens[3]);
    assert!(count >= 0, "bad group count");
    let mut index = 4usize;
    for _ in 0..count {
        assert!(index + 3 <= tokens.len(), "truncated group");
        let title = decode_hex(tokens[index]);
        let icon = parse_i64(tokens[index + 1]);
        let emoji_count = parse_i64(tokens[index + 2]);
        assert!(emoji_count >= 0 && index + 3 + emoji_count as usize <= tokens.len(), "bad emoji count");
        index += 3;
        let mut emojis = Vec::with_capacity(emoji_count as usize);
        for _ in 0..emoji_count {
            emojis.push(decode_hex(tokens[index]));
            index += 1;
        }
        list.emoji_groups.push(EmojiGroup { title, icon_custom_emoji_id: icon, emojis, ..Default::default() });
    }
    assert!(index == tokens.len(), "trailing st arguments");
    list
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    if args.len() != 2 {
        eprintln!("usage: emoji_group_list_probe <script.txt>");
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
                let list = build(&tokens);
                let mut writer = TlWriter::new();
                list.store(&mut writer);
                let bytes = writer.into_bytes();
                println!("st len={} bytes={}", bytes.len(), hex_bytes(&bytes));
            }
            b"p" | b"pv" => {
                let (version, raw_index) = if tokens[0] == b"pv" {
                    (parse_i64(tokens[1]) as i32, 2)
                } else {
                    (CURRENT_VERSION, 1)
                };
                let raw = decode_hex(tokens[raw_index]);
                let mut reader = TlReader::new(&raw);
                let list = EmojiGroupList::parse(&mut reader, version);
                reader.fetch_end();
                let mut writer = TlWriter::new();
                list.store(&mut writer);
                let restore = writer.into_bytes();
                let error_pos = match reader.error_pos() {
                    Some(pos) => pos as i64,
                    None => -1,
                };
                let prefix = if tokens[0] == b"pv" { format!("pv v={} ", version) } else { String::from("p ") };
                println!(
                    "{}ok={} errpos={} left={} restore={}",
                    prefix,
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