//! The `FormattedText` TL wire (`td/telegram/MessageEntity.hpp:17-70`): the
//! `MessageEntity::store`/`parse` template pair and `FormattedText::store`/
//! `parse`, including the `remove_empty_entities` filter `parse` runs.
//!
//! `MessageEntity::Type` is a 24-value enum (`Mention`=0 .. `TonAddress`=23,
//! `Size`=24 is the sentinel). `store`/`parse` branch on the raw `int32`: only
//! `PreCode`(9)/`TextUrl`(10) add an `argument` string, `MentionName`(11) a
//! `user_id` long, `MediaTimestamp`(18) an `int32`, `CustomEmoji`(20) a
//! `custom_emoji_id` long and `FormattedDate`(22) a `FormattedDate`
//! (`int32` date + `int32` flags). Any other `int32` -- including a value
//! outside the enum -- is accepted verbatim and reads no extra field, because
//! `td::parse` on an enum is a raw `static_cast` (`tl_helpers.h:243-248`) with
//! no range check.
//!
//! `remove_empty_entities` (`MessageEntity.cpp:1484-1505`) drops `length <= 0`,
//! a `TextUrl` with an empty `argument`, a `MentionName` whose `user_id` is not
//! `0 < id <= MAX_USER_ID`, a `CustomEmoji` with id `0`, and a `FormattedDate`
//! with `date <= 0`; an unknown type with a positive length is kept.
//!
//! `UserId`/`CustomEmojiId` are both stored as `int64` and read as `int64` here:
//! the probe parser reports `Version::Next - 1`, which is `>= Support64BitIds`
//! (32), so `UserId::parse` takes the 8-byte branch.

#![allow(dead_code)]

use crate::tl_binary::{TlReader, TlWriter};

/// `FormattedDate` (`td/telegram/FormattedDate.h:19-22`): `date_` and
/// `date_flags_`, both `int32`.
#[derive(Clone, Copy, PartialEq, Eq, Debug, Default)]
pub struct FormattedDate {
    pub date: i32,
    pub date_flags: i32,
}

impl FormattedDate {
    /// `FormattedDate::is_valid` (`FormattedDate.h:47`): `date_ > 0`.
    pub fn is_valid(self) -> bool {
        self.date > 0
    }

    /// `FormattedDate::store` (`FormattedDate.hpp:14-18`).
    pub fn store(self, writer: &mut TlWriter) {
        writer.store_int(self.date);
        writer.store_int(self.date_flags);
    }

    /// `FormattedDate::parse` (`FormattedDate.hpp:20-24`).
    pub fn parse(reader: &mut TlReader) -> Self {
        let date = reader.fetch_int();
        let date_flags = reader.fetch_int();
        Self { date, date_flags }
    }
}

/// `UserId::MAX_USER_ID` (`UserId.h:23`): `(1 << 40) - 1`.
pub const MAX_USER_ID: i64 = (1i64 << 40) - 1;

/// `MessageEntity::Type` numeric values (`td/telegram/MessageEntity.h:35-61`).
pub const TYPE_MENTION: i32 = 0;
pub const TYPE_HASHTAG: i32 = 1;
pub const TYPE_BOT_COMMAND: i32 = 2;
pub const TYPE_URL: i32 = 3;
pub const TYPE_EMAIL_ADDRESS: i32 = 4;
pub const TYPE_BOLD: i32 = 5;
pub const TYPE_ITALIC: i32 = 6;
pub const TYPE_CODE: i32 = 7;
pub const TYPE_PRE: i32 = 8;
pub const TYPE_PRE_CODE: i32 = 9;
pub const TYPE_TEXT_URL: i32 = 10;
pub const TYPE_MENTION_NAME: i32 = 11;
pub const TYPE_CASHTAG: i32 = 12;
pub const TYPE_PHONE_NUMBER: i32 = 13;
pub const TYPE_UNDERLINE: i32 = 14;
pub const TYPE_STRIKETHROUGH: i32 = 15;
pub const TYPE_BLOCK_QUOTE: i32 = 16;
pub const TYPE_BANK_CARD_NUMBER: i32 = 17;
pub const TYPE_MEDIA_TIMESTAMP: i32 = 18;
pub const TYPE_SPOILER: i32 = 19;
pub const TYPE_CUSTOM_EMOJI: i32 = 20;
pub const TYPE_EXPANDABLE_BLOCK_QUOTE: i32 = 21;
pub const TYPE_FORMATTED_DATE: i32 = 22;
pub const TYPE_TON_ADDRESS: i32 = 23;
/// `Type::Size`, the sentinel (`24`).
pub const TYPE_SIZE: i32 = 24;

/// `td::MessageEntity` with the fields the wire templates touch. The default
/// mirrors the C++ member initialisers: `offset`/`length`/`media_timestamp`
/// are `-1`, and the `FormattedDate`, `argument`, `user_id` and
/// `custom_emoji_id` members are default-constructed.
#[derive(Clone, PartialEq, Eq, Debug)]
pub struct MessageEntity {
    /// The raw `Type` wire value; any `int32` is kept verbatim.
    pub type_: i32,
    pub offset: i32,
    pub length: i32,
    pub media_timestamp: i32,
    pub date: FormattedDate,
    pub argument: Vec<u8>,
    pub user_id: i64,
    pub custom_emoji_id: i64,
}

impl Default for MessageEntity {
    fn default() -> Self {
        Self {
            type_: TYPE_SIZE,
            offset: -1,
            length: -1,
            media_timestamp: -1,
            date: FormattedDate::default(),
            argument: Vec::new(),
            user_id: 0,
            custom_emoji_id: 0,
        }
    }
}

impl MessageEntity {
    /// `MessageEntity::store` (`td/telegram/MessageEntity.hpp:17-38`).
    pub fn store(&self, writer: &mut TlWriter) {
        writer.store_int(self.type_);
        writer.store_int(self.offset);
        writer.store_int(self.length);
        if self.type_ == TYPE_PRE_CODE || self.type_ == TYPE_TEXT_URL {
            writer.store_string(&self.argument);
        }
        if self.type_ == TYPE_MENTION_NAME {
            writer.store_long(self.user_id);
        }
        if self.type_ == TYPE_MEDIA_TIMESTAMP {
            writer.store_int(self.media_timestamp);
        }
        if self.type_ == TYPE_CUSTOM_EMOJI {
            writer.store_long(self.custom_emoji_id);
        }
        if self.type_ == TYPE_FORMATTED_DATE {
            self.date.store(writer);
        }
    }

    /// `MessageEntity::parse` (`td/telegram/MessageEntity.hpp:40-58`).
    pub fn parse(reader: &mut TlReader) -> Self {
        let type_ = reader.fetch_int();
        let offset = reader.fetch_int();
        let length = reader.fetch_int();
        let mut entity = MessageEntity { type_, offset, length, ..Default::default() };
        if type_ == TYPE_PRE_CODE || type_ == TYPE_TEXT_URL {
            entity.argument = reader.fetch_string();
        }
        if type_ == TYPE_MENTION_NAME {
            entity.user_id = reader.fetch_long();
        }
        if type_ == TYPE_MEDIA_TIMESTAMP {
            entity.media_timestamp = reader.fetch_int();
        }
        if type_ == TYPE_CUSTOM_EMOJI {
            entity.custom_emoji_id = reader.fetch_long();
        }
        if type_ == TYPE_FORMATTED_DATE {
            entity.date = FormattedDate::parse(reader);
        }
        entity
    }
}

/// `remove_empty_entities` (`td/telegram/MessageEntity.cpp:1484-1505`).
pub fn remove_empty_entities(entities: &mut Vec<MessageEntity>) {
    entities.retain(|entity| {
        if entity.length <= 0 {
            return false;
        }
        match entity.type_ {
            TYPE_TEXT_URL => !entity.argument.is_empty(),
            TYPE_MENTION_NAME => 0 < entity.user_id && entity.user_id <= MAX_USER_ID,
            TYPE_CUSTOM_EMOJI => entity.custom_emoji_id != 0,
            TYPE_FORMATTED_DATE => entity.date.is_valid(),
            _ => true,
        }
    });
}

/// `td::FormattedText` (`td/telegram/MessageEntity.h:132-144`).
#[derive(Clone, PartialEq, Eq, Debug, Default)]
pub struct FormattedTextWire {
    pub text: Vec<u8>,
    pub entities: Vec<MessageEntity>,
}

impl FormattedTextWire {
    /// `FormattedText::store` (`td/telegram/MessageEntity.hpp:60-64`): the text
    /// string, then `store(vector<MessageEntity>)` (an `int32` count and the
    /// elements).
    pub fn store(&self, writer: &mut TlWriter) {
        writer.store_string(&self.text);
        writer.store_vector_len(self.entities.len());
        for entity in &self.entities {
            entity.store(writer);
        }
    }

    /// `FormattedText::parse` (`td/telegram/MessageEntity.hpp:66-70`): the text,
    /// the entities, then `remove_empty_entities`. `td::parse(vector)` reads the
    /// count as `uint32` and refuses it when the remaining byte count is
    /// smaller, leaving the vector empty (`tl_helpers.h:170-179`).
    pub fn parse(reader: &mut TlReader) -> Self {
        let text = reader.fetch_string();
        let size = reader.fetch_uint() as usize;
        let mut entities = Vec::new();
        if reader.left_len() >= size {
            entities = Vec::with_capacity(size);
            for _ in 0..size {
                entities.push(MessageEntity::parse(reader));
            }
        } else {
            reader.set_error();
        }
        remove_empty_entities(&mut entities);
        FormattedTextWire { text, entities }
    }
}