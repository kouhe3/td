//! `td/telegram/CurrencyAmount.hpp:15-47` plus `StarAmount.hpp:14-27` and
//! `TonAmount.hpp:14-27`: the `store`/`parse` templates.
//!
//! Wire: a `uint32` of two **computed** flags — has_star_amount
//! (`star_amount_ != StarAmount()`) and has_ton_amount (`ton_amount_ !=
//! TonAmount()`); both defaults are all zero, so an all-zero sub-object is not
//! written. Then `type_` (`int32`, a cast, never validated), the optional
//! `StarAmount` (`int64` star_count + `int32` nanostar_count) and the optional
//! `TonAmount` (`int64` ton_amount).
//!
//! Note the width mix inside StarAmount: the count is `int64`, the nanograms
//! `int32`. Nothing here validates anything; there is no CHECK.

#![allow(dead_code)]

use crate::tl_binary::{TlReader, TlWriter};

/// `td/telegram/StarAmount.h:17-19`.
#[derive(Clone, Default)]
pub struct StarAmount {
    pub star_count: i64,
    pub nanostar_count: i32,
}

impl StarAmount {
    pub fn is_default(&self) -> bool {
        self.star_count == 0 && self.nanostar_count == 0
    }

    pub fn store(&self, writer: &mut TlWriter) {
        writer.store_long(self.star_count);
        writer.store_int(self.nanostar_count);
    }

    pub fn parse(reader: &mut TlReader) -> StarAmount {
        StarAmount { star_count: reader.fetch_long(), nanostar_count: reader.fetch_int() }
    }
}

/// `td/telegram/TonAmount.h:16-17`.
#[derive(Clone, Default)]
pub struct TonAmount {
    pub ton_amount: i64,
}

impl TonAmount {
    pub fn is_default(&self) -> bool {
        self.ton_amount == 0
    }

    pub fn store(&self, writer: &mut TlWriter) {
        writer.store_long(self.ton_amount);
    }

    pub fn parse(reader: &mut TlReader) -> TonAmount {
        TonAmount { ton_amount: reader.fetch_long() }
    }
}

/// `td/telegram/CurrencyAmount.h:18-22`: `None`, `Star`, `Ton`.
pub const TYPE_NONE: i32 = 0;
pub const TYPE_STAR: i32 = 1;
pub const TYPE_TON: i32 = 2;

#[derive(Clone, Default)]
pub struct CurrencyAmount {
    pub type_: i32,
    pub star_amount: StarAmount,
    pub ton_amount: TonAmount,
}

impl CurrencyAmount {
    pub fn store(&self, writer: &mut TlWriter) {
        let has_star_amount = !self.star_amount.is_default();
        let has_ton_amount = !self.ton_amount.is_default();
        let mut flags = 0u32;
        if has_star_amount {
            flags |= 1;
        }
        if has_ton_amount {
            flags |= 2;
        }
        writer.store_uint(flags);
        writer.store_int(self.type_);
        if has_star_amount {
            self.star_amount.store(writer);
        }
        if has_ton_amount {
            self.ton_amount.store(writer);
        }
    }

    pub fn parse(reader: &mut TlReader) -> CurrencyAmount {
        let flags = reader.fetch_uint();
        let has_star_amount = flags & 1 != 0;
        let has_ton_amount = flags & 2 != 0;
        if flags & !0x3 != 0 {
            reader.set_error();
        }
        let mut amount = CurrencyAmount::default();
        amount.type_ = reader.fetch_int();
        if has_star_amount {
            amount.star_amount = StarAmount::parse(reader);
        }
        if has_ton_amount {
            amount.ton_amount = TonAmount::parse(reader);
        }
        amount
    }
}