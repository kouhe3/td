// (Unofficial) Rust side of the `misc_value_wires` lane; the oracle is
// `tools/fixtures/misc_value_wires_probe.cpp` over the real
// `BusinessGreetingMessage.hpp`, `StarGiftBackground.hpp` and `Birthdate.hpp`
// templates.
//
// Build: cargo build --release --target x86_64-pc-windows-gnu --bin misc_value_wires_probe
// Run:   rust/target/x86_64-pc-windows-gnu/release/misc_value_wires_probe.exe <script.txt>
//
// Same script language and same stdout bytes as the C++ probe.
//
// Commands:
//   g <shortcut_id> <recipients> <inactivity_days>
//   gp <wire-hex>
//   s <center> <edge> <text>
//   sp <wire-hex>
//   b <value>
//   bp <wire-hex>
//
// Output (one line per command):
//   g len=<n> bytes=<hex>
//   gp ok=<0|1> errpos=<n> left=<n> sid=<n> rbits=<5 bits> users=<csv|-> excl=<csv|-> days=<n> restore=<hex>
//   s len=<n> bytes=<hex>
//   sp ok=<0|1> errpos=<n> left=<n> center=<n> edge=<n> text=<n> restore=<hex>
//   b len=<n> bytes=<hex>
//   bp ok=<0|1> errpos=<n> left=<n> value=<n> empty=<0|1> restore=<hex>

#[allow(dead_code)]
#[path = "../script_tokens.rs"]
mod script_tokens;

#[allow(dead_code)]
#[path = "../telegram_dependencies.rs"]
mod telegram_dependencies;

#[allow(dead_code)]
#[path = "../telegram_dialog_id.rs"]
mod telegram_dialog_id;

#[allow(dead_code)]
#[path = "../telegram_business_recipients.rs"]
mod telegram_business_recipients;

#[allow(dead_code)]
#[path = "../tl_binary.rs"]
mod tl_binary;

#[allow(dead_code)]
#[path = "../telegram_misc_value_wires.rs"]
mod telegram_misc_value_wires;

use script_tokens::{split, split_tokens, trim_line};
use telegram_business_recipients::BusinessRecipients;
use telegram_misc_value_wires::{
    BirthdateWire, BusinessGreetingMessageWire, StarGiftBackgroundWire,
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

fn bits_string(value: u32, count: usize) -> String {
    (0..count).map(|index| if value & (1 << index) != 0 { '1' } else { '0' }).collect()
}

fn parse_user_ids(token: &[u8]) -> Vec<i64> {
    if token == b"-" {
        return Vec::new();
    }
    split(token, b',').into_iter().map(parse_i64).collect()
}

fn format_user_ids(ids: &[i64]) -> String {
    if ids.is_empty() {
        return "-".to_string();
    }
    ids.iter().map(|id| id.to_string()).collect::<Vec<_>>().join(",")
}

fn build_recipients(spec: &[u8]) -> BusinessRecipients {
    let mut recipients = BusinessRecipients::default();
    if spec == b"-" {
        return recipients;
    }
    let parts = split(spec, b'/');
    if parts.len() != 3 || parts[0].len() != 5 {
        eprintln!("recipients want <5 bits>/<users>/<excluded>");
        std::process::exit(2);
    }
    let bits = parts[0];
    recipients.existing_chats = bits[0] == b'1';
    recipients.new_chats = bits[1] == b'1';
    recipients.contacts = bits[2] == b'1';
    recipients.non_contacts = bits[3] == b'1';
    recipients.exclude_selected = bits[4] == b'1';
    recipients.user_ids = parse_user_ids(parts[1]);
    recipients.excluded_user_ids = parse_user_ids(parts[2]);
    recipients
}

fn parse_greeting(raw: &[u8]) {
    let mut reader = TlReader::new(raw);
    let value = BusinessGreetingMessageWire::parse(&mut reader);
    reader.fetch_end();
    let error_pos = match reader.error_pos() {
        Some(pos) => pos as i64,
        None => -1,
    };
    let mut writer = TlWriter::new();
    value.store(&mut writer);
    let restore = writer.into_bytes();
    let mut recipient_bits = 0u32;
    recipient_bits |= u32::from(value.recipients.existing_chats);
    recipient_bits |= u32::from(value.recipients.new_chats) << 1;
    recipient_bits |= u32::from(value.recipients.contacts) << 2;
    recipient_bits |= u32::from(value.recipients.non_contacts) << 3;
    recipient_bits |= u32::from(value.recipients.exclude_selected) << 4;
    println!(
        "gp ok={} errpos={} left={} sid={} rbits={} users={} excl={} days={} restore={}",
        reader.ok() as u8,
        error_pos,
        reader.left_len(),
        value.shortcut_id,
        bits_string(recipient_bits, 5),
        format_user_ids(&value.recipients.user_ids),
        format_user_ids(&value.recipients.excluded_user_ids),
        value.inactivity_days,
        hex_bytes(&restore)
    );
}

fn parse_background(raw: &[u8]) {
    let mut reader = TlReader::new(raw);
    let value = StarGiftBackgroundWire::parse(&mut reader);
    reader.fetch_end();
    let error_pos = match reader.error_pos() {
        Some(pos) => pos as i64,
        None => -1,
    };
    let mut writer = TlWriter::new();
    value.store(&mut writer);
    let restore = writer.into_bytes();
    println!(
        "sp ok={} errpos={} left={} center={} edge={} text={} restore={}",
        reader.ok() as u8,
        error_pos,
        reader.left_len(),
        value.center_color,
        value.edge_color,
        value.text_color,
        hex_bytes(&restore)
    );
}

fn parse_birthdate(raw: &[u8]) {
    let mut reader = TlReader::new(raw);
    let value = BirthdateWire::parse(&mut reader);
    reader.fetch_end();
    let error_pos = match reader.error_pos() {
        Some(pos) => pos as i64,
        None => -1,
    };
    let mut writer = TlWriter::new();
    value.store(&mut writer);
    let restore = writer.into_bytes();
    println!(
        "bp ok={} errpos={} left={} value={} empty={} restore={}",
        reader.ok() as u8,
        error_pos,
        reader.left_len(),
        value.birthdate,
        value.is_empty() as u8,
        hex_bytes(&restore)
    );
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    if args.len() != 2 {
        eprintln!("usage: misc_value_wires_probe <script.txt>");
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
            b"g" => {
                if tokens.len() != 4 {
                    eprintln!("g wants shortcut, recipients and days");
                    std::process::exit(2);
                }
                let value = BusinessGreetingMessageWire {
                    shortcut_id: parse_i32(tokens[1]),
                    recipients: build_recipients(tokens[2]),
                    inactivity_days: parse_i32(tokens[3]),
                };
                let mut writer = TlWriter::new();
                value.store(&mut writer);
                let bytes = writer.into_bytes();
                println!("g len={} bytes={}", bytes.len(), hex_bytes(&bytes));
            }
            b"gp" => {
                if tokens.len() != 2 {
                    eprintln!("gp wants a wire");
                    std::process::exit(2);
                }
                parse_greeting(&decode_hex(tokens[1]));
            }
            b"s" => {
                if tokens.len() != 4 {
                    eprintln!("s wants three colours");
                    std::process::exit(2);
                }
                let value = StarGiftBackgroundWire {
                    center_color: parse_i32(tokens[1]),
                    edge_color: parse_i32(tokens[2]),
                    text_color: parse_i32(tokens[3]),
                };
                let mut writer = TlWriter::new();
                value.store(&mut writer);
                let bytes = writer.into_bytes();
                println!("s len={} bytes={}", bytes.len(), hex_bytes(&bytes));
            }
            b"sp" => {
                if tokens.len() != 2 {
                    eprintln!("sp wants a wire");
                    std::process::exit(2);
                }
                parse_background(&decode_hex(tokens[1]));
            }
            b"b" => {
                if tokens.len() != 2 {
                    eprintln!("b wants a value");
                    std::process::exit(2);
                }
                let value = BirthdateWire { birthdate: parse_i32(tokens[1]) };
                let mut writer = TlWriter::new();
                value.store(&mut writer);
                let bytes = writer.into_bytes();
                println!("b len={} bytes={}", bytes.len(), hex_bytes(&bytes));
            }
            b"bp" => {
                if tokens.len() != 2 {
                    eprintln!("bp wants a wire");
                    std::process::exit(2);
                }
                parse_birthdate(&decode_hex(tokens[1]));
            }
            other => {
                eprintln!("unknown command {}", String::from_utf8_lossy(other));
                std::process::exit(2);
            }
        }
    }
}
