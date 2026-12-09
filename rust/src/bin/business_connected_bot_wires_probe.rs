// (Unofficial) Rust side of the `business_connected_bot_wires` lane; the oracle
// is `tools/fixtures/business_connected_bot_wires_probe.cpp` over the real
// `td/telegram/BusinessConnectedBot.hpp` templates.
//
// Build: cargo build --release --target x86_64-pc-windows-gnu --bin business_connected_bot_wires_probe
// Run:   rust/target/x86_64-pc-windows-gnu/release/business_connected_bot_wires_probe.exe <script.txt>
//
// Same script language and same stdout bytes as the C++ probe.
//
// Commands:
//   st <user_id> <recipients> <rights-bits> <device> <location> <date>
//   p <wire-hex>
//
// `<recipients>` is `-` or `<5 bits>/<users>/<excluded>`; `<rights-bits>` is
// fourteen 0/1 characters; `<device>`/`<location>` are `-`, `hex-<bytes>` or
// plain text.
//
// Output (one line per command):
//   st len=<n> bytes=<hex>
//   p ok=<0|1> errpos=<n> left=<n> flags=<5 bits> user=<n> rbits=<5 bits> users=<csv|-> excl=<csv|-> rights=<14 bits> device=<hex|-> location=<hex|-> date=<n> restore=<hex>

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
#[path = "../telegram_business_bot_rights.rs"]
mod telegram_business_bot_rights;

#[allow(dead_code)]
#[path = "../telegram_business_connected_bot_wire.rs"]
mod telegram_business_connected_bot_wire;

use script_tokens::{parse_name, split, split_tokens, trim_line};
use telegram_business_bot_rights::BusinessBotRights;
use telegram_business_connected_bot_wire::BusinessConnectedBotWire;
use telegram_business_recipients::BusinessRecipients;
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

fn render_text(bytes: &[u8]) -> String {
    if bytes.is_empty() {
        "-".to_string()
    } else {
        hex_bytes(bytes)
    }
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

fn build_rights(token: &[u8]) -> BusinessBotRights {
    if token.len() != 14 {
        eprintln!("rights want 14 bits");
        std::process::exit(2);
    }
    let mut rights = BusinessBotRights::default();
    for (index, bit) in rights.flags.iter_mut().enumerate() {
        *bit = token[index] == b'1';
    }
    rights
}

fn build_bot(tokens: &[&[u8]]) -> BusinessConnectedBotWire {
    if tokens.len() != 7 {
        eprintln!("st wants 6 arguments, got {}", tokens.len() - 1);
        std::process::exit(2);
    }
    BusinessConnectedBotWire {
        user_id: parse_i64(tokens[1]),
        recipients: build_recipients(tokens[2]),
        rights: build_rights(tokens[3]),
        device: parse_name(tokens[4]),
        location: parse_name(tokens[5]),
        date: parse_i32(tokens[6]),
    }
}

fn parse_and_print(raw: &[u8]) {
    let mut reader = TlReader::new(raw);
    // `Version::Next - 1`, the version the oracle parser reports.
    let bot = BusinessConnectedBotWire::parse(&mut reader, 61);
    reader.fetch_end();
    let error_pos = match reader.error_pos() {
        Some(pos) => pos as i64,
        None => -1,
    };
    let mut writer = TlWriter::new();
    bot.store(&mut writer);
    let restore = writer.into_bytes();
    let flags = 2
        | (u32::from(!bot.device.is_empty()) << 2)
        | (u32::from(!bot.location.is_empty()) << 3)
        | (u32::from(bot.date != 0) << 4);
    let mut recipient_bits = 0u32;
    recipient_bits |= u32::from(bot.recipients.existing_chats);
    recipient_bits |= u32::from(bot.recipients.new_chats) << 1;
    recipient_bits |= u32::from(bot.recipients.contacts) << 2;
    recipient_bits |= u32::from(bot.recipients.non_contacts) << 3;
    recipient_bits |= u32::from(bot.recipients.exclude_selected) << 4;
    let mut rights_bits = 0u32;
    for (index, flag) in bot.rights.flags.iter().enumerate() {
        rights_bits |= u32::from(*flag) << index;
    }
    println!(
        "p ok={} errpos={} left={} flags={} user={} rbits={} users={} excl={} rights={} device={} location={} date={} restore={}",
        reader.ok() as u8,
        error_pos,
        reader.left_len(),
        bits_string(flags, 5),
        bot.user_id,
        bits_string(recipient_bits, 5),
        format_user_ids(&bot.recipients.user_ids),
        format_user_ids(&bot.recipients.excluded_user_ids),
        bits_string(rights_bits, 14),
        render_text(&bot.device),
        render_text(&bot.location),
        bot.date,
        hex_bytes(&restore)
    );
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    if args.len() != 2 {
        eprintln!("usage: business_connected_bot_wires_probe <script.txt>");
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
                let bot = build_bot(&tokens);
                let mut writer = TlWriter::new();
                bot.store(&mut writer);
                let bytes = writer.into_bytes();
                println!("st len={} bytes={}", bytes.len(), hex_bytes(&bytes));
            }
            b"p" => {
                if tokens.len() != 2 {
                    eprintln!("p wants a wire");
                    std::process::exit(2);
                }
                parse_and_print(&decode_hex(tokens[1]));
            }
            other => {
                eprintln!("unknown command {}", String::from_utf8_lossy(other));
                std::process::exit(2);
            }
        }
    }
}
