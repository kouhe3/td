// (Unofficial) Rust side of the `giveaway_parameters` lane; the oracle is
// `tools/fixtures/giveaway_parameters_probe.cpp` over the real
// `td/telegram/GiveawayParameters.hpp` `store`/`parse` templates.
//
// Build: cargo build --release --target x86_64-pc-windows-gnu --bin giveaway_parameters_probe
// Run:   rust/target/x86_64-pc-windows-gnu/release/giveaway_parameters_probe.exe <script.txt>
//
// Same script language and same stdout bytes as the C++ probe.
//
// Commands:
//   st <boosted int64> <only-new 0|1> <winners-visible 0|1> <additional csv|-> <date int32>
//      <countries csv|-> <prize|-|"">
//   p <wire-hex>                  parse at version Next - 1 (64-bit channel ids)
//   pv <version> <wire-hex>       parse at an explicit version
//
// Output (one line per command):
//   st len=<n> bytes=<hex>
//   p ok=<0|1> errpos=<n> left=<n> boosted=<int64> additional=<csv|-> only=<0|1>
//     visible=<0|1> date=<int32> countries=<csv|-> prize=<text|-> restore=<hex>
//   pv version=<n> ok=... (same tail)

#[allow(dead_code)]
#[path = "../script_tokens.rs"]
mod script_tokens;

#[allow(dead_code)]
#[path = "../tl_binary.rs"]
mod tl_binary;

#[allow(dead_code)]
#[path = "../telegram_giveaway_parameters_wire.rs"]
mod telegram_giveaway_parameters_wire;

use script_tokens::{split_tokens, trim_line};
use telegram_giveaway_parameters_wire::GiveawayParametersWire;
use tl_binary::{TlReader, TlWriter};

fn hex_bytes(bytes: &[u8]) -> String {
    const DIGITS: &[u8; 16] = b"0123456789abcdef";
    let mut out = String::with_capacity(bytes.len() * 2);
    for byte in bytes {
        out.push(DIGITS[(byte >> 4) as usize] as char);
        out.push(DIGITS[(byte & 15) as usize] as char);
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

fn is_empty_token(token: &[u8]) -> bool {
    token == b"\"\""
}

fn token_string(token: &[u8]) -> Vec<u8> {
    if is_empty_token(token) {
        Vec::new()
    } else {
        token.to_vec()
    }
}

fn render_str(value: &[u8]) -> String {
    if value.is_empty() {
        return String::from("\"\"");
    }
    const DIGITS: &[u8; 16] = b"0123456789abcdef";
    let mut out = String::new();
    for &byte in value {
        if (32..127).contains(&byte) && byte != b',' && byte != b'"' && byte != b'\\' {
            out.push(byte as char);
        } else {
            out.push('\\');
            out.push('x');
            out.push(DIGITS[(byte >> 4) as usize] as char);
            out.push(DIGITS[(byte & 15) as usize] as char);
        }
    }
    out
}

fn render_str_list(values: &[Vec<u8>]) -> String {
    if values.is_empty() {
        return String::from("-");
    }
    values.iter().map(|value| render_str(value)).collect::<Vec<_>>().join(",")
}

fn render_channel_ids(ids: &[i64]) -> String {
    if ids.is_empty() {
        return String::from("-");
    }
    ids.iter().map(|id| id.to_string()).collect::<Vec<_>>().join(",")
}

fn build_parameters(tokens: &[&[u8]]) -> GiveawayParametersWire {
    if tokens.len() != 8 {
        eprintln!("st wants 7 arguments");
        std::process::exit(2);
    }
    give_away(
        parse_i64(tokens[1]),
        tokens[2] == b"1",
        tokens[3] == b"1",
        split_csv(tokens[4]).into_iter().map(parse_i64).collect(),
        parse_i32(tokens[5]),
        split_csv(tokens[6]).into_iter().map(token_string).collect(),
        if tokens[7] == b"-" { Vec::new() } else { token_string(tokens[7]) },
    )
}

fn give_away(
    boosted_channel_id: i64,
    only_new_subscribers: bool,
    winners_are_visible: bool,
    additional_channel_ids: Vec<i64>,
    date: i32,
    country_codes: Vec<Vec<u8>>,
    prize_description: Vec<u8>,
) -> GiveawayParametersWire {
    GiveawayParametersWire {
        boosted_channel_id,
        additional_channel_ids,
        only_new_subscribers,
        winners_are_visible,
        date,
        country_codes,
        prize_description,
    }
}

fn print_parsed(prefix: &str, value: &GiveawayParametersWire, reader: &TlReader, restore: &[u8]) {
    let error_pos = match reader.error_pos() {
        Some(pos) => pos as i64,
        None => -1,
    };
    println!(
        "{} ok={} errpos={} left={} boosted={} additional={} only={} visible={} date={} countries={} prize={} restore={}",
        prefix,
        reader.ok() as u8,
        error_pos,
        reader.left_len(),
        value.boosted_channel_id,
        render_channel_ids(&value.additional_channel_ids),
        value.only_new_subscribers as u8,
        value.winners_are_visible as u8,
        value.date,
        render_str_list(&value.country_codes),
        render_str(&value.prize_description),
        hex_bytes(restore)
    );
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    if args.len() != 2 {
        eprintln!("usage: giveaway_parameters_probe <script.txt>");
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
                let value = build_parameters(&tokens);
                let mut writer = TlWriter::new();
                value.store(&mut writer);
                let bytes = writer.into_bytes();
                println!("st len={} bytes={}", bytes.len(), hex_bytes(&bytes));
            }
            b"p" | b"pv" => {
                let explicit_version = tokens[0] == b"pv";
                if tokens.len() != if explicit_version { 3 } else { 2 } {
                    eprintln!("p wants a wire; pv wants a version and a wire");
                    std::process::exit(2);
                }
                let version = if explicit_version { parse_i32(tokens[1]) } else { 61 };
                let raw = decode_hex(tokens[if explicit_version { 2 } else { 1 }]);
                let mut reader = TlReader::new(&raw);
                let value = GiveawayParametersWire::parse(&mut reader, version);
                reader.fetch_end();
                let mut writer = TlWriter::new();
                value.store(&mut writer);
                let restore = writer.into_bytes();
                let prefix = if explicit_version { format!("pv version={}", version) } else { String::from("p") };
                print_parsed(&prefix, &value, &reader, &restore);
            }
            other => {
                eprintln!("unknown command {}", String::from_utf8_lossy(other));
                std::process::exit(2);
            }
        }
    }
}