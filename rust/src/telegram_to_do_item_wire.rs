//! The `ToDoItem` TL wire (`td/telegram/ToDoItem.hpp:17-30`): the
//! `ToDoItem::store`/`parse` template pair. The wire is a `uint32` flag word
//! (no bits set, so always zero and refused if nonzero on parse), `id_`
//! (`int32`), then `title_` (`FormattedText`: a text string + a
//! `vector<MessageEntity>`) exactly as `td/telegram/MessageEntity.hpp:60-70`.
//!
//! `parse` ends with `ToDoItem::validate` (`ToDoItem.cpp:61-69`, called with
//! `message_date = 0`, so neither `LOG(ERROR)` fires):
//!   * `remove_unallowed_quote_user_entities(title_, true, true)`
//!     (`MessageEntity.cpp:4994-4998`) keeps a `MessageEntity` iff
//!     `is_allowed_quote_entity_type` OR `is_found_entity_type(_, true, true)`;
//!   * if `!check_utf8(title_.text)` (`utf8.cpp:91-110`) the title is cleared to
//!     the empty `FormattedText` (text and entities both gone).
//!
//! Nothing here CHECKs: the flag word's `END_PARSE_FLAGS` calls
//! `parser.set_error`, then parsing continues on zeros (no early return), so a
//! bad flag word still leaves a well-formed (empty) object to re-store.

#![allow(dead_code)]

use crate::telegram_message_entity_wire::FormattedTextWire;
use crate::tl_binary::{TlReader, TlWriter};

/// `td::check_utf8` (`tdutils/td/utils/utf8.cpp:91-110`): the shift-based DFA
/// is RFC 3629 strict -- it rejects overlong forms, surrogate encodings, code
/// points past U+10FFFF and any truncated tail. `std::str::from_utf8` rejects
/// exactly the same set.
pub fn check_utf8(bytes: &[u8]) -> bool {
    std::str::from_utf8(bytes).is_ok()
}

/// `is_allowed_quote_entity_type` (`MessageEntity.cpp:4924-4934`).
pub fn is_allowed_quote_entity_type(type_: i32) -> bool {
    matches!(
        type_,
        5   // Bold
        | 6 // Italic
        | 14 // Underline
        | 15 // Strikethrough
        | 19 // Spoiler
        | 20 // CustomEmoji
        | 22 // FormattedDate
    )
}

/// `is_found_entity_type(type, skip_bot_commands = true, skip_media_timestamps =
/// true)` (`MessageEntity.cpp:1763-1785`): `BotCommand` and `MediaTimestamp`
/// fall to the "skipped" branch and return false here.
pub fn is_found_entity_type(type_: i32) -> bool {
    matches!(
        type_,
        0   // Mention
        | 1 // Hashtag
        | 3 // Url
        | 4 // EmailAddress
        | 12 // Cashtag
        | 13 // PhoneNumber
        | 17 // BankCardNumber
        | 23 // TonAddress
    )
}

/// `remove_unallowed_quote_user_entities(text, true, true)`
/// (`MessageEntity.cpp:4994-4998`). Returns whether anything was removed
/// (`td::remove_if`'s result), which `validate` ignores but keeps for fidelity.
pub fn remove_unallowed_quote_user_entities(entities: &mut Vec<crate::telegram_message_entity_wire::MessageEntity>) -> bool {
    let before = entities.len();
    entities.retain(|entity| {
        is_allowed_quote_entity_type(entity.type_) || is_found_entity_type(entity.type_)
    });
    entities.len() != before
}

/// `ToDoItem::validate(0, "parse")` (`ToDoItem.cpp:61-69`): drop the
/// disallowed entity kinds, then clear the whole title when its text is not
/// valid UTF-8.
pub fn validate(title: &mut FormattedTextWire) {
    remove_unallowed_quote_user_entities(&mut title.entities);
    if !check_utf8(&title.text) {
        *title = FormattedTextWire::default();
    }
}

/// `td::ToDoItem` (`td/telegram/ToDoItem.h:29-31`): `id_` and `title_`.
#[derive(Clone, PartialEq, Eq, Debug, Default)]
pub struct ToDoItemWire {
    pub id: i32,
    pub title: FormattedTextWire,
}

impl ToDoItemWire {
    /// `ToDoItem::store` (`ToDoItem.hpp:17-22`): a zero flag word, `id_`, then
    /// `title_`. `store` never filters entities -- only a later `parse` does.
    pub fn store(&self, writer: &mut TlWriter) {
        writer.store_uint(0);
        writer.store_int(self.id);
        self.title.store(writer);
    }

    /// `ToDoItem::parse` (`ToDoItem.hpp:24-30`): read the flag word (refused if
    /// nonzero, but parsing continues), `id_`, `title_`, then `validate(0,
    /// "parse")`.
    pub fn parse(reader: &mut TlReader) -> Self {
        let flags = reader.fetch_uint();
        if flags != 0 {
            reader.set_error();
        }
        let id = reader.fetch_int();
        let mut title = FormattedTextWire::parse(reader);
        validate(&mut title);
        ToDoItemWire { id, title }
    }
}