//! The `StarGiftSettings` TL wire
//! (`td/telegram/StarGiftSettings.hpp:15-40`), nesting the
//! `DisallowedGiftsSettings` wire.
//!
//! A `uint32` flag word with two bits: bit0 `display_gifts_button_` (a real
//! stored member) and bit1
//! `has_default_disallowed_gifts = disallowed_gifts.is_default()`
//! (**derived** on every store). The nested five-bit word follows only when bit1
//! is clear. Parsing refuses nonzero unknown bits in both words but keeps
//! reading; the outer check runs before the nested word is read. Nothing CHECKs.

#![allow(dead_code)]

use crate::telegram_disallowed_gifts_settings_wire::DisallowedGiftsSettingsWire;
use crate::tl_binary::{TlReader, TlWriter};

/// `td::StarGiftSettings` (`StarGiftSettings.h:18-20`).
#[derive(Clone, Copy, Default, PartialEq, Eq, Debug)]
pub struct StarGiftSettingsWire {
    pub display_gifts_button: bool,
    pub disallowed_gifts: DisallowedGiftsSettingsWire,
}

impl StarGiftSettingsWire {
    /// `StarGiftSettings::store` (`StarGiftSettings.hpp:15-26`): the derived
    /// default bit, then the nested word only when the settings are not default.
    pub fn store(&self, writer: &mut TlWriter) {
        let has_default_disallowed_gifts = self.disallowed_gifts.is_default();
        let flags = (self.display_gifts_button as u32) | ((has_default_disallowed_gifts as u32) << 1);
        writer.store_uint(flags);
        if !has_default_disallowed_gifts {
            self.disallowed_gifts.store(writer);
        }
    }

    /// `StarGiftSettings::parse` (`StarGiftSettings.hpp:28-40`): both bits, the
    /// unknown-bit check, then the nested word only when bit1 is clear.
    pub fn parse(reader: &mut TlReader) -> Self {
        let flags = reader.fetch_uint();
        let display_gifts_button = flags & 1 != 0;
        let has_default_disallowed_gifts = flags & 2 != 0;
        if flags & !3 != 0 {
            reader.set_error();
        }
        let disallowed_gifts = if has_default_disallowed_gifts {
            DisallowedGiftsSettingsWire::default()
        } else {
            DisallowedGiftsSettingsWire::parse(reader)
        };
        StarGiftSettingsWire { display_gifts_button, disallowed_gifts }
    }
}