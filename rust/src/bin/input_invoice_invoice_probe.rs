// (Unofficial) Rust side of the `input_invoice_invoice` lane; the oracle is
// `tools/fixtures/input_invoice_invoice_probe.cpp` over the real
// `td/telegram/InputInvoice.hpp` templates.
//
// Build: cargo build --release --target x86_64-pc-windows-gnu --bin input_invoice_invoice_probe
// Run:   rust/target/x86_64-pc-windows-gnu/release/input_invoice_invoice_probe.exe <script.txt>
//
// Same script language and same stdout bytes as the C++ probe. No `--check`
// case: `store` has no CHECK path.
//
// Commands:
//   st <is_test> <need_name> <need_phone> <need_email> <need_ship> <flexible>
//      <send_phone> <send_email> <currency-hex|-> <label-hex:amount csv|->
//      <max_tip int64> <suggested int64 csv|-> <recurring-hex|-> <terms-hex|->
//      <subscription_period int32>
//   p <wire-hex>                  parse
//
// Output (one line per command):
//   st len=<n> bytes=<hex>
//   p ok=<0|1> errpos=<n> left=<n> test=<0|1> need_name=<0|1> need_phone=<0|1>
//     need_email=<0|1> need_ship=<0|1> flexible=<0|1> send_phone=<0|1>
//     send_email=<0|1> currency=<hex|-> parts=<label-hex:amount csv|->
//     tip=<int64> suggested=<csv|-> recurring=<hex|-> terms=<hex|->
//     period=<int32> restore=<hex>

#[allow(dead_code)]
#[path = "../script_tokens.rs"]
mod script_tokens;

#[allow(dead_code)]
#[path = "../tl_binary.rs"]
mod tl_binary;

#[allow(dead_code)]
#[path = "../telegram_input_invoice_invoice_wire.rs"]
mod telegram_input_invoice_invoice_wire;

use script_tokens::{split_tokens, trim_line};
use telegram_input_invoice_invoice_wire::{InvoiceWire, LabeledPricePartWire};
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

fn parse_bool(token: &[u8]) -> bool {
    parse_i64(token) != 0
}

fn hex_or_dash(bytes: &[u8]) -> String {
    if bytes.is_empty() {
        String::from("-")
    } else {
        hex_bytes(bytes)
    }
}

fn bool_digit(value: bool) -> u8 {
    if value {
        1
    } else {
        0
    }
}

fn split_char(text: &[u8], separator: u8) -> Vec<&[u8]> {
    text.split(|c| *c == separator).collect()
}

// args: eight booleans, currency-hex, parts-csv, max-tip, suggested-csv,
//       recurring-hex, terms-hex, period
fn build_invoice(args: &[&[u8]]) -> InvoiceWire {
    if args.len() != 15 {
        eprintln!("st wants 15 arguments");
        std::process::exit(2);
    }
    let mut value = InvoiceWire {
        is_test: parse_bool(args[0]),
        need_name: parse_bool(args[1]),
        need_phone_number: parse_bool(args[2]),
        need_email_address: parse_bool(args[3]),
        need_shipping_address: parse_bool(args[4]),
        is_flexible: parse_bool(args[5]),
        send_phone_number_to_provider: parse_bool(args[6]),
        send_email_address_to_provider: parse_bool(args[7]),
        currency: decode_hex(args[8]),
        max_tip_amount: parse_i64(args[10]),
        recurring_payment_terms_of_service_url: decode_hex(args[12]),
        terms_of_service_url: decode_hex(args[13]),
        subscription_period: parse_i32(args[14]),
        ..Default::default()
    };
    for item in split_char(args[9], b',') {
        if item == b"-" {
            continue;
        }
        let parts = split_char(item, b':');
        if parts.len() != 2 {
            eprintln!("price part wants label-hex:amount");
            std::process::exit(2);
        }
        value.price_parts.push(LabeledPricePartWire {
            label: decode_hex(parts[0]),
            amount: parse_i64(parts[1]),
        });
    }
    for item in split_char(args[11], b',') {
        if item == b"-" {
            continue;
        }
        value.suggested_tip_amounts.push(parse_i64(item));
    }
    value
}

fn parts_text(parts: &[LabeledPricePartWire]) -> String {
    if parts.is_empty() {
        return String::from("-");
    }
    parts
        .iter()
        .map(|part| format!("{}:{}", hex_or_dash(&part.label), part.amount))
        .collect::<Vec<_>>()
        .join(",")
}

fn amounts_text(amounts: &[i64]) -> String {
    if amounts.is_empty() {
        return String::from("-");
    }
    amounts.iter().map(|amount| amount.to_string()).collect::<Vec<_>>().join(",")
}

fn print_invoice(value: &InvoiceWire, reader: &mut TlReader) -> String {
    reader.fetch_end();
    let error_pos: i64 = match reader.error_pos() {
        Some(pos) => pos as i64,
        None => -1,
    };
    let mut writer = TlWriter::new();
    value.store(&mut writer);
    let restore = hex_bytes(&writer.into_bytes());
    format!(
        "p ok={} errpos={error_pos} left={} test={} need_name={} need_phone={} need_email={} need_ship={} \
         flexible={} send_phone={} send_email={} currency={} parts={} tip={} suggested={} recurring={} terms={} \
         period={} restore={restore}",
        bool_digit(reader.ok()),
        reader.left_len(),
        bool_digit(value.is_test),
        bool_digit(value.need_name),
        bool_digit(value.need_phone_number),
        bool_digit(value.need_email_address),
        bool_digit(value.need_shipping_address),
        bool_digit(value.is_flexible),
        bool_digit(value.send_phone_number_to_provider),
        bool_digit(value.send_email_address_to_provider),
        hex_or_dash(&value.currency),
        parts_text(&value.price_parts),
        value.max_tip_amount,
        amounts_text(&value.suggested_tip_amounts),
        hex_or_dash(&value.recurring_payment_terms_of_service_url),
        hex_or_dash(&value.terms_of_service_url),
        value.subscription_period
    )
}

fn main() {
    let argv: Vec<String> = std::env::args().collect();
    if argv.len() != 2 {
        eprintln!("usage: input_invoice_invoice_probe <script.txt>");
        std::process::exit(2);
    }
    let script = std::fs::read(&argv[1]).unwrap_or_else(|error| {
        eprintln!("cannot open {}: {error}", argv[1]);
        std::process::exit(2);
    });
    for raw_line in script.split(|byte| *byte == b'\n') {
        let line = trim_line(raw_line);
        if line.is_empty() || line[0] == b'#' {
            continue;
        }
        let tokens = split_tokens(line);
        let command = tokens[0];
        if command == b"st" {
            let args: Vec<&[u8]> = tokens[1..].to_vec();
            let value = build_invoice(&args);
            let mut writer = TlWriter::new();
            value.store(&mut writer);
            let bytes = writer.into_bytes();
            println!("st len={} bytes={}", bytes.len(), hex_bytes(&bytes));
        } else if command == b"p" {
            if tokens.len() != 2 {
                eprintln!("p wants a wire");
                std::process::exit(2);
            }
            let raw = decode_hex(tokens[1]);
            let mut reader = TlReader::new(&raw);
            let value = InvoiceWire::parse(&mut reader);
            println!("{}", print_invoice(&value, &mut reader));
        } else {
            eprintln!("bad command");
            std::process::exit(2);
        }
    }
}