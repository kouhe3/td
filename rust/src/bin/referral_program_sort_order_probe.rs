// (Unofficial) Rust side of the `referral_program_sort_order` lane; the oracle
// is `tools/fixtures/referral_program_sort_order_probe.cpp` over the real
// `td/telegram/ReferralProgramSortOrder.{h,cpp}`.
//
// Build: cargo build --release --target x86_64-pc-windows-gnu \
//            --bin referral_program_sort_order_probe
// Run:   rust/target/x86_64-pc-windows-gnu/release/referral_program_sort_order_probe.exe <script.txt>
//        ... --check forge
//
// Measured behaviour this side reproduces:
//   * `td::ReferralProgramSortOrder` is
//     `enum class ReferralProgramSortOrder : int32 { Profitability, Date, Revenue }`
//     (0, 1, 2);
//   * the nullptr arm is Profitability, and the three td_api classes map
//     injectively: affiliateProgramSortOrderProfitability -> 0,
//     affiliateProgramSortOrderCreationDate -> 1,
//     affiliateProgramSortOrderRevenue -> 2 (`Date` and `Revenue` are separate
//     rows, not re-derived from the class declaration order);
//   * any other get_id() hits the `default:` UNREACHABLE, reached by a forged
//     object_ptr<AffiliateProgramSortOrder> that really holds a
//     stickerTypeMask vtable (get_id() -1765394796). The release profile is
//     `panic = "abort"`, so it is a hard exit after the flushed `rsoforge` /
//     `before` line, like the C++ UNREACHABLE.

use std::io::Write;

#[allow(dead_code)]
#[path = "../script_tokens.rs"]
mod script_tokens;

use script_tokens::{split_tokens, trim_line};

// td/generate/auto/td/telegram/td_api.h:
//   affiliateProgramSortOrderProfitability::ID = -1963282585
//   affiliateProgramSortOrderCreationDate::ID  = -1558628083
//   affiliateProgramSortOrderRevenue::ID       = 1923269304
// and, for the forged check case, stickerTypeMask::ID = -1765394796.
const PROFITABILITY_ID: i32 = -1963282585;
const CREATION_DATE_ID: i32 = -1558628083;
const REVENUE_ID: i32 = 1923269304;
const STICKER_TYPE_MASK_ID: i32 = -1765394796;

/// `td::ReferralProgramSortOrder`:
/// `enum class ReferralProgramSortOrder : int32 { Profitability, Date, Revenue }`.
/// Kept as a raw int so an unknown value is representable and each function's
/// `UNREACHABLE` arm stays reachable, exactly like `static_cast<...>` in C++.
#[derive(Clone, Copy)]
struct ReferralProgramSortOrder(i32);

impl ReferralProgramSortOrder {
    const PROFITABILITY: ReferralProgramSortOrder = ReferralProgramSortOrder(0);
    const DATE: ReferralProgramSortOrder = ReferralProgramSortOrder(1);
    const REVENUE: ReferralProgramSortOrder = ReferralProgramSortOrder(2);

    /// The name table this lane owns; the enum member order is pinned by it.
    fn name(self) -> &'static str {
        match self.0 {
            0 => "Profitability",
            1 => "Date",
            2 => "Revenue",
            other => panic!("ReferralProgramSortOrder({}): UNREACHABLE", other),
        }
    }
}

/// `get_referral_program_sort_order(const object_ptr<AffiliateProgramSortOrder> &)`:
/// nullptr is Profitability, otherwise the switch is over `order->get_id()`.
fn from_td_api(object: Option<i32>) -> ReferralProgramSortOrder {
    let Some(id) = object else {
        return ReferralProgramSortOrder::PROFITABILITY;
    };
    match id {
        PROFITABILITY_ID => ReferralProgramSortOrder::PROFITABILITY,
        CREATION_DATE_ID => ReferralProgramSortOrder::DATE,
        REVENUE_ID => ReferralProgramSortOrder::REVENUE,
        other => panic!("get_referral_program_sort_order(id {}): UNREACHABLE", other),
    }
}

/// The three td_api classes (as their `get_id()`) by script index.
fn make_order_object(token: &[u8]) -> i32 {
    match token {
        b"0" => PROFITABILITY_ID,
        b"1" => CREATION_DATE_ID,
        b"2" => REVENUE_ID,
        other => panic!("bad rso token {}", String::from_utf8_lossy(other)),
    }
}

fn parse_i32(token: &[u8]) -> i32 {
    std::str::from_utf8(token).unwrap().parse().unwrap()
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    let mut out = std::io::stdout();
    if args.len() == 3 && args[1] == "--check" {
        let _ = writeln!(out, "before");
        out.flush().unwrap();
        match args[2].as_str() {
            "forge" => {
                // `get_referral_program_sort_order` over an
                // object_ptr<AffiliateProgramSortOrder> that really holds a
                // td_api::stickerTypeMask -> default arm.
                let _ = writeln!(
                    out,
                    "after={}",
                    from_td_api(Some(STICKER_TYPE_MASK_ID)).0
                );
            }
            other => {
                eprintln!("unknown check case {}", other);
                std::process::exit(2);
            }
        }
        out.flush().unwrap();
        return;
    }
    if args.len() != 2 {
        eprintln!("usage: referral_program_sort_order_probe <script.txt>");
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
            b"rso" => {
                let index = parse_i32(tokens[1]);
                let order = from_td_api(Some(make_order_object(tokens[1])));
                let _ = writeln!(
                    out,
                    "rso n={} enum={} name={}",
                    index,
                    order.0,
                    order.name()
                );
            }
            b"rsonull" => {
                let order = from_td_api(None);
                let _ = writeln!(out, "rsonull enum={} name={}", order.0, order.name());
            }
            b"rsoforge" => {
                let _ = writeln!(out, "rsoforge");
                out.flush().unwrap();
                let _ = writeln!(
                    out,
                    "rsoforge enum={}",
                    from_td_api(Some(STICKER_TYPE_MASK_ID)).0
                );
            }
            _ => {
                eprintln!("bad command");
                std::process::exit(2);
            }
        }
    }
    out.flush().unwrap();
}