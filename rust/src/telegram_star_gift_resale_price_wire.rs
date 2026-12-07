//! The `StarGiftResalePrice` TL wire (`td/telegram/StarGiftResalePrice.hpp:14-30`):
//! the `StarGiftResalePrice::store`/`parse` template pair.
//!
//! Wire: a `uint32` flag word with one bit (`has_amount = amount_ != 0`; parsing
//! refuses a nonzero higher bit but keeps reading on zeros), then `type_`
//! (`Type : int32`, `{None=0, Star=1, Ton=2}`), then `amount_` (`int64`) only
//! when `has_amount`.
//!
//! The flag is DERIVED from `amount_` on every `store` (it is not a member), and
//! `amount_` is only read when the flag is set, so a non-canonical wire
//! (`has_amount = 1` with `amount = 0`) re-stores as the default: a zero flag
//! word, the type, and NO amount field. Nothing CHECKs.

#![allow(dead_code)]

use crate::tl_binary::{TlReader, TlWriter};

/// `StarGiftResalePrice::Type` values (`StarGiftResalePrice.h:29`).
pub const TYPE_NONE: i32 = 0;
pub const TYPE_STAR: i32 = 1;
pub const TYPE_TON: i32 = 2;

/// `td::StarGiftResalePrice` (`StarGiftResalePrice.h:30-31`): `type_` and
/// `amount_`.
#[derive(Clone, Copy, PartialEq, Eq, Debug, Default)]
pub struct StarGiftResalePriceWire {
    /// The raw `Type` wire value; any `int32` is kept verbatim.
    pub type_: i32,
    pub amount: i64,
}

impl StarGiftResalePriceWire {
    /// `StarGiftResalePrice::store` (`StarGiftResalePrice.hpp:14-23`): the
    /// derived `has_amount` flag, `type_`, then `amount_` only when set.
    pub fn store(&self, writer: &mut TlWriter) {
        let has_amount = self.amount != 0;
        writer.store_uint(if has_amount { 1 } else { 0 });
        writer.store_int(self.type_);
        if has_amount {
            writer.store_long(self.amount);
        }
    }

    /// `StarGiftResalePrice::parse` (`StarGiftResalePrice.hpp:25-34`): the flag
    /// word (refused above bit 0, but the bit is read first and parsing
    /// continues), `type_`, then `amount_` only when `has_amount`.
    pub fn parse(reader: &mut TlReader) -> Self {
        let flags = reader.fetch_uint();
        let has_amount = flags & 1 != 0;
        if flags & !1 != 0 {
            reader.set_error();
        }
        let type_ = reader.fetch_int();
        let amount = if has_amount { reader.fetch_long() } else { 0 };
        StarGiftResalePriceWire { type_, amount }
    }
}