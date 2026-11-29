// (Unofficial) Rust side of the `birthdate` lane; the oracle is
// `tools/fixtures/birthdate_probe.cpp` over the real
// `td/telegram/Birthdate.{h,cpp}`.
//
// Build: cargo build --release --target x86_64-pc-windows-gnu --bin birthdate_probe
// Run:   rust/target/x86_64-pc-windows-gnu/release/birthdate_probe.exe <script.txt>
//
// Rules this side reproduces (docs/facts.md F411):
//   * `init` zeroes a year outside `[1800, 3000]` **before** validating the day,
//     so the day is checked against `days_in_month(0, month)` for rejected
//     years, and year 0 is a leap year;
//   * the month is rejected before `days_in_month` is consulted, which is why
//     month 0 never indexes the table at `-1`;
//   * the packed value is `day | (month << 5) | (year << 9)`, read back with the
//     masks `& 31`, `>> 5 & 15`, `>> 9`;
//   * the `telegram_api::birthday` constructor ignores its `flags_`, and
//     `get_input_birthday` sets `YEAR_MASK` from the *stored* year;
//   * every rejection is the empty object (`birthdate_ == 0`), which prints as
//     `unknown birthdate`.

use std::fmt::Write as _;
use std::io::Write;

#[allow(dead_code)]
#[path = "../script_tokens.rs"]
mod script_tokens;

use script_tokens::{split_tokens, trim_line};

/// `telegram_api::birthday::YEAR_MASK`.
const YEAR_MASK: i32 = 1;

fn is_leap(year: i32) -> bool {
    year % 4 == 0 && (year % 100 != 0 || year % 400 == 0)
}

/// `HttpDate::days_in_month`, called only with `1 <= month <= 12`.
fn days_in_month(year: i32, month: i32) -> i32 {
    const CNT: [i32; 12] = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31];
    CNT[(month - 1) as usize] + i32::from(month == 2 && is_leap(year))
}

/// `td::Birthdate`.
#[derive(Clone, Copy, PartialEq)]
struct Birthdate {
    birthdate: i32,
}

impl Birthdate {
    fn new() -> Birthdate {
        Birthdate { birthdate: 0 }
    }

    /// Both `object_ptr` constructors funnel through here; a null object
    /// returns without touching the state.
    fn from_parts(day: Option<i32>, month: i32, year: i32) -> Birthdate {
        let mut birthdate = Birthdate::new();
        if let Some(day) = day {
            birthdate.init(day, month, year);
        }
        birthdate
    }

    fn init(&mut self, day: i32, month: i32, year: i32) {
        let year = if year < 1800 || year > 3000 { 0 } else { year };
        if month <= 0 || month > 12 || day <= 0 || day > days_in_month(year, month) {
            return;
        }
        self.birthdate = day | (month << 5) | (year << 9);
    }

    fn is_empty(self) -> bool {
        self.birthdate == 0
    }

    fn day(self) -> i32 {
        self.birthdate & 31
    }

    fn month(self) -> i32 {
        (self.birthdate >> 5) & 15
    }

    fn year(self) -> i32 {
        self.birthdate >> 9
    }

    /// `get_birthdate_object`: `None` is the null `object_ptr`.
    fn object(self) -> Option<(i32, i32, i32)> {
        if self.is_empty() {
            None
        } else {
            Some((self.day(), self.month(), self.year()))
        }
    }

    /// `get_input_birthday`: `(flags, day, month, year)`.
    fn input(self) -> (i32, i32, i32, i32) {
        let year = self.year();
        let flags = if year != 0 { YEAR_MASK } else { 0 };
        (flags, self.day(), self.month(), year)
    }

    /// `operator<<`: the year is printed only when it reads back non-zero.
    fn render(self) -> String {
        if self.is_empty() {
            return "unknown birthdate".to_string();
        }
        let year = self.year();
        let mut text = format!("birthdate {}.{}", self.day(), self.month());
        if year != 0 {
            let _ = write!(text, ".{}", year);
        }
        text
    }
}

fn hex_of(text: &str) -> String {
    if text.is_empty() {
        return "-".to_string();
    }
    let mut hex = String::with_capacity(text.len() * 2);
    for byte in text.bytes() {
        let _ = write!(hex, "{:02x}", byte);
    }
    hex
}

fn number(token: &[u8]) -> i32 {
    std::str::from_utf8(token)
        .expect("bad integer")
        .parse::<i32>()
        .expect("bad integer")
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    if args.len() != 2 {
        eprintln!("usage: birthdate_probe <script.txt>");
        std::process::exit(2);
    }

    let script = std::fs::read(&args[1]).expect("cannot read script");
    let mut out = std::io::BufWriter::new(std::io::stdout());

    for raw_line in script.split(|c| *c == b'\n') {
        let line = trim_line(raw_line);
        if line.is_empty() || line[0] == b'#' {
            continue;
        }
        let tokens = split_tokens(line);
        match tokens[0] {
            b"td" => emit(
                &mut out,
                "td",
                Birthdate::from_parts(Some(number(tokens[1])), number(tokens[2]), number(tokens[3])),
            ),
            b"api" => emit(
                &mut out,
                "api",
                Birthdate::from_parts(Some(number(tokens[2])), number(tokens[3]), number(tokens[4])),
            ),
            b"empty" => emit(&mut out, "empty", Birthdate::new()),
            b"nulltd" => emit(&mut out, "nulltd", Birthdate::from_parts(None, 0, 0)),
            b"nullapi" => emit(&mut out, "nullapi", Birthdate::from_parts(None, 0, 0)),
            b"eqtd" => {
                let left = Birthdate::from_parts(Some(number(tokens[1])), number(tokens[2]), number(tokens[3]));
                let right = Birthdate::from_parts(Some(number(tokens[4])), number(tokens[5]), number(tokens[6]));
                let _ = writeln!(out, "eqtd eq={} ne={}", (left == right) as u8, (left != right) as u8);
            }
            b"eqta" => {
                let left = Birthdate::from_parts(Some(number(tokens[2])), number(tokens[3]), number(tokens[4]));
                // token 5 is the `api` side's flags_, which the constructor ignores.
                let right = Birthdate::from_parts(Some(number(tokens[6])), number(tokens[7]), number(tokens[8]));
                let _ = writeln!(out, "eqta eq={} ne={}", (left == right) as u8, (left != right) as u8);
            }
            other => {
                let _ = out.flush();
                eprintln!("unknown command {}", String::from_utf8_lossy(other));
                std::process::exit(2);
            }
        }
    }
}

fn emit<W: Write>(out: &mut W, src: &str, birthdate: Birthdate) {
    let object = match birthdate.object() {
        None => "null".to_string(),
        Some((day, month, year)) => format!("{}.{}.{}", day, month, year),
    };
    let (flags, day, month, year) = birthdate.input();
    let _ = writeln!(
        out,
        "bd src={} empty={} obj={} in=flags:{}:{}.{}.{} print={}",
        src,
        birthdate.is_empty() as u8,
        object,
        flags,
        day,
        month,
        year,
        hex_of(&birthdate.render())
    );
}