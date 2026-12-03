// (Unofficial) Rust side of the `unread_message_reaction` lane; the oracle is
// `tools/fixtures/unread_message_reaction_probe.cpp` over the real
// `td/telegram/MessageReaction.hpp` templates.
//
// Build: cargo build --release --target x86_64-pc-windows-gnu --bin unread_message_reaction_probe
// Run:   rust/target/x86_64-pc-windows-gnu/release/unread_message_reaction_probe.exe <script.txt>
//        unread_message_reaction_probe --check store_empty
//
// Same script language and same stdout bytes as the C++ probe.

#[allow(dead_code)]
#[path = "../script_tokens.rs"]
mod script_tokens;

#[allow(dead_code)]
#[path = "../tl_binary.rs"]
mod tl_binary;

#[allow(dead_code)]
#[path = "../telegram_unread_message_reaction.rs"]
mod telegram_unread_message_reaction;

use script_tokens::{split_tokens, trim_line};
use telegram_unread_message_reaction::UnreadMessageReaction;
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

fn build(tokens: &[&[u8]]) -> UnreadMessageReaction {
    assert!(tokens.len() == 4, "st wants 3 arguments");
    UnreadMessageReaction {
        is_big: tokens[1] == b"1",
        reaction: decode_hex(tokens[2]),
        sender_dialog_id: parse_i64(tokens[3]),
    }
}

fn main() {
    std::panic::set_hook(Box::new(|info| {
        eprintln!("{info}");
        std::process::exit(3);
    }));
    let args: Vec<String> = std::env::args().collect();
    if args.len() == 3 && args[1] == "--check" {
        if args[2] != "store_empty" {
            eprintln!("unknown check case {}", args[2]);
            std::process::exit(2);
        }
        let unread_reaction = UnreadMessageReaction {
            is_big: false,
            reaction: Vec::new(),
            sender_dialog_id: 42,
        };
        println!("before");
        let mut writer = TlWriter::new();
        unread_reaction.store(&mut writer);
        // Surviving the store means the CHECK did not fire.
        eprintln!("check store_empty survived");
        return;
    }
    if args.len() != 2 {
        eprintln!("usage: unread_message_reaction_probe <script.txt> | --check <case>");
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
                let unread_reaction = build(&tokens);
                let mut writer = TlWriter::new();
                unread_reaction.store(&mut writer);
                let bytes = writer.into_bytes();
                println!("st len={} bytes={}", bytes.len(), hex_bytes(&bytes));
            }
            b"p" => {
                let raw = decode_hex(tokens[1]);
                let mut reader = TlReader::new(&raw);
                let unread_reaction = UnreadMessageReaction::parse(&mut reader);
                reader.fetch_end();
                let error_pos = match reader.error_pos() {
                    Some(pos) => pos as i64,
                    None => -1,
                };
                let restore = if unread_reaction.reaction.is_empty() {
                    String::from("-")
                } else {
                    let mut writer = TlWriter::new();
                    unread_reaction.store(&mut writer);
                    hex_bytes(&writer.into_bytes())
                };
                println!(
                    "p ok={} errpos={} left={} restore={}",
                    reader.ok() as u8,
                    error_pos,
                    reader.left_len(),
                    restore
                );
            }
            other => {
                eprintln!("unknown command {}", String::from_utf8_lossy(other));
                std::process::exit(2);
            }
        }
    }
}