// (Unofficial) Rust side of the `business_recipients` lane; the oracle is
// `tools/fixtures/business_recipients_probe.cpp` over the real
// `td/telegram/BusinessRecipients.{h,cpp}`.
//
// Build: cargo build --release --target x86_64-pc-windows-gnu --bin business_recipients_probe
// Run:   rust/target/x86_64-pc-windows-gnu/release/business_recipients_probe.exe <script.txt>
//
// Rules this side reproduces (README of the probe spells the C++ out):
//   * the wire constructor keeps `0 < id <= 2^40 - 1` only, in the wire order,
//     duplicates included (`UserId::get_user_ids(users_, true)`);
//   * the `td_api` constructor keeps dialog ids of `DialogType::User` only and
//     reads the excluded list only when `allow_excluded`, appending it to the
//     tail of `user_ids_` and clearing it when `exclude_selected_` is set;
//   * `operator<<` prints `received by [all private chats except ]{user N, …}`
//     followed by one `, <clause> ` per set switch, in the order contacts,
//     non-contacts, existing chats, new chats, with `excluded_user_ids_`
//     never printed;
//   * `operator==` compares all seven members, `excluded_user_ids_` included.

use std::io::Write;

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

use script_tokens::{parse_flag, split_tokens, trim_line};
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

fn parse_i64(token: &[u8]) -> i64 {
    std::str::from_utf8(token)
        .unwrap_or_else(|_| panic!("bad integer token"))
        .parse()
        .unwrap_or_else(|_| panic!("bad integer token"))
}

fn parse_i64_list(token: &[u8]) -> Vec<i64> {
    if token == b"-" {
        return Vec::new();
    }
    token.split(|c| *c == b',').map(parse_i64).collect()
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

fn render_ids(ids: &[i64]) -> String {
    if ids.is_empty() {
        return "-".to_string();
    }
    ids.iter().map(|id| id.to_string()).collect::<Vec<_>>().join(",")
}

/// `st`: the `store` bytes, plus the `TlStorerCalcLength` count.
fn store_line(recipients: &BusinessRecipients) -> String {
    let mut writer = TlWriter::new();
    recipients.store(&mut writer);
    format!("st len={} bytes={}", writer.len(), hex_bytes(&writer.into_bytes()))
}

/// `p`: `parse` from a hand-written wire, then `fetch_end`.
fn parse_line(wire: &[u8]) -> String {
    let mut reader = TlReader::new(wire);
    let mut recipients = BusinessRecipients::default();
    recipients.parse(&mut reader);
    reader.fetch_end();
    let error_pos = match reader.error_pos() {
        Some(pos) => pos as i64,
        None => -1,
    };
    format!(
        "p ok={} errpos={} left={} print={} excl={}",
        reader.ok() as i32,
        error_pos,
        reader.left_len(),
        hex_bytes(recipients.render().as_bytes()),
        render_ids(&recipients.excluded_user_ids)
    )
}

struct Writer<'a> {
    stdout: &'a mut dyn Write,
}

impl Writer<'_> {
    fn line(&mut self, text: &str) {
        self.stdout.write_all(text.as_bytes()).unwrap();
        self.stdout.write_all(b"\n").unwrap();
    }
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    if args.len() != 2 {
        eprintln!("usage: business_recipients_probe <script.txt>");
        std::process::exit(2);
    }
    let script = std::fs::read(&args[1]).unwrap_or_else(|e| {
        eprintln!("cannot open {}: {e}", args[1]);
        std::process::exit(2);
    });

    let mut stdout = std::io::stdout();
    let mut writer = Writer { stdout: &mut stdout };
    for raw_line in script.split(|c| *c == b'\n') {
        let line = trim_line(raw_line);
        if line.is_empty() || line[0] == b'#' {
            continue;
        }
        let tokens = split_tokens(line);
        match tokens[0] {
            b"wire" => {
                assert_eq!(tokens.len(), 7, "wire needs 6 arguments");
                let recipients = BusinessRecipients::from_wire(
                    &parse_i64_list(tokens[1]),
                    parse_flag(tokens[2]),
                    parse_flag(tokens[3]),
                    parse_flag(tokens[4]),
                    parse_flag(tokens[5]),
                    parse_flag(tokens[6]),
                );
                writer.line(&format!("br src=wire print={}", hex_bytes(recipients.render().as_bytes())));
            }
            b"bot" => {
                assert_eq!(tokens.len(), 8, "bot needs 7 arguments");
                let recipients = BusinessRecipients::from_bot(
                    &parse_i64_list(tokens[1]),
                    &parse_i64_list(tokens[2]),
                    parse_flag(tokens[3]),
                    parse_flag(tokens[4]),
                    parse_flag(tokens[5]),
                    parse_flag(tokens[6]),
                    parse_flag(tokens[7]),
                );
                writer.line(&format!("br src=bot print={}", hex_bytes(recipients.render().as_bytes())));
            }
            b"td" => {
                assert_eq!(tokens.len(), 9, "td needs 8 arguments");
                let recipients = BusinessRecipients::from_td(
                    &parse_i64_list(tokens[1]),
                    &parse_i64_list(tokens[2]),
                    parse_flag(tokens[3]),
                    parse_flag(tokens[4]),
                    parse_flag(tokens[5]),
                    parse_flag(tokens[6]),
                    parse_flag(tokens[7]),
                    parse_flag(tokens[8]),
                );
                writer.line(&format!("br src=td print={}", hex_bytes(recipients.render().as_bytes())));
            }
            b"eqw" => {
                assert_eq!(tokens.len(), 13, "eqw needs 12 arguments");
                let left = BusinessRecipients::from_wire(
                    &parse_i64_list(tokens[1]),
                    parse_flag(tokens[2]),
                    parse_flag(tokens[3]),
                    parse_flag(tokens[4]),
                    parse_flag(tokens[5]),
                    parse_flag(tokens[6]),
                );
                let right = BusinessRecipients::from_wire(
                    &parse_i64_list(tokens[7]),
                    parse_flag(tokens[8]),
                    parse_flag(tokens[9]),
                    parse_flag(tokens[10]),
                    parse_flag(tokens[11]),
                    parse_flag(tokens[12]),
                );
                writer.line(&equality(&left, &right));
            }
            b"eqb" => {
                assert_eq!(tokens.len(), 15, "eqb needs 14 arguments");
                let left = BusinessRecipients::from_bot(
                    &parse_i64_list(tokens[1]),
                    &parse_i64_list(tokens[2]),
                    parse_flag(tokens[3]),
                    parse_flag(tokens[4]),
                    parse_flag(tokens[5]),
                    parse_flag(tokens[6]),
                    parse_flag(tokens[7]),
                );
                let right = BusinessRecipients::from_bot(
                    &parse_i64_list(tokens[8]),
                    &parse_i64_list(tokens[9]),
                    parse_flag(tokens[10]),
                    parse_flag(tokens[11]),
                    parse_flag(tokens[12]),
                    parse_flag(tokens[13]),
                    parse_flag(tokens[14]),
                );
                writer.line(&equality(&left, &right));
            }
            b"eqt" => {
                assert_eq!(tokens.len(), 17, "eqt needs 16 arguments");
                let left = BusinessRecipients::from_td(
                    &parse_i64_list(tokens[1]),
                    &parse_i64_list(tokens[2]),
                    parse_flag(tokens[3]),
                    parse_flag(tokens[4]),
                    parse_flag(tokens[5]),
                    parse_flag(tokens[6]),
                    parse_flag(tokens[7]),
                    parse_flag(tokens[8]),
                );
                let right = BusinessRecipients::from_td(
                    &parse_i64_list(tokens[9]),
                    &parse_i64_list(tokens[10]),
                    parse_flag(tokens[11]),
                    parse_flag(tokens[12]),
                    parse_flag(tokens[13]),
                    parse_flag(tokens[14]),
                    parse_flag(tokens[15]),
                    parse_flag(tokens[16]),
                );
                writer.line(&equality(&left, &right));
            }
            b"st" => {
                assert_eq!(tokens.len(), 8, "st needs 7 arguments");
                let recipients = BusinessRecipients::from_bot(
                    &parse_i64_list(tokens[1]),
                    &parse_i64_list(tokens[2]),
                    parse_flag(tokens[3]),
                    parse_flag(tokens[4]),
                    parse_flag(tokens[5]),
                    parse_flag(tokens[6]),
                    parse_flag(tokens[7]),
                );
                writer.line(&store_line(&recipients));
            }
            b"p" => {
                assert_eq!(tokens.len(), 2, "p needs 1 argument");
                writer.line(&parse_line(&decode_hex(tokens[1])));
            }
            b"eqwb" => {
                assert_eq!(tokens.len(), 14, "eqwb needs 13 arguments");
                let left = BusinessRecipients::from_wire(
                    &parse_i64_list(tokens[1]),
                    parse_flag(tokens[2]),
                    parse_flag(tokens[3]),
                    parse_flag(tokens[4]),
                    parse_flag(tokens[5]),
                    parse_flag(tokens[6]),
                );
                let right = BusinessRecipients::from_bot(
                    &parse_i64_list(tokens[7]),
                    &parse_i64_list(tokens[8]),
                    parse_flag(tokens[9]),
                    parse_flag(tokens[10]),
                    parse_flag(tokens[11]),
                    parse_flag(tokens[12]),
                    parse_flag(tokens[13]),
                );
                writer.line(&equality(&left, &right));
            }
            other => {
                eprintln!("unknown command {}", String::from_utf8_lossy(other));
                std::process::exit(2);
            }
        }
    }
}

fn equality(left: &BusinessRecipients, right: &BusinessRecipients) -> String {
    let equal = left == right;
    format!("eq={} ne={}", equal as i32, (!equal) as i32)
}