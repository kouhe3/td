// (Unofficial) Rust side of the `referral_program_info` lane; the oracle is
// `tools/fixtures/referral_program_info_probe.cpp` over the real
// `td/telegram/ReferralProgramInfo.hpp` `store`/`parse` templates, with the
// already judged `ReferralProgramParameters` and `StarAmount` wires nested.
//
// Build: cargo build --release --target x86_64-pc-windows-gnu --bin referral_program_info_probe
// Run:   rust/target/x86_64-pc-windows-gnu/release/referral_program_info_probe.exe <script.txt>
//
// Same script language and same stdout bytes as the C++ probe.
//
// Commands:
//   st <commission int32> <months int32> <end-date int32> <stars int64> <nano int32>
//   p <wire-hex>
//
// Output (one line per command):
//   st len=<n> bytes=<hex>
//   p ok=<0|1> errpos=<n> left=<n> commission=<n> months=<n> pvalid=<0|1> end_date=<n> stars=<n> nano=<n> valid=<0|1> restore=<hex>

#[allow(dead_code)]
#[path = "../script_tokens.rs"]
mod script_tokens;

#[allow(dead_code)]
#[path = "../tl_binary.rs"]
mod tl_binary;

#[allow(dead_code)]
#[path = "../telegram_referral_program_parameters_wire.rs"]
mod telegram_referral_program_parameters_wire;

#[allow(dead_code)]
#[path = "../telegram_star_amount_wire.rs"]
mod telegram_star_amount_wire;

#[allow(dead_code)]
#[path = "../telegram_referral_program_info_wire.rs"]
mod telegram_referral_program_info_wire;

use script_tokens::{split_tokens, trim_line};
use telegram_referral_program_info_wire::ReferralProgramInfoWire;
use telegram_referral_program_parameters_wire::ReferralProgramParametersWire;
use telegram_star_amount_wire::StarAmountWire;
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

fn print_parsed(reader: &mut TlReader) {
    let value = ReferralProgramInfoWire::parse(reader);
    reader.fetch_end();
    let error_pos = match reader.error_pos() {
        Some(pos) => pos as i64,
        None => -1,
    };
    let mut writer = TlWriter::new();
    value.store(&mut writer);
    let restore = writer.into_bytes();
    println!(
        "p ok={} errpos={} left={} commission={} months={} pvalid={} end_date={} stars={} nano={} valid={} restore={}",
        reader.ok() as u8,
        error_pos,
        reader.left_len(),
        value.parameters.commission,
        value.parameters.month_count,
        value.parameters.is_valid() as u8,
        value.end_date,
        value.daily_star_amount.star_count,
        value.daily_star_amount.nanostar_count,
        value.is_valid() as u8,
        hex_bytes(&restore)
    );
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    if args.len() != 2 {
        eprintln!("usage: referral_program_info_probe <script.txt>");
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
                if tokens.len() != 6 {
                    eprintln!("st wants 5 arguments");
                    std::process::exit(2);
                }
                let value = ReferralProgramInfoWire {
                    parameters: ReferralProgramParametersWire {
                        commission: parse_i32(tokens[1]),
                        month_count: parse_i32(tokens[2]),
                    },
                    end_date: parse_i32(tokens[3]),
                    daily_star_amount: StarAmountWire {
                        star_count: parse_i64(tokens[4]),
                        nanostar_count: parse_i32(tokens[5]),
                    },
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