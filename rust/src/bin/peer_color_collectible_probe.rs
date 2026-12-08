// (Unofficial) Rust side of the `peer_color_collectible` lane; the oracle is
// `tools/fixtures/peer_color_collectible_probe.cpp` over the real
// `td/telegram/PeerColorCollectible.hpp` `store`/`parse` templates.
//
// Build: cargo build --release --target x86_64-pc-windows-gnu --bin peer_color_collectible_probe
// Run:   rust/target/x86_64-pc-windows-gnu/release/peer_color_collectible_probe.exe <script.txt>
//
// Same script language and same stdout bytes as the C++ probe.
//
// Commands:
//   st <unique-gift-id int64> <gift-emoji-id int64> <background-emoji-id int64> <light-accent int32>
//      <light-colors csv|-> <dark-accent int32> <dark-colors csv|->
//   p <wire-hex>
//
// Output (one line per command):
//   st len=<n> bytes=<hex>
//   p ok=<0|1> errpos=<n> left=<n> gift=<int64> emoji=<int64> bg=<int64> light=<int32> light_colors=<csv|-> dark=<int32> dark_colors=<csv|-> restore=<hex>

#[allow(dead_code)]
#[path = "../script_tokens.rs"]
mod script_tokens;

#[allow(dead_code)]
#[path = "../tl_binary.rs"]
mod tl_binary;

#[allow(dead_code)]
#[path = "../telegram_peer_color_collectible_wire.rs"]
mod telegram_peer_color_collectible_wire;

use script_tokens::{split_tokens, trim_line};
use telegram_peer_color_collectible_wire::PeerColorCollectibleWire;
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

fn parse_i32_list(token: &[u8]) -> Vec<i32> {
    split_csv(token).into_iter().map(parse_i32).collect()
}

fn render_i32_list(values: &[i32]) -> String {
    if values.is_empty() {
        return String::from("-");
    }
    values.iter().map(|value| value.to_string()).collect::<Vec<_>>().join(",")
}

fn build_color(tokens: &[&[u8]]) -> PeerColorCollectibleWire {
    if tokens.len() != 8 {
        eprintln!("st wants 7 arguments");
        std::process::exit(2);
    }
    PeerColorCollectibleWire {
        unique_gift_id: parse_i64(tokens[1]),
        gift_custom_emoji_id: parse_i64(tokens[2]),
        background_custom_emoji_id: parse_i64(tokens[3]),
        light_accent_color: parse_i32(tokens[4]),
        light_colors: parse_i32_list(tokens[5]),
        dark_accent_color: parse_i32(tokens[6]),
        dark_colors: parse_i32_list(tokens[7]),
    }
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    if args.len() != 2 {
        eprintln!("usage: peer_color_collectible_probe <script.txt>");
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
                let value = build_color(&tokens);
                let mut writer = TlWriter::new();
                value.store(&mut writer);
                let bytes = writer.into_bytes();
                println!("st len={} bytes={}", bytes.len(), hex_bytes(&bytes));
            }
            b"p" => {
                if tokens.len() != 2 {
                    eprintln!("p wants a wire");
                    std::process::exit(2);
                }
                let raw = decode_hex(tokens[1]);
                let mut reader = TlReader::new(&raw);
                let value = PeerColorCollectibleWire::parse(&mut reader);
                reader.fetch_end();
                let mut writer = TlWriter::new();
                value.store(&mut writer);
                let restore = writer.into_bytes();
                let error_pos = match reader.error_pos() {
                    Some(pos) => pos as i64,
                    None => -1,
                };
                println!(
                    "p ok={} errpos={} left={} gift={} emoji={} bg={} light={} light_colors={} dark={} dark_colors={} restore={}",
                    reader.ok() as u8,
                    error_pos,
                    reader.left_len(),
                    value.unique_gift_id,
                    value.gift_custom_emoji_id,
                    value.background_custom_emoji_id,
                    value.light_accent_color,
                    render_i32_list(&value.light_colors),
                    value.dark_accent_color,
                    render_i32_list(&value.dark_colors),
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