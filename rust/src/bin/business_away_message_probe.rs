// (Unofficial) Rust side of the `business_away_message` lane; the oracle is
// `tools/fixtures/business_away_message_probe.cpp` over the real
// `td/telegram/BusinessAwayMessage.hpp` and
// `td/telegram/BusinessAwayMessageSchedule.hpp` `store`/`parse` templates.
//
// Build: cargo build --release --target x86_64-pc-windows-gnu --bin business_away_message_probe
// Run:   rust/target/x86_64-pc-windows-gnu/release/business_away_message_probe.exe <script.txt>
//
// Same script language and same stdout bytes as the C++ probe.
//
// Commands:
//   msg <shortcut> <offline 0|1> <recipients-flags 0..31> <n-users> [ids...]
//       <n-excluded> [ids...] <schedule-type> <start> <end>
//   sched <schedule-type> <start> <end>
//   p <message-wire-hex>
//   ps <schedule-wire-hex>
//
// Output (one line per command):
//   msg len=<n> bytes=<hex>
//   sched len=<n> bytes=<hex>
//   p ok=<0|1> errpos=<n> left=<n> shortcut=<n> offline=<0|1> rf=<n> users=<ids|-> excl=<ids|-> stype=<n> start=<n> end=<n> restore=<hex>
//   ps ok=<0|1> errpos=<n> left=<n> stype=<n> start=<n> end=<n> restore=<hex>

#[allow(dead_code)]
#[path = "../script_tokens.rs"]
mod script_tokens;

#[allow(dead_code)]
#[path = "../tl_binary.rs"]
mod tl_binary;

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
#[path = "../telegram_business_away_message_wire.rs"]
mod telegram_business_away_message_wire;

use script_tokens::{split_tokens, trim_line};
use telegram_business_away_message_wire::{BusinessAwayMessageScheduleWire, BusinessAwayMessageWire};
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

fn ids_text(ids: &[i64]) -> String {
    if ids.is_empty() {
        return String::from("-");
    }
    ids.iter().map(|id| id.to_string()).collect::<Vec<_>>().join(",")
}

fn recipients_flags(recipients: &BusinessRecipients) -> u32 {
    (recipients.existing_chats as u32)
        | ((recipients.new_chats as u32) << 1)
        | ((recipients.contacts as u32) << 2)
        | ((recipients.non_contacts as u32) << 3)
        | ((recipients.exclude_selected as u32) << 4)
}

fn at<'a>(tokens: &'a [&'a [u8]], index: usize) -> &'a [u8] {
    *tokens.get(index).unwrap_or_else(|| {
        eprintln!("missing argument");
        std::process::exit(2);
    })
}

fn build_message(tokens: &[&[u8]]) -> BusinessAwayMessageWire {
    if tokens.len() < 9 {
        eprintln!("msg wants at least 8 arguments");
        std::process::exit(2);
    }
    let mut i = 1;
    let shortcut_id = parse_i32(at(tokens, i));
    i += 1;
    let offline_only = at(tokens, i) == b"1";
    i += 1;
    let flags = parse_i32(at(tokens, i));
    i += 1;
    let mut recipients = BusinessRecipients {
        existing_chats: flags & 1 != 0,
        new_chats: flags & 2 != 0,
        contacts: flags & 4 != 0,
        non_contacts: flags & 8 != 0,
        exclude_selected: flags & 16 != 0,
        ..Default::default()
    };
    let user_count = parse_i64(at(tokens, i));
    i += 1;
    for _ in 0..user_count {
        recipients.user_ids.push(parse_i64(at(tokens, i)));
        i += 1;
    }
    let excluded_count = parse_i64(at(tokens, i));
    i += 1;
    for _ in 0..excluded_count {
        recipients.excluded_user_ids.push(parse_i64(at(tokens, i)));
        i += 1;
    }
    let type_ = parse_i32(at(tokens, i));
    i += 1;
    let start_date = parse_i32(at(tokens, i));
    i += 1;
    let end_date = parse_i32(at(tokens, i));
    i += 1;
    if i != tokens.len() {
        eprintln!("msg has trailing arguments");
        std::process::exit(2);
    }
    BusinessAwayMessageWire {
        shortcut_id,
        offline_only,
        recipients,
        schedule: BusinessAwayMessageScheduleWire { type_, start_date, end_date },
    }
}

fn build_schedule(tokens: &[&[u8]]) -> BusinessAwayMessageScheduleWire {
    if tokens.len() != 4 {
        eprintln!("sched wants 3 arguments");
        std::process::exit(2);
    }
    BusinessAwayMessageScheduleWire {
        type_: parse_i32(tokens[1]),
        start_date: parse_i32(tokens[2]),
        end_date: parse_i32(tokens[3]),
    }
}

fn error_pos(reader: &TlReader) -> i64 {
    match reader.error_pos() {
        Some(pos) => pos as i64,
        None => -1,
    }
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    if args.len() != 2 {
        eprintln!("usage: business_away_message_probe <script.txt>");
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
            b"msg" => {
                let message = build_message(&tokens);
                let mut writer = TlWriter::new();
                message.store(&mut writer);
                let bytes = writer.into_bytes();
                println!("msg len={} bytes={}", bytes.len(), hex_bytes(&bytes));
            }
            b"sched" => {
                let schedule = build_schedule(&tokens);
                let mut writer = TlWriter::new();
                schedule.store(&mut writer);
                let bytes = writer.into_bytes();
                println!("sched len={} bytes={}", bytes.len(), hex_bytes(&bytes));
            }
            b"p" => {
                let raw = decode_hex(tokens[1]);
                let mut reader = TlReader::new(&raw);
                let message = BusinessAwayMessageWire::parse(&mut reader);
                reader.fetch_end();
                let mut writer = TlWriter::new();
                message.store(&mut writer);
                let restore = writer.into_bytes();
                println!(
                    "p ok={} errpos={} left={} shortcut={} offline={} rf={} users={} excl={} stype={} start={} end={} restore={}",
                    reader.ok() as u8,
                    error_pos(&reader),
                    reader.left_len(),
                    message.shortcut_id,
                    message.offline_only as u8,
                    recipients_flags(&message.recipients),
                    ids_text(&message.recipients.user_ids),
                    ids_text(&message.recipients.excluded_user_ids),
                    message.schedule.type_,
                    message.schedule.start_date,
                    message.schedule.end_date,
                    hex_bytes(&restore)
                );
            }
            b"ps" => {
                let raw = decode_hex(tokens[1]);
                let mut reader = TlReader::new(&raw);
                let schedule = BusinessAwayMessageScheduleWire::parse(&mut reader);
                reader.fetch_end();
                let mut writer = TlWriter::new();
                schedule.store(&mut writer);
                let restore = writer.into_bytes();
                println!(
                    "ps ok={} errpos={} left={} stype={} start={} end={} restore={}",
                    reader.ok() as u8,
                    error_pos(&reader),
                    reader.left_len(),
                    schedule.type_,
                    schedule.start_date,
                    schedule.end_date,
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