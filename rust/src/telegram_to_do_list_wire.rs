//! The `ToDoList` TL wire (`td/telegram/ToDoList.hpp:17-31`): the
//! `ToDoList::store`/`parse` template pair.
//!
//! Wire: a `uint32` flag word with two bits (`others_can_append_` bit 0,
//! `others_can_complete_` bit 1; parsing refuses any higher bit but, like every
//! `END_PARSE_FLAGS`, only sets the error and keeps reading on zeros), then
//! `title_` (`FormattedText`: text string + `vector<MessageEntity>`), then
//! `items_` (`vector<ToDoItem>`: an `int32` count and each `ToDoItem`'s own
//! `store` -- a zero flag word, its `id_`, its `title_`).
//!
//! `parse` ends with `ToDoList::validate("parse ToDoList")`
//! (`ToDoList.cpp:97-104`):
//!   * `remove_unallowed_quote_entities(title_)` (`MessageEntity.cpp:4990-4992`)
//!     keeps ONLY `is_allowed_quote_entity_type` (Bold/Italic/Underline/
//!     Strikethrough/Spoiler/CustomEmoji/FormattedDate) -- the "found" entity
//!     kinds (Mention/Hashtag/Url/...) are dropped from the list title, and the
//!     list title is NOT UTF-8-checked;
//!   * for every item, `ToDoItem::validate(0, "parse ToDoList")` runs again --
//!     idempotent, since `ToDoItem::parse` already validated each item -- keeping
//!     `is_allowed_quote_entity_type` OR `is_found_entity_type` and clearing an
//!     item whose title text is not valid UTF-8.
//!
//! Nothing CHECKs.

#![allow(dead_code)]

use crate::telegram_message_entity_wire::{FormattedTextWire, MessageEntity};
use crate::telegram_to_do_item_wire::{is_allowed_quote_entity_type, validate, ToDoItemWire};
use crate::tl_binary::{TlReader, TlWriter};

/// `remove_unallowed_quote_entities(text)` (`MessageEntity.cpp:4990-4992`):
/// keeps only the allowed-quote entity kinds -- unlike
/// `remove_unallowed_quote_user_entities`, no "found" kind survives.
pub fn remove_unallowed_quote_entities(entities: &mut Vec<MessageEntity>) -> bool {
    let before = entities.len();
    entities.retain(|entity| is_allowed_quote_entity_type(entity.type_));
    entities.len() != before
}

/// `td::ToDoList` (`td/telegram/ToDoList.h:29-32`): `title_`, `items_`,
/// `others_can_append_`, `others_can_complete_`.
#[derive(Clone, PartialEq, Eq, Debug, Default)]
pub struct ToDoListWire {
    pub title: FormattedTextWire,
    pub items: Vec<ToDoItemWire>,
    pub others_can_append: bool,
    pub others_can_complete: bool,
}

impl ToDoListWire {
    /// `ToDoList::store` (`ToDoList.hpp:17-25`): the two-bit flag word, `title_`,
    /// then `store(vector<ToDoItem>)`.
    pub fn store(&self, writer: &mut TlWriter) {
        let mut flags = 0u32;
        if self.others_can_append {
            flags |= 1;
        }
        if self.others_can_complete {
            flags |= 2;
        }
        writer.store_uint(flags);
        self.title.store(writer);
        writer.store_vector_len(self.items.len());
        for item in &self.items {
            item.store(writer);
        }
    }

    /// `ToDoList::parse` (`ToDoList.hpp:27-31`): the flag word (refused above
    /// bit 1, but parsing continues), `title_`, `items_`, then `validate("parse
    /// ToDoList")`.
    pub fn parse(reader: &mut TlReader) -> Self {
        let flags = reader.fetch_uint();
        let others_can_append = flags & 1 != 0;
        let others_can_complete = (flags >> 1) & 1 != 0;
        if flags & !3 != 0 {
            reader.set_error();
        }
        let mut title = FormattedTextWire::parse(reader);
        let size = reader.fetch_uint() as usize;
        let mut items = Vec::new();
        if reader.left_len() >= size {
            items = Vec::with_capacity(size);
            for _ in 0..size {
                items.push(ToDoItemWire::parse(reader));
            }
        } else {
            reader.set_error();
        }
        // `ToDoList::validate("parse ToDoList")`.
        remove_unallowed_quote_entities(&mut title.entities);
        for item in items.iter_mut() {
            validate(&mut item.title);
        }
        ToDoListWire { title, items, others_can_append, others_can_complete }
    }
}