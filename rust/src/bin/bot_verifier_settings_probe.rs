// (Unofficial) Rust side of the `bot_verifier_settings` lane; the oracle is
// `tools/fixtures/bot_verifier_settings_probe.cpp` over the real
// `td/telegram/BotVerifierSettings.hpp` templates and the `MessageEntity`
// payload they carry.
//
// Build: cargo build --release --target x86_64-pc-windows-gnu --bin bot_verifier_settings_probe
// Run:   rust/target/x86_64-pc-windows-gnu/release/bot_verifier_settings_probe.exe <script.txt>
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
#[path = "../telegram_dialog_filter.rs"]
mod telegram_dialog_filter;

#[allow(dead_code)]
#[path = "../telegram_bot_verifier_settings.rs"]
mod telegram_bot_verifier_settings;

use script_tokens::{split_tokens, trim_line};
use telegram_bot_verifier_settings::BotVerifierSettings;
use telegram_dialog_filter::{
    Entity, ENTITY_CUSTOM_EMOJI, ENTITY_FORMATTED_DATE, ENTITY_MEDIA_TIMESTAMP, ENTITY_MENTION_NAME,
    ENTITY_PRE_CODE, ENTITY_TEXT_URL,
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

fn make_entity(token: &[u8]) -> Entity {
    let parts: Vec<&[u8]> = token.split(|c| *c == b',').collect();
    assert!(parts.len() >= 3, "bad entity token");
    let type_ = parse_i32(parts[0]);
    let mut entity = Entity {
        type_,
        offset: parse_i32(parts[1]),
        length: parse_i32(parts[2]),
        ..Default::default()
    };
    let extra = parts.get(3).copied().unwrap_or(b"-");
    match type_ {
        ENTITY_PRE_CODE | ENTITY_TEXT_URL => entity.argument = decode_hex(extra),
        ENTITY_MENTION_NAME => entity.user_id = parse_i64(extra),
        ENTITY_MEDIA_TIMESTAMP => entity.media_timestamp = parse_i32(extra),
        ENTITY_CUSTOM_EMOJI => entity.custom_emoji_id = parse_i64(extra),
        ENTITY_FORMATTED_DATE => {
            entity.date = parse_i32(extra);
            entity.date_flags = parts.get(4).map_or(0, |token| parse_i32(token));
        }
        _ => {}
    }
    entity
}

fn build(tokens: &[&[u8]]) -> BotVerifierSettings {
    assert!(tokens.len() == 6, "st wants 5 arguments");
    let mut settings = BotVerifierSettings {
        icon: parse_i64(tokens[1]),
        company: decode_hex(tokens[2]),
        can_modify_custom_description: tokens[3] == b"1",
        text: decode_hex(tokens[4]),
        entities: Vec::new(),
    };
    if tokens[5] != b"-" {
        settings.entities = tokens[5].split(|c| *c == b';').map(make_entity).collect();
    }
    settings
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    if args.len() != 2 {
        eprintln!("usage: bot_verifier_settings_probe <script.txt>");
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
                let settings = build(&tokens);
                let mut writer = TlWriter::new();
                settings.store(&mut writer);
                let bytes = writer.into_bytes();
                println!("st len={} bytes={}", bytes.len(), hex_bytes(&bytes));
            }
            b"p" => {
                let raw = decode_hex(tokens[1]);
                let mut reader = TlReader::new(&raw);
                let settings = BotVerifierSettings::parse(&mut reader);
                reader.fetch_end();
                let mut writer = TlWriter::new();
                settings.store(&mut writer);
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