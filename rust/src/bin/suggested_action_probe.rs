// (Unofficial) Rust side of the `suggested_action` lane; the oracle is
// `tools/fixtures/suggested_action_probe.cpp` over the real
// `td/telegram/SuggestedAction.hpp` `store`/`parse` templates.
//
// Build: cargo build --release --target x86_64-pc-windows-gnu --bin suggested_action_probe
// Run:   rust/target/x86_64-pc-windows-gnu/release/suggested_action_probe.exe <script.txt>
//
// Same script language and same stdout bytes as the C++ probe.
//
// Commands:
//   st <type-int> <dialog-id> <relogin-days> <custom-hex|-> <title-hex|-> <desc-hex|-> <url-hex|->
//   ste <type-int> <dialog-id> <relogin-days> <custom-hex|-> <title-hex|-> <desc-hex|-> <url-hex|-> <etype> <eoff> <elen>
//   p <wire-hex>
//
// Output (one line per command):
//   st len=<n> bytes=<hex>
//   p ok=<0|1> errpos=<n> left=<n> type=<n> dialog=<n> relogin=<n> custom=<hex|-> title=<hex|-> tent=<list|-> desc=<hex|-> dent=<list|-> url=<hex|-> restore=<hex>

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
#[path = "../telegram_formatted_text.rs"]
mod telegram_formatted_text;

#[allow(dead_code)]
#[path = "../telegram_suggested_action_wire.rs"]
mod telegram_suggested_action_wire;

use script_tokens::{split_tokens, trim_line};
use telegram_formatted_text::{Entity, EntityType, FormattedText};
use telegram_suggested_action_wire::SuggestedActionWire;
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

fn hex_or_dash(bytes: &[u8]) -> String {
    if bytes.is_empty() {
        String::from("-")
    } else {
        hex_bytes(bytes)
    }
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

fn entities_text(entities: &[Entity]) -> String {
    if entities.is_empty() {
        return String::from("-");
    }
    entities
        .iter()
        .map(|entity| format!("{}:{}:{}", entity.type_.wire_value(), entity.offset, entity.length))
        .collect::<Vec<_>>()
        .join(",")
}

fn build_action(tokens: &[&[u8]]) -> SuggestedActionWire {
    let first = 1;
    if tokens.len() != first + 7 && tokens.len() != first + 10 {
        eprintln!("action spec wants 7 or 10 arguments");
        std::process::exit(2);
    }
    let mut title = FormattedText { text: decode_hex(tokens[first + 4]), entities: Vec::new() };
    if tokens.len() == first + 10 {
        let type_value = parse_i32(tokens[first + 7]);
        let type_ = EntityType::from_wire(type_value).unwrap_or_else(|| {
            eprintln!("unsupported entity type {type_value}");
            std::process::exit(2);
        });
        title.entities.push(Entity {
            type_,
            offset: parse_i32(tokens[first + 8]),
            length: parse_i32(tokens[first + 9]),
        });
    }
    SuggestedActionWire {
        type_: parse_i32(tokens[first]),
        dialog_id: parse_i64(tokens[first + 1]),
        otherwise_relogin_days: parse_i32(tokens[first + 2]),
        custom_type: decode_hex(tokens[first + 3]),
        title,
        description: FormattedText { text: decode_hex(tokens[first + 5]), entities: Vec::new() },
        url: decode_hex(tokens[first + 6]),
    }
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    if args.len() != 2 {
        eprintln!("usage: suggested_action_probe <script.txt>");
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
                let value = build_action(&tokens);
                let mut writer = TlWriter::new();
                value.store(&mut writer);
                let bytes = writer.into_bytes();
                println!("st len={} bytes={}", bytes.len(), hex_bytes(&bytes));
            }
            b"ste" => {
                if tokens.len() != 11 {
                    eprintln!("ste wants 10 arguments");
                    std::process::exit(2);
                }
                let value = build_action(&tokens);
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
                let value = SuggestedActionWire::parse(&mut reader);
                reader.fetch_end();
                let mut writer = TlWriter::new();
                value.store(&mut writer);
                let restore = writer.into_bytes();
                let error_pos = match reader.error_pos() {
                    Some(pos) => pos as i64,
                    None => -1,
                };
                println!(
                    "p ok={} errpos={} left={} type={} dialog={} relogin={} custom={} title={} tent={} desc={} dent={} url={} restore={}",
                    reader.ok() as u8,
                    error_pos,
                    reader.left_len(),
                    value.type_,
                    value.dialog_id,
                    value.otherwise_relogin_days,
                    hex_or_dash(&value.custom_type),
                    hex_or_dash(&value.title.text),
                    entities_text(&value.title.entities),
                    hex_or_dash(&value.description.text),
                    entities_text(&value.description.entities),
                    hex_or_dash(&value.url),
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