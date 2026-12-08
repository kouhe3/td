// (Unofficial) Rust side of the `last_forwarded_message_info` lane; the oracle is
// `tools/fixtures/last_forwarded_message_info_probe.cpp` over the real
// `td/telegram/MessageForwardInfo.hpp` `store`/`parse` templates and the
// `validate()` tail of `parse`.
//
// Build: cargo build --release --target x86_64-pc-windows-gnu --bin last_forwarded_message_info_probe
// Run:   rust/target/x86_64-pc-windows-gnu/release/last_forwarded_message_info_probe.exe <script.txt>
//
// Same script language and same stdout bytes as the C++ probe.
//
// Commands:
//   st <dialog-id int64> <message-id int64> <sender-dialog-id int64> <sender-name-hex|-> <date int32> <is-outgoing 0|1>
//   p <wire-hex>
//
// Output (one line per command):
//   st len=<n> bytes=<hex>
//   p ok=<0|1> errpos=<n> left=<n> dialog=<int64> message=<int64> sender=<int64> name=<hex|-> date=<int32> outgoing=<0|1> restore=<hex>

#[allow(dead_code)]
#[path = "../script_tokens.rs"]
mod script_tokens;

#[allow(dead_code)]
#[path = "../tl_binary.rs"]
mod tl_binary;

#[allow(dead_code)]
#[path = "../telegram_last_forwarded_message_info_wire.rs"]
mod telegram_last_forwarded_message_info_wire;

use script_tokens::{split_tokens, trim_line};
use telegram_last_forwarded_message_info_wire::LastForwardedMessageInfoWire;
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

fn build_info(tokens: &[&[u8]]) -> LastForwardedMessageInfoWire {
    if tokens.len() != 7 {
        eprintln!("st wants 6 arguments");
        std::process::exit(2);
    }
    LastForwardedMessageInfoWire {
        dialog_id: parse_i64(tokens[1]),
        message_id: parse_i64(tokens[2]),
        sender_dialog_id: parse_i64(tokens[3]),
        sender_name: decode_hex(tokens[4]),
        date: parse_i32(tokens[5]),
        is_outgoing: tokens[6] == b"1",
    }
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    if args.len() != 2 {
        eprintln!("usage: last_forwarded_message_info_probe <script.txt>");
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
                let value = build_info(&tokens);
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
                let value = LastForwardedMessageInfoWire::parse(&mut reader);
                reader.fetch_end();
                let mut writer = TlWriter::new();
                value.store(&mut writer);
                let restore = writer.into_bytes();
                let error_pos = match reader.error_pos() {
                    Some(pos) => pos as i64,
                    None => -1,
                };
                println!(
                    "p ok={} errpos={} left={} dialog={} message={} sender={} name={} date={} outgoing={} restore={}",
                    reader.ok() as u8,
                    error_pos,
                    reader.left_len(),
                    value.dialog_id,
                    value.message_id,
                    value.sender_dialog_id,
                    hex_or_dash(&value.sender_name),
                    value.date,
                    value.is_outgoing as u8,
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