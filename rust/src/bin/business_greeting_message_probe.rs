// (Unofficial) Rust side of the `business_greeting_message` lane; the oracle is
// `tools/fixtures/business_greeting_message_probe.cpp` over the real
// `td/telegram/BusinessGreetingMessage.{h,cpp}`.
//
// Build: cargo build --release --target x86_64-pc-windows-gnu --bin business_greeting_message_probe
// Run:   rust/target/x86_64-pc-windows-gnu/release/business_greeting_message_probe.exe <script.txt>
//
// Same script language and same stdout bytes as the C++ probe.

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
#[path = "../telegram_business_greeting_message.rs"]
mod telegram_business_greeting_message;

use script_tokens::{split_tokens, trim_line};
use telegram_business_greeting_message::BusinessGreetingMessage;

fn render_hex(data: &[u8]) -> String {
    if data.is_empty() {
        return "-".to_string();
    }
    let mut out = String::with_capacity(data.len() * 2);
    for byte in data {
        out.push_str(&format!("{:02x}", byte));
    }
    out
}

fn parse_i64(token: &[u8]) -> i64 {
    std::str::from_utf8(token)
        .unwrap()
        .parse()
        .unwrap_or_else(|_| {
            eprintln!("bad integer");
            std::process::exit(2);
        })
}

fn parse_i64_csv(token: &[u8]) -> Vec<i64> {
    if token == b"-" {
        return Vec::new();
    }
    token.split(|c| *c == b',').map(parse_i64).collect()
}

fn parse_flags5(token: &[u8]) -> [bool; 5] {
    assert!(token.len() == 5, "expected 5 flags");
    let mut flags = [false; 5];
    for (index, c) in token.iter().enumerate() {
        flags[index] = *c == b'1';
    }
    flags
}

fn make_wire_message(parts: &[&[u8]]) -> BusinessGreetingMessage {
    assert!(parts.len() == 4, "spec needs 4 parts");
    let flags = parse_flags5(parts[2]);
    BusinessGreetingMessage::from_wire(
        parse_i64(parts[0]) as i32,
        &parse_i64_csv(parts[1]),
        flags[0],
        flags[1],
        flags[2],
        flags[3],
        flags[4],
        parse_i64(parts[3]) as i32,
    )
}

fn print_row(prefix: &str, message: &BusinessGreetingMessage) {
    println!(
        "{} valid={} empty={} shortcut={} recips={} days={} print={}",
        prefix,
        message.is_valid() as u8,
        message.is_empty() as u8,
        message.shortcut_id,
        render_hex(message.recipients.render().as_bytes()),
        message.inactivity_days,
        render_hex(message.print().as_bytes())
    );
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    if args.len() != 2 {
        eprintln!("usage: business_greeting_message_probe <script.txt>");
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
                let spec = [tokens[1], tokens[2], tokens[3], tokens[4]];
                let message = make_wire_message(&spec);
                print_row("wire", &message);
            }
            b"td" => {
                let flags = parse_flags5(tokens[3]);
                let message = BusinessGreetingMessage::from_td(
                    parse_i64(tokens[1]) as i32,
                    &parse_i64_csv(tokens[2]),
                    flags[0],
                    flags[1],
                    flags[2],
                    flags[3],
                    flags[4],
                    parse_i64(tokens[4]) as i32,
                );
                print_row("td", &message);
            }
            b"tdnull" => {
                let message = BusinessGreetingMessage::default();
                print_row("tdnull", &message);
            }
            b"eq" => {
                let separator = tokens
                    .iter()
                    .position(|token| *token == b";;")
                    .unwrap_or_else(|| {
                        eprintln!("eq needs a ;; separator");
                        std::process::exit(2);
                    });
                let parse_spec = |spec: &[u8]| {
                    let parts: Vec<&[u8]> = spec.split(|c| *c == b':').collect();
                    make_wire_message(&parts)
                };
                let lhs = parse_spec(tokens[separator - 1]);
                let rhs = parse_spec(tokens[separator + 1]);
                println!(
                    "eq eq={} a={} b={} adays={} bdays={}",
                    (lhs == rhs) as u8,
                    render_hex(lhs.print().as_bytes()),
                    render_hex(rhs.print().as_bytes()),
                    lhs.inactivity_days,
                    rhs.inactivity_days
                );
            }
            _ => {
                eprintln!("bad command");
                std::process::exit(2);
            }
        }
    }
}