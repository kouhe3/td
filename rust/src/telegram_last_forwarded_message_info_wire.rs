//! The `LastForwardedMessageInfo` TL wire (`td/telegram/MessageForwardInfo.hpp:18-56`):
//! the `store`/`parse` template pair and the `validate()` tail of `parse`
//! (`MessageForwardInfo.h:53`, implemented beside the `.hpp`).
//!
//! A `uint32` flag word with four bits, in this order: `sender_dialog_id`
//! valid, `!sender_name.empty()`, `date > 0` (three derived bits) and
//! `is_outgoing` (the one real flag, no payload). Then `dialog_id` and
//! `message_id` (`int64` each, unconditional), then the conditional payload in
//! the same field order: sender (`int64`), name (TL string), date (`int32`).
//! The default object is 20 bytes.
//!
//! `parse` ends with `validate()`, which is not on the wire: a mismatched
//! dialog/message validity, an invalid non-zero sender, or a sender/name with a
//! non-positive date resets the whole object to `{}`. That is not an error --
//! `ok` stays true -- but the restore becomes twenty zero bytes.
//!
//! No CHECK on the wire, so no abort pair.

#![allow(dead_code)]

use crate::tl_binary::{TlReader, TlWriter};

/// `UserId::MAX_USER_ID` (`UserId.h:23`).
const MAX_USER_ID: i64 = (1 << 40) - 1;
/// `ChatId::MAX_CHAT_ID` (`ChatId.h:23`).
const MAX_CHAT_ID: i64 = 999999999999;
/// `ChannelId::MAX_CHANNEL_ID` (`ChannelId.h:24`).
const MAX_CHANNEL_ID: i64 = 1000000000000 - (1 << 31);
/// `ChannelId::MAX_MONOFORUM_CHANNEL_ID` (`ChannelId.h:26`).
const MAX_MONOFORUM_CHANNEL_ID: i64 = 3000000000000;
/// `DialogId::ZERO_SECRET_CHAT_ID` (`DialogId.h:26`).
const ZERO_SECRET_CHAT_ID: i64 = -2000000000000;
/// `DialogId::ZERO_CHANNEL_ID` (`DialogId.h:27`).
const ZERO_CHANNEL_ID: i64 = -1000000000000;

/// `DialogId::is_valid()` = `get_type() != DialogType::None`
/// (`DialogId.cpp:16-51`): the branch order matters. The channel branch
/// excludes exactly `ZERO_CHANNEL_ID`, which then falls into the unbounded
/// secret-chat branch, so `-1e12` is a valid secret chat id (F591).
pub fn dialog_id_valid(id: i64) -> bool {
    if id < 0 {
        if -MAX_CHAT_ID <= id {
            return true;
        }
        if ZERO_CHANNEL_ID - MAX_CHANNEL_ID <= id && id != ZERO_CHANNEL_ID {
            return true;
        }
        if ZERO_SECRET_CHAT_ID + i32::MIN as i64 <= id && id != ZERO_SECRET_CHAT_ID {
            return true;
        }
        return ZERO_CHANNEL_ID - MAX_MONOFORUM_CHANNEL_ID <= id;
    }
    0 < id && id <= MAX_USER_ID
}

/// `MessageId::SERVER_ID_SHIFT` (`MessageId.h:27`).
const MESSAGE_ID_SERVER_SHIFT: i64 = 20;
/// `MessageId::FULL_TYPE_MASK` (`MessageId.h:30`).
const MESSAGE_ID_FULL_TYPE_MASK: i64 = (1 << MESSAGE_ID_SERVER_SHIFT) - 1;
/// `MessageId::TYPE_MASK` (`MessageId.h:29`).
const MESSAGE_ID_TYPE_MASK: i64 = (1 << 3) - 1;
/// `MessageId::max()` (`MessageId.h:73-75`).
const MESSAGE_ID_MAX: i64 = ((1 << 31) - 1) << MESSAGE_ID_SERVER_SHIFT;
/// `MessageId::TYPE_YET_UNSENT` (`MessageId.h:32`).
const MESSAGE_ID_TYPE_YET_UNSENT: i64 = 1;
/// `MessageId::TYPE_LOCAL` (`MessageId.h:33`).
const MESSAGE_ID_TYPE_LOCAL: i64 = 2;

/// `MessageId::is_valid()` (`MessageId.cpp:115-124`).
pub fn message_id_valid(id: i64) -> bool {
    if id <= 0 || id > MESSAGE_ID_MAX {
        return false;
    }
    if id & MESSAGE_ID_FULL_TYPE_MASK == 0 {
        return true;
    }
    let message_type = id & MESSAGE_ID_TYPE_MASK;
    message_type == MESSAGE_ID_TYPE_YET_UNSENT || message_type == MESSAGE_ID_TYPE_LOCAL
}

/// `td::LastForwardedMessageInfo` (`MessageForwardInfo.h:29-53`).
#[derive(Clone, Default, PartialEq, Eq, Debug)]
pub struct LastForwardedMessageInfoWire {
    pub dialog_id: i64,
    pub message_id: i64,
    pub sender_dialog_id: i64,
    pub sender_name: Vec<u8>,
    pub date: i32,
    pub is_outgoing: bool,
}

impl LastForwardedMessageInfoWire {
    fn flags(&self) -> u32 {
        ((dialog_id_valid(self.sender_dialog_id)) as u32)
            | ((!self.sender_name.is_empty()) as u32) << 1
            | ((self.date > 0) as u32) << 2
            | (self.is_outgoing as u32) << 3
    }

    /// `LastForwardedMessageInfo::store` (`MessageForwardInfo.hpp:18-40`).
    pub fn store(&self, writer: &mut TlWriter) {
        writer.store_uint(self.flags());
        writer.store_long(self.dialog_id);
        writer.store_long(self.message_id);
        if dialog_id_valid(self.sender_dialog_id) {
            writer.store_long(self.sender_dialog_id);
        }
        if !self.sender_name.is_empty() {
            writer.store_string(&self.sender_name);
        }
        if self.date > 0 {
            writer.store_int(self.date);
        }
    }

    /// `LastForwardedMessageInfo::parse` (`MessageForwardInfo.hpp:42-56`): the
    /// flag word (bits above the fourth record an error and parsing continues
    /// on zeros), the two unconditional ids, each payload by its bit, then
    /// `validate()`.
    pub fn parse(reader: &mut TlReader) -> Self {
        let flags = reader.fetch_uint();
        if flags & !0xf != 0 {
            reader.set_error();
        }
        let dialog_id = reader.fetch_long();
        let message_id = reader.fetch_long();
        let sender_dialog_id = if flags & 1 != 0 { reader.fetch_long() } else { 0 };
        let sender_name = if flags & 2 != 0 { reader.fetch_string() } else { Vec::new() };
        let date = if flags & 4 != 0 { reader.fetch_int() } else { 0 };
        let mut info = LastForwardedMessageInfoWire {
            dialog_id,
            message_id,
            sender_dialog_id,
            sender_name,
            date,
            is_outgoing: flags & 8 != 0,
        };
        info.validate();
        info
    }

    /// `LastForwardedMessageInfo::validate` (`MessageForwardInfo.h:53`): the
    /// three inconsistency conditions reset the whole object to `{}`.
    pub fn validate(&mut self) {
        if dialog_id_valid(self.dialog_id) != message_id_valid(self.message_id)
            || (self.sender_dialog_id != 0 && !dialog_id_valid(self.sender_dialog_id))
            || ((self.sender_dialog_id != 0 || !self.sender_name.is_empty()) && self.date <= 0)
        {
            *self = LastForwardedMessageInfoWire::default();
        }
    }
}