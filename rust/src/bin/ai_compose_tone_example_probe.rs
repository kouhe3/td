// (Unofficial) Rust side of the `ai_compose_tone_example` lane; the oracle is
// `tools/fixtures/ai_compose_tone_example_probe.cpp` over the real
// `td/telegram/AiComposeToneExample.{h,cpp}`.
//
// Build: cargo build --release --target x86_64-pc-windows-gnu --bin ai_compose_tone_example_probe
// Run:   rust/target/x86_64-pc-windows-gnu/release/ai_compose_tone_example_probe.exe <script.txt>
//
// Measured behaviour this side reproduces:
//   1. the constructor runs each side through `get_formatted_text(nullptr,
//      textWithEntities, skip_media_timestamps = true, skip_trim = false,
//      source)` -- the same pipeline as `TermsOfService`, except that the
//      server entity list may be non-empty, so `fix_formatted_text` takes its
//      entity path (`check_utf8` + bounds + `remove_empty_entities` +
//      `fix_entities` + `clean_input_string_with_entities`) instead of the
//      `clean_input_string` fast path;
//   2. `is_empty()` is the AND of the two `FormattedText::is_empty()`, and
//      `FormattedText::is_empty()` is only `text.empty()` -- entities never
//      enter it, so an entity-carrying text that cleans down to nothing is
//      empty;
//   3. the object getter returns `None` iff `is_empty()`, otherwise
//      `textCompositionStyleExample(formattedText(from), formattedText(to))`
//      (`get_formatted_text_object(..., skip_bot_commands = true,
//      max_media_timestamp = -1)`, which passes every entity kind this grammar
//      can build straight through);
//   4. `operator==` compares `from_text_` and `to_text_`, and
//      `FormattedText::operator==` compares the text bytes AND the entity
//      vectors, so equal texts with different entities are unequal.
//
// The text pipeline is the same subset `terms_of_service_probe.rs` carries
// (`clean_input_string`, `replace_offending_characters`, `strip_empty_characters`
// as `is_empty_string`); the entity half is transcribed from
// `MessageEntity.cpp` for the six entity kinds the grammar can build (`bold`,
// `italic`, `underline`, `strikethrough`, `spoiler`, `code`), which makes
// `is_blockquote` and `is_continuous` false and keeps the blockquote bucket of
// `fix_entities` provably empty (asserted, not silently dropped):
//   * `sort_entities` is `(offset asc, length desc, type priority asc)` with the
//     C++ priorities (Code 20, Bold 90, Italic 91, Underline 92,
//     Strikethrough 93, Spoiler 94);
//   * `are_entities_valid` is the fast-path predicate: sorted, nested only
//     inside a non-splittable parent, no same type nested, no `code` inside
//     anything, no splittable parent and no same-type overlap;
//   * the slow path is `remove_intersecting_entities` over the non-splittable
//     bucket plus `resplit_entities` -> `split_entities`, which cuts splittable
//     entities around `code` (and drops the part that would cover it, because a
//     pre entity removes nested splittable output) and merges same-type
//     adjacency;
//   * `clean_input_string_with_entities` recomputes entity offsets/lengths in
//     UTF-16 units while control bytes become spaces and `\r`, U+2028..U+202E,
//     U+0333/U+033F/U+034A disappear; entity bounds are validated first
//     (`0..=1000000`) and an entity beginning or ending inside a surrogate pair
//     is a 400 error (the C++ `CHECK` there is only reachable for a jump of
//     more than one unit, which the loop cannot make);
//   * `remove_invalid_entities` reports the last non-whitespace UTF-16 offset
//     (`-1` when the text is all spaces/newlines, which clears both text and
//     entities through `allow_empty`), and the rtrim/ltrim then clamp and shift
//     the entities;
//   * `is_empty_string` clears text made only of spaces and empty characters
//     (`allow_empty_string = false`), and the 35000-byte limit truncates on a
//     UTF-8 boundary and drops entities past the new UTF-16 length.
//
// One documented gap: `get_formatted_text`'s error fallback re-scans the text
// with `find_entities(text, true, true)`. That scan is NOT mirrored (it is the
// whole URL/mention/hashtag/phone/date recogniser); this side emits no
// entities there. The corpus keeps every fallback text free of each pattern the
// scan recognises, so a recognised entity would surface as a `fent`/`tent`
// mismatch instead of being papered over -- and a text that pairs a
// recognisable pattern with a rejected entity stays `unmeasured`.
//
// Commands: `ace <from> <fents> <to> <tents>`, `acenull`, and
// `cmp <fromA> <fentsA> <toA> <tentsA> <fromB> <fentsB> <toB> <tentsB>`.
// Payloads are `-` (empty), `hex-<digits>`, or a bare even-length hex string;
// entity lists are `-` or `<kind>:<offset>:<length>` comma lists. Output:
//   ace empty=<0|1> obj=null
//   ace empty=0 obj=<int32 class id> from=<hex> fent=<n> to=<hex> tent=<n>
//   cmp eq=<0|1> ne=<0|1>

use std::io::Write;

#[allow(dead_code)]
#[path = "../script_tokens.rs"]
mod script_tokens;

use script_tokens::{hex_digit, split_tokens, trim_line};

/// `td::td_api::textCompositionStyleExample::ID`.
const TEXT_COMPOSITION_STYLE_EXAMPLE_ID: i32 = -43329922;


#[allow(dead_code)]
#[path = "../telegram_formatted_text.rs"]
mod telegram_formatted_text;

#[allow(dead_code)]
#[path = "../tl_binary.rs"]
mod tl_binary;

use telegram_formatted_text::{
    get_formatted_text, Entity, EntityType, FormattedText, FormattedTextObject,
};

/// `td::td_api::textCompositionStyleExample`.
struct TextCompositionStyleExampleObject {
    source_text: FormattedTextObject,
    result_text: FormattedTextObject,
}

impl TextCompositionStyleExampleObject {
    fn get_id(&self) -> i32 {
        TEXT_COMPOSITION_STYLE_EXAMPLE_ID
    }
}

/// `td::AiComposeToneExample`: two `FormattedText`s.
struct AiComposeToneExample {
    from_text: FormattedText,
    to_text: FormattedText,
}

impl AiComposeToneExample {
    /// `AiComposeToneExample() = default;`
    fn new() -> Self {
        Self { from_text: FormattedText::default(), to_text: FormattedText::default() }
    }

    /// `AiComposeToneExample(telegram_api::object_ptr<aiComposeToneExample> &&)`.
    fn from_api(from: &[u8], from_entities: Vec<Entity>, to: &[u8], to_entities: Vec<Entity>) -> Self {
        Self { from_text: get_formatted_text(from, from_entities), to_text: get_formatted_text(to, to_entities) }
    }

    fn is_empty(&self) -> bool {
        self.from_text.is_empty() && self.to_text.is_empty()
    }

    /// `get_text_composition_style_example_object()`.
    fn get_text_composition_style_example_object(&self) -> Option<TextCompositionStyleExampleObject> {
        if self.is_empty() {
            return None;
        }
        Some(TextCompositionStyleExampleObject {
            source_text: FormattedTextObject::from_formatted_text(&self.from_text),
            result_text: FormattedTextObject::from_formatted_text(&self.to_text),
        })
    }
}

impl PartialEq for AiComposeToneExample {
    fn eq(&self, other: &Self) -> bool {
        self.from_text == other.from_text && self.to_text == other.to_text
    }
}

fn parse_i32(token: &[u8]) -> i32 {
    // strtoll + a narrowing cast, like the C++ probe: INT32_MIN/MAX and the
    // out-of-range magnitudes both survive
    std::str::from_utf8(token).unwrap().parse::<i64>().unwrap() as i32
}

fn decode_hex(token: &[u8]) -> Vec<u8> {
    let token = match token {
        b"-" => return Vec::new(),
        token if token.len() > 4 && &token[..4] == b"hex-" => &token[4..],
        token => token,
    };
    if token.len() % 2 != 0 {
        eprintln!("odd-length hex token");
        std::process::exit(2);
    }
    let mut result = Vec::with_capacity(token.len() / 2);
    for pair in token.chunks(2) {
        let hi = match hex_digit(pair[0]) {
            Some(value) => value,
            None => {
                eprintln!("bad hex digit");
                std::process::exit(2);
            }
        };
        let lo = match hex_digit(pair[1]) {
            Some(value) => value,
            None => {
                eprintln!("bad hex digit");
                std::process::exit(2);
            }
        };
        result.push((hi << 4) | lo);
    }
    result
}

fn make_entity(spec: &[u8]) -> Entity {
    let parts = script_tokens::split(spec, b':');
    if parts.len() != 3 {
        eprintln!("bad entity spec");
        std::process::exit(2);
    }
    let type_ = match parts[0] {
        b"bold" => EntityType::Bold,
        b"italic" => EntityType::Italic,
        b"underline" => EntityType::Underline,
        b"strikethrough" => EntityType::Strikethrough,
        b"spoiler" => EntityType::Spoiler,
        b"code" => EntityType::Code,
        _ => {
            eprintln!("bad entity kind");
            std::process::exit(2);
        }
    };
    Entity { type_, offset: parse_i32(parts[1]), length: parse_i32(parts[2]) }
}

fn parse_entities(token: &[u8]) -> Vec<Entity> {
    if token == b"-" {
        return Vec::new();
    }
    // `td::full_split` yields an empty last spec for a trailing comma, so the
    // C++ probe exits with "bad entity spec"; `script_tokens::split` drops it
    if token.last() == Some(&b',') {
        eprintln!("bad entity spec");
        std::process::exit(2);
    }
    script_tokens::split(token, b',').into_iter().map(make_entity).collect()
}

fn append_hex(out: &mut Vec<u8>, bytes: &[u8]) {
    const DIGITS: &[u8; 16] = b"0123456789abcdef";
    for &byte in bytes {
        out.push(DIGITS[(byte >> 4) as usize]);
        out.push(DIGITS[(byte & 0x0f) as usize]);
    }
}

fn append_ace(out: &mut Vec<u8>, example: &AiComposeToneExample) {
    match example.get_text_composition_style_example_object() {
        None => {
            out.extend_from_slice(format!("ace empty={} obj=null\n", example.is_empty() as i32).as_bytes());
        }
        Some(object) => {
            out.extend_from_slice(
                format!("ace empty={} obj={} from=", example.is_empty() as i32, object.get_id()).as_bytes(),
            );
            append_hex(out, &object.source_text.text);
            out.extend_from_slice(format!(" fent={} to=", object.source_text.entities.len()).as_bytes());
            append_hex(out, &object.result_text.text);
            out.extend_from_slice(format!(" tent={}\n", object.result_text.entities.len()).as_bytes());
        }
    }
}

/// One `ace` spec: four tokens.
fn example_from_tokens(tokens: &[&[u8]]) -> AiComposeToneExample {
    let from = decode_hex(tokens[0]);
    let from_entities = parse_entities(tokens[1]);
    let to = decode_hex(tokens[2]);
    let to_entities = parse_entities(tokens[3]);
    AiComposeToneExample::from_api(&from, from_entities, &to, to_entities)
}

fn main() {
    let mut args = std::env::args_os().skip(1);
    let path = match args.next() {
        Some(path) => path,
        None => {
            eprintln!("usage: ai_compose_tone_example_probe <script.txt>");
            std::process::exit(2);
        }
    };
    let script = match std::fs::read(&path) {
        Ok(script) => script,
        Err(error) => {
            eprintln!("cannot read {:?}: {}", path, error);
            std::process::exit(2);
        }
    };

    let mut out: Vec<u8> = Vec::new();
    for raw_line in script.split(|c| *c == b'\n') {
        let line = trim_line(raw_line);
        if line.is_empty() || line[0] == b'#' {
            continue;
        }
        let tokens = split_tokens(line);
        match tokens[0] {
            b"ace" => {
                if tokens.len() != 5 {
                    eprintln!("bad ace command");
                    std::process::exit(2);
                }
                append_ace(&mut out, &example_from_tokens(&tokens[1..5]));
            }
            b"acenull" => {
                if tokens.len() != 1 {
                    eprintln!("bad acenull command");
                    std::process::exit(2);
                }
                append_ace(&mut out, &AiComposeToneExample::new());
            }
            b"cmp" => {
                if tokens.len() != 9 {
                    eprintln!("bad cmp command");
                    std::process::exit(2);
                }
                let lhs = example_from_tokens(&tokens[1..5]);
                let rhs = example_from_tokens(&tokens[5..9]);
                out.extend_from_slice(
                    format!("cmp eq={} ne={}\n", (lhs == rhs) as i32, (lhs != rhs) as i32).as_bytes(),
                );
            }
            _ => {
                eprintln!("bad command");
                std::process::exit(2);
            }
        }
    }

    std::io::stdout().write_all(&out).unwrap();
}