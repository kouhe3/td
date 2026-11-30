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

use script_tokens::{split_tokens, trim_line};
use telegram_business_bot_rights::BusinessBotRights;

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
            _ => {
                eprintln!("bad command");
                std::process::exit(2);
            }
        }
    }
}