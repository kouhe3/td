//! The `ReferralProgramParameters` TL wire
//! (`td/telegram/ReferralProgramParameters.hpp:14-36`): the `store`/`parse`
//! template pair.
//!
//! Wire: a `uint32` flag word with one **derived** bit
//! (`has_month_count = month_count != 0`; parsing refuses a nonzero higher bit
//! but keeps reading), then `commission` (`int32`), then `month_count`
//! (`int32`) only when the flag is set.
//!
//! `store` does not validate; `parse` validates afterwards and sets the parser
//! error when `is_valid() = 1 <= commission <= 999 && 0 <= month_count <= 36`
//! fails. The error position is after the last field read (8 or 12), and the
//! first error wins because `set_error` keeps the earliest position.

#![allow(dead_code)]

use crate::tl_binary::{TlReader, TlWriter};

/// `td::ReferralProgramParameters` (`ReferralProgramParameters.h:18-19`).
#[derive(Clone, Copy, Default, PartialEq, Eq, Debug)]
pub struct ReferralProgramParametersWire {
    pub commission: i32,
    pub month_count: i32,
}

impl ReferralProgramParametersWire {
    /// `ReferralProgramParameters::is_valid`
    /// (`ReferralProgramParameters.h:37-39`).
    pub fn is_valid(&self) -> bool {
        (1..=999).contains(&self.commission) && (0..=36).contains(&self.month_count)
    }

    /// `ReferralProgramParameters::store`
    /// (`ReferralProgramParameters.hpp:14-22`): the derived month flag, the
    /// commission, then the month count only when nonzero. No validation.
    pub fn store(&self, writer: &mut TlWriter) {
        let has_month_count = self.month_count != 0;
        writer.store_uint(has_month_count as u32);
        writer.store_int(self.commission);
        if has_month_count {
            writer.store_int(self.month_count);
        }
    }

    /// `ReferralProgramParameters::parse`
    /// (`ReferralProgramParameters.hpp:24-36`): the flag word (refused above
    /// bit 0, but the bit is read first and parsing continues), the commission,
    /// the optional month count, then the validity check that calls
    /// `set_error`.
    pub fn parse(reader: &mut TlReader) -> Self {
        let flags = reader.fetch_uint();
        let has_month_count = flags & 1 != 0;
        if flags & !1 != 0 {
            reader.set_error();
        }
        let commission = reader.fetch_int();
        let month_count = if has_month_count { reader.fetch_int() } else { 0 };
        let parameters = ReferralProgramParametersWire { commission, month_count };
        if !parameters.is_valid() {
            reader.set_error();
        }
        parameters
    }
}