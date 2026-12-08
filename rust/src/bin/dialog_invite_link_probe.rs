// (Unofficial) Rust side of the `dialog_invite_link` lane; the oracle is
// `tools/fixtures/dialog_invite_link_probe.cpp` over the real
// `td/telegram/DialogInviteLink.hpp` templates.
//
// Build: cargo build --release --target x86_64-pc-windows-gnu --bin dialog_invite_link_probe
// Run:   rust/target/x86_64-pc-windows-gnu/release/dialog_invite_link_probe.exe <script.txt>
//
// Same script language and same stdout bytes as the C++ probe. No `--check`
// case: `store` has no CHECK path.
//
// Commands:
//   st <creator int64> <date int32> <invite-hex|-> <title-hex|-> <revoked>
//      <permanent> <expire int32> <usage_limit> <usage_count> <edit_date>
//      <request_count> <join_request> <period int32> <amount int64>
//      <expired_usage_count int32>
//   p <wire-hex>                  parse at version Next - 1 (64-bit user ids)
//   pv <version> <wire-hex>       parse at an explicit version
//
// Output (one line per command):
//   st len=<n> bytes=<hex>
//   p ok=<0|1> errpos=<n> left=<n> valid=<0|1> invite=<hex|-> creator=<int64>
//     date=<int32> title=<hex|-> revoked=<0|1> permanent=<0|1> expire=<int32>
//     usage_limit=<int32> usage_count=<int32> edit=<int32> request=<int32>
//     join=<0|1> period=<int32> amount=<int64> expired=<int32> restore=<hex>
//   pv version=<n> ok=... (same tail)

#[allow(dead_code)]
#[path = "../script_tokens.rs"]
mod script_tokens;

#[allow(dead_code)]
#[path = "../tl_binary.rs"]
mod tl_binary;

#[allow(dead_code)]
#[path = "../telegram_star_subscription_pricing.rs"]
mod telegram_star_subscription_pricing;

#[allow(dead_code)]
#[path = "../telegram_dialog_invite_link_wire.rs"]
mod telegram_dialog_invite_link_wire;

use script_tokens::{split_tokens, trim_line};
use telegram_dialog_invite_link_wire::DialogInviteLinkWire;
use telegram_star_subscription_pricing::StarSubscriptionPricing;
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

// args: creator date invite-hex title-hex revoked permanent expire usage_limit
//       usage_count edit_date request_count join_request period amount
//       expired_usage_count
fn build_invite_link(args: &[&[u8]]) -> DialogInviteLinkWire {
    if args.len() != 15 {
        eprintln!("st wants 15 arguments");
        std::process::exit(2);
    }
    DialogInviteLinkWire {
        creator_user_id: parse_i64(args[0]),
        date: parse_i32(args[1]),
        invite_link: decode_hex(args[2]),
        title: decode_hex(args[3]),
        is_revoked: parse_bool(args[4]),
        is_permanent: parse_bool(args[5]),
        expire_date: parse_i32(args[6]),
        usage_limit: parse_i32(args[7]),
        usage_count: parse_i32(args[8]),
        edit_date: parse_i32(args[9]),
        request_count: parse_i32(args[10]),
        creates_join_request: parse_bool(args[11]),
        pricing: StarSubscriptionPricing { period: parse_i32(args[12]), amount: parse_i64(args[13]) },
        expired_usage_count: parse_i32(args[14]),
    }
}

fn print_invite_link(prefix: &str, value: &DialogInviteLinkWire, reader: &mut TlReader) -> String {
    reader.fetch_end();
    let error_pos: i64 = match reader.error_pos() {
        Some(pos) => pos as i64,
        None => -1,
    };
    let mut writer = TlWriter::new();
    value.store(&mut writer);
    let restore = hex_bytes(&writer.into_bytes());
    format!(
        "{prefix} ok={} errpos={error_pos} left={} valid={} invite={} creator={} date={} title={} revoked={} \
         permanent={} expire={} usage_limit={} usage_count={} edit={} request={} join={} period={} amount={} \
         expired={} restore={restore}",
        bool_digit(reader.ok()),
        reader.left_len(),
        bool_digit(value.is_valid()),
        hex_or_dash(&value.invite_link),
        value.creator_user_id,
        value.date,
        hex_or_dash(&value.title),
        bool_digit(value.is_revoked),
        bool_digit(value.is_permanent),
        value.expire_date,
        value.usage_limit,
        value.usage_count,
        value.edit_date,
        value.request_count,
        bool_digit(value.creates_join_request),
        value.pricing.period,
        value.pricing.amount,
        value.expired_usage_count
    )
}

fn main() {
    let argv: Vec<String> = std::env::args().collect();
    if argv.len() != 2 {
        eprintln!("usage: dialog_invite_link_probe <script.txt>");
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
            let value = build_invite_link(&args);
            let mut writer = TlWriter::new();
            value.store(&mut writer);
            let bytes = writer.into_bytes();
            println!("st len={} bytes={}", bytes.len(), hex_bytes(&bytes));
        } else if command == b"p" || command == b"pv" {
            let explicit_version = command == b"pv";
            let wanted = if explicit_version { 3 } else { 2 };
            if tokens.len() != wanted {
                eprintln!("p wants a wire; pv wants a version and a wire");
                std::process::exit(2);
            }
            let version = if explicit_version { parse_i32(tokens[1]) } else { 61 };
            let raw = decode_hex(tokens[if explicit_version { 2 } else { 1 }]);
            let mut reader = TlReader::new(&raw);
            let value = DialogInviteLinkWire::parse(&mut reader, version);
            let prefix = if explicit_version { format!("pv version={version}") } else { String::from("p") };
            println!("{}", print_invite_link(&prefix, &value, &mut reader));
        } else {
            eprintln!("bad command");
            std::process::exit(2);
        }
    }
}