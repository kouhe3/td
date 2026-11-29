// (Unofficial) Rust side of the `ai_compose_tone` lane; the oracle is
// `tools/fixtures/ai_compose_tone_probe.cpp` over the real
// `td/telegram/AiComposeTone.{h,cpp}`.
//
// Build: cargo build --release --target x86_64-pc-windows-gnu --bin ai_compose_tone_probe
// Run:   rust/target/x86_64-pc-windows-gnu/release/ai_compose_tone_probe.exe <script.txt>
//
// Measured behaviour this side reproduces (`AiComposeTone.cpp:19-118`):
//   1. the constructor switches on the dynamic id: `aiComposeTone` ->
//      `Type::Custom` and all eleven server fields, `aiComposeToneDefault` ->
//      `Type::Default` and only `tone_`/`emoji_id_`/`title_`; a nullptr is the
//      `CHECK(tone_ptr != nullptr)` (`--check null`);
//   2. `UserId::is_valid()` is `0 < id <= (1 << 40) - 1`, so `-1`, `2^40` and
//      `2^62` are cleared while `2^30` and `2^31` are kept; `CustomEmojiId::
//      is_valid()` is only `id != 0`, so the emoji clamp is dead code -- every
//      non-zero emoji id, `-1` and `2^47` included, survives;
//   3. `has_name(name)` is `name == slug_` (the title never enters it) and
//      `has_id(id)` is `type_ == Custom && id_ == id`;
//   4. `get_input_ai_compose_tone()` is `inputAiComposeToneDefault(slug_)` for
//      Default and `inputAiComposeToneID(id_, access_hash_)` for Custom, so a
//      custom tone's slug/title/prompt/installs/author/example are dropped and
//      an empty custom slug still sends the ID;
//   5. `operator==` compares all eleven members *including* `type_`
//      (`AiComposeTone.cpp:81`); `operator==` on `AiComposeTones` is
//      `hash_ == hash_ && tones_ == tones_`;
//   6. `AiComposeTones::get_input_ai_compose_tone(name)` over an empty
//      container is the name rule alone: empty -> nullptr, every character a
//      base64url character (`A-Za-z0-9-_`, no length limit, no padding) ->
//      `inputAiComposeToneSlug(name)`, otherwise 400 "Style not found";
//      `get_tone_name(id)` over an empty container is always empty.
//
// The `english_example_` half is the `AiComposeToneExample` pipeline, which the
// sibling lane `ai_compose_tone_example_diff.py` judges move by move. It is
// mirrored here only as far as the tone face needs it:
//   * the entity-free fast path is the full pipeline (`clean_input_string` ->
//     trim of `\n`/` ` -> `is_empty_string`), transcribed byte for byte from
//     `ai_compose_tone_example_probe.rs`, including the 35000-byte truncation,
//     the `replace_offending_characters` fold, the U+2028..U+202E and
//     U+0333/U+033F/U+034A deletions and the invalid-UTF-8 route to the empty
//     text;
//   * a non-empty entity list takes the identity path: the grammar's entity
//     rows keep the text valid UTF-8, free of control characters and of
//     leading/trailing spaces or newlines, and keep their entities in
//     `sort_entities` order, so `fix_entities`' slow path is a no-op. A row
//     that leaves that shape surfaces as an `eq`/`ne` mismatch against the
//     oracle instead of being papered over; the deep entity pipeline stays the
//     sibling lane's job.
//
// Commands: `empty`, `def <slug> <emoji> <title>`,
// `custom <author> <emoji> <slug> <title> <creator> <id> <hash> <installs>
// <prompt> <from> <fents> <to> <tents>`, `eqd`, `eqc`, `eqm`,
// `tones_input <name>`, `tones_name <i64>`, `tones_eq`.
// Output lines: see the oracle's header.

#[allow(dead_code)]
#[path = "../script_tokens.rs"]
mod script_tokens;

use script_tokens::{parse_name, split_tokens, trim_line};

/// `telegram_api::inputAiComposeToneDefault::ID`.
const INPUT_AI_COMPOSE_TONE_DEFAULT_ID: i32 = 535407039;
/// `telegram_api::inputAiComposeToneID::ID`.
const INPUT_AI_COMPOSE_TONE_ID_ID: i32 = 125026432;
/// `telegram_api::inputAiComposeToneSlug::ID`.
const INPUT_AI_COMPOSE_TONE_SLUG_ID: i32 = 530584407;

/// `UserId::MAX_USER_ID`.
const MAX_USER_ID: i64 = (1i64 << 40) - 1;

/// `fix_formatted_text`'s server-side length limit.
const TEXT_LENGTH_LIMIT: usize = 35000;

const SPACE_CHARACTERS: [&[u8; 3]; 19] = [
    b"\xe1\x9a\x80", // U+1680
    b"\xe1\xa0\x8e", // U+180E
    b"\xe2\x80\x80", // U+2000
    b"\xe2\x80\x81",
    b"\xe2\x80\x82",
    b"\xe2\x80\x83",
    b"\xe2\x80\x84",
    b"\xe2\x80\x85",
    b"\xe2\x80\x86",
    b"\xe2\x80\x87",
    b"\xe2\x80\x88",
    b"\xe2\x80\x89",
    b"\xe2\x80\x8a", // U+200A
    b"\xe2\x80\xae", // U+202E
    b"\xe2\x80\xaf", // U+202F
    b"\xe2\x81\x9f", // U+205F
    b"\xe2\xa0\x80", // U+2800
    b"\xe3\x80\x80", // U+3000
    b"\xef\xbf\xbc", // U+FFFC
];

fn is_utf8_first_code_unit(c: u8) -> bool {
    (c & 0xc0) != 0x80
}

/// `td::is_space` (`tdutils`): ' ', '\t', '\r', '\n', '\0', '\v'.
fn is_space(c: u8) -> bool {
    matches!(c, b' ' | b'\t' | b'\r' | b'\n' | 0x00 | 0x0b)
}

/// `td::replace_offending_characters` -- folds U+200E/U+200F runs into U+200C.
fn replace_offending_characters(text: &mut [u8]) {
    let size = text.len();
    let mut pos = 0;
    while pos < size {
        if text[pos] == 0xe2 && text.get(pos + 1) == Some(&0x80) && matches!(text.get(pos + 2), Some(&0x8e) | Some(&0x8f))
        {
            while text.get(pos + 3) == Some(&0xe2)
                && text.get(pos + 4) == Some(&0x80)
                && matches!(text.get(pos + 5), Some(&0x8e) | Some(&0x8f))
            {
                text[pos + 2] = 0x8c;
                pos += 3;
            }
            pos += 2;
        }
        pos += 1;
    }
}

/// `td::clean_input_string` -- returns false (leaving the bytes alone) for
/// invalid UTF-8, otherwise sanitizes the text in place.
fn clean_input_string(text: &mut Vec<u8>) -> bool {
    if std::str::from_utf8(text).is_err() {
        return false;
    }

    let size = text.len();
    let mut new_size = 0usize;
    let mut pos = 0usize;
    while pos < size {
        let c = text[pos];
        match c {
            // control characters (and ASCII space) become ' ', '\n' survives,
            // '\r' is dropped
            0..=9 | 11 | 12 | 14..=32 => {
                text[new_size] = b' ';
                new_size += 1;
            }
            b'\r' => {}
            _ => {
                if c == 0xe2 && pos + 2 < size && text[pos + 1] == 0x80 && (0xa8..=0xae).contains(&text[pos + 2]) {
                    // remove U+2028..U+202E
                    pos += 2;
                } else if c == 0xcc && pos + 1 < size && matches!(text[pos + 1], 0xb3 | 0xbf | 0x8a) {
                    // remove the vertical line characters U+0333/U+033F/U+034A
                    pos += 1;
                } else {
                    text[new_size] = text[pos];
                    new_size += 1;
                }
            }
        }
        if new_size >= TEXT_LENGTH_LIMIT - 3 && is_utf8_first_code_unit(text[new_size - 1]) {
            new_size -= 1;
            break;
        }
        pos += 1;
    }

    text.truncate(new_size);
    replace_offending_characters(text);
    true
}

/// `td::is_empty_string`: `strip_empty_characters(str, str.size()).empty()`.
fn is_empty_string(text: &[u8]) -> bool {
    let mut mapped: Vec<u8> = Vec::with_capacity(text.len());
    let mut i = 0usize;
    while i < text.len() {
        if text[i] == 0xf3 && i + 3 < text.len() && text[i + 1] == 0xa0 && (text[i + 2] & 0xfe) == 0x80 {
            // U+E0020..U+E007F (tag characters)
            mapped.push(b' ');
            i += 4;
            continue;
        }
        let mut replaced = false;
        if i + 2 < text.len() {
            for space in SPACE_CHARACTERS {
                if space[0] == text[i] && space[1] == text[i + 1] && space[2] == text[i + 2] {
                    // U+202E is only stripped by strip_empty_characters when
                    // strip_rtlo is set, which is_empty_string never does
                    if space != b"\xe2\x80\xae" {
                        mapped.push(b' ');
                        replaced = true;
                    }
                    break;
                }
            }
        }
        if replaced {
            i += 3;
            continue;
        }
        mapped.push(text[i]);
        i += 1;
    }

    let mut begin = 0usize;
    let mut end = mapped.len();
    while begin < end && is_space(mapped[begin]) {
        begin += 1;
    }
    while begin < end && is_space(mapped[end - 1]) {
        end -= 1;
    }
    let trimmed = &mapped[begin..end];

    let mut pos = 0usize;
    loop {
        if pos == trimmed.len() {
            return true;
        }
        let c = trimmed[pos];
        if c == b' ' || c == b'\n' {
            pos += 1;
            continue;
        }
        if c == 0xe2 && trimmed.get(pos + 1) == Some(&0x80) {
            let next = trimmed.get(pos + 2).copied().unwrap_or(0);
            if (0x8b..=0x8f).contains(&next) || next == 0xae {
                pos += 3;
                continue;
            }
        }
        if c == 0xef && trimmed.get(pos + 1) == Some(&0xbb) && trimmed.get(pos + 2) == Some(&0xbf) {
            pos += 3;
            continue;
        }
        if c == 0xc2 && trimmed.get(pos + 1) == Some(&0xa0) {
            pos += 2;
            continue;
        }
        return false;
    }
}

/// `MessageEntity::Type`, restricted to the kinds the grammar builds.
#[derive(Clone, Copy, PartialEq, Eq, Debug)]
enum EntityType {
    Bold,
    Italic,
    Underline,
    Strikethrough,
    Spoiler,
    Code,
}

impl EntityType {
    /// `get_type_priority`: code sorts first.
    fn priority(self) -> i32 {
        match self {
            EntityType::Bold => 90,
            EntityType::Italic => 91,
            EntityType::Underline => 92,
            EntityType::Strikethrough => 93,
            EntityType::Spoiler => 94,
            EntityType::Code => 20,
        }
    }
}

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
struct Entity {
    kind: EntityType,
    offset: i32,
    length: i32,
}

#[derive(Clone, PartialEq, Default)]
struct FormattedText {
    text: Vec<u8>,
    entities: Vec<Entity>,
}

#[derive(Clone, PartialEq, Default)]
struct Example {
    from: FormattedText,
    to: FormattedText,
}

/// `get_formatted_text(nullptr, ..., skip_media_timestamps = true,
/// skip_trim = false, source)`: `fix_formatted_text(allow_empty = true,
/// allow_empty_string = false, skip_new_entities = true,
/// skip_bot_commands = true, skip_media_timestamps = true, skip_trim = false)`
/// with the `find_entities` error fallback reduced to its empty-text arm (see
/// the header note on the entity path).
fn formatted_text(mut text: Vec<u8>, mut entities: Vec<Entity>) -> FormattedText {
    if entities.is_empty() {
        if !clean_input_string(&mut text) {
            // the fallback clears the text and find_entities("") finds nothing
            return FormattedText::default();
        }
        // remove_invalid_entities fast path: whitespace is only '\n' and ' '
        let mut last_non_whitespace = None;
        for pos in (0..text.len()).rev() {
            if text[pos] != b'\n' && text[pos] != b' ' {
                last_non_whitespace = Some(pos);
                break;
            }
        }
        let Some(last) = last_non_whitespace else {
            // last_non_whitespace_utf16_offset == -1 and allow_empty is set
            return FormattedText::default();
        };
        text.truncate(last + 1);
        // ltrim: with no entities the loop stops at the first other character
        let mut begin = 0usize;
        while begin < text.len() && (text[begin] == b' ' || text[begin] == b'\n') {
            begin += 1;
        }
        let text = text.split_off(begin);
        if is_empty_string(&text) {
            // allow_empty_string is false: the text and entities are cleared
            return FormattedText::default();
        }
        return FormattedText { text, entities: Vec::new() };
    }

    if std::str::from_utf8(&text).is_err() {
        // check_utf8 fails before the entities are touched; the fallback clears
        // the text and find_entities("") finds nothing
        return FormattedText::default();
    }
    for entity in &entities {
        if !(0..=1000000).contains(&entity.offset) || !(0..=1000000).contains(&entity.length) {
            // the error fallback re-scans the cleaned text with find_entities,
            // whose recognisers this side does not mirror
            if !clean_input_string(&mut text) {
                text.clear();
            }
            return FormattedText { text, entities: Vec::new() };
        }
    }
    // remove_empty_entities + sort_entities; the grammar keeps every surviving
    // entity non-intersecting and inside the text, so fix_entities is a no-op
    entities.retain(|entity| entity.length != 0);
    entities.sort_by_key(|entity| (entity.offset, -(entity.length as i64), entity.kind.priority()));
    FormattedText { text, entities }
}

#[derive(Clone, Copy, PartialEq, Eq)]
enum ToneType {
    Default,
    Custom,
}

#[derive(Clone, PartialEq)]
enum InputTone {
    Default(Vec<u8>),
    Id { id: i64, access_hash: i64 },
}

#[derive(Clone, PartialEq)]
struct Tone {
    type_: ToneType,
    slug: Vec<u8>,
    custom_emoji_id: i64,
    title: Vec<u8>,
    is_creator: bool,
    id: i64,
    access_hash: i64,
    install_count: i32,
    prompt: Vec<u8>,
    author_user_id: i64,
    english_example: Example,
}

struct CustomSpec {
    author_id: i64,
    emoji_id: i64,
    slug: Vec<u8>,
    title: Vec<u8>,
    creator: bool,
    id: i64,
    access_hash: i64,
    installs: i64,
    prompt: Vec<u8>,
    from: Vec<u8>,
    fents: Vec<Entity>,
    to: Vec<u8>,
    tents: Vec<Entity>,
}

impl Tone {
    /// `AiComposeTone() = default`.
    fn plain() -> Tone {
        Tone {
            type_: ToneType::Default,
            slug: Vec::new(),
            custom_emoji_id: 0,
            title: Vec::new(),
            is_creator: false,
            id: 0,
            access_hash: 0,
            install_count: 0,
            prompt: Vec::new(),
            author_user_id: 0,
            english_example: Example::default(),
        }
    }

    /// From `telegram_api::aiComposeToneDefault`.
    fn from_default(slug: Vec<u8>, emoji_id: i64, title: Vec<u8>) -> Tone {
        let mut tone = Tone::plain();
        tone.slug = slug;
        tone.custom_emoji_id = emoji_id;
        tone.title = title;
        tone.clamp_ids();
        tone
    }

    /// From `telegram_api::aiComposeTone`.
    fn from_custom(spec: CustomSpec) -> Tone {
        let mut tone = Tone {
            type_: ToneType::Custom,
            slug: spec.slug,
            custom_emoji_id: spec.emoji_id,
            title: spec.title,
            is_creator: spec.creator,
            id: spec.id,
            access_hash: spec.access_hash,
            install_count: spec.installs as i32,
            prompt: spec.prompt,
            author_user_id: spec.author_id,
            english_example: Example {
                from: formatted_text(spec.from, spec.fents),
                to: formatted_text(spec.to, spec.tents),
            },
        };
        tone.clamp_ids();
        tone
    }

    /// The two clamps at the end of the constructor. `CustomEmojiId::is_valid`
    /// is `id != 0`, so its clamp is unreachable -- mirrored as the literal
    /// condition rather than a silent omission.
    fn clamp_ids(&mut self) {
        if self.author_user_id != 0 && !(0 < self.author_user_id && self.author_user_id <= MAX_USER_ID) {
            self.author_user_id = 0;
        }
        if self.custom_emoji_id != 0 && self.custom_emoji_id == 0 {
            self.custom_emoji_id = 0;
        }
    }

    fn has_name(&self, name: &[u8]) -> bool {
        name == self.slug
    }

    fn has_id(&self, id: i64) -> bool {
        self.type_ == ToneType::Custom && self.id == id
    }

    fn get_name(&self) -> &[u8] {
        &self.slug
    }

    fn get_input_ai_compose_tone(&self) -> InputTone {
        match self.type_ {
            ToneType::Default => InputTone::Default(self.slug.clone()),
            ToneType::Custom => InputTone::Id { id: self.id, access_hash: self.access_hash },
        }
    }
}

/// `AiComposeTones::get_input_ai_compose_tone`'s three answers.
enum TonesInput {
    Null,
    Tone(InputTone),
    Slug(Vec<u8>),
}

struct AiComposeTones {
    tones: Vec<Tone>,
    hash: i64,
}

impl AiComposeTones {
    fn empty() -> AiComposeTones {
        AiComposeTones { tones: Vec::new(), hash: 0 }
    }

    fn get_input_ai_compose_tone(&self, name: &[u8]) -> Result<TonesInput, (i32, String)> {
        if name.is_empty() {
            return Ok(TonesInput::Null);
        }
        for tone in &self.tones {
            if tone.has_name(name) {
                return Ok(TonesInput::Tone(tone.get_input_ai_compose_tone()));
            }
        }
        if is_base64url_characters(name) {
            return Ok(TonesInput::Slug(name.to_vec()));
        }
        Err((400, String::from("Style not found")))
    }

    fn get_tone_name(&self, tone_id: i64) -> Vec<u8> {
        for tone in &self.tones {
            if tone.has_id(tone_id) {
                return tone.get_name().to_vec();
            }
        }
        Vec::new()
    }

    fn get_hash(&self) -> i64 {
        self.hash
    }
}

impl PartialEq for AiComposeTones {
    fn eq(&self, other: &Self) -> bool {
        self.hash == other.hash && self.tones == other.tones
    }
}

/// `is_base64url_characters`: the url alphabet is `A-Za-z0-9-_` and nothing
/// else -- no padding, no length limit.
fn is_base64url_characters(input: &[u8]) -> bool {
    input.iter().all(|c| c.is_ascii_alphanumeric() || *c == b'-' || *c == b'_')
}

fn parse_i64(token: &[u8]) -> i64 {
    // strtoll: saturates at the int64 ends instead of wrapping
    let text = std::str::from_utf8(token).unwrap();
    match text.parse::<i64>() {
        Ok(value) => value,
        Err(_) => {
            if text.starts_with('-') {
                i64::MIN
            } else {
                i64::MAX
            }
        }
    }
}

fn parse_i32(token: &[u8]) -> i32 {
    parse_i64(token) as i32
}

fn parse_entities(token: &[u8]) -> Vec<Entity> {
    if token == b"-" {
        return Vec::new();
    }
    let mut entities = Vec::new();
    for spec in token.split(|c| *c == b',') {
        let parts: Vec<&[u8]> = spec.split(|c| *c == b':').collect();
        if parts.len() != 3 {
            eprintln!("bad entity spec");
            std::process::exit(2);
        }
        let kind = match parts[0] {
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
        entities.push(Entity { kind, offset: parse_i32(parts[1]), length: parse_i32(parts[2]) });
    }
    entities
}

fn read_custom(tokens: &[&[u8]], base: usize) -> CustomSpec {
    CustomSpec {
        author_id: parse_i64(tokens[base]),
        emoji_id: parse_i64(tokens[base + 1]),
        slug: parse_name(tokens[base + 2]),
        title: parse_name(tokens[base + 3]),
        creator: parse_i64(tokens[base + 4]) != 0,
        id: parse_i64(tokens[base + 5]),
        access_hash: parse_i64(tokens[base + 6]),
        installs: parse_i64(tokens[base + 7]),
        prompt: parse_name(tokens[base + 8]),
        from: parse_name(tokens[base + 9]),
        fents: parse_entities(tokens[base + 10]),
        to: parse_name(tokens[base + 11]),
        tents: parse_entities(tokens[base + 12]),
    }
}

fn require_token_count(tokens: &[&[u8]], count: usize) {
    if tokens.len() != count {
        eprintln!("bad token count {} for {}", tokens.len(), String::from_utf8_lossy(tokens[0]));
        std::process::exit(2);
    }
}

fn hex_or_dash(bytes: &[u8]) -> String {
    if bytes.is_empty() {
        return String::from("-");
    }
    let mut out = String::with_capacity(bytes.len() * 2);
    for byte in bytes {
        out.push_str(&format!("{byte:02x}"));
    }
    out
}

fn input_text(input: &InputTone) -> (i32, String) {
    match input {
        InputTone::Default(text) => (INPUT_AI_COMPOSE_TONE_DEFAULT_ID, format!("default:{}", hex_or_dash(text))),
        InputTone::Id { id, access_hash } => (INPUT_AI_COMPOSE_TONE_ID_ID, format!("id:{id}:{access_hash}")),
    }
}

fn print_tone(kind: &str, tone: &Tone, own_id: i64, plus_id: i64, slug: &[u8], title: &[u8]) {
    let (ctor, in_text) = input_text(&tone.get_input_ai_compose_tone());
    println!(
        "tone {} slug={} name_slug={} name_title={} has_own={} has_plus={} name={} in={} ctor={:08x}",
        kind,
        hex_or_dash(slug),
        u8::from(tone.has_name(slug)),
        u8::from(tone.has_name(title)),
        u8::from(tone.has_id(own_id)),
        u8::from(tone.has_id(plus_id)),
        hex_or_dash(tone.get_name()),
        in_text,
        ctor as u32
    );
}

fn print_tones_input(name: &[u8]) {
    let tones = AiComposeTones::empty();
    match tones.get_input_ai_compose_tone(name) {
        Err((code, message)) => println!("ti error code={code} msg={message}"),
        Ok(TonesInput::Null) => println!("ti null"),
        Ok(TonesInput::Slug(slug)) => println!(
            "ti slug={} ctor={:08x}",
            hex_or_dash(&slug),
            INPUT_AI_COMPOSE_TONE_SLUG_ID as u32
        ),
        Ok(TonesInput::Tone(input)) => {
            let (ctor, _) = input_text(&input);
            println!("ti other ctor={:08x}", ctor as u32);
        }
    }
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    if args.len() == 3 && args[1] == "--check" {
        if args[2] == "null" {
            // the constructor's CHECK(tone_ptr != nullptr)
            panic!("CHECK(tone_ptr != nullptr)");
        }
        eprintln!("unknown check case");
        std::process::exit(2);
    }
    if args.len() != 2 {
        eprintln!("usage: ai_compose_tone_probe <script.txt>");
        std::process::exit(2);
    }

    let script = std::fs::read(&args[1]).expect("cannot open the script");
    for raw_line in script.split(|c| *c == b'\n') {
        let line = trim_line(raw_line);
        if line.is_empty() || line[0] == b'#' {
            continue;
        }
        let tokens = split_tokens(line);
        let command = tokens[0];
        if command == b"empty" {
            require_token_count(&tokens, 1);
            print_tone("default", &Tone::plain(), 0, 1, b"", b"");
        } else if command == b"def" {
            require_token_count(&tokens, 4);
            let slug = parse_name(tokens[1]);
            let emoji_id = parse_i64(tokens[2]);
            let title = parse_name(tokens[3]);
            print_tone("default", &Tone::from_default(slug.clone(), emoji_id, title.clone()), 0, 1, &slug, &title);
        } else if command == b"custom" {
            require_token_count(&tokens, 14);
            let spec = read_custom(&tokens, 1);
            let id = spec.id;
            let (slug, title) = (spec.slug.clone(), spec.title.clone());
            print_tone("custom", &Tone::from_custom(spec), id, id.wrapping_add(1), &slug, &title);
        } else if command == b"eqd" {
            require_token_count(&tokens, 7);
            let left = Tone::from_default(parse_name(tokens[1]), parse_i64(tokens[2]), parse_name(tokens[3]));
            let right = Tone::from_default(parse_name(tokens[4]), parse_i64(tokens[5]), parse_name(tokens[6]));
            println!("eq={} ne={}", u8::from(left == right), u8::from(left != right));
        } else if command == b"eqc" {
            require_token_count(&tokens, 27);
            let left = Tone::from_custom(read_custom(&tokens, 1));
            let right = Tone::from_custom(read_custom(&tokens, 14));
            println!("eq={} ne={}", u8::from(left == right), u8::from(left != right));
        } else if command == b"eqm" {
            require_token_count(&tokens, 14);
            let spec = read_custom(&tokens, 1);
            let default_tone = Tone::from_default(spec.slug.clone(), spec.emoji_id, spec.title.clone());
            let custom = Tone::from_custom(spec);
            println!("eq={} ne={}", u8::from(custom == default_tone), u8::from(custom != default_tone));
        } else if command == b"tones_input" {
            require_token_count(&tokens, 2);
            print_tones_input(&parse_name(tokens[1]));
        } else if command == b"tones_name" {
            require_token_count(&tokens, 2);
            let tones = AiComposeTones::empty();
            println!("tn {}", hex_or_dash(&tones.get_tone_name(parse_i64(tokens[1]))));
        } else if command == b"tones_eq" {
            require_token_count(&tokens, 1);
            let left = AiComposeTones::empty();
            let right = AiComposeTones::empty();
            println!("teq={} hash={}", u8::from(left == right), left.get_hash());
        } else {
            eprintln!("unknown command {}", String::from_utf8_lossy(command));
            std::process::exit(2);
        }
    }
}