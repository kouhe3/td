// (Unofficial) Rust side of the `dependencies` lane; the oracle is
// `tools/fixtures/dependencies_probe.cpp` over the four real
// `add_dependencies` implementations.
//
// Build: cargo build --release --target x86_64-pc-windows-gnu --bin dependencies_probe
// Run:   rust/target/x86_64-pc-windows-gnu/release/dependencies_probe.exe <script.txt>
//
// Same script language and same stdout bytes as the C++ probe: the ids are
// printed **sorted**, because the C++ container is a `FlatHashSet`.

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
#[path = "../telegram_formatted_text.rs"]
mod telegram_formatted_text;

#[allow(dead_code)]
#[path = "../telegram_fact_check.rs"]
mod telegram_fact_check;

#[allow(dead_code)]
#[path = "../telegram_bot_verification.rs"]
mod telegram_bot_verification;

#[allow(dead_code)]
#[path = "../tl_binary.rs"]
mod tl_binary;

#[allow(dead_code)]
#[path = "../telegram_chat_theme.rs"]
mod telegram_chat_theme;

#[allow(dead_code)]
#[path = "../telegram_business_recipients.rs"]
mod telegram_business_recipients;

use script_tokens::{hex_digit, split_tokens, trim_line};
use telegram_bot_verification::BotVerification;
use telegram_business_recipients::BusinessRecipients;
use telegram_chat_theme::ChatTheme;
use telegram_dependencies::Dependencies;
use telegram_fact_check::FactCheck;
use telegram_formatted_text::{Entity, EntityType};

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

fn parse_i32(token: &[u8]) -> i32 {
    std::str::from_utf8(token).unwrap().parse::<i64>().unwrap() as i32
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

fn make_entity(spec: &[u8]) -> Entity {
    let parts = script_tokens::split(spec, b':');
    if parts.len() != 3 {
        eprintln!("bad entity spec");
        std::process::exit(2);
    }
    let type_ = match parts[0] {
        b"bold" => EntityType::Bold,
        b"italic" => EntityType::Italic,
        b"underline" => EntityType::Underline,
        b"strikethrough" => EntityType::Strikethrough,
        b"spoiler" => EntityType::Spoiler,
        b"code" => EntityType::Code,
        _ => {
            eprintln!("bad entity kind");
            std::process::exit(2);
        }
    };
    Entity { type_, offset: parse_i32(parts[1]), length: parse_i32(parts[2]) }
}

fn parse_entities(token: &[u8]) -> Vec<Entity> {
    if token == b"-" {
        return Vec::new();
    }
    if token.last() == Some(&b',') {
        eprintln!("bad entity spec");
        std::process::exit(2);
    }
    script_tokens::split(token, b',').into_iter().map(make_entity).collect()
}

fn parse_id_csv(token: &[u8]) -> Vec<i64> {
    if token == b"-" {
        return Vec::new();
    }
    script_tokens::split(token, b',').into_iter().map(parse_i64).collect()
}

fn print_dependencies(prefix: &str, dependencies: &Dependencies) {
    let ids = dependencies.sorted_user_ids();
    let rendered = if ids.is_empty() {
        "-".to_string()
    } else {
        ids.iter().map(|id| id.to_string()).collect::<Vec<_>>().join(",")
    };
    println!("{} users={}", prefix, rendered);
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    if args.len() != 2 {
        eprintln!("usage: dependencies_probe <script.txt>");
        std::process::exit(2);
    }

    let script = std::fs::read(&args[1]).expect("cannot read script");
    for raw_line in script.split(|c| *c == b'\n') {
        let line = trim_line(raw_line);
        if line.is_empty() || line[0] == b'#' {
            continue;
        }
        let tokens = split_tokens(line);
        let mut dependencies = Dependencies::default();
        match tokens[0] {
            b"fc" => {
                // The factory rejects a zero hash; the dependency walk only
                // reads the text, so a fixed hash keeps it reachable.
                let fact_check =
                    FactCheck::make(1, false, Vec::new(), &decode_hex(tokens[3]), parse_entities(tokens[4]));
                fact_check.add_dependencies(&mut dependencies);
                print_dependencies("fc", &dependencies);
            }
            b"bv" => {
                let verification = BotVerification::from_wire(
                    parse_i64(tokens[1]),
                    parse_i64(tokens[2]),
                    &decode_hex(tokens[3]),
                    parse_entities(tokens[4]),
                );
                verification.add_dependencies(&mut dependencies);
                print_dependencies("bv", &dependencies);
            }
            b"ct" => {
                let theme = if tokens[1] == b"def" {
                    ChatTheme::default()
                } else {
                    ChatTheme::emoji(decode_hex(tokens[1]))
                };
                theme.add_dependencies(&mut dependencies);
                print_dependencies("ct", &dependencies);
            }
            b"br" => {
                let recipients = BusinessRecipients::from_bot(
                    &parse_id_csv(tokens[1]),
                    &parse_id_csv(tokens[2]),
                    false,
                    false,
                    false,
                    false,
                    false,
                );
                recipients.add_dependencies(&mut dependencies);
                print_dependencies("br", &dependencies);
            }
            _ => {
                eprintln!("bad command");
                std::process::exit(2);
            }
        }
    }
}