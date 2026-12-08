// (Unofficial) Rust side of the `star_gift_attribute_original_details` lane;
// the oracle is `tools/fixtures/star_gift_attribute_original_details_probe.cpp`
// over the real `td/telegram/StarGiftAttribute.hpp` templates.
//
// Build: cargo build --release --target x86_64-pc-windows-gnu --bin star_gift_attribute_original_details_probe
// Run:   rust/target/x86_64-pc-windows-gnu/release/star_gift_attribute_original_details_probe.exe <script.txt>
//
// Same script language and same stdout bytes as the C++ probe.
//
// Commands:
//   st <sender int64> <receiver int64> <date int32> <text-hex|->_hex>
//      <type:offset:length csv|->
//   p <wire-hex>                  parse at version Next - 1 (64-bit user ids)
//   pv <version> <wire-hex>       parse at an explicit version
//   --check store <spec>          build and store a 5-argument spec; aborts when invalid
//
// Output (one line per command):
//   st len=<n> bytes=<hex>
//   p ok=<0|1> errpos=<n> left=<n> valid=<0|1> sender=<int64> stype=<0..4>
//     receiver=<int64> rtype=<0..4> date=<int32> text=<hex|-> entities=<csv|->
//     restore=<hex|->
//   pv version=<n> ok=... (same tail)

#[allow(dead_code)]
#[path = "../script_tokens.rs"]
mod script_tokens;

#[allow(dead_code)]
#[path = "../tl_binary.rs"]
mod tl_binary;

#[allow(dead_code)]
#[path = "../telegram_dialog_id.rs"]
mod telegram_dialog_id;

#[allow(dead_code)]
#[path = "../telegram_message_entity_wire.rs"]
mod telegram_message_entity_wire;

#[allow(dead_code)]
#[path = "../telegram_star_gift_attribute_original_details_wire.rs"]
mod telegram_star_gift_attribute_original_details_wire;

use script_tokens::{split_tokens, trim_line};
use telegram_dialog_id::{DialogId, DialogType};
use telegram_message_entity_wire::{FormattedTextWire, MessageEntity};
use telegram_star_gift_attribute_original_details_wire::OriginalDetailsWire;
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

fn split_char(text: &[u8], separator: u8) -> Vec<&[u8]> {
    text.split(|c| *c == separator).collect()
}

fn dialog_type_number(dialog_type: DialogType) -> u8 {
    match dialog_type {
        DialogType::None => 0,
        DialogType::User => 1,
        DialogType::Chat => 2,
        DialogType::Channel => 3,
        DialogType::SecretChat => 4,
    }
}

fn parse_entity(item: &[u8]) -> MessageEntity {
    let parts = split_char(item, b':');
    if parts.len() != 3 {
        eprintln!("entity wants type:offset:length");
        std::process::exit(2);
    }
    MessageEntity {
        type_: parse_i32(parts[0]),
        offset: parse_i32(parts[1]),
        length: parse_i32(parts[2]),
        ..Default::default()
    }
}

fn entities_text(entities: &[MessageEntity]) -> String {
    if entities.is_empty() {
        return String::from("-");
    }
    entities
        .iter()
        .map(|entity| format!("{}:{}:{}", entity.type_, entity.offset, entity.length))
        .collect::<Vec<_>>()
        .join(",")
}

fn hex_or_dash(bytes: &[u8]) -> String {
    if bytes.is_empty() {
        String::from("-")
    } else {
        hex_bytes(bytes)
    }
}

// args: sender receiver date text-hex entities-csv
fn build_details(args: &[&[u8]]) -> OriginalDetailsWire {
    if args.len() != 5 {
        eprintln!("st wants 5 arguments");
        std::process::exit(2);
    }
    let mut entities = Vec::new();
    for item in split_char(args[4], b',') {
        if item == b"-" {
            continue;
        }
        entities.push(parse_entity(item));
    }
    OriginalDetailsWire {
        sender: DialogId::from_int64(parse_i64(args[0])),
        receiver: DialogId::from_int64(parse_i64(args[1])),
        date: parse_i32(args[2]),
        message: FormattedTextWire { text: decode_hex(args[3]), entities },
    }
}

fn print_details(prefix: &str, value: &OriginalDetailsWire, reader: &TlReader) {
    let error_pos = match reader.error_pos() {
        Some(pos) => pos as i64,
        None => -1,
    };
    let valid = value.is_valid();
    let restore = if valid {
        let mut writer = TlWriter::new();
        value.store(&mut writer);
        hex_bytes(&writer.into_bytes())
    } else {
        String::from("-")
    };
    println!(
        "{} ok={} errpos={} left={} valid={} sender={} stype={} receiver={} rtype={} date={} text={} entities={} restore={}",
        prefix,
        reader.ok() as u8,
        error_pos,
        reader.left_len(),
        valid as u8,
        value.sender.id,
        dialog_type_number(value.sender.get_type()),
        value.receiver.id,
        dialog_type_number(value.receiver.get_type()),
        value.date,
        hex_or_dash(&value.message.text),
        entities_text(&value.message.entities),
        restore
    );
}

fn main() {
    std::panic::set_hook(Box::new(|info| {
        eprintln!("{info}");
        std::process::exit(3);
    }));
    let args: Vec<String> = std::env::args().collect();
    if args.len() == 4 && args[1] == "--check" {
        if args[2] != "store" {
            eprintln!("unknown check");
            std::process::exit(2);
        }
        let spec = split_tokens(trim_line(args[3].as_bytes()));
        let value = build_details(&spec);
        let mut writer = TlWriter::new();
        value.store(&mut writer);
        println!("survived len={}", writer.into_bytes().len());
        return;
    }
    if args.len() != 2 {
        eprintln!("usage: star_gift_attribute_original_details_probe <script.txt> | --check store <spec>");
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
                let value = build_details(&tokens[1..]);
                let mut writer = TlWriter::new();
                value.store(&mut writer);
                let bytes = writer.into_bytes();
                println!("st len={} bytes={}", bytes.len(), hex_bytes(&bytes));
            }
            b"p" | b"pv" => {
                let explicit_version = tokens[0] == b"pv";
                if tokens.len() != if explicit_version { 3 } else { 2 } {
                    eprintln!("p wants a wire; pv wants a version and a wire");
                    std::process::exit(2);
                }
                let version = if explicit_version { parse_i32(tokens[1]) } else { 61 };
                let raw = decode_hex(tokens[if explicit_version { 2 } else { 1 }]);
                let mut reader = TlReader::new(&raw);
                let value = OriginalDetailsWire::parse(&mut reader, version);
                reader.fetch_end();
                let prefix = if explicit_version { format!("pv version={}", version) } else { String::from("p") };
                print_details(&prefix, &value, &reader);
            }
            other => {
                eprintln!("unknown command {}", String::from_utf8_lossy(other));
                std::process::exit(2);
            }
        }
    }
}