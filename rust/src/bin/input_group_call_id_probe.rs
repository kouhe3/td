// (Unofficial) Rust side of the `input_group_call_id` lane; the oracle is
// `tools/fixtures/input_group_call_id_probe.cpp` over the real
// `td/telegram/InputGroupCallId.{h,cpp}`.
//
// Build: cargo build --release --target x86_64-pc-windows-gnu --bin input_group_call_id_probe
// Run:   rust/target/x86_64-pc-windows-gnu/release/input_group_call_id_probe.exe <script.txt>
//        ... --check null
//
// Measured behaviour this side reproduces:
//   * `InputGroupCallId` is two int64 fields, `group_call_id_` and
//     `access_hash_`; `==`/`!=` compare ONLY `group_call_id_`, while
//     `is_identical` compares both;
//   * `is_valid()` is `group_call_id_ != 0`, independent of the access hash;
//   * `get_hash()` is `Hash<int64>()(group_call_id_)` -- td's `Hash<int64>` is
//     `randomize_hash(static_cast<uint32>(value + (value >> 32)))` with the
//     murmur3 finalizer below;
//   * `operator<<` renders `input group call <id>` with no access hash;
//   * the object constructor stores both fields for a real `inputGroupCall`,
//     leaves BOTH at zero for a wrong-class object (the `LOG(ERROR)` arm), and
//     panics on the null pointer (`CHECK(input_group_call != nullptr)`);
//   * the release profile is `panic = "abort"`, so the `--check null` arm is a
//     hard exit after the flushed `before` line, like the C++ `CHECK`.

use std::io::Write;

#[allow(dead_code)]
#[path = "../script_tokens.rs"]
mod script_tokens;

use script_tokens::{split_tokens, trim_line};

// td/generate/auto/td/telegram/telegram_api.h:
//   inputGroupCall::ID      = -659913713
//   inputGroupCallSlug::ID  = -33127873
const INPUT_GROUP_CALL_ID: i32 = -659913713;
const INPUT_GROUP_CALL_SLUG_ID: i32 = -33127873;

/// `td::InputGroupCallId`: `int64 group_call_id_ = 0; int64 access_hash_ = 0;`
/// with its two constructors and predicates. `PartialEq` is spelled out rather
/// than derived so it compares only the group call id, exactly like
/// `operator==`.
#[derive(Clone, Copy)]
struct InputGroupCallId {
    group_call_id: i64,
    access_hash: i64,
}

impl PartialEq for InputGroupCallId {
    fn eq(&self, other: &Self) -> bool {
        self.group_call_id == other.group_call_id
    }
}

impl Eq for InputGroupCallId {}

impl InputGroupCallId {
    /// `InputGroupCallId()`: both fields default to zero.
    fn empty() -> InputGroupCallId {
        InputGroupCallId { group_call_id: 0, access_hash: 0 }
    }

    /// `InputGroupCallId(int64 group_call_id, int64 access_hash)`.
    fn new(group_call_id: i64, access_hash: i64) -> InputGroupCallId {
        InputGroupCallId { group_call_id, access_hash }
    }

    /// `is_identical`: both fields, unlike `operator==`.
    fn is_identical(self, other: InputGroupCallId) -> bool {
        self.group_call_id == other.group_call_id && self.access_hash == other.access_hash
    }

    /// `is_valid()`: only the group call id.
    fn is_valid(self) -> bool {
        self.group_call_id != 0
    }

    /// `get_hash()`: `Hash<int64>()(group_call_id_)`.
    fn get_hash(self) -> u32 {
        hash_int64(self.group_call_id)
    }

    /// `get_group_call_id()`.
    fn get_group_call_id(self) -> i64 {
        self.group_call_id
    }

    /// `get_input_group_call()`: an `inputGroupCall` carrying both fields.
    fn get_input_group_call(self) -> ApiInputGroupCall {
        ApiInputGroupCall::InputGroupCall { id: self.group_call_id, access_hash: self.access_hash }
    }
}

/// `operator<<`: `"input group call " << group_call_id_`, no access hash.
impl std::fmt::Display for InputGroupCallId {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        write!(f, "input group call {}", self.group_call_id)
    }
}

/// A stand-in for `telegram_api::object_ptr<telegram_api::InputGroupCall>`:
/// the null pointer plus the two concrete subclasses the constructor branches
/// on (`inputGroupCall` stores both fields, `inputGroupCallSlug` stores a slug).
enum ApiInputGroupCall {
    Null,
    InputGroupCall { id: i64, access_hash: i64 },
    #[allow(dead_code)]
    Slug { slug: String },
}

impl ApiInputGroupCall {
    /// The generated `get_id()`, the only thing the constructor branches on.
    fn object_id(&self) -> i32 {
        match self {
            ApiInputGroupCall::Null => panic!("get_id() on a null object_ptr"),
            ApiInputGroupCall::InputGroupCall { .. } => INPUT_GROUP_CALL_ID,
            ApiInputGroupCall::Slug { .. } => INPUT_GROUP_CALL_SLUG_ID,
        }
    }
}

/// `InputGroupCallId(const object_ptr<InputGroupCall> &)`:
/// `CHECK` on null, a LOG(ERROR) and both fields left at zero on a wrong class,
/// and both fields stored verbatim for `inputGroupCall`.
fn from_object(object: &ApiInputGroupCall) -> InputGroupCallId {
    if let ApiInputGroupCall::Null = object {
        panic!("CHECK(input_group_call != nullptr) failed");
    }
    if object.object_id() != INPUT_GROUP_CALL_ID {
        return InputGroupCallId::empty();
    }
    match object {
        ApiInputGroupCall::InputGroupCall { id, access_hash } => {
            InputGroupCallId::new(*id, *access_hash)
        }
        _ => unreachable!("object_id said inputGroupCall"),
    }
}

/// tdutils/td/utils/HashTableUtils.h: `randomize_hash`.
fn randomize_hash(mut h: u32) -> u32 {
    h ^= h >> 16;
    h = h.wrapping_mul(0x85eb_ca6b);
    h ^= h >> 13;
    h = h.wrapping_mul(0xc2b2_ae35);
    h ^= h >> 16;
    h
}

/// `Hash<int64>::operator()`:
/// `randomize_hash(static_cast<uint32>(value + (value >> 32)))`.
fn hash_int64(value: i64) -> u32 {
    randomize_hash(value.wrapping_add(value >> 32) as u32)
}

/// The access hash the value would put back on the wire; the header has no
/// access-hash getter, so read it off the object the value builds.
fn wire_access_hash(value: InputGroupCallId) -> i64 {
    match value.get_input_group_call() {
        ApiInputGroupCall::InputGroupCall { access_hash, .. } => access_hash,
        _ => unreachable!("get_input_group_call builds an inputGroupCall"),
    }
}

fn parse_i64(token: &[u8]) -> i64 {
    std::str::from_utf8(token).unwrap().parse().unwrap()
}

fn parse_i64_at(tokens: &[&[u8]], index: usize) -> i64 {
    match tokens.get(index) {
        Some(token) => parse_i64(token),
        None => {
            eprintln!("missing argument");
            std::process::exit(2);
        }
    }
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    let mut out = std::io::stdout();
    if args.len() == 3 && args[1] == "--check" {
        let _ = writeln!(out, "before");
        out.flush().unwrap();
        match args[2].as_str() {
            // `CHECK(input_group_call != nullptr)` in the object constructor.
            "null" => {
                let value = from_object(&ApiInputGroupCall::Null);
                let _ = writeln!(out, "after={}", value.get_group_call_id());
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
        eprintln!("usage: input_group_call_id_probe <script.txt>");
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
            b"mk" => {
                let id = parse_i64_at(&tokens, 1);
                let hash = parse_i64_at(&tokens, 2);
                let value = InputGroupCallId::new(id, hash);
                let _ = writeln!(
                    out,
                    "mk id={} hash={} valid={} print={} hash={} get={}",
                    id,
                    hash,
                    u8::from(value.is_valid()),
                    value,
                    value.get_hash(),
                    value.get_group_call_id()
                );
            }
            b"eq" => {
                let first = InputGroupCallId::new(parse_i64_at(&tokens, 1), parse_i64_at(&tokens, 2));
                let second =
                    InputGroupCallId::new(parse_i64_at(&tokens, 3), parse_i64_at(&tokens, 4));
                let _ = writeln!(
                    out,
                    "eq eq={} ne={} ident={}",
                    u8::from(first == second),
                    u8::from(first != second),
                    u8::from(first.is_identical(second))
                );
            }
            b"tl" => {
                let id = parse_i64_at(&tokens, 1);
                let hash = parse_i64_at(&tokens, 2);
                let value = InputGroupCallId::new(id, hash);
                let object = value.get_input_group_call();
                let back = from_object(&object);
                let _ = writeln!(
                    out,
                    "tl id={} hash={} backid={} backhash={}",
                    id,
                    hash,
                    back.get_group_call_id(),
                    wire_access_hash(back)
                );
            }
            b"tlslug" => {
                let object = ApiInputGroupCall::Slug { slug: "slug".to_string() };
                let value = from_object(&object);
                let _ = writeln!(
                    out,
                    "tlslug id={} hash={} valid={} print={}",
                    value.get_group_call_id(),
                    wire_access_hash(value),
                    u8::from(value.is_valid()),
                    value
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