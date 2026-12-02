// (Unofficial) Rust side of the `dialog_filter` lane; the oracle is
// `tools/fixtures/dialog_filter_probe.cpp` over the real
// `td/telegram/DialogFilter.{h,cpp}` templates.
//
// Build: cargo build --release --target x86_64-pc-windows-gnu --bin dialog_filter_probe
// Run:   rust/target/x86_64-pc-windows-gnu/release/dialog_filter_probe.exe <script.txt>
//
// Same script language and same stdout bytes as the C++ probe.

#[allow(dead_code)]
#[path = "../script_tokens.rs"]
mod script_tokens;

#[allow(dead_code)]
#[path = "../tl_binary.rs"]
mod tl_binary;

#[allow(dead_code)]
#[path = "../telegram_dialog_filter.rs"]
mod telegram_dialog_filter;

use script_tokens::{split_tokens, trim_line};
use telegram_dialog_filter::{
    DialogFilter, Entity, InputDialogId, ENTITY_CUSTOM_EMOJI, ENTITY_FORMATTED_DATE, ENTITY_MEDIA_TIMESTAMP,
    ENTITY_MENTION_NAME, ENTITY_PRE_CODE, ENTITY_TEXT_URL,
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

fn make_input_dialog_ids(token: &[u8]) -> Vec<InputDialogId> {
    if token == b"-" {
        return Vec::new();
    }
    token
        .split(|c| *c == b',')
        .map(|pair| {
            let parts: Vec<&[u8]> = pair.split(|c| *c == b':').collect();
            assert!(parts.len() == 2, "bad dialog id token");
            InputDialogId { dialog_id: parse_i64(parts[0]), access_hash: parse_i64(parts[1]) }
        })
        .collect()
}

fn build(tokens: &[&[u8]]) -> DialogFilter {
    assert!(tokens.len() == 10, "st wants 9 arguments");
    let bools = tokens[1];
    assert!(bools.len() == 11, "expected 11 bools");
    let bit = |index: usize| bools[index] == b'1';
    let mut filter = DialogFilter::new();
    filter.exclude_muted = bit(0);
    filter.exclude_read = bit(1);
    filter.exclude_archived = bit(2);
    filter.include_contacts = bit(3);
    filter.include_non_contacts = bit(4);
    filter.include_bots = bit(5);
    filter.include_groups = bit(6);
    filter.include_channels = bit(7);
    filter.is_shareable = bit(8);
    filter.has_my_invites = bit(9);
    filter.animate_title = bit(10);
    filter.dialog_filter_id = parse_i32(tokens[2]);
    filter.title_text = decode_hex(tokens[3]);
    filter.emoji = decode_hex(tokens[4]);
    filter.color_id = parse_i32(tokens[5]);
    filter.pinned_dialog_ids = make_input_dialog_ids(tokens[6]);
    filter.included_dialog_ids = make_input_dialog_ids(tokens[7]);
    filter.excluded_dialog_ids = make_input_dialog_ids(tokens[8]);
    if tokens[9] != b"-" {
        filter.title_entities = tokens[9].split(|c| *c == b';').map(make_entity).collect();
    }
    filter
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    if args.len() != 2 {
        eprintln!("usage: dialog_filter_probe <script.txt>");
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
                let filter = build(&tokens);
                let mut writer = TlWriter::new();
                filter.store(&mut writer);
                let bytes = writer.into_bytes();
                println!("st len={} bytes={}", bytes.len(), hex_bytes(&bytes));
            }
            b"p" => {
                let raw = decode_hex(tokens[1]);
                let mut reader = TlReader::new(&raw);
                let filter = DialogFilter::parse(&mut reader);
                reader.fetch_end();
                let mut writer = TlWriter::new();
                filter.store(&mut writer);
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