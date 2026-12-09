// (Unofficial) Rust side of the `ai_compose_tone_wires` lane; the oracle is
// `tools/fixtures/ai_compose_tone_wires_probe.cpp` over the real
// `td/telegram/AiComposeToneExample.hpp` / `AiComposeTone.hpp` templates.
//
// Build: cargo build --release --target x86_64-pc-windows-gnu --bin ai_compose_tone_wires_probe
// Run:   rust/target/x86_64-pc-windows-gnu/release/ai_compose_tone_wires_probe.exe <script.txt>
//
// Same script language and same stdout bytes as the C++ probe.
//
// Commands:
//   e <from> <to>            one example
//   ep <wire-hex>            parse one example
//   t <type> <slug> <emoji> <title> <creator 0|1> <id> <access> <install> <author> <prompt> <from> <to>
//   tp <wire-hex>            parse one tone
//   ts <tones>               `-` or tone specs joined by ';'
//   tps <wire-hex>           parse one container
//
// A `<from>`/`<to>` token is `<text>|<entities>`, the `<text>` being `-` or a
// bare even-length hex string and the entities the `formatted_text_probe`
// spec. A tone spec joins the twelve `t` arguments with '/'.
//
// Output (one line per command):
//   e len=<n> bytes=<hex>
//   ep ok=<0|1> errpos=<n> left=<n> empty=<0|1> ftext=<hex|-> fents=<spec|-> ttext=<hex|-> tents=<spec|-> restore=<hex>
//   t len=<n> bytes=<hex>
//   tp ok=<0|1> errpos=<n> left=<n> type=<n> slug=<hex|-> emoji=<n> title=<hex|-> creator=<0|1> id=<n> access=<n> inst=<n> author=<n> prompt=<hex|-> ftext=<hex|-> fents=<spec|-> ttext=<hex|-> tents=<spec|-> restore=<hex>
//   ts len=<n> bytes=<hex>
//   tps ok=<0|1> errpos=<n> left=<n> n=<count> hash=<n> tones=<spec|-> restore=<hex>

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
#[path = "../telegram_ai_compose_tone_wires.rs"]
mod telegram_ai_compose_tone_wires;

use script_tokens::{parse_name, split, split_tokens, trim_line};
use telegram_ai_compose_tone_wires::{
    AiComposeToneExampleWire, AiComposeToneWire, AiComposeTonesWire,
};
use telegram_message_entity_wire::{
    FormattedDate, FormattedTextWire, MessageEntity, TYPE_CUSTOM_EMOJI, TYPE_FORMATTED_DATE,
    TYPE_MEDIA_TIMESTAMP, TYPE_MENTION_NAME, TYPE_PRE_CODE, TYPE_TEXT_URL,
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

fn parse_flag(token: &[u8]) -> bool {
    token == b"1"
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

fn parse_formatted_text(token: &[u8]) -> FormattedTextWire {
    let parts = split(token, b'|');
    if parts.len() != 2 {
        eprintln!("formatted text wants <text>|<entities>");
        std::process::exit(2);
    }
    FormattedTextWire { text: decode_hex(parts[0]), entities: parse_entities(parts[1]) }
}

fn format_formatted_text(text: &FormattedTextWire) -> String {
    format!("{}|{}", render_text(&text.text), format_entities(&text.entities))
}

fn print_formatted_text(prefix: &str, text: &FormattedTextWire) {
    print!(
        " {}text={} {}ents={}",
        prefix,
        render_text(&text.text),
        prefix,
        format_entities(&text.entities)
    );
}

fn build_tone_fields(fields: &[&[u8]]) -> AiComposeToneWire {
    if fields.len() != 12 {
        eprintln!("a tone wants 12 fields, got {}", fields.len());
        std::process::exit(2);
    }
    AiComposeToneWire {
        type_: parse_i32(fields[0]),
        slug: parse_name(fields[1]),
        custom_emoji_id: parse_i64(fields[2]),
        title: parse_name(fields[3]),
        is_creator: parse_flag(fields[4]),
        id: parse_i64(fields[5]),
        access_hash: parse_i64(fields[6]),
        install_count: parse_i32(fields[7]),
        author_user_id: parse_i64(fields[8]),
        prompt: parse_name(fields[9]),
        english_example: AiComposeToneExampleWire {
            from_text: parse_formatted_text(fields[10]),
            to_text: parse_formatted_text(fields[11]),
        },
    }
}

fn build_tone(spec: &[u8]) -> AiComposeToneWire {
    if spec == b"-" {
        return AiComposeToneWire::default();
    }
    build_tone_fields(&split(spec, b'/'))
}

fn build_tones(token: &[u8]) -> AiComposeTonesWire {
    let mut tones = AiComposeTonesWire::default();
    if token == b"-" {
        return tones;
    }
    for part in split(token, b';') {
        tones.tones.push(build_tone(part));
    }
    tones
}

fn format_tone(tone: &AiComposeToneWire) -> String {
    format!(
        "{}/{}/{}/{}/{}/{}/{}/{}/{}/{}/{}/{}",
        tone.type_,
        render_text(&tone.slug),
        tone.custom_emoji_id,
        render_text(&tone.title),
        tone.is_creator as u8,
        tone.id,
        tone.access_hash,
        tone.install_count,
        tone.author_user_id,
        render_text(&tone.prompt),
        format_formatted_text(&tone.english_example.from_text),
        format_formatted_text(&tone.english_example.to_text)
    )
}

fn format_tones(tones: &[AiComposeToneWire]) -> String {
    if tones.is_empty() {
        return "-".to_string();
    }
    tones.iter().map(format_tone).collect::<Vec<_>>().join(";")
}

fn store_bytes<T>(value: &T, store: impl Fn(&T, &mut TlWriter)) -> Vec<u8> {
    let mut writer = TlWriter::new();
    store(value, &mut writer);
    writer.into_bytes()
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    if args.len() != 2 {
        eprintln!("usage: ai_compose_tone_wires_probe <script.txt>");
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
            b"e" => {
                if tokens.len() != 3 {
                    eprintln!("e wants <from> <to>");
                    std::process::exit(2);
                }
                let value = AiComposeToneExampleWire {
                    from_text: parse_formatted_text(tokens[1]),
                    to_text: parse_formatted_text(tokens[2]),
                };
                let bytes = store_bytes(&value, |value, writer| value.store(writer));
                println!("e len={} bytes={}", bytes.len(), hex_bytes(&bytes));
            }
            b"ep" => {
                if tokens.len() != 2 {
                    eprintln!("ep wants a wire");
                    std::process::exit(2);
                }
                let raw = decode_hex(tokens[1]);
                let mut reader = TlReader::new(&raw);
                let value = AiComposeToneExampleWire::parse(&mut reader);
                reader.fetch_end();
                let restore = store_bytes(&value, |value, writer| value.store(writer));
                let error_pos = match reader.error_pos() {
                    Some(pos) => pos as i64,
                    None => -1,
                };
                print!(
                    "ep ok={} errpos={} left={} empty={}",
                    reader.ok() as u8,
                    error_pos,
                    reader.left_len(),
                    value.is_empty() as u8
                );
                print_formatted_text("f", &value.from_text);
                print_formatted_text("t", &value.to_text);
                println!(" restore={}", hex_bytes(&restore));
            }
            b"t" => {
                if tokens.len() != 13 {
                    eprintln!("t wants 12 arguments, got {}", tokens.len() - 1);
                    std::process::exit(2);
                }
                let value = build_tone_fields(&tokens[1..13]);
                let bytes = store_bytes(&value, |value, writer| value.store(writer));
                println!("t len={} bytes={}", bytes.len(), hex_bytes(&bytes));
            }
            b"tp" => {
                if tokens.len() != 2 {
                    eprintln!("tp wants a wire");
                    std::process::exit(2);
                }
                let raw = decode_hex(tokens[1]);
                let mut reader = TlReader::new(&raw);
                // `Version::Next - 1`, the same version the oracle parser reports.
                let value = AiComposeToneWire::parse(&mut reader, 61);
                reader.fetch_end();
                let restore = store_bytes(&value, |value, writer| value.store(writer));
                let error_pos = match reader.error_pos() {
                    Some(pos) => pos as i64,
                    None => -1,
                };
                print!(
                    "tp ok={} errpos={} left={} type={} slug={} emoji={} title={} creator={} id={} access={} inst={} author={} prompt={}",
                    reader.ok() as u8,
                    error_pos,
                    reader.left_len(),
                    value.type_,
                    render_text(&value.slug),
                    value.custom_emoji_id,
                    render_text(&value.title),
                    value.is_creator as u8,
                    value.id,
                    value.access_hash,
                    value.install_count,
                    value.author_user_id,
                    render_text(&value.prompt)
                );
                print_formatted_text("f", &value.english_example.from_text);
                print_formatted_text("t", &value.english_example.to_text);
                println!(" restore={}", hex_bytes(&restore));
            }
            b"ts" => {
                if tokens.len() != 2 {
                    eprintln!("ts wants a tone list");
                    std::process::exit(2);
                }
                let value = build_tones(tokens[1]);
                let bytes = store_bytes(&value, |value, writer| value.store(writer));
                println!("ts len={} bytes={}", bytes.len(), hex_bytes(&bytes));
            }
            b"tps" => {
                if tokens.len() != 2 {
                    eprintln!("tps wants a wire");
                    std::process::exit(2);
                }
                let raw = decode_hex(tokens[1]);
                let mut reader = TlReader::new(&raw);
                let value = AiComposeTonesWire::parse(&mut reader, 61);
                reader.fetch_end();
                let restore = store_bytes(&value, |value, writer| value.store(writer));
                let error_pos = match reader.error_pos() {
                    Some(pos) => pos as i64,
                    None => -1,
                };
                println!(
                    "tps ok={} errpos={} left={} n={} hash={} tones={} restore={}",
                    reader.ok() as u8,
                    error_pos,
                    reader.left_len(),
                    value.tones.len(),
                    value.hash,
                    format_tones(&value.tones),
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
