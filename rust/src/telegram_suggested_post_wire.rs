//! The `SuggestedPost` TL wire (`td/telegram/SuggestedPost.hpp:18-52`): the
//! `store`/`parse` template pair, composed with the already judged
//! `SuggestedPostPrice` wire (`SuggestedPostPrice.hpp:14-34`).
//!
//! A `uint32` flag word with four bits in `STORE_FLAG` order: `is_accepted_`
//! and `is_rejected_` (real, no payload), `!price_.is_empty()` and
//! `schedule_date_ != 0`. `SuggestedPostPrice::is_empty()` is
//! `type_ == Type::None`, so a nonzero amount alone does not make the price
//! present, while a `Type::Star` price with amount zero does. Then the nested
//! price when bit2 is set, and the `int32` schedule date when bit3 is set. The
//! default object is four bytes.
//!
//! Nothing validates; `store` recomputes both derived bits, so a wire with
//! bit2 set and `type_ == None` re-stores without the price segment, and bit3
//! with a zero date disappears the same way. No CHECK and no version branch.

#![allow(dead_code)]

use crate::tl_binary::{TlReader, TlWriter};
use crate::telegram_suggested_post_price_wire::{SuggestedPostPriceWire, TYPE_NONE};

#[derive(Clone, Default)]
pub struct SuggestedPostWire {
    pub price: SuggestedPostPriceWire,
    pub schedule_date: i32,
    pub is_accepted: bool,
    pub is_rejected: bool,
}

impl SuggestedPostWire {
    /// `SuggestedPost::store` (`SuggestedPost.hpp:18-34`).
    pub fn store(&self, writer: &mut TlWriter) {
        let has_price = self.price.type_ != TYPE_NONE;
        let has_schedule_date = self.schedule_date != 0;
        let mut flags = self.is_accepted as u32;
        if self.is_rejected {
            flags |= 2;
        }
        if has_price {
            flags |= 4;
        }
        if has_schedule_date {
            flags |= 8;
        }
        writer.store_uint(flags);
        if has_price {
            self.price.store(writer);
        }
        if has_schedule_date {
            writer.store_int(self.schedule_date);
        }
    }

    /// `SuggestedPost::parse` (`SuggestedPost.hpp:36-52`): the flag word (bits
    /// above the fourth record an error and parsing continues on zeros), then
    /// the price when bit2 is set and the date when bit3 is set.
    pub fn parse(reader: &mut TlReader) -> Self {
        let flags = reader.fetch_uint();
        if flags & !0xf != 0 {
            reader.set_error();
        }
        let price = if flags & 4 != 0 {
            SuggestedPostPriceWire::parse(reader)
        } else {
            SuggestedPostPriceWire::default()
        };
        let schedule_date = if flags & 8 != 0 { reader.fetch_int() } else { 0 };
        SuggestedPostWire {
            price,
            schedule_date,
            is_accepted: flags & 1 != 0,
            is_rejected: flags & 2 != 0,
        }
    }
}