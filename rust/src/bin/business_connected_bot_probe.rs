// (Unofficial) Rust side of the `business_connected_bot` lane; the oracle is
// `tools/fixtures/business_connected_bot_probe.cpp` over the real
// `td/telegram/BusinessConnectedBot.{h,cpp}`.
//
// Build: cargo build --release --target x86_64-pc-windows-gnu --bin business_connected_bot_probe
// Run:   rust/target/x86_64-pc-windows-gnu/release/business_connected_bot_probe.exe <script.txt>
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
#[path = "../telegram_business_bot_rights.rs"]
mod telegram_business_bot_rights;

#[allow(dead_code)]
#[path = "../telegram_business_connected_bot.rs"]
mod telegram_business_connected_bot;

use std::io::Write;

use script_tokens::{split_tokens, trim_line};
use telegram_business_connected_bot::BusinessConnectedBot;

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

fn hex_digit(c: u8) -> u8 {
    match c {
        b'0'..=b'9' => c - b'0',
        b'a'..=b'f' => c - b'a' + 10,
        b'A'..=b'F' => c - b'A' + 10,
        _ => {
            eprintln!("bad hex");
            std::process::exit(2);
        }
    }
}

fn parse_hex(token: &[u8]) -> Vec<u8> {
    if token == b"-" || token.is_empty() {
        return Vec::new();
    }
    assert!(token.len() % 2 == 0, "odd hex");
    let mut out = Vec::with_capacity(token.len() / 2);
    for pair in token.chunks(2) {
        out.push((hex_digit(pair[0]) << 4) | hex_digit(pair[1]));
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

fn parse_flags14(token: &[u8]) -> [bool; 14] {
    assert!(token.len() == 14, "expected 14 flags");
    let mut flags = [false; 14];
    for (index, c) in token.iter().enumerate() {
        flags[index] = *c == b'1';
    }
    flags
}

fn print_row(prefix: &str, bot: &BusinessConnectedBot) {
    println!(
        "{} valid={} user={} recips={} rights={} device={} location={} date={} print={}",
        prefix,
        bot.is_valid() as u8,
        bot.user_id,
        render_hex(bot.recipients.render().as_bytes()),
        render_hex(bot.rights.print().as_bytes()),
        render_hex(&bot.device),
        render_hex(&bot.location),
        bot.date,
        render_hex(bot.print().as_bytes())
    );
}

fn make_wire_bot(parts: &[&[u8]]) -> BusinessConnectedBot {
    assert!(parts.len() == 8, "spec needs 8 parts");
    let flags = parse_flags5(parts[3]);
    BusinessConnectedBot::from_wire(
        parse_i64(parts[0]),
        &parse_i64_csv(parts[1]),
        &parse_i64_csv(parts[2]),
        flags[0],
        flags[1],
        flags[2],
        flags[3],
        flags[4],
        parse_flags14(parts[4]),
        parse_hex(parts[5]),
        parse_hex(parts[6]),
        parse_i64(parts[7]) as i32,
    )
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    if args.len() == 3 && args[1] == "--check" {
        match args[2].as_str() {
            "wirenull" => {
                print!("before=wirenull\n");
                let _ = std::io::stdout().flush();
                std::process::abort();
            }
            _ => {
                eprintln!("unknown check case");
                std::process::exit(2);
            }
        }
    }
    if args.len() != 2 {
        eprintln!("usage: business_connected_bot_probe <script.txt>");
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
                let spec = [
                    tokens[1], tokens[2], tokens[3], tokens[4], tokens[5], tokens[6], tokens[7], tokens[8],
                ];
                let bot = make_wire_bot(&spec);
                print_row("wire", &bot);
            }
            b"td" => {
                let flags = parse_flags5(tokens[4]);
                let bot = BusinessConnectedBot::from_td(
                    parse_i64(tokens[1]),
                    &parse_i64_csv(tokens[2]),
                    &parse_i64_csv(tokens[3]),
                    flags[0],
                    flags[1],
                    flags[2],
                    flags[3],
                    flags[4],
                    parse_flags14(tokens[5]),
                );
                print_row("td", &bot);
            }
            b"tdnull" => {
                let bot = BusinessConnectedBot::default();
                print_row("tdnull", &bot);
            }
            b"def" => {
                let bot = BusinessConnectedBot::default();
                print_row("def", &bot);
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
                    make_wire_bot(&parts)
                };
                let lhs = parse_spec(tokens[separator - 1]);
                let rhs = parse_spec(tokens[separator + 1]);
                println!(
                    "eq eq={} a={} b={} adate={} bdate={} adevice={} bdevice={} aloc={} bloc={}",
                    (lhs == rhs) as u8,
                    render_hex(lhs.print().as_bytes()),
                    render_hex(rhs.print().as_bytes()),
                    lhs.date,
                    rhs.date,
                    render_hex(&lhs.device),
                    render_hex(&rhs.device),
                    render_hex(&lhs.location),
                    render_hex(&rhs.location)
                );
            }
            _ => {
                eprintln!("bad command");
                std::process::exit(2);
            }
        }
    }
}