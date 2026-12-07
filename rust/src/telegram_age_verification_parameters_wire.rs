//! The `AgeVerificationParameters` TL wire
//! (`td/telegram/AgeVerificationParameters.hpp:14-32`): the
//! `AgeVerificationParameters::store`/`parse` template pair.
//!
//! Wire: a `uint32` flag word with one bit (`need_verification_`; parsing
//! refuses a nonzero bit above 0 but keeps reading on zeros), then
//! `bot_username_` (TL string), `country_` (TL string), `min_age_` (`int32`).
//! No validation, so the default object is `4 + 4 + 4 + 4 = 16` bytes.
//!
//! The flag is a real stored member (not derived), so it round-trips verbatim.
//! Nothing CHECKs.

#![allow(dead_code)]

use crate::tl_binary::{TlReader, TlWriter};

/// `td::AgeVerificationParameters` (`AgeVerificationParameters.h:23-26`).
#[derive(Clone, PartialEq, Eq, Debug, Default)]
pub struct AgeVerificationParametersWire {
    pub need_verification: bool,
    pub bot_username: Vec<u8>,
    pub country: Vec<u8>,
    pub min_age: i32,
}

impl AgeVerificationParametersWire {
    /// `AgeVerificationParameters::store` (`AgeVerificationParameters.hpp:14-23`).
    pub fn store(&self, writer: &mut TlWriter) {
        writer.store_uint(if self.need_verification { 1 } else { 0 });
        writer.store_string(&self.bot_username);
        writer.store_string(&self.country);
        writer.store_int(self.min_age);
    }

    /// `AgeVerificationParameters::parse` (`AgeVerificationParameters.hpp:25-32`):
    /// the flag word (refused above bit 0, but the bit is read first and parsing
    /// continues), then the two strings and the `int32`, no validation.
    pub fn parse(reader: &mut TlReader) -> Self {
        let flags = reader.fetch_uint();
        let need_verification = flags & 1 != 0;
        if flags & !1 != 0 {
            reader.set_error();
        }
        let bot_username = reader.fetch_string();
        let country = reader.fetch_string();
        let min_age = reader.fetch_int();
        AgeVerificationParametersWire { need_verification, bot_username, country, min_age }
    }
}