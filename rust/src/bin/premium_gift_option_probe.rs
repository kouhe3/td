// (Unofficial) Rust side of the `premium_gift_option` lane; the oracle is
// `tools/fixtures/premium_gift_option_probe.cpp` over the real
// `td/telegram/PremiumGiftOption.hpp` `store`/`parse` templates.
//
// Build: cargo build --release --target x86_64-pc-windows-gnu --bin premium_gift_option_probe
// Run:   rust/target/x86_64-pc-windows-gnu/release/premium_gift_option_probe.exe <script.txt>
//
// Same script language and same stdout bytes as the C++ probe.
//
// Commands:
//   st <months> <is_current 0|1> <is_upgrade 0|1> <currency-hex|-> <amount> <bot-url-hex|-> <store-product-hex|-> <transaction-hex|->
//   p <wire-hex>
//
// Output (one line per command):
//   st len=<n> bytes=<hex>
//   p ok=<0|1> errpos=<n> left=<n> months=<n> current=<0|1> upgrade=<0|1> currency=<hex|-> amount=<int64> bot=<hex|-> store=<hex|-> tx=<hex|-> restore=<hex>

#[allow(dead_code)]
#[path = "../script_tokens.rs"]
mod script_tokens;

#[allow(dead_code)]
#[path = "../tl_binary.rs"]
mod tl_binary;

#[allow(dead_code)]
#[path = "../telegram_premium_gift_option_wire.rs"]
mod telegram_premium_gift_option_wire;

use script_tokens::{split_tokens, trim_line};
use telegram_premium_gift_option_wire::PremiumGiftOptionWire;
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

fn build_option(tokens: &[&[u8]]) -> PremiumGiftOptionWire {
    if tokens.len() != 9 {
        eprintln!("st wants 8 arguments");
        std::process::exit(2);
    }
    PremiumGiftOptionWire {
        months: parse_i32(tokens[1]),
        is_current: tokens[2] == b"1",
        is_upgrade: tokens[3] == b"1",
        currency: decode_hex(tokens[4]),
        amount: parse_i64(tokens[5]),
        bot_url: decode_hex(tokens[6]),
        store_product: decode_hex(tokens[7]),
        transaction: decode_hex(tokens[8]),
    }
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    if args.len() != 2 {
        eprintln!("usage: premium_gift_option_probe <script.txt>");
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
                let value = build_option(&tokens);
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
                let value = PremiumGiftOptionWire::parse(&mut reader);
                reader.fetch_end();
                let mut writer = TlWriter::new();
                value.store(&mut writer);
                let restore = writer.into_bytes();
                let error_pos = match reader.error_pos() {
                    Some(pos) => pos as i64,
                    None => -1,
                };
                println!(
                    "p ok={} errpos={} left={} months={} current={} upgrade={} currency={} amount={} bot={} store={} tx={} restore={}",
                    reader.ok() as u8,
                    error_pos,
                    reader.left_len(),
                    value.months,
                    value.is_current as u8,
                    value.is_upgrade as u8,
                    hex_or_dash(&value.currency),
                    value.amount,
                    hex_or_dash(&value.bot_url),
                    hex_or_dash(&value.store_product),
                    hex_or_dash(&value.transaction),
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