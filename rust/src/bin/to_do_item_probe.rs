// (Unofficial) Rust side of the `to_do_item` lane; the oracle is
// `tools/fixtures/to_do_item_probe.cpp` over the real
// `td/telegram/ToDoItem.hpp` `store`/`parse` templates (plus the
// `FormattedText`/`MessageEntity` wire and `remove_unallowed_quote_user_entities`
// / `check_utf8` that `parse`'s `validate` runs).
//
// Build: cargo build --release --target x86_64-pc-windows-gnu --bin to_do_item_probe
// Run:   rust/target/x86_64-pc-windows-gnu/release/to_do_item_probe.exe <script.txt>
//
// Same script language and same stdout bytes as the C++ probe.
//
// Commands:
//   st <id> <text-hex> <entity-spec>
//   p <wire-hex>
//
// `<text-hex>` is `-` (empty) or a bare even-length hex string. `<entity-spec>`
// is `-` (no entities) or a comma list; each element is
// `<type>:<offset>:<length>` plus the type's own trailing fields, in `store`
// order:
//   PreCode(9)/TextUrl(10)  :<argument-hex>   (`-` = empty)
//   MentionName(11)         :<user_id>
//   MediaTimestamp(18)      :<media_timestamp>
//   CustomEmoji(20)         :<custom_emoji_id>
//   FormattedDate(22)       :<date>:<date_flags>
//
// Output (one line per command):
//   st len=<n> bytes=<hex>
//   p ok=<0|1> errpos=<n> left=<n> id=<n> text=<hex|null> ents=<spec|null> restore=<hex>

#[allow(dead_code)]
#[path = "../script_tokens.rs"]
mod script_tokens;

#[allow(dead_code)]
#[path = "../tl_binary.rs"]
mod tl_binary;

#[allow(dead_code)]
#[path = "../telegram_message_entity_wire.rs"]
mod telegram_message_entity_wire;

#[allow(dead_code)]
#[path = "../telegram_to_do_item_wire.rs"]
mod telegram_to_do_item_wire;

use script_tokens::{split, split_tokens, trim_line};
use telegram_message_entity_wire::{
    FormattedDate, FormattedTextWire, MessageEntity, TYPE_CUSTOM_EMOJI, TYPE_FORMATTED_DATE, TYPE_MEDIA_TIMESTAMP,
    TYPE_MENTION_NAME, TYPE_PRE_CODE, TYPE_TEXT_URL,
};
use telegram_to_do_item_wire::ToDoItemWire;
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

fn parse_entity(token: &[u8]) -> MessageEntity {
    let parts = split(token, b':');
    let type_ = parse_i32(parts[0]);
    let offset = parse_i32(parts[1]);
    let length = parse_i32(parts[2]);
    let mut entity = MessageEntity { type_, offset, length, ..Default::default() };
    match type_ {
        TYPE_PRE_CODE | TYPE_TEXT_URL => entity.argument = decode_hex(parts[3]),
        TYPE_MENTION_NAME => entity.user_id = parse_i64(parts[3]),
        TYPE_MEDIA_TIMESTAMP => entity.media_timestamp = parse_i32(parts[3]),
        TYPE_CUSTOM_EMOJI => entity.custom_emoji_id = parse_i64(parts[3]),
        TYPE_FORMATTED_DATE => {
            entity.date = FormattedDate { date: parse_i32(parts[3]), date_flags: parse_i32(parts[4]) };
        }
        _ => {}
    }
    entity
}

fn parse_entities(token: &[u8]) -> Vec<MessageEntity> {
    if token == b"-" {
        return Vec::new();
    }
    split(token, b',').into_iter().map(parse_entity).collect()
}

fn format_entity(entity: &MessageEntity) -> String {
    let mut out = format!("{}:{}:{}", entity.type_, entity.offset, entity.length);
    match entity.type_ {
        TYPE_PRE_CODE | TYPE_TEXT_URL => {
            out.push(':');
            if entity.argument.is_empty() {
                out.push('-');
            } else {
                out.push_str(&hex_bytes(&entity.argument));
            }
        }
        TYPE_MENTION_NAME => out.push_str(&format!(":{}", entity.user_id)),
        TYPE_MEDIA_TIMESTAMP => out.push_str(&format!(":{}", entity.media_timestamp)),
        TYPE_CUSTOM_EMOJI => out.push_str(&format!(":{}", entity.custom_emoji_id)),
        TYPE_FORMATTED_DATE => out.push_str(&format!(":{}:{}", entity.date.date, entity.date.date_flags)),
        _ => {}
    }
    out
}

fn format_entities(entities: &[MessageEntity]) -> String {
    if entities.is_empty() {
        return "-".to_string();
    }
    entities.iter().map(format_entity).collect::<Vec<_>>().join(",")
}

fn render_text(bytes: &[u8]) -> String {
    if bytes.is_empty() {
        "-".to_string()
    } else {
        hex_bytes(bytes)
    }
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    if args.len() != 2 {
        eprintln!("usage: to_do_item_probe <script.txt>");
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
                let id = parse_i32(tokens[1]);
                let text = decode_hex(tokens[2]);
                let entities = parse_entities(tokens[3]);
                let value = ToDoItemWire { id, title: FormattedTextWire { text, entities } };
                let mut writer = TlWriter::new();
                value.store(&mut writer);
                let bytes = writer.into_bytes();
                println!("st len={} bytes={}", bytes.len(), hex_bytes(&bytes));
            }
            b"p" => {
                let raw = decode_hex(tokens[1]);
                let mut reader = TlReader::new(&raw);
                let value = ToDoItemWire::parse(&mut reader);
                reader.fetch_end();
                let mut writer = TlWriter::new();
                value.store(&mut writer);
                let restore = writer.into_bytes();
                let error_pos = match reader.error_pos() {
                    Some(pos) => pos as i64,
                    None => -1,
                };
                println!(
                    "p ok={} errpos={} left={} id={} text={} ents={} restore={}",
                    reader.ok() as u8,
                    error_pos,
                    reader.left_len(),
                    value.id,
                    render_text(&value.title.text),
                    format_entities(&value.title.entities),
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