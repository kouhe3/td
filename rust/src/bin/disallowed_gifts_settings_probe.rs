// (Unofficial) Rust side of the `disallowed_gifts_settings` lane; the oracle is
// `tools/fixtures/disallowed_gifts_settings_probe.cpp` over the real
// `td/telegram/DisallowedGiftsSettings.{h,cpp}`.
//
// Build: cargo build --release --target x86_64-pc-windows-gnu --bin disallowed_gifts_settings_probe
// Run:   rust/target/x86_64-pc-windows-gnu/release/disallowed_gifts_settings_probe.exe <script.txt>
//
// Rules this side reproduces (docs/facts.md F410):
//   * the `acceptedGiftTypes` constructor inverts every flag, the
//     `disallowedGiftsSettings` constructor does not;
//   * `get_accepted_gift_types_object` passes the flags in the object's order
//     `(unlimited, limited, unique, from_channels, premium)` — `from_channels`
//     before `premium` — while the print string and `==` use
//     `(unlimited, limited, unique, premium, from_channels)`;
//   * `get_input_disallowed_gifts_settings` is null exactly when nothing is
//     disallowed;
//   * the default constructor is the all-allowed state.

use std::io::Write;

#[allow(dead_code)]
#[path = "../script_tokens.rs"]
mod script_tokens;

use script_tokens::{split_tokens, trim_line};

/// Field order used everywhere on this side: 0 unlimited, 1 limited, 2 unique,
/// 3 premium, 4 from channels.
#[derive(Clone, Copy)]
struct DisallowedGiftsSettings {
    disallow: [bool; 5],
}

impl DisallowedGiftsSettings {
    /// Five characters in the accepted object's own order:
    /// unlimited, limited, unique, from channels, premium.
    fn from_allowed(flags: &[u8]) -> DisallowedGiftsSettings {
        let allowed = |index: usize| flags[index] == b'1';
        DisallowedGiftsSettings {
            disallow: [!allowed(0), !allowed(1), !allowed(2), !allowed(4), !allowed(3)],
        }
    }

    /// Five characters in the wire object's order:
    /// unlimited, limited, unique, premium, from channels.
    fn from_disallowed(flags: &[u8]) -> DisallowedGiftsSettings {
        let disallowed = |index: usize| flags[index] == b'1';
        DisallowedGiftsSettings {
            disallow: [
                disallowed(0),
                disallowed(1),
                disallowed(2),
                disallowed(3),
                disallowed(4),
            ],
        }
    }

    fn allow_nothing() -> DisallowedGiftsSettings {
        DisallowedGiftsSettings { disallow: [true; 5] }
    }

    fn is_default(self) -> bool {
        self.disallow.iter().all(|value| !value)
    }

    /// `get_accepted_gift_types_object`: `from_channels` before `premium`.
    fn accepted(self) -> String {
        let flag = |value: bool| if value { "1" } else { "0" };
        format!(
            "unlimited={} limited={} unique={} fromchannels={} premium={}",
            flag(!self.disallow[0]),
            flag(!self.disallow[1]),
            flag(!self.disallow[2]),
            flag(!self.disallow[4]),
            flag(!self.disallow[3])
        )
    }

    fn input(self) -> String {
        if self.is_default() {
            return "input=null".to_string();
        }
        let mut text = String::from("input=0b");
        for value in self.disallow {
            text.push(if value { '1' } else { '0' });
        }
        text
    }

    /// `operator<<`: only the allowed kinds, in the print order.
    fn print(self) -> String {
        let names = ["(unlimited)", "(limited)", "(unique)", "(premium)", "(from channels)"];
        let mut text = String::new();
        for index in 0..5 {
            if !self.disallow[index] {
                text.push_str(names[index]);
            }
        }
        text
    }
}

impl PartialEq for DisallowedGiftsSettings {
    fn eq(&self, other: &Self) -> bool {
        self.disallow == other.disallow
    }
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    let mut out = std::io::stdout();
    if args.len() != 2 {
        eprintln!("usage: disallowed_gifts_settings_probe <script.txt>");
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
            b"td" => {
                let flags = tokens[1];
                let settings = DisallowedGiftsSettings::from_allowed(flags);
                let _ = writeln!(
                    out,
                    "td flags={} {} default={} print={} {}",
                    String::from_utf8_lossy(flags),
                    settings.accepted(),
                    settings.is_default() as u8,
                    settings.print(),
                    settings.input()
                );
            }
            b"api" => {
                let flags = tokens[1];
                let settings = DisallowedGiftsSettings::from_disallowed(flags);
                let _ = writeln!(
                    out,
                    "api flags={} {} default={} print={} {}",
                    String::from_utf8_lossy(flags),
                    settings.accepted(),
                    settings.is_default() as u8,
                    settings.print(),
                    settings.input()
                );
            }
            b"nothing" => {
                let settings = DisallowedGiftsSettings::allow_nothing();
                let _ = writeln!(
                    out,
                    "nothing {} default={} print={} {}",
                    settings.accepted(),
                    settings.is_default() as u8,
                    settings.print(),
                    settings.input()
                );
            }
            b"plain" => {
                let settings = DisallowedGiftsSettings { disallow: [false; 5] };
                let _ = writeln!(
                    out,
                    "plain {} default={} print={} {}",
                    settings.accepted(),
                    settings.is_default() as u8,
                    settings.print(),
                    settings.input()
                );
            }
            b"eq" => {
                let left = DisallowedGiftsSettings::from_allowed(tokens[1]);
                let right = DisallowedGiftsSettings::from_allowed(tokens[2]);
                let _ = writeln!(out, "eq={} ne={}", (left == right) as u8, (left != right) as u8);
            }
            other => {
                eprintln!("unknown command {}", String::from_utf8_lossy(other));
                std::process::exit(2);
            }
        }
    }
}