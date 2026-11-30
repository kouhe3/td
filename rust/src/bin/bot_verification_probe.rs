// (Unofficial) Rust side of the `bot_verification` lane; the oracle is
// `tools/fixtures/bot_verification_probe.cpp` over the real
// `td/telegram/BotVerification.{h,cpp}`.
//
// Build: cargo build --release --target x86_64-pc-windows-gnu --bin bot_verification_probe
// Run:   rust/target/x86_64-pc-windows-gnu/release/bot_verification_probe.exe <script.txt>
//
// Same script language and same stdout bytes as the C++ probe.

#[allow(dead_code)]
#[path = "../script_tokens.rs"]
mod script_tokens;

#[allow(dead_code)]
#[path = "../telegram_dependencies.rs"]
mod telegram_dependencies;

#[allow(dead_code)]
#[path = "../telegram_formatted_text.rs"]
mod telegram_formatted_text;

#[allow(dead_code)]
#[path = "../telegram_bot_verification.rs"]
mod telegram_bot_verification;

use script_tokens::{hex_digit, split_tokens, trim_line};
use telegram_bot_verification::BotVerification;
use telegram_formatted_text::{Entity, EntityType};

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

fn parse_i32(token: &[u8]) -> i32 {
    // strtoll + a narrowing cast, like the C++ probe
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

/// `MessageEntity::Type`'s C++ enum value, which is what the oracle prints.
fn cxx_type(type_: EntityType) -> i32 {
    match type_ {
        EntityType::Bold => 5,
        EntityType::Italic => 6,
        EntityType::Underline => 14,
        EntityType::Strikethrough => 15,
        EntityType::Spoiler => 19,
        EntityType::Code => 7,
    }
}

fn render_entities(entities: &[Entity]) -> String {
    if entities.is_empty() {
        return "-".to_string();
    }
    let mut out = String::new();
    for entity in entities {
        if !out.is_empty() {
            out.push(',');
        }
        out.push_str(&format!(
            "{}:{}:{}",
            cxx_type(entity.type_),
            entity.offset,
            entity.length
        ));
    }
    out
}

fn print_verification(prefix: &str, verification: &BotVerification) {
    println!(
        "{} valid={} print={} bot={} icon={} text={} ents={}",
        prefix,
        verification.is_valid() as i32,
        render_hex(&verification.print_bytes()),
        verification.bot_user_id,
        verification.icon,
        render_hex(&verification.description.text),
        render_entities(&verification.description.entities)
    );
}

/// One four-token spec: `<bot> <icon> <text-hex> <entities>`.
fn verification_from_spec(tokens: &[&[u8]]) -> BotVerification {
    if tokens.len() != 4 {
        eprintln!("spec needs 4 tokens");
        std::process::exit(2);
    }
    BotVerification::from_wire(
        parse_i64(tokens[0]),
        parse_i64(tokens[1]),
        &decode_hex(tokens[2]),
        parse_entities(tokens[3]),
    )
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    if args.len() != 2 {
        eprintln!("usage: bot_verification_probe <script.txt>");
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
            b"bv" => {
                if tokens.len() != 5 {
                    eprintln!("bad bv command");
                    std::process::exit(2);
                }
                let verification = verification_from_spec(&tokens[1..]);
                print_verification("bv", &verification);
            }
            b"bvnull" => {
                let verification = BotVerification::default();
                print_verification("bvnull", &verification);
            }
            b"get" => {
                if tokens.len() != 5 {
                    eprintln!("bad get command");
                    std::process::exit(2);
                }
                let result = BotVerification::get_bot_verification(
                    parse_i64(tokens[1]),
                    parse_i64(tokens[2]),
                    &decode_hex(tokens[3]),
                    parse_entities(tokens[4]),
                );
                match result {
                    None => println!("get null=1"),
                    Some(verification) => print_verification("get", &verification),
                }
            }
            b"eq" => {
                let separator = tokens
                    .iter()
                    .position(|token| *token == b";;")
                    .unwrap_or_else(|| {
                        eprintln!("eq needs a ;; separator");
                        std::process::exit(2);
                    });
                let lhs = verification_from_spec(&tokens[1..separator]);
                let rhs = verification_from_spec(&tokens[separator + 1..]);
                println!("eq eq={}", (lhs == rhs) as i32);
            }
            _ => {
                eprintln!("bad command");
                std::process::exit(2);
            }
        }
    }
}