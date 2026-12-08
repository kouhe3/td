//! The `DisallowedGiftsSettings` wire
//! (`td/telegram/DisallowedGiftsSettings.hpp:14-40`), the nested half of
//! `StarGiftSettings`.
//!
//! A single five-bit `uint32` flag word, in field order: unlimited, limited,
//! unique, premium, gifts from channels. Parsing refuses nonzero unknown bits
//! but keeps reading. `is_default()` is true iff all five bits are clear.
//! This is the wire face only; the constructors and printers belong to the
//! `disallowed_gifts_settings` lane (F409/F410).

#![allow(dead_code)]

use crate::tl_binary::{TlReader, TlWriter};

/// `td::DisallowedGiftsSettings` (`DisallowedGiftsSettings.h:18-22`).
#[derive(Clone, Copy, Default, PartialEq, Eq, Debug)]
pub struct DisallowedGiftsSettingsWire {
    /// `[unlimited, limited, unique, premium, gifts from channels]`.
    pub disallow: [bool; 5],
}

impl DisallowedGiftsSettingsWire {
    /// `DisallowedGiftsSettings::is_default` (`DisallowedGiftsSettings.h:46-50`).
    pub fn is_default(&self) -> bool {
        self.disallow.iter().all(|&value| !value)
    }

    /// `DisallowedGiftsSettings::store` (`DisallowedGiftsSettings.hpp:14-21`):
    /// one five-bit flag word.
    pub fn store(&self, writer: &mut TlWriter) {
        let flags = self
            .disallow
            .iter()
            .enumerate()
            .fold(0u32, |acc, (index, &value)| acc | ((value as u32) << index));
        writer.store_uint(flags);
    }

    /// `DisallowedGiftsSettings::parse` (`DisallowedGiftsSettings.hpp:23-40`):
    /// the flag word, refused above bit 4 but read first and parsing continues.
    pub fn parse(reader: &mut TlReader) -> Self {
        let flags = reader.fetch_uint();
        if flags & !0x1f != 0 {
            reader.set_error();
        }
        let mut disallow = [false; 5];
        for (index, value) in disallow.iter_mut().enumerate() {
            *value = flags & (1 << index) != 0;
        }
        DisallowedGiftsSettingsWire { disallow }
    }
}