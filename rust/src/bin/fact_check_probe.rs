// (Unofficial) Rust side of the `fact_check` lane; the oracle is
// `tools/fixtures/fact_check_probe.cpp` over the real
// `td/telegram/FactCheck.{h,cpp}`.
//
// Build: cargo build --release --target x86_64-pc-windows-gnu --bin fact_check_probe
// Run:   rust/target/x86_64-pc-windows-gnu/release/fact_check_probe.exe <script.txt>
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
#[path = "../tl_binary.rs"]
mod tl_binary;

#[allow(dead_code)]
#[path = "../telegram_fact_check.rs"]
mod telegram_fact_check;

use script_tokens::{hex_digit, split_tokens, trim_line};
use telegram_fact_check::FactCheck;
use telegram_formatted_text::{Entity, EntityType};
use tl_binary::{TlReader, TlWriter};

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

fn parse_bool(token: &[u8]) -> bool {
    match token {
        b"0" => false,
        b"1" => true,
        _ => {
            eprintln!("expected 0 or 1");
            std::process::exit(2);
        }
    }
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
            entity.type_.wire_value(),
            entity.offset,
            entity.length
        ));
    }
    out
}

fn print_fact_check(prefix: &str, fact_check: &FactCheck) {
    let mut line = format!(
        "{} null=0 empty={} need={} hash={} country={} text={} ents={}",
        prefix,
        fact_check.is_empty() as i32,
        fact_check.need_check as i32,
        fact_check.hash,
        render_hex(&fact_check.country_code),
        render_hex(&fact_check.text.text),
        render_entities(&fact_check.text.entities)
    );
    match fact_check.get_fact_check_object() {
        None => line.push_str(" obj=null"),
        Some(object) => line.push_str(&format!(
            " obj={} ocountry={} otext={} oent={}",
            object.get_id(),
            render_hex(&object.country_code),
            render_hex(&object.text.text),
            object.text.entities.len()
        )),
    }
    println!("{}", line);
}

/// One five-token spec: `<hash> <need_check> <country-hex> <text-hex> <entities>`.
fn fact_check_from_spec(tokens: &[&[u8]]) -> FactCheck {
    if tokens.len() != 5 {
        eprintln!("spec needs 5 tokens");
        std::process::exit(2);
    }
    FactCheck::make(
        parse_i64(tokens[0]),
        parse_bool(tokens[1]),
        decode_hex(tokens[2]),
        &decode_hex(tokens[3]),
        parse_entities(tokens[4]),
    )
}

/// `st`: `FactCheck::store` bytes, plus the `TlStorerCalcLength` count.
fn store_line(fact_check: &FactCheck) -> String {
    let mut writer = TlWriter::new();
    fact_check.store(&mut writer);
    format!("st len={} bytes={}", writer.len(), render_hex(&writer.into_bytes()))
}

/// `p`: `FactCheck::parse` from a hand-written wire, then `fetch_end`.
fn parse_line(wire: &[u8]) -> String {
    let mut reader = TlReader::new(wire);
    let mut fact_check = FactCheck::default();
    fact_check.parse(&mut reader);
    reader.fetch_end();
    let error_pos = match reader.error_pos() {
        Some(pos) => pos as i64,
        None => -1,
    };
    format!(
        "p ok={} errpos={} left={} need={} hash={} country={} text={} ents={}",
        reader.ok() as i32,
        error_pos,
        reader.left_len(),
        fact_check.need_check as i32,
        fact_check.hash,
        render_hex(&fact_check.country_code),
        render_hex(&fact_check.text.text),
        render_entities(&fact_check.text.entities)
    )
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    if args.len() != 2 {
        eprintln!("usage: fact_check_probe <script.txt>");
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
            b"get" => {
                if tokens.len() != 7 {
                    eprintln!("bad get command");
                    std::process::exit(2);
                }
                let fact_check = FactCheck::from_wire(
                    parse_bool(tokens[1]),
                    parse_i64(tokens[2]),
                    parse_bool(tokens[3]),
                    decode_hex(tokens[4]),
                    &decode_hex(tokens[5]),
                    parse_entities(tokens[6]),
                );
                match fact_check {
                    None => println!("get null=1"),
                    Some(fact_check) => print_fact_check("get", &fact_check),
                }
            }
            b"getnull" => {
                if tokens.len() != 2 {
                    eprintln!("bad getnull command");
                    std::process::exit(2);
                }
                // the C++ side passes a null pointer; the only observable is
                // that the factory yields nothing, for either `is_bot` value
                let fact_check = FactCheck::from_wire(parse_bool(tokens[1]), 0, false, Vec::new(), &[], Vec::new());
                println!("getnull null={}", (fact_check.is_none()) as i32);
            }
            b"mk" => {
                let fact_check = fact_check_from_spec(&tokens[1..]);
                print_fact_check("mk", &fact_check);
            }
            b"upd" => {
                let separator = tokens
                    .iter()
                    .position(|token| *token == b";;")
                    .unwrap_or_else(|| {
                        eprintln!("needs a ;; separator");
                        std::process::exit(2);
                    });
                let mut lhs = fact_check_from_spec(&tokens[1..separator]);
                let rhs = fact_check_from_spec(&tokens[separator + 1..]);
                lhs.update_from(&rhs);
                println!(
                    "upd need={} hash={} country={} text={} ents={}",
                    lhs.need_check as i32,
                    lhs.hash,
                    render_hex(&lhs.country_code),
                    render_hex(&lhs.text.text),
                    render_entities(&lhs.text.entities)
                );
            }
            b"eq" => {
                let separator = tokens
                    .iter()
                    .position(|token| *token == b";;")
                    .unwrap_or_else(|| {
                        eprintln!("needs a ;; separator");
                        std::process::exit(2);
                    });
                let lhs = fact_check_from_spec(&tokens[1..separator]);
                let rhs = fact_check_from_spec(&tokens[separator + 1..]);
                println!("eq eq={}", (lhs == rhs) as i32);
            }
            b"st" => {
                let fact_check = fact_check_from_spec(&tokens[1..]);
                println!("{}", store_line(&fact_check));
            }
            b"p" => {
                if tokens.len() != 2 {
                    eprintln!("bad p command");
                    std::process::exit(2);
                }
                println!("{}", parse_line(&decode_hex(tokens[1])));
            }
            _ => {
                eprintln!("bad command");
                std::process::exit(2);
            }
        }
    }
}