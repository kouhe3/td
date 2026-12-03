// (Unofficial) Rust side of the `business_work_hours` lane; the oracle is
// `tools/fixtures/business_work_hours_probe.cpp` over the real
// `td/telegram/BusinessWorkHours.hpp` templates plus the nested
// `WorkHoursInterval`.
//
// Build: cargo build --release --target x86_64-pc-windows-gnu --bin business_work_hours_probe
// Run:   rust/target/x86_64-pc-windows-gnu/release/business_work_hours_probe.exe <script.txt>
//
// Same script language and same stdout bytes as the C++ probe. No `--check`
// case: nothing here has a CHECK path.

#[allow(dead_code)]
#[path = "../script_tokens.rs"]
mod script_tokens;

#[allow(dead_code)]
#[path = "../tl_binary.rs"]
mod tl_binary;

#[allow(dead_code)]
#[path = "../telegram_business_work_hours.rs"]
mod telegram_business_work_hours;

use script_tokens::{split_tokens, trim_line};
use telegram_business_work_hours::{BusinessWorkHours, WorkHoursInterval};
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

fn build_interval(tokens: &[&[u8]]) -> WorkHoursInterval {
    assert!(tokens.len() == 3, "sti wants 2 arguments");
    WorkHoursInterval { start_minute: parse_i32(tokens[1]), end_minute: parse_i32(tokens[2]) }
}

fn build(tokens: &[&[u8]]) -> BusinessWorkHours {
    assert!(tokens.len() >= 3, "st wants a time zone and an interval count");
    let time_zone_id = if tokens[1] == b"-" { Vec::new() } else { tokens[1].to_vec() };
    let count = parse_i64(tokens[2]);
    assert!(count >= 0 && (count as usize) * 2 == tokens.len() - 3, "st wants 2 numbers per interval");
    let mut work_hours = Vec::with_capacity(count as usize);
    for index in 0..count as usize {
        work_hours.push(WorkHoursInterval {
            start_minute: parse_i32(tokens[3 + 2 * index]),
            end_minute: parse_i32(tokens[3 + 2 * index + 1]),
        });
    }
    BusinessWorkHours { work_hours, time_zone_id }
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    if args.len() != 2 {
        eprintln!("usage: business_work_hours_probe <script.txt>");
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
            b"sti" => {
                let interval = build_interval(&tokens);
                let mut writer = TlWriter::new();
                interval.store(&mut writer);
                let bytes = writer.into_bytes();
                println!("sti len={} bytes={}", bytes.len(), hex_bytes(&bytes));
            }
            b"st" => {
                let work_hours = build(&tokens);
                let mut writer = TlWriter::new();
                work_hours.store(&mut writer);
                let bytes = writer.into_bytes();
                println!("st len={} bytes={}", bytes.len(), hex_bytes(&bytes));
            }
            b"p" => {
                let raw = decode_hex(tokens[1]);
                let mut reader = TlReader::new(&raw);
                let work_hours = BusinessWorkHours::parse(&mut reader);
                reader.fetch_end();
                let mut writer = TlWriter::new();
                work_hours.store(&mut writer);
                let restore = writer.into_bytes();
                let error_pos = match reader.error_pos() {
                    Some(pos) => pos as i64,
                    None => -1,
                };
                println!(
                    "p ok={} errpos={} left={} restore={}",
                    reader.ok() as u8,
                    error_pos,
                    reader.left_len(),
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