//! The `PremiumGiftOption` TL wire (`td/telegram/PremiumGiftOption.hpp:14-70`):
//! the `store`/`parse` template pair.
//!
//! A `uint32` flag word with eight bits, in this order: `months != 0`,
//! `!currency.empty()`, `amount != 0`, `!bot_url.empty()`,
//! `!store_product.empty()`, `is_current` (real), `is_upgrade` (real),
//! `!transaction.empty()`. The payload follows in the same field order, each
//! only when its bit is set: months (`int32`), currency (TL string), amount
//! (`int64`), bot_url, store_product and transaction (TL strings). The two real
//! flags have no payload and sit between the string bits.
//!
//! No validation on the wire, no version branch, no CHECK.

#![allow(dead_code)]

use crate::tl_binary::{TlReader, TlWriter};

/// `td::PremiumGiftOption` (`PremiumGiftOption.h:18-26`).
#[derive(Clone, Default, PartialEq, Eq, Debug)]
pub struct PremiumGiftOptionWire {
    pub months: i32,
    pub is_current: bool,
    pub is_upgrade: bool,
    pub currency: Vec<u8>,
    pub amount: i64,
    pub bot_url: Vec<u8>,
    pub store_product: Vec<u8>,
    pub transaction: Vec<u8>,
}

impl PremiumGiftOptionWire {
    fn flags(&self) -> u32 {
        ((self.months != 0) as u32)
            | ((!self.currency.is_empty()) as u32) << 1
            | ((self.amount != 0) as u32) << 2
            | ((!self.bot_url.is_empty()) as u32) << 3
            | ((!self.store_product.is_empty()) as u32) << 4
            | (self.is_current as u32) << 5
            | (self.is_upgrade as u32) << 6
            | ((!self.transaction.is_empty()) as u32) << 7
    }

    /// `PremiumGiftOption::store` (`PremiumGiftOption.hpp:14-46`).
    pub fn store(&self, writer: &mut TlWriter) {
        writer.store_uint(self.flags());
        if self.months != 0 {
            writer.store_int(self.months);
        }
        if !self.currency.is_empty() {
            writer.store_string(&self.currency);
        }
        if self.amount != 0 {
            writer.store_long(self.amount);
        }
        if !self.bot_url.is_empty() {
            writer.store_string(&self.bot_url);
        }
        if !self.store_product.is_empty() {
            writer.store_string(&self.store_product);
        }
        if !self.transaction.is_empty() {
            writer.store_string(&self.transaction);
        }
    }

    /// `PremiumGiftOption::parse` (`PremiumGiftOption.hpp:48-70`): the flag
    /// word (no unknown bits are possible below bit 8; above it the parser
    /// records an error and keeps reading), then each payload field by its bit.
    pub fn parse(reader: &mut TlReader) -> Self {
        let flags = reader.fetch_uint();
        if flags & !0xff != 0 {
            reader.set_error();
        }
        let months = if flags & 1 != 0 { reader.fetch_int() } else { 0 };
        let is_current = flags & (1 << 5) != 0;
        let is_upgrade = flags & (1 << 6) != 0;
        let currency = if flags & 2 != 0 { reader.fetch_string() } else { Vec::new() };
        let amount = if flags & 4 != 0 { reader.fetch_long() } else { 0 };
        let bot_url = if flags & 8 != 0 { reader.fetch_string() } else { Vec::new() };
        let store_product = if flags & 16 != 0 { reader.fetch_string() } else { Vec::new() };
        let transaction = if flags & 128 != 0 { reader.fetch_string() } else { Vec::new() };
        PremiumGiftOptionWire {
            months,
            is_current,
            is_upgrade,
            currency,
            amount,
            bot_url,
            store_product,
            transaction,
        }
    }
}