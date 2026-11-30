//! The `FormattedText` pipeline shared by `FactCheck` and `AiComposeToneExample`:
//! `get_formatted_text(nullptr, textWithEntities, skip_media_timestamps = true,
//! skip_trim = false, source)` and everything it runs -- `clean_input_string`,
//! `get_message_entities` for the six grammar entity kinds, `fix_entities`,
//! `clean_input_string_with_entities`, `remove_invalid_entities`, the trims, the
//! 35000-byte truncation and `FormattedText::operator==`.
//!
//! Extracted verbatim from `bin/ai_compose_tone_example_probe.rs` (round 106,
//! behaviour-preserving; that lane's output is byte-identical before and
//! after). The documented gap travels with it: `get_formatted_text`'s error
//! fallback re-scans the text with `find_entities`, which is not mirrored --
//! both lanes keep fallback texts free of every recognisable pattern.

#![allow(dead_code)]

use crate::tl_binary::{TlReader, TlWriter};

/// `fix_formatted_text`'s server-side length limit.
pub const TEXT_LENGTH_LIMIT: usize = 35000;

pub const SPACE_CHARACTERS: [&[u8; 3]; 19] = [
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

pub fn is_utf8_first_code_unit(c: u8) -> bool {
    (c & 0xc0) != 0x80
}

/// `td::is_space` (`tdutils`): ' ', '\t', '\r', '\n', '\0', '\v'.
pub fn is_space(c: u8) -> bool {
    matches!(c, b' ' | b'\t' | b'\r' | b'\n' | 0x00 | 0x0b)
}

/// `td::replace_offending_characters` -- folds U+200E/U+200F runs into U+200C.
pub fn replace_offending_characters(text: &mut [u8]) {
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
pub fn clean_input_string(text: &mut Vec<u8>) -> bool {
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
pub fn is_empty_string(text: &[u8]) -> bool {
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
pub fn text_length(text: &[u8]) -> i32 {
    let mut result = 0i32;
    for &c in text {
        result += i32::from(is_utf8_first_code_unit(c)) + i32::from((c & 0xf8) == 0xf0);
    }
    result
}

/// `MessageEntity::Type`, restricted to the kinds the script grammar builds.
#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum EntityType {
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
    pub fn type_mask(self) -> i32 {
        1 << (self as i32)
    }

    pub fn priority(self) -> i32 {
        match self {
            EntityType::Bold => 90,
            EntityType::Italic => 91,
            EntityType::Underline => 92,
            EntityType::Strikethrough => 93,
            EntityType::Spoiler => 94,
            EntityType::Code => 20,
        }
    }

    pub fn is_splittable(self) -> bool {
        matches!(
            self,
            EntityType::Bold | EntityType::Italic | EntityType::Underline | EntityType::Strikethrough | EntityType::Spoiler
        )
    }

    pub fn is_pre(self) -> bool {
        self == EntityType::Code
    }

    pub fn is_blockquote(self) -> bool {
        false
    }

    pub fn is_continuous(self) -> bool {
        false
    }

    /// `get_splittable_entity_type_index`.
    pub fn splittable_index(self) -> usize {
        match self {
            EntityType::Bold => 0,
            EntityType::Italic => 1,
            EntityType::Underline => 2,
            EntityType::Strikethrough => 3,
            EntityType::Spoiler => 4,
            EntityType::Code => unreachable!("code is not a splittable entity"),
        }
    }

    /// `MessageEntity::Type`'s numeric value (`MessageEntity.h:35-61`), which is
    /// also how `td::store(type, storer)` encodes it.
    pub fn wire_value(self) -> i32 {
        match self {
            EntityType::Bold => 5,
            EntityType::Italic => 6,
            EntityType::Code => 7,
            EntityType::Underline => 14,
            EntityType::Strikethrough => 15,
            EntityType::Spoiler => 19,
        }
    }

    /// The inverse, restricted to the kinds this grammar can build.
    pub fn from_wire(value: i32) -> Option<Self> {
        match value {
            5 => Some(EntityType::Bold),
            6 => Some(EntityType::Italic),
            7 => Some(EntityType::Code),
            14 => Some(EntityType::Underline),
            15 => Some(EntityType::Strikethrough),
            19 => Some(EntityType::Spoiler),
            _ => None,
        }
    }
}

pub const SPLITTABLE_MASK: i32 = (1 << 0) | (1 << 1) | (1 << 2) | (1 << 3) | (1 << 4);
pub const CONTINUOUS_MASK: i32 = 0;
pub const BLOCKQUOTE_MASK: i32 = 0;

/// `td::MessageEntity` with the fields this grammar can set (`argument`,
/// `user_id`, `custom_emoji_id` and `date` stay default, which is what
/// `MessageEntity::operator==` compares too).
#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub struct Entity {
    pub type_: EntityType,
    pub offset: i32,
    pub length: i32,
}

/// `MessageEntity::operator<`.
pub fn compare_entities(lhs: &Entity, rhs: &Entity) -> std::cmp::Ordering {
    if lhs.offset != rhs.offset {
        return lhs.offset.cmp(&rhs.offset);
    }
    if lhs.length != rhs.length {
        return rhs.length.cmp(&lhs.length);
    }
    lhs.type_.priority().cmp(&rhs.type_.priority())
}

pub fn sort_entities(entities: &mut [Entity]) {
    entities.sort_by(compare_entities);
}

pub fn remove_empty_entities(entities: &mut Vec<Entity>) {
    entities.retain(|entity| entity.length > 0);
}

/// `remove_invalid_entities`: returns
/// `(last_non_whitespace_pos, last_non_whitespace_utf16_offset)`; the second is
/// `-1` when the text has no non-whitespace byte.
pub fn remove_invalid_entities(text: &[u8], entities: &mut Vec<Entity>) -> (usize, i32) {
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
pub fn are_entities_valid(entities: &[Entity]) -> bool {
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
pub fn remove_intersecting_entities(entities: &mut Vec<Entity>) {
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
pub fn flush_entities(offset: i32, begin_pos: &mut [i32; 5], end_pos: &mut [i32; 5], result: &mut Vec<Entity>) {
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
pub fn add_entities(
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
pub fn add_offset(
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
pub fn split_entities(entities: &mut Vec<Entity>, other_entities: &[Entity]) {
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
pub fn resplit_entities(mut splittable_entities: Vec<Entity>, mut entities: Vec<Entity>) -> Vec<Entity> {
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
pub fn fix_entities(entities: &mut Vec<Entity>) {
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
pub fn check_sorted(entities: &[Entity]) {
    for pair in entities.windows(2) {
        assert!(compare_entities(&pair[0], &pair[1]) != std::cmp::Ordering::Greater, "entities must be sorted");
    }
}

/// `clean_input_string_with_entities` -- cleans the text and keeps the entity
/// offsets in UTF-16 units in step with the deleted characters.
pub fn clean_input_string_with_entities(text: &[u8], entities: &mut Vec<Entity>) -> Result<Vec<u8>, ()> {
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
pub struct FormattedText {
    pub text: Vec<u8>,
    pub entities: Vec<Entity>,
}

impl FormattedText {
    pub fn is_empty(&self) -> bool {
        self.text.is_empty()
    }

    /// `FormattedText::store` (`td/telegram/MessageEntity.hpp:60-64`).
    pub fn store(&self, writer: &mut TlWriter) {
        writer.store_string(&self.text);
        store_message_entities(&self.entities, writer);
    }

    /// `FormattedText::parse` (`td/telegram/MessageEntity.hpp:66-70`): the text,
    /// the entities, then `remove_empty_entities` -- a zero-length entity on the
    /// wire does not survive.
    pub fn parse(&mut self, reader: &mut TlReader) {
        self.text = reader.fetch_string();
        self.entities = parse_message_entities(reader);
        remove_empty_entities(&mut self.entities);
    }
}

/// `fix_formatted_text(text, entities, allow_empty = true, allow_empty_string =
/// false, skip_new_entities = true, skip_bot_commands = false,
/// skip_media_timestamps = true, skip_trim = false)`.
pub fn fix_formatted_text(text: &[u8], mut entities: Vec<Entity>) -> Result<FormattedText, ()> {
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
pub fn get_formatted_text(text: &[u8], entities: Vec<Entity>) -> FormattedText {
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
#[derive(Clone, PartialEq, Eq, Debug)]
pub struct FormattedTextObject {
    pub text: Vec<u8>,
    pub entities: Vec<Entity>,
}

impl FormattedTextObject {
    pub fn from_formatted_text(text: &FormattedText) -> Self {
        Self { text: text.text.clone(), entities: text.entities.clone() }
    }
}

/// `td::store(vector<MessageEntity>)` with `MessageEntity::store`
/// (`tdutils/td/utils/tl_helpers.h:155-161`, `td/telegram/MessageEntity.hpp:17-38`):
/// only the six kinds the shared grammar builds, none of which carries a
/// conditional field.
pub fn store_message_entities(entities: &[Entity], writer: &mut TlWriter) {
    writer.store_int(entities.len() as i32);
    for entity in entities {
        writer.store_int(entity.type_.wire_value());
        writer.store_int(entity.offset);
        writer.store_int(entity.length);
    }
}

/// `td::parse(vector<MessageEntity>)` (`tl_helpers.h:167-176`): the count is a
/// `uint32` and the guard compares it against the remaining bytes, not the
/// element size. A type outside the six judged kinds records an error and stops
/// (unmeasured: the other 18 `MessageEntity::Type` values carry their own
/// conditional fields).
pub fn parse_message_entities(reader: &mut TlReader) -> Vec<Entity> {
    let size = reader.fetch_uint() as usize;
    if reader.left_len() < size {
        reader.set_error();
        return Vec::new();
    }
    let mut entities = Vec::with_capacity(size);
    for _ in 0..size {
        let type_value = reader.fetch_int();
        let offset = reader.fetch_int();
        let length = reader.fetch_int();
        let type_ = match EntityType::from_wire(type_value) {
            Some(type_) => type_,
            None => {
                reader.set_error();
                return entities;
            }
        };
        entities.push(Entity { type_, offset, length });
    }
    entities
}
