//! `td/telegram/TempPasswordState.hpp:14-28`: the `store`/`parse` templates.
//!
//! Wire: `temp_password` (one TL string) and `valid_until` (`int32`) — there is
//! no flag word. `store` starts with `CHECK(has_temp_password)`, so a default
//! state cannot be written; `parse` sets the flag unconditionally and never
//! validates the password, so an empty password round-trips and even a failed
//! parse leaves a writable object.

#![allow(dead_code)]

use crate::tl_binary::{TlReader, TlWriter};

/// `td/telegram/TempPasswordState.h:15-27`.
#[derive(Clone, Default)]
pub struct TempPasswordState {
    pub has_temp_password: bool,
    pub temp_password: Vec<u8>,
    pub valid_until: i32,
}

impl TempPasswordState {
    pub fn store(&self, writer: &mut TlWriter) {
        assert!(self.has_temp_password, "TempPasswordState::store CHECK(has_temp_password) failed");
        writer.store_string(&self.temp_password);
        writer.store_int(self.valid_until);
    }

    pub fn parse(reader: &mut TlReader) -> TempPasswordState {
        TempPasswordState {
            has_temp_password: true,
            temp_password: reader.fetch_string(),
            valid_until: reader.fetch_int(),
        }
    }
}