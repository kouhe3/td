// (Unofficial) Rust side of the `story_interaction_info` lane; the oracle is
// `tools/fixtures/story_interaction_info_probe.cpp` over the real
// `td/telegram/StoryInteractionInfo.hpp` `store`/`parse` templates.
//
// Build: cargo build --release --target x86_64-pc-windows-gnu --bin story_interaction_info_probe
// Run:   rust/target/x86_64-pc-windows-gnu/release/story_interaction_info_probe.exe <script.txt>
//        story_interaction_info_probe --check store_empty_reaction | --check parse_empty_reaction
//
// Same script language and same stdout bytes as the C++ probe.
//
// Commands:
//   st <view_count> <recent-ids csv|-> <reaction_count> <has_viewers 0|1> <forward_count> <pairs csv|emojihex:count|->
//   p <wire-hex>              parse with 64-bit user ids (the oracle's Next - 1)
//   pv <version> <wire-hex>   parse with the version's UserId branch (>= 32 is 64-bit)
//
// Output (one line per command):
//   st len=<n> bytes=<hex>
//   p ok=<0|1> errpos=<n> left=<n> view=<int32> ids=<csv|-> reaction=<int32> viewers=<0|1> forward=<int32> pairs=<emojihex:count,...|-> restore=<hex>

#[allow(dead_code)]
#[path = "../script_tokens.rs"]
mod script_tokens;

#[allow(dead_code)]
#[path = "../tl_binary.rs"]
mod tl_binary;

#[allow(dead_code)]
#[path = "../telegram_story_interaction_info_wire.rs"]
mod telegram_story_interaction_info_wire;

use script_tokens::{split_tokens, trim_line};
use telegram_story_interaction_info_wire::StoryInteractionInfoWire;
use tl_binary::{TlReader, TlWriter};

/// `Version::Support64BitIds` (`Version.h:49`).
const SUPPORT_64_BIT_IDS: i32 = 32;

fn hex_bytes(bytes: &[u8]) -> String {
    const DIGITS: &[u8; 16] = b"0123456789abcdef";
    let mut out = String::with_capacity(bytes.len() * 2);
    for byte in bytes {
        out.push(DIGITS[(byte >> 4) as usize] as char);
        out.push(DIGITS[(byte & 15) as usize] as char);
    }
    out
}

fn hex_or_dash(bytes: &[u8]) -> String {
    if bytes.is_empty() {
        String::from("-")
    } else {
        hex_bytes(bytes)
    }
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
    std::str::from_utf8(token)
        .unwrap_or_else(|_| panic!("bad integer token"))
        .parse()
        .unwrap_or_else(|_| panic!("bad integer token"))
}

fn parse_i32(token: &[u8]) -> i32 {
    parse_i64(token) as i32
}

fn split_csv(token: &[u8]) -> Vec<&[u8]> {
    if token == b"-" {
        return Vec::new();
    }
    token.split(|c| *c == b',').collect()
}

fn build_info(tokens: &[&[u8]]) -> StoryInteractionInfoWire {
    if tokens.len() != 7 {
        eprintln!("st wants 6 arguments");
        std::process::exit(2);
    }
    let mut recent_viewer_user_ids = Vec::new();
    for id in split_csv(tokens[2]) {
        recent_viewer_user_ids.push(parse_i64(id));
    }
    let mut reaction_counts = Vec::new();
    for pair in split_csv(tokens[6]) {
        let colon = pair.iter().position(|c| *c == b':').unwrap_or_else(|| {
            eprintln!("reaction pair wants emoji:count");
            std::process::exit(2);
        });
        reaction_counts.push((decode_hex(&pair[..colon]), parse_i32(&pair[colon + 1..])));
    }
    StoryInteractionInfoWire {
        view_count: parse_i32(tokens[1]),
        recent_viewer_user_ids,
        reaction_count: parse_i32(tokens[3]),
        has_viewers: tokens[4] == b"1",
        forward_count: parse_i32(tokens[5]),
        reaction_counts,
    }
}

fn render_ids(ids: &[i64]) -> String {
    if ids.is_empty() {
        return String::from("-");
    }
    ids.iter().map(|id| id.to_string()).collect::<Vec<_>>().join(",")
}

fn render_pairs(pairs: &[(Vec<u8>, i32)]) -> String {
    if pairs.is_empty() {
        return String::from("-");
    }
    pairs
        .iter()
        .map(|(reaction, count)| format!("{}:{}", hex_or_dash(reaction), count))
        .collect::<Vec<_>>()
        .join(",")
}

fn check_case(case: &str) -> i32 {
    match case {
        "store_empty_reaction" => {
            println!("before");
            let info = StoryInteractionInfoWire {
                reaction_counts: vec![(Vec::new(), 1)],
                ..StoryInteractionInfoWire::default()
            };
            let mut writer = TlWriter::new();
            info.store(&mut writer);
            println!("check store_empty_reaction survived, len={}", writer.len());
            0
        }
        "parse_empty_reaction" => {
            let mut raw = Vec::new();
            for value in [32i32, 0, 1, 0, 5] {
                raw.extend_from_slice(&value.to_le_bytes());
            }
            let mut reader = TlReader::new(&raw);
            let info = StoryInteractionInfoWire::parse(&mut reader, true);
            println!("parsed ok={}", reader.ok() as u8);
            let mut writer = TlWriter::new();
            info.store(&mut writer);
            println!("check parse_empty_reaction survived, len={}", writer.len());
            0
        }
        other => {
            eprintln!("unknown check case {other}");
            2
        }
    }
}

fn main() {
    std::panic::set_hook(Box::new(|info| {
        eprintln!("{info}");
        std::process::exit(3);
    }));
    let args: Vec<String> = std::env::args().collect();
    if args.len() == 3 && args[1] == "--check" {
        std::process::exit(check_case(&args[2]));
    }
    if args.len() != 2 {
        eprintln!("usage: story_interaction_info_probe <script.txt> | --check <case>");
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
            b"st" => {
                let value = build_info(&tokens);
                let mut writer = TlWriter::new();
                value.store(&mut writer);
                let bytes = writer.into_bytes();
                println!("st len={} bytes={}", bytes.len(), hex_bytes(&bytes));
            }
            b"p" | b"pv" => {
                let explicit_version = tokens[0] == b"pv";
                let expected = if explicit_version { 3 } else { 2 };
                if tokens.len() != expected {
                    eprintln!("p wants a wire; pv wants a version and a wire");
                    std::process::exit(2);
                }
                let wide = if explicit_version {
                    parse_i32(tokens[1]) >= SUPPORT_64_BIT_IDS
                } else {
                    true
                };
                let raw = decode_hex(tokens[if explicit_version { 2 } else { 1 }]);
                let mut reader = TlReader::new(&raw);
                let value = StoryInteractionInfoWire::parse(&mut reader, wide);
                reader.fetch_end();
                let mut writer = TlWriter::new();
                value.store(&mut writer);
                let restore = writer.into_bytes();
                let error_pos = match reader.error_pos() {
                    Some(pos) => pos as i64,
                    None => -1,
                };
                println!(
                    "p ok={} errpos={} left={} view={} ids={} reaction={} viewers={} forward={} pairs={} restore={}",
                    reader.ok() as u8,
                    error_pos,
                    reader.left_len(),
                    value.view_count,
                    render_ids(&value.recent_viewer_user_ids),
                    value.reaction_count,
                    value.has_viewers as u8,
                    value.forward_count,
                    render_pairs(&value.reaction_counts),
                    hex_bytes(&restore)
                );
            }
            other => {
                eprintln!("unknown command {}", String::from_utf8_lossy(other));
                std::process::exit(2);
            }
        }
    }
}