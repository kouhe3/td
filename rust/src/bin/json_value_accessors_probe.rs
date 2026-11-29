// (Unofficial) Rust side of the `json_value_accessors` lane; the oracle is
// `tools/fixtures/json_value_accessors_probe.cpp` over the real
// `td::get_json_value_*` from libtdcore.a.
//
// Build: cargo build --release --target x86_64-pc-windows-gnu --bin json_value_accessors_probe
// Run:   rust/target/x86_64-pc-windows-gnu/release/json_value_accessors_probe.exe <script.txt>
//
// Same script language and same stdout bytes as the C++ probe: every command
// builds one JSON value and runs all five accessors on a fresh copy of it, then
// prints `bv=<0|1> iv=<int32> lv=<int64> dv=<16 hex digits> sv=<hex|->`.
// `--check <case>` exists only so the harness can compare "did the process
// abort" for a null JSONValue.

use std::io::Write;

#[path = "../telegram_json_value.rs"]
mod telegram_json_value;

use telegram_json_value::*;

fn from_hex(token: &[u8]) -> Vec<u8> {
    assert!(token.len() % 2 == 0, "odd hex length");
    token
        .chunks(2)
        .map(|pair| {
            let digit = |c: u8| match c {
                b'0'..=b'9' => c - b'0',
                b'a'..=b'f' => c - b'a' + 10,
                b'A'..=b'F' => c - b'A' + 10,
                _ => panic!("bad hex digit"),
            };
            digit(pair[0]) * 16 + digit(pair[1])
        })
        .collect()
}

fn to_hex(data: &[u8]) -> String {
    let mut result = String::with_capacity(data.len() * 2);
    for byte in data {
        result.push_str(&format!("{byte:02x}"));
    }
    result
}

fn check_case(name: &str) -> i32 {
    let mut out = std::io::stdout();
    let _ = writeln!(out, "before=null");
    out.flush().unwrap();
    let line = match name {
        "null_bool" => format!("survived={}", get_json_value_bool(None, "bv") as u8),
        "null_int" => format!("survived={}", get_json_value_int(None, "iv")),
        "null_long" => format!("survived={}", get_json_value_long(None, "lv")),
        "null_double" => format!("survived={:016x}", get_json_value_double(None, "dv").to_bits()),
        "null_string" => format!("survived={}", to_hex(&get_json_value_string(None, "sv"))),
        _ => {
            eprintln!("unknown check case");
            return 2;
        }
    };
    println!("{line}");
    0
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    if args.len() == 3 && args[1] == "--check" {
        std::process::exit(check_case(&args[2]));
    }
    if args.len() != 2 {
        eprintln!("usage: json_value_accessors_probe <script.txt>");
        std::process::exit(2);
    }
    let script = std::fs::read(&args[1]).expect("cannot read script");
    let mut out = std::io::BufWriter::new(std::io::stdout());
    for raw_line in script.split(|c| *c == b'\n') {
        let line: &[u8] = raw_line.trim_ascii();
        if line.is_empty() || line[0] == b'#' {
            continue;
        }
        let tokens: Vec<&[u8]> = line.split(|c| *c == b' ').filter(|t| !t.is_empty()).collect();
        let value = match tokens[0] {
            b"bool" => JsonValue::Bool(tokens[1] == b"1"),
            b"bits" => {
                let bits = u64::from_str_radix(std::str::from_utf8(tokens[1]).expect("ascii bits"), 16)
                    .expect("16 hex digits");
                JsonValue::Number(f64::from_bits(bits))
            }
            b"str" => {
                JsonValue::Str(if tokens[1] == b"-" { Vec::new() } else { from_hex(tokens[1]) })
            }
            b"arr" => JsonValue::Array,
            b"obj" => JsonValue::Object,
            other => {
                eprintln!("unknown command {}", String::from_utf8_lossy(other));
                std::process::exit(2);
            }
        };
        let bv = get_json_value_bool(Some(value.clone()), "bv");
        let iv = get_json_value_int(Some(value.clone()), "iv");
        let lv = get_json_value_long(Some(value.clone()), "lv");
        let dv = get_json_value_double(Some(value.clone()), "dv");
        let sv = get_json_value_string(Some(value), "sv");
        let _ = writeln!(
            out,
            "bv={} iv={} lv={} dv={:016x} sv={}",
            bv as u8,
            iv,
            lv,
            dv.to_bits(),
            if sv.is_empty() { "-".to_string() } else { to_hex(&sv) }
        );
    }
}