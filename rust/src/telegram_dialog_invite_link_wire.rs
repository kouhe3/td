//! The `DialogInviteLink` TL wire (`td/telegram/DialogInviteLink.hpp:19-118`):
//! the `store`/`parse` pair of `DialogInviteLink.h:19-49`.
//!
//! An eleven-bit `uint32` flag word: bit0 `is_revoked`, bit1 `is_permanent`,
//! bit7 `creates_join_request` are real bits; bit2/3/4/5/6/8/10 are derived from
//! `expire_date`/`usage_limit`/`usage_count`/`edit_date`/`request_count`/
//! `title`/`expired_usage_count` being non-zero, and bit9 from
//! `!pricing.is_empty()`, i.e. `period > 0 && amount > 0`. Then the always-written
//! `invite_link` (a TL string), `creator_user_id` (int64), `date` (int32), the
//! optional int32 fields in that order, the optional title, the optional pricing
//! (`telegram_star_subscription_pricing.rs`), and the optional expired count.
//!
//! `store` has no `CHECK` and validates nothing. `parse` records unknown bits
//! (above bit10) as an error at offset 4 and keeps going; afterwards it runs
//! `if (creates_join_request_) usage_limit_ = 0;`, so a wire that sets both
//! bits loses bit3 on restore. `UserId::store` is always an int64 while
//! `UserId::parse` switches at `Version::Support64BitIds` (33).

#![allow(dead_code)]

use crate::telegram_star_subscription_pricing::StarSubscriptionPricing;
use crate::tl_binary::{TlReader, TlWriter};

/// `static_cast<int32>(td::Version::Support64BitIds)`, measured as 33.
pub const SUPPORT_64_BIT_IDS: i32 = 33;

/// `UserId::MAX_USER_ID` (`td/telegram/UserId.h:27`).
pub const MAX_USER_ID: i64 = (1 << 40) - 1;

/// `td::DialogInviteLink` (`DialogInviteLink.h:19-49`).
#[derive(Clone, Default)]
pub struct DialogInviteLinkWire {
    pub invite_link: Vec<u8>,
    pub title: Vec<u8>,
    pub creator_user_id: i64,
    pub pricing: StarSubscriptionPricing,
    pub date: i32,
    pub edit_date: i32,
    pub expire_date: i32,
    pub usage_limit: i32,
    pub usage_count: i32,
    pub expired_usage_count: i32,
    pub request_count: i32,
    pub creates_join_request: bool,
    pub is_revoked: bool,
    pub is_permanent: bool,
}

fn fetch_user_id(reader: &mut TlReader, version: i32) -> i64 {
    if version >= SUPPORT_64_BIT_IDS {
        reader.fetch_long()
    } else {
        reader.fetch_int() as i64
    }
}

impl DialogInviteLinkWire {
    /// `DialogInviteLink::is_valid` (`DialogInviteLink.h:64-66`).
    pub fn is_valid(&self) -> bool {
        !self.invite_link.is_empty()
            && 0 < self.creator_user_id
            && self.creator_user_id <= MAX_USER_ID
            && self.date > 0
    }

    /// `StarSubscriptionPricing::is_empty` (`StarSubscriptionPricing.h:34-36`).
    fn has_pricing(&self) -> bool {
        !(self.pricing.period <= 0 || self.pricing.amount <= 0)
    }

    /// `DialogInviteLink::store` (`DialogInviteLink.hpp:19-68`).
    pub fn store(&self, writer: &mut TlWriter) {
        let has_expire_date = self.expire_date != 0;
        let has_usage_limit = self.usage_limit != 0;
        let has_usage_count = self.usage_count != 0;
        let has_edit_date = self.edit_date != 0;
        let has_request_count = self.request_count != 0;
        let has_title = !self.title.is_empty();
        let has_pricing = self.has_pricing();
        let has_expired_usage_count = self.expired_usage_count != 0;
        let flags = (self.is_revoked as u32)
            | ((self.is_permanent as u32) << 1)
            | ((has_expire_date as u32) << 2)
            | ((has_usage_limit as u32) << 3)
            | ((has_usage_count as u32) << 4)
            | ((has_edit_date as u32) << 5)
            | ((has_request_count as u32) << 6)
            | ((self.creates_join_request as u32) << 7)
            | ((has_title as u32) << 8)
            | ((has_pricing as u32) << 9)
            | ((has_expired_usage_count as u32) << 10);
        writer.store_uint(flags);
        writer.store_string(&self.invite_link);
        writer.store_long(self.creator_user_id);
        writer.store_int(self.date);
        if has_expire_date {
            writer.store_int(self.expire_date);
        }
        if has_usage_limit {
            writer.store_int(self.usage_limit);
        }
        if has_usage_count {
            writer.store_int(self.usage_count);
        }
        if has_edit_date {
            writer.store_int(self.edit_date);
        }
        if has_request_count {
            writer.store_int(self.request_count);
        }
        if has_title {
            writer.store_string(&self.title);
        }
        if has_pricing {
            self.pricing.store(writer);
        }
        if has_expired_usage_count {
            writer.store_int(self.expired_usage_count);
        }
    }

    /// `DialogInviteLink::parse` (`DialogInviteLink.hpp:70-117`).
    pub fn parse(reader: &mut TlReader, version: i32) -> Self {
        let flags = reader.fetch_uint();
        if flags & !0x7FF != 0 {
            reader.set_error();
        }
        let invite_link = reader.fetch_string();
        let creator_user_id = fetch_user_id(reader, version);
        let date = reader.fetch_int();
        let expire_date = if flags & 0x004 != 0 { reader.fetch_int() } else { 0 };
        let usage_limit = if flags & 0x008 != 0 { reader.fetch_int() } else { 0 };
        let usage_count = if flags & 0x010 != 0 { reader.fetch_int() } else { 0 };
        let edit_date = if flags & 0x020 != 0 { reader.fetch_int() } else { 0 };
        let request_count = if flags & 0x040 != 0 { reader.fetch_int() } else { 0 };
        let title = if flags & 0x100 != 0 { reader.fetch_string() } else { Vec::new() };
        let pricing =
            if flags & 0x200 != 0 { StarSubscriptionPricing::parse(reader) } else { StarSubscriptionPricing::default() };
        let expired_usage_count = if flags & 0x400 != 0 { reader.fetch_int() } else { 0 };
        let creates_join_request = flags & 0x080 != 0;
        DialogInviteLinkWire {
            invite_link,
            title,
            creator_user_id,
            pricing,
            date,
            edit_date,
            expire_date,
            usage_limit: if creates_join_request { 0 } else { usage_limit },
            usage_count,
            expired_usage_count,
            request_count,
            creates_join_request,
            is_revoked: flags & 1 != 0,
            is_permanent: flags & 2 != 0,
        }
    }
}