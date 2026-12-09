//! The `MessageForwardInfo` TL wire (`td/telegram/MessageForwardInfo.hpp:68-104`):
//! the outer `store`/`parse` template pair, composed from the already judged
//! `MessageOrigin` (`MessageOrigin.hpp:16-67`) and `LastForwardedMessageInfo`
//! (`MessageForwardInfo.hpp:18-62`) wires.
//!
//! A `uint32` flag word with three bits in `STORE_FLAG` order: `is_imported_`
//! (real, no payload), `!last_message_info_.is_empty()` and
//! `!psa_type_.empty()`. `is_empty()` is full equality with a default object,
//! so an `is_outgoing_`-only nested row still counts as non-empty. Then the
//! origin (its own five derived bits and payload), the `int32` date, the nested
//! last-message row when bit1 is set, and the psa type (a TL string) when bit2
//! is set. The default object is twelve bytes.
//!
//! The outer `parse` has no `validate()`, but `LastForwardedMessageInfo::parse`
//! still validates its own row: an inconsistent nested row written by `store`
//! comes back as `{}`, and the outer bit1 disappears on the next store. The
//! nested `MessageOrigin::parse` keeps its channel `CHECK`, reachable through
//! the wrapper; that is not modelled here beyond the shared port's assertion.

#![allow(dead_code)]

use crate::tl_binary::{TlReader, TlWriter};
use crate::telegram_last_forwarded_message_info_wire::LastForwardedMessageInfoWire;
use crate::telegram_message_origin::{MessageOrigin, CURRENT_VERSION};

#[derive(Clone, Default)]
pub struct MessageForwardInfoWire {
    pub origin: MessageOrigin,
    pub date: i32,
    pub last_message_info: LastForwardedMessageInfoWire,
    pub psa_type: Vec<u8>,
    pub is_imported: bool,
}

impl MessageForwardInfoWire {
    /// `MessageForwardInfo::store` (`MessageForwardInfo.hpp:68-85`).
    pub fn store(&self, writer: &mut TlWriter) {
        let has_last_message_info = self.last_message_info != LastForwardedMessageInfoWire::default();
        let mut flags = self.is_imported as u32;
        if has_last_message_info {
            flags |= 2;
        }
        if !self.psa_type.is_empty() {
            flags |= 4;
        }
        writer.store_uint(flags);
        self.origin.store(writer);
        writer.store_int(self.date);
        if has_last_message_info {
            self.last_message_info.store(writer);
        }
        if !self.psa_type.is_empty() {
            writer.store_string(&self.psa_type);
        }
    }

    /// `MessageForwardInfo::parse` (`MessageForwardInfo.hpp:87-104`) at the
    /// database's current version.
    pub fn parse(reader: &mut TlReader) -> Self {
        Self::parse_with_version(reader, CURRENT_VERSION)
    }

    /// The same parse with `parser.version()` forced; only the nested origin's
    /// `UserId` branch reads it.
    pub fn parse_with_version(reader: &mut TlReader, version: i32) -> Self {
        let flags = reader.fetch_uint();
        if flags & !0x7 != 0 {
            reader.set_error();
        }
        let origin = MessageOrigin::parse_with_version(reader, version);
        let date = reader.fetch_int();
        let last_message_info = if flags & 2 != 0 {
            LastForwardedMessageInfoWire::parse(reader)
        } else {
            LastForwardedMessageInfoWire::default()
        };
        let psa_type = if flags & 4 != 0 { reader.fetch_string() } else { Vec::new() };
        MessageForwardInfoWire {
            origin,
            date,
            last_message_info,
            psa_type,
            is_imported: flags & 1 != 0,
        }
    }
}