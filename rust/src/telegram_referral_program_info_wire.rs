//! The `ReferralProgramInfo` TL wire
//! (`td/telegram/ReferralProgramInfo.hpp:19-54`): the `store`/`parse` template
//! pair, composed with the already judged `ReferralProgramParameters`
//! (`ReferralProgramParameters.hpp:14-36`) and `StarAmount`
//! (`StarAmount.hpp:14-24`) wires.
//!
//! A `uint32` outer flag word with two **derived** bits: `end_date_ != 0`
//! (negative dates included) and `daily_star_amount_ != StarAmount()` (either
//! the int64 star count or the int32 nanostar count nonzero). Then the
//! always-written nested parameters (their own derived month bit, the
//! commission int32, the optional month count int32), the optional `int32` end
//! date and the optional star amount.
//!
//! The default object is 12 bytes, but the nested parameters are invalid for
//! `commission == 0`, so the all-zero wire parses with an error at 12. `store`
//! does not validate; `parse` validates after every field is read and sets the
//! parser error when `parameters.is_valid() && end_date >= 0` fails; the
//! earliest error wins, and the nested parameters check first. `store`
//! recomputes both derived bits, so a set bit with a zero value re-stores
//! without its segment. Nothing CHECKs and there is no version branch.

#![allow(dead_code)]

use crate::tl_binary::{TlReader, TlWriter};
use crate::telegram_referral_program_parameters_wire::ReferralProgramParametersWire;
use crate::telegram_star_amount_wire::StarAmountWire;

/// `td::ReferralProgramInfo` (`ReferralProgramInfo.h:17-19`):
/// `parameters_`, `end_date_` and `daily_star_amount_`.
#[derive(Clone, Copy, Default, PartialEq, Eq, Debug)]
pub struct ReferralProgramInfoWire {
    pub parameters: ReferralProgramParametersWire,
    pub end_date: i32,
    pub daily_star_amount: StarAmountWire,
}

impl ReferralProgramInfoWire {
    /// `ReferralProgramInfo::is_valid` (`ReferralProgramInfo.h:33-35`).
    pub fn is_valid(&self) -> bool {
        self.parameters.is_valid() && self.end_date >= 0
    }

    /// `ReferralProgramInfo::store` (`ReferralProgramInfo.hpp:19-34`): the two
    /// derived outer bits, the parameters, then the end date and the star
    /// amount only when their bits are set. No validation.
    pub fn store(&self, writer: &mut TlWriter) {
        let has_end_date = self.end_date != 0;
        let has_daily_star_amount = self.daily_star_amount != StarAmountWire::default();
        let mut flags = 0u32;
        if has_end_date {
            flags |= 1;
        }
        if has_daily_star_amount {
            flags |= 2;
        }
        writer.store_uint(flags);
        self.parameters.store(writer);
        if has_end_date {
            writer.store_int(self.end_date);
        }
        if has_daily_star_amount {
            self.daily_star_amount.store(writer);
        }
    }

    /// `ReferralProgramInfo::parse` (`ReferralProgramInfo.hpp:36-54`): the
    /// outer flag word (bits above the second record an error and parsing
    /// continues), the nested parameters (which validate themselves), the
    /// optional end date and star amount, then the composed validity check
    /// that calls `set_error` (the earliest error wins).
    pub fn parse(reader: &mut TlReader) -> Self {
        let flags = reader.fetch_uint();
        if flags & !0x3 != 0 {
            reader.set_error();
        }
        let parameters = ReferralProgramParametersWire::parse(reader);
        let end_date = if flags & 1 != 0 { reader.fetch_int() } else { 0 };
        let daily_star_amount = if flags & 2 != 0 {
            StarAmountWire::parse(reader)
        } else {
            StarAmountWire::default()
        };
        let info = ReferralProgramInfoWire { parameters, end_date, daily_star_amount };
        if !info.is_valid() {
            reader.set_error();
        }
        info
    }
}