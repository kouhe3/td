//! `td/telegram/StarSubscriptionPricing.hpp:14-30`: the `store`/`parse` templates.
//!
//! Wire: a `uint32` flag word with **zero** declared bits — the macro pair
//! still writes it, so `store` always emits 0, while `parse`'s
//! `END_PARSE_FLAGS` sees `bit_offset_parse == 0` and rejects any set bit.
//! Then `period_` (`int32`) and `amount_` (`int64`), neither validated: the
//! `is_empty()` predicate belongs to the object face. No CHECK.

#![allow(dead_code)]

use crate::tl_binary::{TlReader, TlWriter};

/// `td/telegram/StarSubscriptionPricing.h:17-45`.
#[derive(Clone, Default)]
pub struct StarSubscriptionPricing {
    pub period: i32,
    pub amount: i64,
}

impl StarSubscriptionPricing {
    pub fn store(&self, writer: &mut TlWriter) {
        // `BEGIN_STORE_FLAGS`/`END_STORE_FLAGS` with no `STORE_FLAG` between them.
        writer.store_uint(0);
        writer.store_int(self.period);
        writer.store_long(self.amount);
    }

    pub fn parse(reader: &mut TlReader) -> StarSubscriptionPricing {
        let flags = reader.fetch_uint();
        if flags != 0 {
            reader.set_error();
        }
        StarSubscriptionPricing { period: reader.fetch_int(), amount: reader.fetch_long() }
    }
}