// (Unofficial) Rust side of the `group_call_message_limit` lane; the oracle is
// `tools/fixtures/group_call_message_limit_probe.cpp` over the real
// `td/telegram/GroupCallMessageLimit.{h,cpp}`.
//
// Build: cargo build --release --target x86_64-pc-windows-gnu --bin group_call_message_limit_probe
// Run:   rust/target/x86_64-pc-windows-gnu/release/group_call_message_limit_probe.exe <script.txt>
//
// Same script language and same stdout bytes as the C++ probe; `--check <case>`
// exists only so the harness can compare "did the process abort".

use std::io::Write;

#[allow(dead_code)]
#[path = "../script_tokens.rs"]
mod script_tokens;

#[allow(dead_code)]
#[path = "../telegram_json_value.rs"]
mod telegram_json_value;

#[allow(dead_code)]
#[path = "../telegram_group_call_message_limit.rs"]
mod telegram_group_call_message_limit;

use script_tokens::{split_tokens, trim_line};
use telegram_group_call_message_limit::{
    GroupCallMessageLimit, GroupCallMessageLimits, WireValue,
};
use telegram_json_value::JsonValue;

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

fn parse_f64(bytes: &[u8]) -> f64 {
    std::str::from_utf8(bytes).unwrap().parse().unwrap()
}

fn parse_atom(spec: &[u8]) -> WireValue {
    match spec {
        b"null" => WireValue::atom(JsonValue::Null),
        b"true" => WireValue::atom(JsonValue::Bool(true)),
        b"false" => WireValue::atom(JsonValue::Bool(false)),
        b"number" => WireValue::atom(JsonValue::Number(0.0)),
        b"string" => WireValue::atom(JsonValue::Str(Vec::new())),
        b"array" => WireValue::array(Vec::new()),
        b"object" => WireValue::object(Vec::new()),
        _ => {
            if spec.len() < 2 || spec[1] != b':' {
                eprintln!("bad value spec");
                std::process::exit(2);
            }
            let payload = &spec[2..];
            match spec[0] {
                b'n' => WireValue::atom(JsonValue::Number(parse_f64(payload))),
                b's' => WireValue::atom(JsonValue::Str(payload.to_vec())),
                b'b' => WireValue::atom(JsonValue::Bool(payload != b"0")),
                b'z' => WireValue::atom(JsonValue::Null),
                b'o' => WireValue::object(Vec::new()),
                b'a' => WireValue::array(Vec::new()),
                _ => {
                    eprintln!("bad value spec");
                    std::process::exit(2);
                }
            }
        }
    }
}

fn parse_member(token: &[u8]) -> (Vec<u8>, JsonValue) {
    let colon = token.iter().position(|c| *c == b':');
    let colon = match colon {
        Some(index) if index > 0 => index,
        _ => {
            eprintln!("bad member token");
            std::process::exit(2);
        }
    };
    let value = match parse_atom(&token[colon + 1..]) {
        WireValue::Atom(value) => value,
        _ => {
            eprintln!("bad member value");
            std::process::exit(2);
        }
    };
    (token[..colon].to_vec(), value)
}

fn parse_object(fields: &[&[u8]]) -> WireValue {
    WireValue::object(fields.iter().map(|token| parse_member(token)).collect())
}

/// `-` null, `!` bool, `?` number, `#` string, `{}` empty object, else an
/// object of `+`-joined `key:spec` fields.
fn parse_element(spec: &[u8]) -> WireValue {
    match spec {
        b"-" => WireValue::atom(JsonValue::Null),
        b"!" => WireValue::atom(JsonValue::Bool(true)),
        b"?" => WireValue::atom(JsonValue::Number(0.0)),
        b"#" => WireValue::atom(JsonValue::Str(Vec::new())),
        b"{}" => WireValue::object(Vec::new()),
        _ => {
            let fields: Vec<&[u8]> = spec.split(|c| *c == b'+').collect();
            parse_object(&fields)
        }
    }
}

fn print_limit(prefix: &str, limit: &GroupCallMessageLimit) {
    let (object_id, min, pin, text, emoji, c1, c2, cb) = limit.level_object();
    println!(
        "{} valid={} obj={} min={} pin={} text={} emoji={} c1={} c2={} cb={}",
        prefix,
        limit.is_valid() as u8,
        object_id,
        min,
        pin,
        text,
        emoji,
        c1,
        c2,
        cb
    );
}

fn print_limits(limits: &GroupCallMessageLimits) {
    let (object_id, levels) = limits.update_object();
    println!("limits obj={} n={}", object_id, levels.len());
    for (index, level) in levels.iter().enumerate() {
        let (_, min, pin, text, emoji, c1, c2, cb) = level;
        println!(
            "lvl i={} min={} pin={} text={} emoji={} c1={} c2={} cb={}",
            index, min, pin, text, emoji, c1, c2, cb
        );
    }
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    if args.len() == 3 && args[1] == "--check" {
        match args[2].as_str() {
            "null_limit" => {
                print!("before=null\n");
                let _ = std::io::stdout().flush();
                std::process::abort();
            }
            "lvl_negative" => {
                print!("before=basic\n");
                let _ = std::io::stdout().flush();
                let _ = GroupCallMessageLimits::basic().get_level(-1);
                unreachable!();
            }
            "lvl_empty" => {
                print!("before=empty\n");
                let _ = std::io::stdout().flush();
                let _ = GroupCallMessageLimits::default().get_level(0);
                unreachable!();
            }
            "lvl_null" => {
                print!("before=null\n");
                let _ = std::io::stdout().flush();
                let limits =
                    GroupCallMessageLimits::from_wire(&WireValue::atom(JsonValue::Null));
                let _ = limits.get_level(0);
                unreachable!();
            }
            _ => {
                eprintln!("unknown check case");
                std::process::exit(2);
            }
        }
    }

    if args.len() != 2 {
        eprintln!("usage: group_call_message_limit_probe <script.txt>");
        std::process::exit(2);
    }

    let script = std::fs::read(&args[1]).expect("cannot read script");
    let mut current_limits = GroupCallMessageLimits::default();
    for raw_line in script.split(|c| *c == b'\n') {
        let line = trim_line(raw_line);
        if line.is_empty() || line[0] == b'#' {
            continue;
        }
        let tokens = split_tokens(line);
        match tokens[0] {
            b"lim" => {
                let atom = tokens.len() == 2 && !tokens[1].contains(&b':');
                let limit = if atom {
                    let value = parse_atom(tokens[1]);
                    GroupCallMessageLimit::from_wire(&value)
                } else {
                    let fields: Vec<&[u8]> = tokens[1..].to_vec();
                    GroupCallMessageLimit::from_wire(&parse_object(&fields))
                };
                print_limit("lim", &limit);
            }
            b"basic" => print_limit("basic", &GroupCallMessageLimit::basic()),
            b"cmp" => {
                let separator = tokens.iter().position(|token| *token == b";;");
                let separator = match separator {
                    Some(index) => index,
                    None => {
                        eprintln!("cmp needs a ;; separator");
                        std::process::exit(2);
                    }
                };
                let lhs = GroupCallMessageLimit::from_wire(&parse_object(&tokens[1..separator]));
                let rhs = GroupCallMessageLimit::from_wire(&parse_object(&tokens[separator + 1..]));
                println!(
                    "cmp eq={} lt={} gt={}",
                    (lhs == rhs) as u8,
                    lhs.less(&rhs) as u8,
                    rhs.less(&lhs) as u8
                );
            }
            b"limits" => {
                let atom = tokens.len() == 2
                    && !tokens[1].contains(&b':')
                    && !tokens[1].contains(&b',')
                    && !tokens[1].contains(&b'+');
                current_limits = if atom {
                    GroupCallMessageLimits::from_wire(&parse_atom(tokens[1]))
                } else {
                    let items: Vec<WireValue> = tokens[1]
                        .split(|c| *c == b',')
                        .map(parse_element)
                        .collect();
                    GroupCallMessageLimits::from_wire(&WireValue::array(items))
                };
                print_limits(&current_limits);
            }
            b"lvl" => {
                let star_count = parse_i64(tokens[1]);
                println!(
                    "lvl n={} value={}",
                    star_count,
                    current_limits.get_level(star_count)
                );
            }
            b"lvln" => {
                let star_count = parse_i64(tokens[1]);
                let value = current_limits.get_level(star_count);
                println!("lvln n={} value={}", star_count, value);
            }
            _ => {
                eprintln!("bad command");
                std::process::exit(2);
            }
        }
    }
}