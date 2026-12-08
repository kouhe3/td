//! The `BusinessAwayMessage` and `BusinessAwayMessageSchedule` TL wire
//! (`td/telegram/BusinessAwayMessage.hpp:14-40`,
//! `td/telegram/BusinessAwayMessageSchedule.hpp:14-47`): both `store`/`parse`
//! template pairs.
//!
//! `BusinessAwayMessage`: a `uint32` flag word with one bit (`offline_only_`,
//! a real stored member; parsing refuses a nonzero higher bit but keeps
//! reading), then `shortcut_id_` (`int32`, no validation), then the nested
//! `BusinessRecipients` wire (reused from `telegram_business_recipients.rs`:
//! seven flag bits, two optional `vector<UserId>`), then the nested schedule.
//!
//! `BusinessAwayMessageSchedule`: a `uint32` flag word with two **derived**
//! bits (`has_start_date = start_date_ != 0`, `has_end_date = end_date_ != 0`),
//! then `type_` (`Type : int32`, `{Always=0, OutsideOfWorkHours=1, Custom=2}`,
//! any `int32` kept verbatim), then the two optional `int32` dates. A
//! non-canonical wire (flag set with a zero date) re-stores with that bit
//! cleared.
//!
//! Nothing CHECKs.

#![allow(dead_code)]

use crate::telegram_business_recipients::BusinessRecipients;
use crate::tl_binary::{TlReader, TlWriter};

/// `BusinessAwayMessageSchedule::Type` values
/// (`BusinessAwayMessageSchedule.h:44`).
pub const SCHEDULE_TYPE_ALWAYS: i32 = 0;
pub const SCHEDULE_TYPE_OUTSIDE_OF_WORK_HOURS: i32 = 1;
pub const SCHEDULE_TYPE_CUSTOM: i32 = 2;

/// `td::BusinessAwayMessageSchedule`
/// (`BusinessAwayMessageSchedule.h:44-48`): `type_` and the two dates.
#[derive(Clone, Copy, PartialEq, Eq, Debug, Default)]
pub struct BusinessAwayMessageScheduleWire {
    /// The raw `Type` wire value; any `int32` is kept verbatim.
    pub type_: i32,
    pub start_date: i32,
    pub end_date: i32,
}

impl BusinessAwayMessageScheduleWire {
    /// `BusinessAwayMessageSchedule::store`
    /// (`BusinessAwayMessageSchedule.hpp:14-28`): the two derived flags, the
    /// type, then each date only when nonzero.
    pub fn store(&self, writer: &mut TlWriter) {
        let has_start_date = self.start_date != 0;
        let has_end_date = self.end_date != 0;
        let flags = (has_start_date as u32) | ((has_end_date as u32) << 1);
        writer.store_uint(flags);
        writer.store_int(self.type_);
        if has_start_date {
            writer.store_int(self.start_date);
        }
        if has_end_date {
            writer.store_int(self.end_date);
        }
    }

    /// `BusinessAwayMessageSchedule::parse`
    /// (`BusinessAwayMessageSchedule.hpp:30-47`): the flag word (refused above
    /// bit 1, but the bits are read first and parsing continues), the type, then
    /// each date only when its bit is set.
    pub fn parse(reader: &mut TlReader) -> Self {
        let flags = reader.fetch_uint();
        let has_start_date = flags & 1 != 0;
        let has_end_date = flags & 2 != 0;
        if flags & !3 != 0 {
            reader.set_error();
        }
        let type_ = reader.fetch_int();
        let start_date = if has_start_date { reader.fetch_int() } else { 0 };
        let end_date = if has_end_date { reader.fetch_int() } else { 0 };
        BusinessAwayMessageScheduleWire { type_, start_date, end_date }
    }
}

/// `td::BusinessAwayMessage` (`BusinessAwayMessage.h:56-60`): the shortcut id,
/// the recipients, the schedule and the offline flag.
#[derive(Clone, Default, PartialEq, Eq)]
pub struct BusinessAwayMessageWire {
    /// `QuickReplyShortcutId`, stored as a bare `int32`; any value is kept.
    pub shortcut_id: i32,
    pub offline_only: bool,
    pub recipients: BusinessRecipients,
    pub schedule: BusinessAwayMessageScheduleWire,
}

impl BusinessAwayMessageWire {
    /// `BusinessAwayMessage::store` (`BusinessAwayMessage.hpp:14-23`): the one
    /// real flag, the shortcut id, the recipients, then the schedule.
    pub fn store(&self, writer: &mut TlWriter) {
        writer.store_uint(if self.offline_only { 1 } else { 0 });
        writer.store_int(self.shortcut_id);
        self.recipients.store(writer);
        self.schedule.store(writer);
    }

    /// `BusinessAwayMessage::parse` (`BusinessAwayMessage.hpp:25-40`): the flag
    /// word (refused above bit 0, but the bit is read first and parsing
    /// continues), the shortcut id, the recipients, then the schedule.
    pub fn parse(reader: &mut TlReader) -> Self {
        let flags = reader.fetch_uint();
        let offline_only = flags & 1 != 0;
        if flags & !1 != 0 {
            reader.set_error();
        }
        let shortcut_id = reader.fetch_int();
        let mut recipients = BusinessRecipients::default();
        recipients.parse(reader);
        let schedule = BusinessAwayMessageScheduleWire::parse(reader);
        BusinessAwayMessageWire { shortcut_id, offline_only, recipients, schedule }
    }
}