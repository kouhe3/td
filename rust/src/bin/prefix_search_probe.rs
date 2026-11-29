// (Unofficial) Rust side of the `prefix_search` lane; the oracle is
// `tools/fixtures/prefix_search_probe.cpp` over
// `td/telegram/misc.cpp::search_strings_by_prefix`, which is the only face of
// this lane — the `Hints` index behind it is judged by the `hints` lane and is
// reused here from `rust/src/telegram_hints.rs`.
//
// Build: cargo build --release --target x86_64-pc-windows-gnu --bin prefix_search_probe
// Run:   rust/target/x86_64-pc-windows-gnu/release/prefix_search_probe.exe <script.txt>
//        (no `--check`: the wrapper reaches no CHECK, `narrow_cast` truncates)
//
// Commands (payloads are `hex-<bytes>`; `-` is the empty string):
//   str <name>                    append one string      -> `str i=… n=…`
//   clear                         drop every string      -> `clear n=0`
//   search <query> <limit> <all>  one wrapper call       -> `search q=… limit=…
//                                    all=… total=… n=… keys=…`
//
// `search_strings_by_prefix` is transcribed literally: entry `i` is added under
// the key `i` with the name `str.empty() ? " " : str`, its rating is `i`, and
// both the total count and the keys are narrowed with `as i32` exactly like
// `narrow_cast<int32>`. So the printed keys are ascending indices and `total`
// is the pre-limit match count (docs/facts.md F316).

use std::env;
use std::fs;
use std::process::ExitCode;

#[allow(dead_code)]
#[path = "../unicode_tables.rs"]
mod unicode_tables;
#[allow(dead_code)]
#[path = "../telegram_hints.rs"]
mod telegram_hints;
#[allow(dead_code)]
#[path = "../script_tokens.rs"]
mod script_tokens;

use script_tokens::{parse_flag, parse_name, split_tokens, trim_line};
use telegram_hints::{hex_or_dash, keys_to_string, Hints};

/// `td::search_strings_by_prefix` — `misc.cpp` verbatim, `Hints` included.
fn search_strings_by_prefix(
    strings: &[Vec<u8>],
    query: &[u8],
    limit: i32,
    return_all_for_empty_query: bool,
) -> (i32, Vec<i32>) {
    let mut hints = Hints::new();
    for (index, name) in strings.iter().enumerate() {
        let key = index as i64;
        hints.add(key, if name.is_empty() { b" " } else { name.as_slice() });
        hints.set_rating(key, key);
    }
    let (total_count, keys) = hints.search(query, limit, return_all_for_empty_query);
    (total_count as i32, keys.into_iter().map(|key| key as i32).collect())
}

fn parse_int(token: &[u8]) -> i32 {
    std::str::from_utf8(token).unwrap().parse().unwrap()
}

fn main() -> ExitCode {
    let args: Vec<String> = env::args().collect();
    if args.len() != 2 {
        eprintln!("usage: prefix_search_probe <script.txt>");
        return ExitCode::from(2);
    }
    let script = match fs::read(&args[1]) {
        Ok(script) => script,
        Err(error) => {
            eprintln!("cannot read {}: {error}", args[1]);
            return ExitCode::from(2);
        }
    };
    let mut strings: Vec<Vec<u8>> = Vec::new();
    for raw_line in script.split(|c| *c == b'\n') {
        let line = trim_line(raw_line);
        if line.is_empty() || line[0] == b'#' {
            continue;
        }
        let tokens = split_tokens(line);
        match tokens[0] {
            b"str" => {
                strings.push(parse_name(tokens[1]));
                println!("str i={} n={}", strings.len() - 1, strings.len());
            }
            b"clear" => {
                strings.clear();
                println!("clear n=0");
            }
            b"search" => {
                let query = parse_name(tokens[1]);
                let limit = parse_int(tokens[2]);
                let all = parse_flag(tokens[3]);
                let (total, keys) = search_strings_by_prefix(&strings, &query, limit, all);
                println!(
                    "search q={} limit={} all={} total={} n={} keys={}",
                    hex_or_dash(&query),
                    limit,
                    all as u8,
                    total,
                    keys.len(),
                    keys_to_string(&keys)
                );
            }
            other => {
                eprintln!("unknown command {:?}", String::from_utf8_lossy(other));
                return ExitCode::from(2);
            }
        }
    }
    ExitCode::SUCCESS
}