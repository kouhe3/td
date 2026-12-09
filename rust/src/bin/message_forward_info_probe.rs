// (Unofficial) Rust side of the `message_forward_info` lane; the oracle is
// `tools/fixtures/message_forward_info_probe.cpp` over the real
// `td/telegram/MessageForwardInfo.hpp` `store`/`parse` templates, with the
// already judged `MessageOrigin` and `LastForwardedMessageInfo` wires nested.
//
// Build: cargo build --release --target x86_64-pc-windows-gnu --bin message_forward_info_probe
// Run:   rust/target/x86_64-pc-windows-gnu/release/message_forward_info_probe.exe <script.txt>
//
// Same script language and same stdout bytes as the C++ probe.
//
// Commands:
//   st <ou> <od> <om> <osig-hex|-> <oname-hex|-> <date> <ldlg> <lmsg> <lsender> <lname-hex|-> <ldate> <lout> <psa-hex|-> <imported>
//   p <wire-hex>
//   pv <version> <wire-hex>
//   --check p <wire-hex>
//
// Output (one line per command):
//   st len=<n> bytes=<hex>
//   p ok=<0|1> errpos=<n> left=<n> uid=<i64> odlg=<i64> omid=<i64> osig=<hex|-> oname=<hex|-> date=<i32> ldlg=<i64> lmsg=<i64> lsender=<i64> lname=<hex|-> ldate=<i32> lout=<0|1> psa=<hex|-> imported=<0|1> restore=<hex>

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
#[path = "../telegram_message_id.rs"]
mod telegram_message_id;

#[allow(dead_code)]
#[path = "../telegram_message_origin.rs"]
mod telegram_message_origin;

#[allow(dead_code)]
#[path = "../telegram_last_forwarded_message_info_wire.rs"]
mod telegram_last_forwarded_message_info_wire;

#[allow(dead_code)]
#[path = "../telegram_message_forward_info_wire.rs"]
mod telegram_message_forward_info_wire;

use script_tokens::{split_tokens, trim_line};
use telegram_last_forwarded_message_info_wire::LastForwardedMessageInfoWire;
use telegram_message_forward_info_wire::MessageForwardInfoWire;
use telegram_message_origin::MessageOrigin;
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

fn build_info(tokens: &[&[u8]]) -> MessageForwardInfoWire {
    if tokens.len() != 15 {
        eprintln!("st wants 14 arguments");
        std::process::exit(2);
    }
    MessageForwardInfoWire {
        origin: MessageOrigin {
            sender_user_id: parse_i64(tokens[1]),
            sender_dialog_id: parse_i64(tokens[2]),
            message_id: parse_i64(tokens[3]),
            author_signature: decode_hex(tokens[4]),
            sender_name: decode_hex(tokens[5]),
        },
        date: parse_i32(tokens[6]),
        last_message_info: LastForwardedMessageInfoWire {
            dialog_id: parse_i64(tokens[7]),
            message_id: parse_i64(tokens[8]),
            sender_dialog_id: parse_i64(tokens[9]),
            sender_name: decode_hex(tokens[10]),
            date: parse_i32(tokens[11]),
            is_outgoing: tokens[12] == b"1",
        },
        psa_type: decode_hex(tokens[13]),
        is_imported: tokens[14] == b"1",
    }
}

fn print_parsed(reader: &mut TlReader, version: i32, must_abort: bool) {
    let value = MessageForwardInfoWire::parse_with_version(reader, version);
    reader.fetch_end();
    let error_pos = match reader.error_pos() {
        Some(pos) => pos as i64,
        None => -1,
    };
    if must_abort {
        println!(
            "survived ok={} errpos={} left={}",
            reader.ok() as u8,
            error_pos,
            reader.left_len()
        );
        return;
    }
    let mut writer = TlWriter::new();
    value.store(&mut writer);
    let restore = writer.into_bytes();
    println!(
        "p ok={} errpos={} left={} uid={} odlg={} omid={} osig={} oname={} date={} ldlg={} lmsg={} lsender={} lname={} ldate={} lout={} psa={} imported={} restore={}",
        reader.ok() as u8,
        error_pos,
        reader.left_len(),
        value.origin.sender_user_id,
        value.origin.sender_dialog_id,
        value.origin.message_id,
        hex_or_dash(&value.origin.author_signature),
        hex_or_dash(&value.origin.sender_name),
        value.date,
        value.last_message_info.dialog_id,
        value.last_message_info.message_id,
        value.last_message_info.sender_dialog_id,
        hex_or_dash(&value.last_message_info.sender_name),
        value.last_message_info.date,
        value.last_message_info.is_outgoing as u8,
        hex_or_dash(&value.psa_type),
        value.is_imported as u8,
        hex_bytes(&restore)
    );
}

fn main() {
    std::panic::set_hook(Box::new(|info| {
        eprintln!("{info}");
        std::process::exit(3);
    }));
    let args: Vec<String> = std::env::args().collect();
    if args.len() == 4 && args[1] == "--check" {
        if args[2] != "p" {
            eprintln!("unknown check");
            std::process::exit(2);
        }
        let raw = decode_hex(args[3].as_bytes());
        let mut reader = TlReader::new(&raw);
        print_parsed(&mut reader, telegram_message_origin::CURRENT_VERSION, true);
        return;
    }
    if args.len() != 2 {
        eprintln!("usage: message_forward_info_probe <script.txt> | --check p <wire-hex>");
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
            b"p" | b"pv" => {
                let explicit_version = tokens[0] == b"pv";
                if tokens.len() != if explicit_version { 3 } else { 2 } {
                    eprintln!("p wants a wire; pv wants a version and a wire");
                    std::process::exit(2);
                }
                let raw = decode_hex(tokens[if explicit_version { 2 } else { 1 }]);
                let version = if explicit_version {
                    parse_i32(tokens[1])
                } else {
                    telegram_message_origin::CURRENT_VERSION
                };
                let mut reader = TlReader::new(&raw);
                print_parsed(&mut reader, version, false);
            }
            other => {
                eprintln!("unknown command {}", String::from_utf8_lossy(other));
                std::process::exit(2);
            }
        }
    }
}