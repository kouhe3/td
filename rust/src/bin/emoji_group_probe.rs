// (Unofficial) Rust side of the `emoji_group` lane; the oracle is
// `tools/fixtures/emoji_group_probe.cpp` over the real
// `td/telegram/EmojiGroup.{h,cpp}`.
//
// Build: cargo build --release --target x86_64-pc-windows-gnu --bin emoji_group_probe
// Run:   rust/target/x86_64-pc-windows-gnu/release/emoji_group_probe.exe <script.txt>
//
// Same script language and same stdout bytes as the C++ probe.

#[allow(dead_code)]
#[path = "../script_tokens.rs"]
mod script_tokens;

#[allow(dead_code)]
#[path = "../telegram_emoji_group.rs"]
mod telegram_emoji_group;

use script_tokens::{hex_digit, split_tokens, trim_line};
use telegram_emoji_group::{now, EmojiGroup, EmojiGroupKind, EmojiGroupList};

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

fn parse_emojis(token: &[u8]) -> Vec<Vec<u8>> {
    if token == b"-" {
        return Vec::new();
    }
    script_tokens::split(token, b',').into_iter().map(decode_hex).collect()
}

fn parse_kind(token: &[u8]) -> EmojiGroupKind {
    match token {
        b"group" => EmojiGroupKind::Group,
        b"greeting" => EmojiGroupKind::Greeting,
        b"premium" => EmojiGroupKind::Premium,
        _ => {
            eprintln!("bad group kind");
            std::process::exit(2);
        }
    }
}

fn kind_name(kind: EmojiGroupKind) -> &'static str {
    match kind {
        EmojiGroupKind::Group => "g",
        EmojiGroupKind::Greeting => "gr",
        EmojiGroupKind::Premium => "pr",
    }
}

/// One `<kind>;<title>;<icon>;<emojis>` spec.
fn group_from_spec(spec: &[u8]) -> EmojiGroup {
    let parts = script_tokens::split(spec, b';');
    if parts.len() != 4 {
        eprintln!("group spec needs 4 semicolon parts");
        std::process::exit(2);
    }
    EmojiGroup::from_wire(
        parse_kind(parts[0]),
        decode_hex(parts[1]),
        parse_i64(parts[2]),
        parse_emojis(parts[3]),
    )
}

fn render_emojis(emojis: &[Vec<u8>]) -> String {
    if emojis.is_empty() {
        return "-".to_string();
    }
    emojis.iter().map(|emoji| render_hex(emoji)).collect::<Vec<_>>().join(",")
}

fn print_group(kind: EmojiGroupKind, group: &EmojiGroup) {
    println!(
        "eg kind={} title={} icon={} emojis={} greeting={} premium={}",
        kind_name(kind),
        render_hex(&group.title),
        group.icon_custom_emoji_id,
        render_emojis(&group.emojis),
        group.is_greeting as i32,
        group.is_premium as i32
    );
}

fn print_list(prefix: &str, list: &EmojiGroupList, now: f64) {
    let ids = list.get_icon_custom_emoji_ids();
    let rendered_ids = if ids.is_empty() {
        "-".to_string()
    } else {
        ids.iter().map(|id| id.to_string()).collect::<Vec<_>>().join(",")
    };
    println!(
        "{} lang={} hash={} ids={} expired={} delta_ok={}",
        prefix,
        render_hex(&list.used_language_codes),
        list.hash,
        rendered_ids,
        list.is_expired(now) as i32,
        list.delta_ok(now) as i32
    );
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    if args.len() != 2 {
        eprintln!("usage: emoji_group_probe <script.txt>");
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
            b"eg" => {
                let kind = parse_kind(tokens[1]);
                let group = EmojiGroup::from_wire(
                    kind,
                    decode_hex(tokens[2]),
                    parse_i64(tokens[3]),
                    parse_emojis(tokens[4]),
                );
                print_group(kind, &group);
            }
            b"egl" | b"eglupd" => {
                let groups: Vec<EmojiGroup> =
                    script_tokens::split(tokens[3], b',').into_iter().map(group_from_spec).collect();
                let mut list = EmojiGroupList::new(decode_hex(tokens[1]), parse_i32(tokens[2]), groups, now());
                if tokens[0] == b"eglupd" {
                    list.update_next_reload_time(now());
                }
                print_list(std::str::from_utf8(tokens[0]).unwrap(), &list, now());
            }
            b"eglnull" => {
                let list = EmojiGroupList::default();
                print_list("eglnull", &list, now());
            }
            _ => {
                eprintln!("bad command");
                std::process::exit(2);
            }
        }
    }
}