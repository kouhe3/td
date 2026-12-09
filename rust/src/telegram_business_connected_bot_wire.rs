//! The `BusinessConnectedBot` TL wire (`td/telegram/BusinessConnectedBot.hpp:19-76`).
//!
//! Wire: a five-bit flag word -- bit0 `can_reply` (a local constant false in
//! store), bit1 `has_rights` (a local constant true), bits 2..4 derived from
//! `device_`/`location_`/`date_` -- then `user_id_` (a `UserId`: eight bytes on
//! store, version-branched on parse), `recipients_` (the judged
//! `BusinessRecipients` pair), `rights_` (the fourteen-bit
//! `BusinessBotRights` word; when bit1 is clear the parse takes
//! `BusinessBotRights::legacy(can_reply)` instead), the optional device
//! string, the optional location string and the optional int32 date.
//!
//! Trap: `store` shadows the `location_` member with a local empty string. The
//! flag is computed from the member before the shadow, but the payload written
//! when bit3 is set is the empty local, so a stored non-empty location only
//! leaves the bit behind; a parsed location lives in the member, so the next
//! store keeps bit3 and rewrites the string as empty. Nothing validates, there
//! is no CHECK, and unknown flag bits record an error at 4 and parsing
//! continues.

#![allow(dead_code)]

use crate::telegram_business_bot_rights::BusinessBotRights;
use crate::telegram_business_recipients::BusinessRecipients;
use crate::tl_binary::{TlReader, TlWriter};

/// `static_cast<int32>(td::Version::Support64BitIds)`, measured as 33.
pub const SUPPORT_64_BIT_IDS: i32 = 33;

/// `STORE_FLAG(has_rights)` with the local constant `true`.
pub const FLAG_HAS_RIGHTS: u32 = 1 << 1;

/// `td::BusinessConnectedBot` (`BusinessConnectedBot.h:21-72`).
#[derive(Clone, Default, PartialEq, Eq)]
pub struct BusinessConnectedBotWire {
    pub user_id: i64,
    pub recipients: BusinessRecipients,
    pub rights: BusinessBotRights,
    pub device: Vec<u8>,
    pub location: Vec<u8>,
    pub date: i32,
}

/// `BusinessBotRights::store` (`BusinessBotRights.hpp:16-36`): the fourteen
/// flags in declaration order.
fn store_rights(rights: &BusinessBotRights, writer: &mut TlWriter) {
    let mut flags = 0u32;
    for (index, flag) in rights.flags.iter().enumerate() {
        if *flag {
            flags |= 1 << index;
        }
    }
    writer.store_uint(flags);
}

/// `BusinessBotRights::parse` (`BusinessBotRights.hpp:38-58`).
fn parse_rights(reader: &mut TlReader) -> BusinessBotRights {
    let flags = reader.fetch_uint();
    if flags & !0x3FFF != 0 {
        reader.set_error();
    }
    let mut bits = [false; 14];
    for (index, bit) in bits.iter_mut().enumerate() {
        *bit = flags & (1 << index) != 0;
    }
    BusinessBotRights { flags: bits }
}

impl BusinessConnectedBotWire {
    /// `BusinessConnectedBot::store` (`BusinessConnectedBot.hpp:19-46`).
    pub fn store(&self, writer: &mut TlWriter) {
        let has_device = !self.device.is_empty();
        let has_location = !self.location.is_empty();
        let has_date = self.date != 0;
        let flags = FLAG_HAS_RIGHTS
            | ((has_device as u32) << 2)
            | ((has_location as u32) << 3)
            | ((has_date as u32) << 4);
        writer.store_uint(flags);
        writer.store_long(self.user_id);
        self.recipients.store(writer);
        store_rights(&self.rights, writer);
        if has_device {
            writer.store_string(&self.device);
        }
        if has_location {
            // The C++ store shadows the member with a local empty `location_`.
            writer.store_string(&[]);
        }
        if has_date {
            writer.store_int(self.date);
        }
    }

    /// `BusinessConnectedBot::parse` (`BusinessConnectedBot.hpp:48-76`): the
    /// `UserId` takes the version branch; the nested recipients parser assumes
    /// eight-byte ids, so the probe pins version 61.
    pub fn parse(reader: &mut TlReader, version: i32) -> Self {
        let flags = reader.fetch_uint();
        let can_reply = flags & 1 != 0;
        let has_rights = flags & 2 != 0;
        let has_device = flags & 4 != 0;
        let has_location = flags & 8 != 0;
        let has_date = flags & 16 != 0;
        if flags & !0x1F != 0 {
            reader.set_error();
        }
        let user_id = if version >= SUPPORT_64_BIT_IDS {
            reader.fetch_long()
        } else {
            reader.fetch_int() as i64
        };
        let mut recipients = BusinessRecipients::default();
        recipients.parse(reader);
        let rights = if has_rights { parse_rights(reader) } else { BusinessBotRights::legacy(can_reply) };
        let device = if has_device { reader.fetch_string() } else { Vec::new() };
        let location = if has_location { reader.fetch_string() } else { Vec::new() };
        let date = if has_date { reader.fetch_int() } else { 0 };
        Self { user_id, recipients, rights, device, location, date }
    }
}
