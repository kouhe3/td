// (Unofficial) Rust side of the `to_do_list` lane; the oracle is
// `tools/fixtures/to_do_list_probe.cpp` over the real `td/telegram/ToDoList.hpp`
// `store`/`parse` templates (plus the nested `ToDoItem` wire and the
// `remove_unallowed_quote_entities` / `ToDoItem::validate` that `parse` runs).
//
// Build: cargo build --release --target x86_64-pc-windows-gnu --bin to_do_list_probe
// Run:   rust/target/x86_64-pc-windows-gnu/release/to_do_list_probe.exe <script.txt>
//
// Same script language and same stdout bytes as the C++ probe.
//
// Commands:
//   st <flags> <title-text-hex> <title-entity-spec> <items>
//   p <wire-hex>
//
// `<flags>` is a decimal int; bit0 = others_can_append, bit1 = others_can_complete
// (store only ever writes those two bits). `<title-text-hex>` is `-` (empty) or a
// bare even-length hex string. `<title-entity-spec>` / each item's entity spec is
// `-` (no entities) or a comma list of `<type>:<offset>:<length>[:extra]`
// (`extra` per type: PreCode/TextUrl `:<argument-hex>`; MentionName `:<user_id>`;
// MediaTimestamp `:<media_timestamp>`; CustomEmoji `:<custom_emoji_id>`;
// FormattedDate `:<date>:<date_flags>`).
//
// `<items>` is `-` (empty vector) or `;`-separated items; each item is
// `<id>|<item-text>|<item-ents>` with `<item-text>` hex-or-`-` and `<item-ents>`
// an entity spec.
//
// Output (one line per command):
//   st len=<n> bytes=<hex>
//   p ok=<0|1> errpos=<n> left=<n> append=<0|1> complete=<0|1> text=<hex|null>
//     tents=<spec|null> items=<spec|null> restore=<hex>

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

#[allow(dead_code)]
#[path = "../telegram_to_do_list_wire.rs"]
mod telegram_to_do_list_wire;

use script_tokens::{split, split_tokens, trim_line};
use telegram_message_entity_wire::{
    FormattedDate, FormattedTextWire, MessageEntity, TYPE_CUSTOM_EMOJI, TYPE_FORMATTED_DATE, TYPE_MEDIA_TIMESTAMP,
    TYPE_MENTION_NAME, TYPE_PRE_CODE, TYPE_TEXT_URL,
};
use telegram_to_do_item_wire::ToDoItemWire;
use telegram_to_do_list_wire::ToDoListWire;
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

fn parse_item(token: &[u8]) -> ToDoItemWire {
    let parts = split(token, b'|');
    ToDoItemWire {
        id: parse_i32(parts[0]),
        title: FormattedTextWire { text: decode_hex(parts[1]), entities: parse_entities(parts[2]) },
    }
}

fn parse_items(token: &[u8]) -> Vec<ToDoItemWire> {
    if token == b"-" {
        return Vec::new();
    }
    split(token, b';').into_iter().map(parse_item).collect()
}

fn format_items(items: &[ToDoItemWire]) -> String {
    if items.is_empty() {
        return "-".to_string();
    }
    items
        .iter()
        .map(|item| format!("{}|{}|{}", item.id, render_text(&item.title.text), format_entities(&item.title.entities)))
        .collect::<Vec<_>>()
        .join(";")
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    if args.len() != 2 {
        eprintln!("usage: to_do_list_probe <script.txt>");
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
                let flags = parse_i32(tokens[1]) as u32;
                let value = ToDoListWire {
                    title: FormattedTextWire { text: decode_hex(tokens[2]), entities: parse_entities(tokens[3]) },
                    items: parse_items(tokens[4]),
                    others_can_append: flags & 1 != 0,
                    others_can_complete: (flags >> 1) & 1 != 0,
                };
                let mut writer = TlWriter::new();
                value.store(&mut writer);
                let bytes = writer.into_bytes();
                println!("st len={} bytes={}", bytes.len(), hex_bytes(&bytes));
            }
            b"p" => {
                let raw = decode_hex(tokens[1]);
                let mut reader = TlReader::new(&raw);
                let value = ToDoListWire::parse(&mut reader);
                reader.fetch_end();
                let mut writer = TlWriter::new();
                value.store(&mut writer);
                let restore = writer.into_bytes();
                let error_pos = match reader.error_pos() {
                    Some(pos) => pos as i64,
                    None => -1,
                };
                println!(
                    "p ok={} errpos={} left={} append={} complete={} text={} tents={} items={} restore={}",
                    reader.ok() as u8,
                    error_pos,
                    reader.left_len(),
                    value.others_can_append as u8,
                    value.others_can_complete as u8,
                    render_text(&value.title.text),
                    format_entities(&value.title.entities),
                    format_items(&value.items),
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