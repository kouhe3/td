// (Unofficial) Rust side of the `business_bot_rights` lane; the oracle is
// `tools/fixtures/business_bot_rights_probe.cpp` over the real
// `td/telegram/BusinessBotRights.{h,cpp}`.
//
// Build: cargo build --release --target x86_64-pc-windows-gnu --bin business_bot_rights_probe
// Run:   rust/target/x86_64-pc-windows-gnu/release/business_bot_rights_probe.exe <script.txt>
//
// Same script language and same stdout bytes as the C++ probe.

#[allow(dead_code)]
#[path = "../script_tokens.rs"]
mod script_tokens;

#[allow(dead_code)]
#[path = "../telegram_business_bot_rights.rs"]
mod telegram_business_bot_rights;

#[allow(dead_code)]
#[path = "../tl_binary.rs"]
mod tl_binary;

use script_tokens::{split_tokens, trim_line};
use telegram_business_bot_rights::BusinessBotRights;
use tl_binary::{TlReader, TlWriter};

/// `BusinessBotRights::store` (`BusinessBotRights.hpp:15-40`): one `uint32`,
/// bit `i` = the `i`-th flag in declaration order. Nothing else follows.
fn store(rights: &BusinessBotRights, writer: &mut TlWriter) {
    let mut word: u32 = 0;
    for (index, flag) in rights.flags.iter().enumerate() {
        if *flag {
            word |= 1 << index;
        }
    }
    writer.store_uint(word);
}

/// `BusinessBotRights::parse`: the same `uint32`, then `END_PARSE_FLAGS`
/// rejects every bit above the 14th — after the flags were already copied.
fn parse(reader: &mut TlReader) -> BusinessBotRights {
    let word = reader.fetch_uint();
    let mut flags = [false; 14];
    for (index, flag) in flags.iter_mut().enumerate() {
        *flag = (word >> index) & 1 != 0;
    }
    if word & !((1u32 << 14) - 1) != 0 {
        reader.set_error();
    }
    BusinessBotRights::from_wire(flags)
}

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
    let mut value: i64 = 0;
    let mut negative = false;
    let mut digits = token;
    if digits.first() == Some(&b'-') {
        negative = true;
        digits = &digits[1..];
    }
    assert!(!digits.is_empty(), "bad integer");
    for c in digits {
        assert!(c.is_ascii_digit(), "bad integer");
        value = value * 10 + i64::from(c - b'0');
    }
    if negative {
        -value
    } else {
        value
    }
}

fn parse_flags(token: &[u8]) -> [bool; 14] {
    assert!(token.len() == 14, "expected 14 flags");
    let mut flags = [false; 14];
    for (index, c) in token.iter().enumerate() {
        assert!(*c == b'0' || *c == b'1', "bad flag");
        flags[index] = *c == b'1';
    }
    flags
}

fn render_flags(flags: &[bool; 14]) -> String {
    flags
        .iter()
        .map(|flag| if *flag { '1' } else { '0' })
        .collect()
}

fn print_row(prefix: &str, flags: &[bool; 14], rights: &BusinessBotRights) {
    let (td_id, td_flags) = rights.td_object();
    let (input_id, input_flags_value, input_bools) = rights.input_object();
    println!(
        "{} flags={} print={} td={} tdflags={} in={} inflags={} inbools={}",
        prefix,
        render_flags(flags),
        rights.print(),
        td_id,
        render_flags(&td_flags),
        input_id,
        input_flags_value,
        render_flags(&input_bools)
    );
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    if args.len() != 2 {
        eprintln!("usage: business_bot_rights_probe <script.txt>");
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
            b"wire" => {
                let flags = parse_flags(tokens[1]);
                let rights = BusinessBotRights::from_wire(flags);
                print_row("wire", &flags, &rights);
            }
            b"wireflags" => {
                let _flags_value = parse_i64(tokens[1]) as i32;
                let flags = parse_flags(tokens[2]);
                let rights = BusinessBotRights::from_wire(flags);
                print_row("wireflags", &flags, &rights);
            }
            b"tdc" => {
                let flags = parse_flags(tokens[1]);
                let rights = BusinessBotRights::from_td(flags);
                print_row("tdc", &flags, &rights);
            }
            b"legacy" => {
                let can_reply = tokens[1] == b"1";
                let mut flags = [false; 14];
                flags[0] = can_reply;
                let rights = BusinessBotRights::legacy(can_reply);
                print_row("legacy", &flags, &rights);
            }
            b"wirenull" => {
                let flags = [false; 14];
                let rights = BusinessBotRights::from_wire(flags);
                print_row("wirenull", &flags, &rights);
            }
            b"tdnull" => {
                let flags = [false; 14];
                let rights = BusinessBotRights::from_td(flags);
                print_row("tdnull", &flags, &rights);
            }
            b"eq" => {
                let separator = tokens
                    .iter()
                    .position(|token| *token == b";;")
                    .unwrap_or_else(|| {
                        eprintln!("eq needs a ;; separator");
                        std::process::exit(2);
                    });
                let lhs_flags = parse_flags(tokens[separator - 1]);
                let rhs_flags = parse_flags(tokens[separator + 1]);
                let lhs = BusinessBotRights::from_wire(lhs_flags);
                let rhs = BusinessBotRights::from_wire(rhs_flags);
                println!(
                    "eq eq={} a={} b={}",
                    (lhs == rhs) as u8,
                    render_flags(&lhs_flags),
                    render_flags(&rhs_flags)
                );
            }
            b"st" => {
                let flags = parse_flags(tokens[1]);
                let rights = BusinessBotRights::from_wire(flags);
                let mut writer = TlWriter::new();
                store(&rights, &mut writer);
                let bytes = writer.into_bytes();
                println!("st flags={} len={} bytes={}", render_flags(&flags), bytes.len(), hex_bytes(&bytes));
            }
            b"p" => {
                let raw = decode_hex(tokens[1]);
                let mut reader = TlReader::new(&raw);
                let rights = parse(&mut reader);
                reader.fetch_end();
                let mut writer = TlWriter::new();
                store(&rights, &mut writer);
                let restore = writer.into_bytes();
                let error_pos = match reader.error_pos() {
                    Some(pos) => pos as i64,
                    None => -1,
                };
                println!(
                    "p ok={} errpos={} left={} flags={} restore={}",
                    reader.ok() as u8,
                    error_pos,
                    reader.left_len(),
                    rights.flags_string(),
                    hex_bytes(&restore)
                );
            }
            _ => {
                eprintln!("bad command");
                std::process::exit(2);
            }
        }
    }
}