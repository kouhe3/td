//! `td/telegram/BotVerification.cpp`: the constructor, the static
//! `get_bot_verification` filter, `is_valid`, `operator==` and `operator<<`
//! (`get_bot_verification_object` needs a live `Td`), plus the `store`/`parse`
//! templates from `td/telegram/BotVerification.hpp`.
//!
//!   * the constructor returns a default object for a null pointer, otherwise
//!     copies `bot_id_` into `UserId` and `icon_` into `CustomEmojiId` without
//!     validation and builds `description_` through
//!     `get_formatted_text(nullptr, ..., true, false, source)`;
//!   * `get_bot_verification` also rejects an invalid result;
//!   * `is_valid()` is `0 < bot_user_id <= 2^40-1 && icon != 0` --
//!     `CustomEmojiId` has NO upper bound, so a negative icon is valid;
//!   * the printer is `verified by user <bot> with custom emoji <icon> and
//!     "<text>" with entities {[Bold, offset = 0, length = 3], ...}`;
//!   * `store` writes a `uint32` flag word (bit 0 = has description entities),
//!     the two ids as `int64`, the text as a TL string and the entity vector;
//!     `parse` reads them back and leaves the entity list alone when the flag is
//!     clear (`BotVerification.hpp:22-55`).

#![allow(dead_code)]

use crate::telegram_dependencies::Dependencies;
use crate::telegram_formatted_text::{get_formatted_text, Entity, EntityType, FormattedText};
use crate::tl_binary::{TlReader, TlWriter};

/// `td::UserId::MAX_USER_ID`.
pub const MAX_USER_ID: i64 = (1i64 << 40) - 1;

#[derive(Clone, Default, PartialEq, Eq)]
pub struct BotVerification {
    pub bot_user_id: i64,
    pub icon: i64,
    pub description: FormattedText,
}

impl BotVerification {
    /// The constructor, with the wire object's three fields passed in.
    pub fn from_wire(bot_id: i64, icon: i64, text: &[u8], entities: Vec<Entity>) -> Self {
        Self { bot_user_id: bot_id, icon, description: get_formatted_text(text, entities) }
    }

    /// `get_bot_verification(nullptr, bot_verification)`: null in, null out,
    /// and an invalid result is rejected too.
    pub fn get_bot_verification(bot_id: i64, icon: i64, text: &[u8], entities: Vec<Entity>) -> Option<Self> {
        let result = Self::from_wire(bot_id, icon, text, entities);
        if !result.is_valid() {
            return None;
        }
        Some(result)
    }

    /// `is_valid()`.
    pub fn is_valid(&self) -> bool {
        0 < self.bot_user_id && self.bot_user_id <= MAX_USER_ID && self.icon != 0
    }

    /// `add_dependencies`: the bot id, then the same empty entity walk as
    /// `FactCheck`.
    pub fn add_dependencies(&self, dependencies: &mut Dependencies) {
        dependencies.add_user_id(self.bot_user_id);
    }

    /// `operator<<`, raw bytes.
    pub fn print_bytes(&self) -> Vec<u8> {
        let mut out = Vec::new();
        out.extend_from_slice(b"verified by user ");
        out.extend_from_slice(self.bot_user_id.to_string().as_bytes());
        out.extend_from_slice(b" with custom emoji ");
        out.extend_from_slice(self.icon.to_string().as_bytes());
        out.extend_from_slice(b" and \"");
        out.extend_from_slice(&self.description.text);
        out.extend_from_slice(b"\" with entities {");
        for (index, entity) in self.description.entities.iter().enumerate() {
            if index > 0 {
                out.extend_from_slice(b", ");
            }
            out.extend_from_slice(b"[");
            out.extend_from_slice(entity_type_name(entity.type_).as_bytes());
            out.extend_from_slice(b", offset = ");
            out.extend_from_slice(entity.offset.to_string().as_bytes());
            out.extend_from_slice(b", length = ");
            out.extend_from_slice(entity.length.to_string().as_bytes());
            out.extend_from_slice(b"]");
        }
        out.extend_from_slice(b"}");
        out
    }

    /// `BotVerification::store` (`BotVerification.hpp:22-30`).
    pub fn store(&self, writer: &mut TlWriter) {
        let has_description_entities = !self.description.entities.is_empty();
        writer.store_uint(has_description_entities as u32);
        writer.store_long(self.bot_user_id);
        writer.store_long(self.icon);
        writer.store_string(&self.description.text);
        if has_description_entities {
            store_message_entities(&self.description.entities, writer);
        }
    }

    /// `BotVerification::parse` (`BotVerification.hpp:41-53`). `END_PARSE_FLAGS`
    /// rejects any bit above bit 0 (`tl_helpers.h:41-57`); the C++ code keeps
    /// parsing after that error, so the object comes out defaulted.
    pub fn parse(&mut self, reader: &mut TlReader) {
        let flags = reader.fetch_uint();
        let has_description_entities = flags & 1 != 0;
        if flags & !1 != 0 {
            reader.set_error();
        }
        self.bot_user_id = reader.fetch_long();
        self.icon = reader.fetch_long();
        self.description.text = reader.fetch_string();
        if has_description_entities {
            self.description.entities = parse_message_entities(reader);
        }
    }
}

/// `operator<<(StringBuilder &, const MessageEntity::Type &)`.
fn entity_type_name(type_: EntityType) -> &'static str {
    match type_ {
        EntityType::Bold => "Bold",
        EntityType::Italic => "Italic",
        EntityType::Underline => "Underline",
        EntityType::Strikethrough => "Strikethrough",
        EntityType::Spoiler => "Spoiler",
        EntityType::Code => "Code",
    }
}

/// `td::parse(vector<MessageEntity>)` (`tl_helpers.h:167-176`): the count is a
/// `uint32` and the guard compares it against the remaining bytes, not the
/// element size. A type outside the six judged kinds records an error and stops
/// (unmeasured: the other 18 `MessageEntity::Type` values carry their own
/// conditional fields).
fn parse_message_entities(reader: &mut TlReader) -> Vec<Entity> {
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

/// `td::store(vector<MessageEntity>)` with `MessageEntity::store`
/// (`tl_helpers.h:155-161`, `MessageEntity.hpp:17-38`): only the six kinds the
/// shared grammar builds, none of which carries a conditional field.
fn store_message_entities(entities: &[Entity], writer: &mut TlWriter) {
    writer.store_int(entities.len() as i32);
    for entity in entities {
        writer.store_int(entity.type_.wire_value());
        writer.store_int(entity.offset);
        writer.store_int(entity.length);
    }
}