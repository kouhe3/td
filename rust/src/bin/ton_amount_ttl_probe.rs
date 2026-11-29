// (Unofficial) Rust side of the `ton_amount_ttl` lane; the oracle is
// `tools/fixtures/ton_amount_ttl_probe.cpp` over the real
// `td/telegram/TonAmount.{h,cpp}` and `td/telegram/MessageTtl.{h,cpp}`.
//
// Build: cargo build --release --target x86_64-pc-windows-gnu --bin ton_amount_ttl_probe
// Run:   rust/target/x86_64-pc-windows-gnu/release/ton_amount_ttl_probe.exe <script.txt>
//
// Rules this side reproduces (docs/facts.md F391):
//   * `TonAmount::get_ton_count` clamps to `1 << 51` on both sides, and a
//     negative amount that is not allowed collapses to 0;
//   * `MessageTtl` zeroes a negative period inside the constructor, so both
//     accessors read 0 afterwards;
//   * neither face has a CHECK or UNREACHABLE path.

use std::io::Write;

#[allow(dead_code)]
#[path = "../script_tokens.rs"]
mod script_tokens;

use script_tokens::{split_tokens, trim_line};

const MAX_TON_AMOUNT: i64 = 1 << 51;

/// `td::TonAmount`.
#[derive(Clone, Copy, PartialEq, Eq)]
struct TonAmount {
    ton_amount: i64,
}

impl TonAmount {
    fn new() -> TonAmount {
        TonAmount { ton_amount: 0 }
    }

    /// The `telegram_api::starsTonAmount` constructor; a null object stays 0.
    fn from_object(value: Option<i64>, allow_negative: bool) -> TonAmount {
        match value {
            Some(amount) => TonAmount {
                ton_amount: TonAmount::get_ton_count(amount, allow_negative),
            },
            None => TonAmount::new(),
        }
    }

    /// `get_ton_count`: a closed interval clamp.
    fn get_ton_count(amount: i64, allow_negative: bool) -> i64 {
        if amount < 0 {
            if !allow_negative {
                return 0;
            }
            if amount < -MAX_TON_AMOUNT {
                return -MAX_TON_AMOUNT;
            }
        } else if amount > MAX_TON_AMOUNT {
            return MAX_TON_AMOUNT;
        }
        amount
    }

    fn is_positive(self) -> bool {
        self.ton_amount > 0
    }

    /// `operator<<`.
    fn print(self) -> String {
        format!("{} TON", self.ton_amount)
    }
}

/// `td::MessageTtl`.
#[derive(Clone, Copy, PartialEq, Eq)]
struct MessageTtl {
    period: i32,
}

impl MessageTtl {
    /// The constructor takes a `source` only for the error log.
    fn new(period: i32) -> MessageTtl {
        MessageTtl {
            period: period.max(0),
        }
    }

    fn is_empty(self) -> bool {
        self.period == 0
    }

    fn get_message_auto_delete_time_object(self) -> i32 {
        self.period.max(0)
    }

    fn get_input_ttl_period(self) -> i32 {
        self.period
    }

    /// `operator<<`.
    fn print(self) -> String {
        format!("MessageTtl[{}]", self.period)
    }
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    let mut out = std::io::stdout();
    if args.len() != 2 {
        eprintln!("usage: ton_amount_ttl_probe <script.txt>");
        std::process::exit(2);
    }

    let script = std::fs::read(&args[1]).expect("cannot read script");
    for raw_line in script.split(|c| *c == b'\n') {
        let line = trim_line(raw_line);
        if line.is_empty() || line[0] == b'#' {
            continue;
        }
        let tokens = split_tokens(line);
        let text = |token: &[u8]| std::str::from_utf8(token).unwrap().to_string();
        let number = |token: &[u8]| -> i64 { text(token).parse().unwrap() };
        let small = |token: &[u8]| -> i32 { text(token).parse().unwrap() };
        let flag = |token: &[u8]| -> bool { small(token) != 0 };
        match tokens[0] {
            b"toncount" => {
                let amount = number(tokens[1]);
                let allow = flag(tokens[2]);
                let _ = writeln!(
                    out,
                    "toncount={} allow={} count={}",
                    amount,
                    allow as u8,
                    TonAmount::get_ton_count(amount, allow)
                );
            }
            b"tonobj" => {
                let amount = number(tokens[1]);
                let allow = flag(tokens[2]);
                let object = TonAmount::from_object(Some(amount), allow);
                let _ = writeln!(
                    out,
                    "tonobj={} allow={} value={} positive={} print={}",
                    amount,
                    allow as u8,
                    object.ton_amount,
                    object.is_positive() as u8,
                    object.print()
                );
            }
            b"tonnull" => {
                let object = TonAmount::from_object(None, true);
                let _ = writeln!(
                    out,
                    "tonnull value={} positive={} print={}",
                    object.ton_amount,
                    object.is_positive() as u8,
                    object.print()
                );
            }
            b"toneq" => {
                let left_value = number(tokens[1]);
                let right_value = number(tokens[2]);
                let left = TonAmount::from_object(Some(left_value), true);
                let right = TonAmount::from_object(Some(right_value), true);
                let _ = writeln!(
                    out,
                    "toneq={},{} eq={} ne={}",
                    left_value,
                    right_value,
                    (left == right) as u8,
                    (left != right) as u8
                );
            }
            b"ttl" => {
                let period = small(tokens[1]);
                let ttl = MessageTtl::new(period);
                let _ = writeln!(
                    out,
                    "ttl={} empty={} obj={} input={} print={}",
                    period,
                    ttl.is_empty() as u8,
                    ttl.get_message_auto_delete_time_object(),
                    ttl.get_input_ttl_period(),
                    ttl.print()
                );
            }
            b"ttleq" => {
                let left_value = small(tokens[1]);
                let right_value = small(tokens[2]);
                let left = MessageTtl::new(left_value);
                let right = MessageTtl::new(right_value);
                let _ = writeln!(
                    out,
                    "ttleq={},{} eq={}",
                    left_value,
                    right_value,
                    (left == right) as u8
                );
            }
            other => {
                eprintln!("unknown command {}", String::from_utf8_lossy(other));
                std::process::exit(2);
            }
        }
    }
}