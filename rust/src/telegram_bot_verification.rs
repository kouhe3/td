//! `td/telegram/BotVerification.cpp`: the constructor, the static
//! `get_bot_verification` filter, `is_valid`, `operator==` and `operator<<`
//! (`get_bot_verification_object` needs a live `Td`, `add_dependencies` only
//! touches a private `Dependencies` set, and `store`/`parse` are never
//! instantiated -- all out of scope).
//!
//!   * the constructor returns a default object for a null pointer, otherwise
//!     copies `bot_id_` into `UserId` and `icon_` into `CustomEmojiId` without
//!     validation and builds `description_` through
//!     `get_formatted_text(nullptr, ..., true, false, source)`;
//!   * `get_bot_verification` also rejects an invalid result;
//!   * `is_valid()` is `0 < bot_user_id <= 2^40-1 && icon != 0` --
//!     `CustomEmojiId` has NO upper bound, so a negative icon is valid;
//!   * the printer is `verified by user <bot> with custom emoji <icon> and
//!     "<text>" with entities {[Bold, offset = 0, length = 3], ...}`.

#![allow(dead_code)]

use crate::telegram_dependencies::Dependencies;
use crate::telegram_formatted_text::{get_formatted_text, Entity, EntityType, FormattedText};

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