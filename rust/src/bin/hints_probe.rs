//! Driver for the `hints` lane: the C++ oracle is
//! `tools/fixtures/hints_probe.cpp` over the real `tdutils/td/utils/Hints.cpp`.
//!
//! ```text
//! hints_probe <script.txt>
//! ```
//!
//! Script lines: `add`, `remove`, `rate`, `search`, `sempty`, `has`, `name`,
//! `size`, `words`.
//!
//! The `Hints` implementation itself (unicode search words, the transliteration
//! maps of translit.cpp, `add`/`search`) lives in the shared
//! `rust/src/telegram_hints.rs`, which `prefix_search_probe` includes as well;
//! this file only parses the script and prints the narration.

use std::env;
use std::fs;
use std::process::ExitCode;

#[allow(dead_code)]
#[path = "../unicode_tables.rs"]
mod unicode_tables;
#[path = "../telegram_hints.rs"]
mod telegram_hints;

use telegram_hints::{get_search_words, hex_or_dash, keys_to_string, Hints};

fn unhex(text: &str) -> Vec<u8> {
    if text == "-" {
        return Vec::new();
    }
    let bytes = text.as_bytes();
    let mut out = Vec::with_capacity(bytes.len() / 2);
    for pair in bytes.chunks_exact(2) {
        let digits = std::str::from_utf8(pair).unwrap();
        out.push(u8::from_str_radix(digits, 16).unwrap());
    }
    out
}

fn main() -> ExitCode {
    let args: Vec<String> = env::args().collect();
    if args.len() != 2 {
        eprintln!("usage: hints_probe <script.txt>");
        return ExitCode::from(2);
    }
    let text = match fs::read_to_string(&args[1]) {
        Ok(text) => text,
        Err(error) => {
            eprintln!("cannot read {}: {error}", args[1]);
            return ExitCode::from(2);
        }
    };
    let mut hints = Hints::new();
    for line in text.lines() {
        let parts: Vec<&str> = line.split_whitespace().collect();
        if parts.is_empty() || parts[0].starts_with('#') {
            continue;
        }
        let op = parts[0];
        match op {
            "add" => {
                let key: i64 = parts[1].parse().unwrap();
                let name = unhex(parts.get(2).copied().unwrap_or("-"));
                hints.add(key, &name);
                println!("add key={} size={}", key, hints.size());
            }
            "remove" => {
                let key: i64 = parts[1].parse().unwrap();
                hints.remove(key);
                println!("remove key={} size={}", key, hints.size());
            }
            "rate" => {
                let key: i64 = parts[1].parse().unwrap();
                let rating: i64 = parts[2].parse().unwrap();
                hints.set_rating(key, rating);
                println!("rate key={} rating={}", key, rating);
            }
            "search" | "sempty" => {
                let (query, limit) = if op == "search" {
                    (unhex(parts.get(1).copied().unwrap_or("-")), parts.get(2).map_or(0, |t| t.parse().unwrap()))
                } else {
                    (Vec::new(), parts.get(1).map_or(0, |t| t.parse().unwrap()))
                };
                let all = op == "sempty" || parts.get(3).copied().unwrap_or("") == "all";
                let (total, keys) = hints.search(&query, limit, all);
                println!(
                    "{} q={} limit={} total={} keys={}",
                    op,
                    hex_or_dash(&query),
                    limit,
                    total,
                    keys_to_string(&keys)
                );
            }
            "has" => {
                let key: i64 = parts[1].parse().unwrap();
                println!("has key={} r={}", key, hints.has_key(key) as i32);
            }
            "name" => {
                let key: i64 = parts[1].parse().unwrap();
                println!("name key={} name={}", key, hex_or_dash(&hints.key_to_string(key)));
            }
            "size" => println!("size n={}", hints.size()),
            "words" => {
                let text = unhex(parts.get(1).copied().unwrap_or("-"));
                let words = get_search_words(&text);
                let out = words.iter().map(|word| hex_or_dash(word)).collect::<Vec<_>>().join(",");
                println!("words in={} out={}", hex_or_dash(&text), if out.is_empty() { "-" } else { out.as_str() });
            }
            other => println!("unknown {other}"),
        }
    }
    ExitCode::SUCCESS
}