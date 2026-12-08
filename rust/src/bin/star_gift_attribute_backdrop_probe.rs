// (Unofficial) Rust side of the `star_gift_attribute_backdrop` lane; the
// oracle is `tools/fixtures/star_gift_attribute_backdrop_probe.cpp` over the
// real `td/telegram/StarGiftAttribute.hpp` `store`/`parse` templates.
//
// Build: cargo build --release --target x86_64-pc-windows-gnu --bin star_gift_attribute_backdrop_probe
// Run:   rust/target/x86_64-pc-windows-gnu/release/star_gift_attribute_backdrop_probe.exe <script.txt>
//
// Same script language and same stdout bytes as the C++ probe.
//
// Commands:
//   st <id> <name-hex|-> <center> <edge> <pattern> <text> <rarity-type> <rarity-permille>
//   p <version> <wire-hex>
//   --check store <id> <name-hex|-> <c1> <c2> <c3> <c4> <rtype> <rperm>
//
// Output (one line per command):
//   st len=<n> bytes=<hex>
//   p ok=<0|1> errpos=<n> left=<n> valid=<0|1> id=<n> name=<hex|-> c1=<n> c2=<n> c3=<n> c4=<n> rtype=<n> rperm=<n> restore=<hex|->

#[allow(dead_code)]
#[path = "../script_tokens.rs"]
mod script_tokens;

#[allow(dead_code)]
#[path = "../tl_binary.rs"]
mod tl_binary;

#[allow(dead_code)]
#[path = "../telegram_star_gift_attribute_rarity_wire.rs"]
mod telegram_star_gift_attribute_rarity_wire;

#[allow(dead_code)]
#[path = "../telegram_star_gift_attribute_backdrop_wire.rs"]
mod telegram_star_gift_attribute_backdrop_wire;

use script_tokens::{split_tokens, trim_line};
use telegram_star_gift_attribute_backdrop_wire::StarGiftAttributeBackdropWire;
use telegram_star_gift_attribute_rarity_wire::StarGiftAttributeRarityWire;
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

fn build_backdrop(tokens: &[&[u8]], first: usize) -> StarGiftAttributeBackdropWire {
    if tokens.len() != first + 8 {
        eprintln!("backdrop spec wants 8 arguments");
        std::process::exit(2);
    }
    StarGiftAttributeBackdropWire {
        id: parse_i32(tokens[first]),
        name: decode_hex(tokens[first + 1]),
        center_color: parse_i32(tokens[first + 2]),
        edge_color: parse_i32(tokens[first + 3]),
        pattern_color: parse_i32(tokens[first + 4]),
        text_color: parse_i32(tokens[first + 5]),
        rarity: StarGiftAttributeRarityWire {
            type_: parse_i32(tokens[first + 6]),
            rarity_permille: parse_i32(tokens[first + 7]),
        },
    }
}

fn main() {
    std::panic::set_hook(Box::new(|info| {
        eprintln!("{info}");
        std::process::exit(3);
    }));
    let args: Vec<String> = std::env::args().collect();
    if args.len() == 4 && args[1] == "--check" {
        if args[2] != "store" {
            eprintln!("unknown check");
            std::process::exit(2);
        }
        let spec = split_tokens(trim_line(args[3].as_bytes()));
        let value = build_backdrop(&spec, 0);
        let mut writer = TlWriter::new();
        value.store(&mut writer);
        println!("survived len={}", writer.into_bytes().len());
        return;
    }
    if args.len() != 2 {
        eprintln!("usage: star_gift_attribute_backdrop_probe <script.txt>");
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
                let value = build_backdrop(&tokens, 1);
                let mut writer = TlWriter::new();
                value.store(&mut writer);
                let bytes = writer.into_bytes();
                println!("st len={} bytes={}", bytes.len(), hex_bytes(&bytes));
            }
            b"p" => {
                if tokens.len() != 3 {
                    eprintln!("p wants a version and a wire");
                    std::process::exit(2);
                }
                let version = parse_i32(tokens[1]);
                let raw = decode_hex(tokens[2]);
                let mut reader = TlReader::new(&raw);
                let value = StarGiftAttributeBackdropWire::parse(&mut reader, version);
                reader.fetch_end();
                let valid = value.is_valid();
                let restore = if valid {
                    let mut writer = TlWriter::new();
                    value.store(&mut writer);
                    hex_bytes(&writer.into_bytes())
                } else {
                    String::from("-")
                };
                let name = if value.name.is_empty() { String::from("-") } else { hex_bytes(&value.name) };
                let error_pos = match reader.error_pos() {
                    Some(pos) => pos as i64,
                    None => -1,
                };
                println!(
                    "p ok={} errpos={} left={} valid={} id={} name={} c1={} c2={} c3={} c4={} rtype={} rperm={} restore={}",
                    reader.ok() as u8,
                    error_pos,
                    reader.left_len(),
                    valid as u8,
                    value.id,
                    name,
                    value.center_color,
                    value.edge_color,
                    value.pattern_color,
                    value.text_color,
                    value.rarity.type_,
                    value.rarity.rarity_permille,
                    restore
                );
            }
            other => {
                eprintln!("unknown command {}", String::from_utf8_lossy(other));
                std::process::exit(2);
            }
        }
    }
}