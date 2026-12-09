// (Unofficial) Rust side of the `reaction_manager_reaction_list` lane; the
// oracle is `tools/fixtures/reaction_manager_reaction_list_probe.cpp` over the
// real `td/telegram/ReactionManager.hpp` `store`/`parse` templates.
//
// Build: cargo build --release --target x86_64-pc-windows-gnu --bin reaction_manager_reaction_list_probe
// Run:   rust/target/x86_64-pc-windows-gnu/release/reaction_manager_reaction_list_probe.exe <script.txt>
//
// Same script language and same stdout bytes as the C++ probe.
//
// Commands:
//   st <reaction-types> <hash int64>
//   p <wire-hex>
//   --check store <spec>     one store that must abort; stdout stays empty
//
// `<reaction-types>` is `-` (empty vector) or comma-separated parts, each
// plain text; a part equal to `-` is the empty string.
//
// Output (one line per command):
//   st len=<n> bytes=<hex>
//   p ok=<0|1> errpos=<n> left=<n> n=<count> types=<hex,hex|-> hash=<n> restore=<hex|->
//
// `types` prints each reaction string as hex, `-` for an empty element; an
// empty vector prints `-` with `n=0`.

#[allow(dead_code)]
#[path = "../script_tokens.rs"]
mod script_tokens;

#[allow(dead_code)]
#[path = "../tl_binary.rs"]
mod tl_binary;

#[allow(dead_code)]
#[path = "../telegram_reaction_manager_reaction_list_wire.rs"]
mod telegram_reaction_manager_reaction_list_wire;

use script_tokens::{split_tokens, trim_line};
use telegram_reaction_manager_reaction_list_wire::ReactionListWire;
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

fn parse_types(token: &[u8]) -> Vec<Vec<u8>> {
    if token == b"-" {
        return Vec::new();
    }
    token
        .split(|c| *c == b',')
        .map(|part| if part == b"-" { Vec::new() } else { part.to_vec() })
        .collect()
}

fn types_text(types: &[Vec<u8>]) -> String {
    if types.is_empty() {
        return "-".to_string();
    }
    types
        .iter()
        .map(|reaction| {
            if reaction.is_empty() {
                "-".to_string()
            } else {
                hex_bytes(reaction)
            }
        })
        .collect::<Vec<_>>()
        .join(",")
}

fn print_parsed(reader: &mut TlReader) {
    let value = ReactionListWire::parse(reader);
    reader.fetch_end();
    let error_pos = match reader.error_pos() {
        Some(pos) => pos as i64,
        None => -1,
    };
    let mut restore = "-".to_string();
    if !value.reaction_types.iter().any(|reaction| reaction.is_empty()) {
        let mut writer = TlWriter::new();
        value.store(&mut writer);
        restore = hex_bytes(&writer.into_bytes());
    }
    println!(
        "p ok={} errpos={} left={} n={} types={} hash={} restore={}",
        reader.ok() as u8,
        error_pos,
        reader.left_len(),
        value.reaction_types.len(),
        types_text(&value.reaction_types),
        value.hash,
        restore
    );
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
        let line = format!("st {}", args[3]);
        let tokens = split_tokens(line.as_bytes());
        let value = ReactionListWire {
            reaction_types: parse_types(tokens[1]),
            hash: parse_i64(tokens[2]),
        };
        let mut writer = TlWriter::new();
        value.store(&mut writer);
        let bytes = writer.into_bytes();
        println!("st len={} bytes={}", bytes.len(), hex_bytes(&bytes));
        return;
    }
    if args.len() != 2 {
        eprintln!("usage: reaction_manager_reaction_list_probe <script.txt> | --check store <spec>");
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
                if tokens.len() != 3 {
                    eprintln!("st wants 2 arguments");
                    std::process::exit(2);
                }
                let value = ReactionListWire {
                    reaction_types: parse_types(tokens[1]),
                    hash: parse_i64(tokens[2]),
                };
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
                print_parsed(&mut reader);
            }
            other => {
                eprintln!("unknown command {}", String::from_utf8_lossy(other));
                std::process::exit(2);
            }
        }
    }
}