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
        if text[pos] == 0xe2 && text.get(pos + 1) == Some(&0x80) && matches!(text.get(pos + 2), Some(&0x8e) | Some(&0x8f)) {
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
/// The transcription `terms_of_service_probe.rs` carries, byte for byte.
fn is_empty_string(text: &[u8]) -> bool {
    // replace all occurrences of the Unicode space characters with ' '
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

    // trim(utf8_truncate(trim(...), max_length)): max_length is the original
    // byte size, which is never smaller than the mapped size, so utf8_truncate
    // cannot cut anything here
    let mut begin = 0usize;
    let mut end = mapped.len();
    while begin < end && is_space(mapped[begin]) {
        begin += 1;
    }
    while begin < end && is_space(mapped[end - 1]) {
        end -= 1;
    }
    let trimmed = &mapped[begin..end];

    // is there any non-empty character?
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

/// `td::utf8_utf16_length`.
fn text_length(text: &[u8]) -> i32 {
    let mut result = 0i32;
    for &c in text {
        result += i32::from(is_utf8_first_code_unit(c)) + i32::from((c & 0xf8) == 0xf0);
    }
    result
}

/// `MessageEntity::Type`, restricted to the kinds the script grammar builds.
#[derive(Clone, Copy, PartialEq, Eq, Debug)]
enum EntityType {
    Bold,
    Italic,
    Underline,
    Strikethrough,
    Spoiler,
    Code,
}

/// `get_entity_type_mask`, `get_type_priority` and the four `is_*_entity`
/// predicates (`MessageEntity.cpp:1528..1583`). `Code` is the only pre entity
/// here; no grammar entity is continuous or blockquote.
impl EntityType {
    fn type_mask(self) -> i32 {
        1 << (self as i32)
    }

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

    fn is_splittable(self) -> bool {
        matches!(
            self,
            EntityType::Bold | EntityType::Italic | EntityType::Underline | EntityType::Strikethrough | EntityType::Spoiler
        )
    }

    fn is_pre(self) -> bool {
        self == EntityType::Code
    }

    fn is_blockquote(self) -> bool {
        false
    }

    fn is_continuous(self) -> bool {
        false
    }

    /// `get_splittable_entity_type_index`.
    fn splittable_index(self) -> usize {
        match self {
            EntityType::Bold => 0,
            EntityType::Italic => 1,
            EntityType::Underline => 2,
            EntityType::Strikethrough => 3,
            EntityType::Spoiler => 4,
            EntityType::Code => unreachable!("code is not a splittable entity"),
        }
    }
}

const SPLITTABLE_MASK: i32 = (1 << 0) | (1 << 1) | (1 << 2) | (1 << 3) | (1 << 4);
const CONTINUOUS_MASK: i32 = 0;
const BLOCKQUOTE_MASK: i32 = 0;

/// `td::MessageEntity` with the fields this grammar can set (`argument`,
/// `user_id`, `custom_emoji_id` and `date` stay default, which is what
/// `MessageEntity::operator==` compares too).
#[derive(Clone, Copy, PartialEq, Eq, Debug)]
struct Entity {
    type_: EntityType,
    offset: i32,
    length: i32,
}

/// `MessageEntity::operator<`.
fn compare_entities(lhs: &Entity, rhs: &Entity) -> std::cmp::Ordering {
    if lhs.offset != rhs.offset {
        return lhs.offset.cmp(&rhs.offset);
    }
    if lhs.length != rhs.length {
        return rhs.length.cmp(&lhs.length);
    }
    lhs.type_.priority().cmp(&rhs.type_.priority())
}

fn sort_entities(entities: &mut [Entity]) {
    entities.sort_by(compare_entities);
}

fn remove_empty_entities(entities: &mut Vec<Entity>) {
    entities.retain(|entity| entity.length > 0);
}

/// `remove_invalid_entities`: returns
/// `(last_non_whitespace_pos, last_non_whitespace_utf16_offset)`; the second is
/// `-1` when the text has no non-whitespace byte.
fn remove_invalid_entities(text: &[u8], entities: &mut Vec<Entity>) -> (usize, i32) {
    if entities.is_empty() {
        // fast path: the UTF-16 offset is unused by the caller on this route
        for pos in 0..text.len() {
            let back_pos = text.len() - pos - 1;
            let c = text[back_pos];
            if c != b'\n' && c != b' ' {
                return (back_pos, 0);
            }
        }
        return (text.len(), -1);
    }

    let mut last_non_whitespace_pos = text.len();
    let mut utf16_offset = 0i32;
    let mut last_non_whitespace_utf16_offset = -1i32;

    remove_empty_entities(entities);

    let size = text.len();
    let mut pos = 0usize;
    while pos < size {
        let c = text[pos];
        match c {
            b'\n' | b' ' => {}
            _ => {
                // the last byte of a multi-byte symbol is where
                // `last_non_whitespace_pos` lands
                while !is_utf8_first_code_unit(*text.get(pos + 1).unwrap_or(&0)) {
                    pos += 1;
                }
                utf16_offset += i32::from(c >= 0xf0);
                last_non_whitespace_pos = pos;
                last_non_whitespace_utf16_offset = utf16_offset;
            }
        }
        utf16_offset += 1;
        pos += 1;
    }
    (last_non_whitespace_pos, last_non_whitespace_utf16_offset)
}

/// `are_entities_valid` -- the `fix_entities` fast path.
fn are_entities_valid(entities: &[Entity]) -> bool {
    if entities.is_empty() {
        return true;
    }

    let mut end_pos = [-1i32; 5];
    let mut nested_entities_stack: Vec<&Entity> = Vec::new();
    let mut nested_entity_type_mask = 0i32;
    for entity in entities {
        while let Some(top) = nested_entities_stack.last() {
            if entity.offset >= top.offset + top.length {
                nested_entity_type_mask -= top.type_.type_mask();
                nested_entities_stack.pop();
            } else {
                break;
            }
        }

        if let Some(top) = nested_entities_stack.last() {
            if entity.offset + entity.length > top.offset + top.length {
                // entity intersects some previous entity
                return false;
            }
            if (nested_entity_type_mask & entity.type_.type_mask()) != 0 {
                // entity has the same type as one of the previous nested
                return false;
            }
            if top.type_.is_pre() {
                // Pre and Code can't contain nested entities
                return false;
            }
            if entity.type_.is_pre() && (nested_entity_type_mask & !BLOCKQUOTE_MASK) != 0 {
                // Pre and Code can't be part of other entities, except blockquote
                return false;
            }
            if (entity.type_.is_continuous() || entity.type_.is_blockquote())
                && (nested_entity_type_mask & CONTINUOUS_MASK) != 0
            {
                return false;
            }
            if entity.type_.is_blockquote() && (nested_entity_type_mask & BLOCKQUOTE_MASK) != 0 {
                return false;
            }
            if (nested_entity_type_mask & SPLITTABLE_MASK) != 0 {
                // the previous nested entity may be needed to split for consistency
                return false;
            }
        }

        if entity.type_.is_splittable() {
            let index = entity.type_.splittable_index();
            if end_pos[index] >= entity.offset {
                // the entities can be merged
                return false;
            }
            end_pos[index] = entity.offset + entity.length;
        }
        nested_entities_stack.push(entity);
        nested_entity_type_mask += entity.type_.type_mask();
    }
    true
}

/// `remove_intersecting_entities` -- keeps the first entity of every overlap
/// chain, dropping the ones nested in it.
fn remove_intersecting_entities(entities: &mut Vec<Entity>) {
    let mut last_entity_end = 0i32;
    let mut left_entities = 0usize;
    for i in 0..entities.len() {
        assert!(entities[i].length > 0, "the pipeline removes empty entities first");
        if entities[i].offset >= last_entity_end {
            last_entity_end = entities[i].offset + entities[i].length;
            entities[left_entities] = entities[i];
            left_entities += 1;
        }
    }
    entities.truncate(left_entities);
}

/// The `flush_entities` lambda of `split_entities`: emits one run per
/// splittable type up to `offset`.
fn flush_entities(offset: i32, begin_pos: &mut [i32; 5], end_pos: &mut [i32; 5], result: &mut Vec<Entity>) {
    for (index, type_) in [
        EntityType::Bold,
        EntityType::Italic,
        EntityType::Underline,
        EntityType::Strikethrough,
        EntityType::Spoiler,
    ]
    .iter()
    .enumerate()
    {
        if end_pos[index] != 0 && begin_pos[index] < offset {
            if end_pos[index] <= offset {
                result.push(Entity { type_: *type_, offset: begin_pos[index], length: end_pos[index] - begin_pos[index] });
                begin_pos[index] = 0;
                end_pos[index] = 0;
            } else {
                result.push(Entity { type_: *type_, offset: begin_pos[index], length: offset - begin_pos[index] });
                begin_pos[index] = offset;
            }
        }
    }
}

/// The `add_entities` lambda of `split_entities`.
fn add_entities(
    end_offset: i32, entities: &[Entity], it: &mut usize, begin_pos: &mut [i32; 5], end_pos: &mut [i32; 5],
    result: &mut Vec<Entity>,
) {
    while let Some(entity) = entities.get(*it) {
        if entity.offset >= end_offset {
            break;
        }
        assert!(entity.type_.is_splittable());
        let index = entity.type_.splittable_index();
        if entity.offset <= end_pos[index] && end_pos[index] != 0 {
            if entity.offset + entity.length > end_pos[index] {
                end_pos[index] = entity.offset + entity.length;
            }
        } else {
            flush_entities(entity.offset, begin_pos, end_pos, result);
            begin_pos[index] = entity.offset;
            end_pos[index] = entity.offset + entity.length;
        }
        *it += 1;
    }
    flush_entities(end_offset, begin_pos, end_pos, result);
}

/// The `add_offset` lambda of `split_entities`: closes every entity that ends
/// at or before `offset`, then cuts the splittable runs there.
fn add_offset(
    offset: i32, entities: &[Entity], it: &mut usize, stack: &mut Vec<Entity>, begin_pos: &mut [i32; 5],
    end_pos: &mut [i32; 5], result: &mut Vec<Entity>,
) {
    while let Some(top) = stack.last().copied() {
        if offset < top.offset + top.length {
            break;
        }
        let old_size = result.len();
        add_entities(top.offset + top.length, entities, it, begin_pos, end_pos, result);
        if top.type_.is_pre() {
            // a pre entity can't contain anything, so drop what was emitted
            // for its own span
            result.truncate(old_size);
        }
        stack.pop();
    }
    add_entities(offset, entities, it, begin_pos, end_pos, result);
}

/// `split_entities`: cuts the splittable entities around `other_entities` and
/// merges same-type adjacency.
fn split_entities(entities: &mut Vec<Entity>, other_entities: &[Entity]) {
    let mut begin_pos = [0i32; 5];
    let mut end_pos = [0i32; 5];
    let mut it = 0usize;
    let mut stack: Vec<Entity> = Vec::new();
    let mut result: Vec<Entity> = Vec::new();
    {
        let input: &[Entity] = entities;
        for other in other_entities {
            add_offset(other.offset, input, &mut it, &mut stack, &mut begin_pos, &mut end_pos, &mut result);
            stack.push(*other);
        }
        add_offset(i32::MAX, input, &mut it, &mut stack, &mut begin_pos, &mut end_pos, &mut result);
    }
    *entities = result;
    sort_entities(entities);
}

/// `resplit_entities`.
fn resplit_entities(mut splittable_entities: Vec<Entity>, mut entities: Vec<Entity>) -> Vec<Entity> {
    if !splittable_entities.is_empty() {
        split_entities(&mut splittable_entities, &entities);

        if entities.is_empty() {
            return splittable_entities;
        }

        entities.extend(splittable_entities);
        sort_entities(&mut entities);
    }
    entities
}

/// `fix_entities`. The blockquote bucket is empty by construction: the grammar
/// builds no blockquote entity, and `remove_entities_intersecting_blockquote`
/// is its fast path when the bucket is empty.
fn fix_entities(entities: &mut Vec<Entity>) {
    sort_entities(entities);

    if are_entities_valid(entities) {
        return;
    }

    let mut continuous_entities: Vec<Entity> = Vec::new();
    let mut blockquote_entities: Vec<Entity> = Vec::new();
    let mut splittable_entities: Vec<Entity> = Vec::new();
    for entity in entities.iter() {
        if entity.type_.is_splittable() {
            splittable_entities.push(*entity);
        } else if entity.type_.is_blockquote() {
            blockquote_entities.push(*entity);
        } else {
            continuous_entities.push(*entity);
        }
    }
    assert!(blockquote_entities.is_empty());
    remove_intersecting_entities(&mut continuous_entities);

    // must be called once to not merge some adjacent entities
    *entities = resplit_entities(splittable_entities, continuous_entities);
}

/// `check_is_sorted` on the way in to `clean_input_string_with_entities`.
fn check_sorted(entities: &[Entity]) {
    for pair in entities.windows(2) {
        assert!(compare_entities(&pair[0], &pair[1]) != std::cmp::Ordering::Greater, "entities must be sorted");
    }
}

/// `clean_input_string_with_entities` -- cleans the text and keeps the entity
/// offsets in UTF-16 units in step with the deleted characters.
fn clean_input_string_with_entities(text: &[u8], entities: &mut Vec<Entity>) -> Result<Vec<u8>, ()> {
    check_sorted(entities);

    struct EntityInfo {
        index: usize,
        utf16_skipped_before: i32,
    }

    let mut nested_entities_stack: Vec<EntityInfo> = Vec::new();
    let mut current_entity = 0usize;

    let mut utf16_offset = 0i32;
    let mut utf16_skipped = 0i32;

    let text_size = text.len();

    let mut result: Vec<u8> = Vec::with_capacity(text_size);
    let mut pos = 0usize;
    while pos <= text_size {
        // `text[pos]` at `text_size` reads the terminator in C++, which is 0
        let c = *text.get(pos).unwrap_or(&0);
        let is_utf8_character_begin = is_utf8_first_code_unit(c);
        if is_utf8_character_begin {
            while let Some(info) = nested_entities_stack.last() {
                let entity_end = entities[info.index].offset + entities[info.index].length;
                if utf16_offset < entity_end {
                    break;
                }

                if utf16_offset != entity_end {
                    assert_eq!(utf16_offset, entity_end + 1, "entity end must not skip a UTF-16 unit");
                    // entity ends in a middle of a UTF-16 symbol
                    return Err(());
                }

                let skipped_before_current_entity = info.utf16_skipped_before;
                let entity = &mut entities[info.index];
                entity.offset -= skipped_before_current_entity;
                entity.length -= utf16_skipped - skipped_before_current_entity;
                nested_entities_stack.pop();
            }
            while current_entity < entities.len() && utf16_offset >= entities[current_entity].offset {
                if utf16_offset != entities[current_entity].offset {
                    assert_eq!(utf16_offset, entities[current_entity].offset + 1, "entity begin must not skip a UTF-16 unit");
                    // entity begins in a middle of a UTF-16 symbol
                    return Err(());
                }
                nested_entities_stack.push(EntityInfo { index: current_entity, utf16_skipped_before: utf16_skipped });
                current_entity += 1;
            }
        }
        if pos == text_size {
            break;
        }

        match c {
            // control characters become ' ', '\n' survives, '\r' is dropped
            0..=9 | 11 | 12 | 14..=32 => {
                result.push(b' ');
                utf16_offset += 1;
            }
            b'\r' => {
                utf16_offset += 1;
                utf16_skipped += 1;
            }
            _ => {
                if is_utf8_character_begin {
                    // >= 4 bytes in a symbol means a surrogate pair
                    utf16_offset += 1 + i32::from(c >= 0xf0);
                }
                if c == 0xe2 && pos + 2 < text_size && text[pos + 1] == 0x80 && (0xa8..=0xae).contains(&text[pos + 2]) {
                    // remove U+2028..U+202E; the C++ `break` still runs the
                    // loop's `pos++`, so the skip is three bytes and one unit
                    pos += 3;
                    utf16_skipped += 1;
                    continue;
                }
                if c == 0xcc && pos + 1 < text_size && matches!(text[pos + 1], 0xb3 | 0xbf | 0x8a) {
                    // remove the vertical line characters U+0333/U+033F/U+034A
                    pos += 2;
                    utf16_skipped += 1;
                    continue;
                }

                result.push(text[pos]);
            }
        }
        pos += 1;
    }

    if current_entity != entities.len() {
        // entity begins after the end of the text
        return Err(());
    }
    if !nested_entities_stack.is_empty() {
        // entity ends after the end of the text
        return Err(());
    }

    replace_offending_characters(&mut result);
    Ok(result)
}

/// `td::FormattedText`: `is_empty()` is only `text.empty()`.
#[derive(Clone, PartialEq, Eq, Default, Debug)]
struct FormattedText {
    text: Vec<u8>,
    entities: Vec<Entity>,
}

impl FormattedText {
    fn is_empty(&self) -> bool {
        self.text.is_empty()
    }
}

/// `fix_formatted_text(text, entities, allow_empty = true, allow_empty_string =
/// false, skip_new_entities = true, skip_bot_commands = false,
/// skip_media_timestamps = true, skip_trim = false)`.
fn fix_formatted_text(text: &[u8], mut entities: Vec<Entity>) -> Result<FormattedText, ()> {
    let mut result: Vec<u8>;
    if entities.is_empty() {
        // fast path
        let mut cleaned = text.to_vec();
        if !clean_input_string(&mut cleaned) {
            return Err(());
        }
        result = cleaned;
    } else {
        if std::str::from_utf8(text).is_err() {
            return Err(());
        }

        for entity in entities.iter() {
            if entity.offset < 0 || entity.offset > 1000000 {
                return Err(());
            }
            if entity.length < 0 || entity.length > 1000000 {
                return Err(());
            }
        }
        remove_empty_entities(&mut entities);

        fix_entities(&mut entities);

        result = clean_input_string_with_entities(text, &mut entities)?;
    }

    let (last_non_whitespace_pos, last_non_whitespace_utf16_offset) =
        remove_invalid_entities(&result, &mut entities);
    if last_non_whitespace_utf16_offset == -1 {
        // allow_empty
        return Ok(FormattedText::default());
    }

    // re-fix entities if needed after removal of some characters
    fix_entities(&mut entities);

    // rtrim
    assert!(last_non_whitespace_pos < result.len());
    result.truncate(last_non_whitespace_pos + 1);
    while let Some(last) = entities.last() {
        if last.offset > last_non_whitespace_utf16_offset {
            entities.pop();
        } else {
            break;
        }
    }
    let mut need_sort = false;
    for entity in entities.iter_mut() {
        if entity.offset + entity.length > last_non_whitespace_utf16_offset + 1 {
            entity.length = last_non_whitespace_utf16_offset + 1 - entity.offset;
            need_sort = true;
            assert!(entity.length > 0);
        }
    }
    if need_sort {
        sort_entities(&mut entities);
    }

    // ltrim
    let first_entity_begin_pos = entities.first().map_or(result.len(), |entity| entity.offset as usize);
    let mut first_non_whitespaces_pos = 0usize;
    while first_non_whitespaces_pos < first_entity_begin_pos
        && (result[first_non_whitespaces_pos] == b' ' || result[first_non_whitespaces_pos] == b'\n')
    {
        first_non_whitespaces_pos += 1;
    }
    let mut text: Vec<u8>;
    if first_non_whitespaces_pos > 0 {
        let offset = first_non_whitespaces_pos as i32;
        text = result[first_non_whitespaces_pos..].to_vec();
        for entity in entities.iter_mut() {
            entity.offset -= offset;
            assert!(entity.offset >= 0);
        }
    } else {
        text = result;
    }

    if is_empty_string(&text) {
        // allow_empty_string = false
        text.clear();
        entities.clear();
    }

    if text.len() > TEXT_LENGTH_LIMIT {
        let mut new_size = TEXT_LENGTH_LIMIT;
        while !is_utf8_first_code_unit(text[new_size]) {
            new_size -= 1;
        }
        text.truncate(new_size);

        let utf16_length = text_length(&text);
        entities.retain(|entity| entity.offset + entity.length <= utf16_length);
    }

    // skip_new_entities = true and skip_media_timestamps = true: no new entities
    Ok(FormattedText { text, entities })
}

/// `get_formatted_text(nullptr, text, entities, true, false, source)`.
fn get_formatted_text(text: &[u8], entities: Vec<Entity>) -> FormattedText {
    match fix_formatted_text(text, entities) {
        Ok(formatted_text) => formatted_text,
        Err(()) => {
            // the fallback: clean the original text and let `find_entities`
            // scan the result -- that scan is not mirrored (see the header),
            // so the entity list is empty here
            let mut text = text.to_vec();
            if !clean_input_string(&mut text) {
                text.clear();
            }
            FormattedText { text, entities: Vec::new() }
        }
    }
}

/// `td::td_api::formattedText` -- text plus the entity objects
/// `get_text_entities_object` hands out. Every grammar entity is neither a bot
/// command nor a media timestamp, so `skip_bot_commands = true` and
/// `max_media_timestamp = -1` drop nothing.
struct FormattedTextObject {
    text: Vec<u8>,
    entities: Vec<Entity>,
}

impl FormattedTextObject {
    fn from_formatted_text(text: &FormattedText) -> Self {
        Self { text: text.text.clone(), entities: text.entities.clone() }
    }
}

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