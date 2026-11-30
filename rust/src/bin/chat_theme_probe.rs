// (Unofficial) Rust side of the `chat_theme` lane; the oracle is
// `tools/fixtures/chat_theme_probe.cpp` over the real
// `td/telegram/ChatTheme.{h,cpp}`.
//
// Build: cargo build --release --target x86_64-pc-windows-gnu --bin chat_theme_probe
// Run:   rust/target/x86_64-pc-windows-gnu/release/chat_theme_probe.exe <script.txt>
//
// Same script language and same stdout bytes as the C++ probe.

#[allow(dead_code)]
#[path = "../script_tokens.rs"]
mod script_tokens;

#[allow(dead_code)]
#[path = "../telegram_dependencies.rs"]
mod telegram_dependencies;

#[allow(dead_code)]
#[path = "../telegram_chat_theme.rs"]
mod telegram_chat_theme;

use script_tokens::{hex_digit, split_tokens, trim_line};
use telegram_chat_theme::ChatTheme;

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

fn decode_hex(token: &[u8]) -> Vec<u8> {
    if token == b"-" {
        return Vec::new();
    }
    if token.len() % 2 != 0 {
        eprintln!("odd-length hex token");
        std::process::exit(2);
    }
    let mut result = Vec::with_capacity(token.len() / 2);
    for pair in token.chunks(2) {
        let hi = match hex_digit(pair[0]) {
            Some(value) => value,
            None => {
                eprintln!("bad hex digit");
                std::process::exit(2);
            }
        };
        let lo = match hex_digit(pair[1]) {
            Some(value) => value,
            None => {
                eprintln!("bad hex digit");
                std::process::exit(2);
            }
        };
        result.push((hi << 4) | lo);
    }
    result
}

/// `def` is the default object; anything else is a hex payload.
fn make_theme(token: &[u8]) -> ChatTheme {
    if token == b"def" {
        return ChatTheme::default();
    }
    ChatTheme::emoji(decode_hex(token))
}

fn print_theme(prefix: &str, theme: &ChatTheme) {
    let mut line = format!(
        "{} default={} gift={} print={}",
        prefix,
        theme.is_default() as i32,
        theme.is_gift() as i32,
        render_hex(&theme.print_bytes())
    );
    match theme.get_chat_theme_object() {
        None => line.push_str(" obj=null"),
        Some(object) => line.push_str(&format!(" obj={} oname={}", object.get_id(), render_hex(&object.name))),
    }
    println!("{}", line);
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    if args.len() != 2 {
        eprintln!("usage: chat_theme_probe <script.txt>");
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
            b"ct" => {
                if tokens.len() != 2 {
                    eprintln!("bad ct command");
                    std::process::exit(2);
                }
                print_theme("ct", &make_theme(tokens[1]));
            }
            b"ctdef" => {
                print_theme("ctdef", &ChatTheme::default());
            }
            b"eq" => {
                let separator = tokens
                    .iter()
                    .position(|token| *token == b";;")
                    .unwrap_or_else(|| {
                        eprintln!("eq needs a ;; separator");
                        std::process::exit(2);
                    });
                let lhs = make_theme(tokens[separator - 1]);
                let rhs = make_theme(tokens[separator + 1]);
                println!("eq eq={}", (lhs == rhs) as i32);
            }
            _ => {
                eprintln!("bad command");
                std::process::exit(2);
            }
        }
    }
}