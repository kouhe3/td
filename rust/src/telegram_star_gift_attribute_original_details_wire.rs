//! The `StarGiftAttributeOriginalDetails` TL wire
//! (`td/telegram/StarGiftAttribute.hpp:79-138`): the `store`/`parse` pair of
//! `StarGiftAttribute.h:102-130`.
//!
//! `store` starts with `CHECK(is_valid())`, i.e. `(sender == DialogId() ||
//! sender.is_valid()) && receiver.is_valid() && date > 0`. Then a `uint32` flag
//! word with four bits: bit0 `sender.get_type() == User`, bit1
//! `!message.is_empty()` (only the text counts), bit2 `sender != DialogId() &&
//! !bit0`, bit3 `receiver.get_type() != User`. The payload is the sender (a
//! `UserId` int64 when bit0, a `DialogId` int64 when bit2, otherwise nothing),
//! the receiver (a `DialogId` int64 when bit3, otherwise a `UserId` int64),
//! `date` (int32), and the optional `FormattedText`.
//!
//! `parse` never validates: a hand-written wire can produce an invalid object,
//! whose store would abort. `UserId::parse` switches at
//! `Version::Support64BitIds` (33), so the parse side takes a version.
//! `DialogId`'s 8-byte encoding and type decoding come from
//! `telegram_dialog_id.rs`; `FormattedText` from `telegram_message_entity_wire`.

#![allow(dead_code)]

use crate::telegram_dialog_id::{DialogId, DialogType};
use crate::telegram_message_entity_wire::FormattedTextWire;
use crate::tl_binary::{TlReader, TlWriter};

/// `static_cast<int32>(td::Version::Support64BitIds)`, measured as 33.
pub const SUPPORT_64_BIT_IDS: i32 = 33;

/// `td::StarGiftAttributeOriginalDetails` (`StarGiftAttribute.h:102-130`).
#[derive(Clone, Default, PartialEq, Eq)]
pub struct OriginalDetailsWire {
    pub sender: DialogId,
    pub receiver: DialogId,
    pub date: i32,
    pub message: FormattedTextWire,
}

fn fetch_user_id(reader: &mut TlReader, version: i32) -> i64 {
    if version >= SUPPORT_64_BIT_IDS {
        reader.fetch_long()
    } else {
        reader.fetch_int() as i64
    }
}

impl OriginalDetailsWire {
    /// `StarGiftAttributeOriginalDetails::is_valid` (`StarGiftAttribute.h:116-119`).
    pub fn is_valid(&self) -> bool {
        (self.sender.id == 0 || self.sender.is_valid()) && self.receiver.is_valid() && self.date > 0
    }

    /// `StarGiftAttributeOriginalDetails::store` (`StarGiftAttribute.hpp:79-106`).
    pub fn store(&self, writer: &mut TlWriter) {
        assert!(self.is_valid(), "StarGiftAttributeOriginalDetails is invalid");
        let has_sender_user_id = self.sender.get_type() == DialogType::User;
        let has_message = !self.message.text.is_empty();
        let has_sender_dialog_id = self.sender.id != 0 && !has_sender_user_id;
        let has_receiver_dialog_id = self.receiver.get_type() != DialogType::User;
        let flags = (has_sender_user_id as u32)
            | ((has_message as u32) << 1)
            | ((has_sender_dialog_id as u32) << 2)
            | ((has_receiver_dialog_id as u32) << 3);
        writer.store_uint(flags);
        if has_sender_user_id {
            writer.store_long(self.sender.get_user_id());
        } else if has_sender_dialog_id {
            writer.store_long(self.sender.id);
        }
        if has_receiver_dialog_id {
            writer.store_long(self.receiver.id);
        } else {
            writer.store_long(self.receiver.get_user_id());
        }
        writer.store_int(self.date);
        if has_message {
            self.message.store(writer);
        }
    }

    /// `StarGiftAttributeOriginalDetails::parse` (`StarGiftAttribute.hpp:108-138`):
    /// the flag word (bits above the fourth record an error and parsing
    /// continues on zeros), then each field by its bits. No validation.
    pub fn parse(reader: &mut TlReader, version: i32) -> Self {
        let flags = reader.fetch_uint();
        if flags & !0xF != 0 {
            reader.set_error();
        }
        let sender = if flags & 1 != 0 {
            DialogId::from_user(fetch_user_id(reader, version))
        } else if flags & 4 != 0 {
            DialogId::from_int64(reader.fetch_long())
        } else {
            DialogId::default()
        };
        let receiver = if flags & 8 != 0 {
            DialogId::from_int64(reader.fetch_long())
        } else {
            DialogId::from_user(fetch_user_id(reader, version))
        };
        let date = reader.fetch_int();
        let message = if flags & 2 != 0 { FormattedTextWire::parse(reader) } else { FormattedTextWire::default() };
        OriginalDetailsWire { sender, receiver, date, message }
    }
}