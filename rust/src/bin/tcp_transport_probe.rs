// (Unofficial) Rust side of the `tcp_transport` lane; the oracle is
// `tools/fixtures/tcp_transport_probe.cpp` over the real
// `td/mtproto/TcpTransport.cpp` (`ObfuscatedTransport`).
//
// Build: cargo build --release --target x86_64-pc-windows-gnu --bin tcp_transport_probe
// Run:   rust/target/x86_64-pc-windows-gnu/release/tcp_transport_probe.exe <script.txt>
//
// Same script language and same stdout bytes as the C++ probe; the RNG is the
// same seeded xorshift64 on both sides, so every emitted byte is comparable.

use std::io::Write;

#[allow(dead_code)]
#[path = "../script_tokens.rs"]
mod script_tokens;

#[allow(dead_code)]
#[path = "../telegram_tcp_transport.rs"]
mod telegram_tcp_transport;

use script_tokens::{split_tokens, trim_line};
use telegram_tcp_transport::ObfuscatedTransport;

fn parse_i64(token: &[u8]) -> i64 {
    let mut value: i64 = 0;
    let mut negative = false;
    let mut digits = token;
    if digits.first() == Some(&b'-') {
        negative = true;
        digits = &digits[1..];
    }
    assert!(!digits.is_empty(), "bad integer");
    for c in digits {
        assert!(c.is_ascii_digit(), "bad integer");
        value = value * 10 + i64::from(c - b'0');
    }
    if negative {
        -value
    } else {
        value
    }
}

fn hex_digit(c: u8) -> u8 {
    match c {
        b'0'..=b'9' => c - b'0',
        b'a'..=b'f' => c - b'a' + 10,
        b'A'..=b'F' => c - b'A' + 10,
        _ => {
            eprintln!("bad hex digit");
            std::process::exit(2);
        }
    }
}

fn parse_hex(token: &[u8]) -> Vec<u8> {
    if token == b"-" || token.is_empty() {
        return Vec::new();
    }
    assert!(token.len() % 2 == 0, "odd hex length");
    let mut out = Vec::with_capacity(token.len() / 2);
    for pair in token.chunks(2) {
        out.push((hex_digit(pair[0]) << 4) | hex_digit(pair[1]));
    }
    out
}

fn render_hex(data: &[u8]) -> String {
    let mut out = String::with_capacity(data.len() * 2);
    for byte in data {
        out.push_str(&format!("{:02x}", byte));
    }
    out
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    if args.len() == 3 && args[1] == "--check" {
        match args[2].as_str() {
            "header10" => {
                print!("before=header10\n");
                let _ = std::io::stdout().flush();
                let mut stream = Vec::new();
                for _ in 0..9 {
                    stream.extend_from_slice(&[0xefu8; 64]);
                }
                let _transport = ObfuscatedTransport::init_fixed(0, Vec::new(), stream);
                println!("after=1");
                return;
            }
            "write3" => {
                let mut transport = ObfuscatedTransport::init(0, Vec::new(), 99);
                print!("before=write3\n");
                let _ = std::io::stdout().flush();
                transport.write(b"abc", false);
                println!("after=1");
                return;
            }
            _ => {
                eprintln!("unknown check case");
                std::process::exit(2);
            }
        }
    }

    if args.len() != 2 {
        eprintln!("usage: tcp_transport_probe <script.txt>");
        std::process::exit(2);
    }

    let script = std::fs::read(&args[1]).expect("cannot read script");
    let mut transport: Option<ObfuscatedTransport> = None;
    let mut pending_in: Vec<u8> = Vec::new();
    for raw_line in script.split(|c| *c == b'\n') {
        let line = trim_line(raw_line);
        if line.is_empty() || line[0] == b'#' {
            continue;
        }
        let tokens = split_tokens(line);
        match tokens[0] {
            b"init" => {
                let seed = parse_i64(tokens[1]) as u64;
                let dc_id = parse_i64(tokens[2]) as i16;
                let secret = parse_hex(tokens[3]);
                let mut fresh = if tokens.len() > 4 && tokens[4] != b"-" {
                    ObfuscatedTransport::init_fixed(dc_id, secret, parse_hex(tokens[4]))
                } else {
                    ObfuscatedTransport::init(dc_id, secret, seed)
                };
                let out = fresh.take_output();
                println!(
                    "init pad={} tls={} dc={} plain={} out={} pre={} app={} ik={} iv={} ok={} ov={}",
                    fresh.padding() as u8,
                    fresh.tls() as u8,
                    fresh.dc_id(),
                    render_hex(fresh.pending_header()),
                    render_hex(&out),
                    fresh.max_prepend_size(),
                    fresh.max_append_size(),
                    render_hex(fresh.in_key()),
                    render_hex(fresh.in_iv()),
                    render_hex(fresh.output_key()),
                    render_hex(fresh.output_iv())
                );
                transport = Some(fresh);
            }
            b"write" => {
                let payload = parse_hex(tokens[1]);
                let quick = tokens[2] == b"1";
                let current = transport.as_mut().expect("init first");
                current.write(&payload, quick);
                let out = current.take_output();
                println!("write out={} n={}", render_hex(&out), out.len());
            }
            b"in" => {
                let payload = parse_hex(tokens[1]);
                let quick = tokens[2] == b"1";
                let pad = parse_i64(tokens[3]) as usize;
                let current = transport.as_mut().expect("init first");
                let wire = current.build_incoming(&payload, quick, pad);
                println!("in n={} bytes={}", wire.len(), render_hex(&wire));
                pending_in = wire;
            }
            b"send" => {
                let count = parse_i64(tokens[1]);
                let take = if count < 0 {
                    pending_in.len()
                } else {
                    std::cmp::min(pending_in.len(), count as usize)
                };
                let chunk: Vec<u8> = pending_in.drain(..take).collect();
                let current = transport.as_mut().expect("init first");
                current.feed(&chunk);
                println!("send n={} left={}", take, pending_in.len());
            }
            b"rawin" => {
                let bytes = parse_hex(tokens[1]);
                let current = transport.as_mut().expect("init first");
                current.feed(&bytes);
                println!("rawin n={}", bytes.len());
            }
            b"read" => {
                let current = transport.as_mut().expect("init first");
                let (size, message, quick_ack) = current.read_next();
                println!(
                    "read rc=ok size={} msg={} qa={} err=0",
                    size,
                    render_hex(&message),
                    quick_ack
                );
            }
            b"max" => {
                let current = transport.as_ref().expect("init first");
                println!(
                    "max pre={} app={}",
                    current.max_prepend_size(),
                    current.max_append_size()
                );
            }
            _ => {
                eprintln!("bad command");
                std::process::exit(2);
            }
        }
    }
}