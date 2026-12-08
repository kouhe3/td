//! The `GiveawayParameters` TL wire (`td/telegram/GiveawayParameters.hpp:14-63`):
//! the `store`/`parse` template pair.
//!
//! A `uint32` flag word with five bits, in this order: bit0
//! `only_new_subscribers` (real member, no payload), bit1
//! `!additional_channel_ids.is_empty()`, bit2 `!country_codes.is_empty()`,
//! bit3 `winners_are_visible` (real member, no payload) and bit4
//! `!prize_description.is_empty()` (the last three derived). Then the
//! unconditional `boosted_channel_id` (an int64), the optional
//! `additional_channel_ids` (`int32` count then an int64 each), **`date`
//! (`int32`, between the two optional list segments)**, the optional
//! `country_codes` (`int32` count then a TL string each) and the optional
//! `prize_description` (TL string).
//!
//! `ChannelId::parse` (`ChannelId.h:57-65`) is versioned: an int64 from
//! `Version::Support64BitIds` (33) on, an int32 sign-extended below it.
//! `is_valid()` does not gate the store; there is no `CHECK` and no parse-time
//! validation.

#![allow(dead_code)]

use crate::tl_binary::{TlReader, TlWriter};

/// `static_cast<int32>(td::Version::Support64BitIds)`; measured by compiling
/// `Version.h` (33, with `Version::Next` = 62).
pub const SUPPORT_64_BIT_IDS: i32 = 33;

/// `td::GiveawayParameters` (`GiveawayParameters.h:23-92`).
#[derive(Clone, Default, PartialEq, Eq, Debug)]
pub struct GiveawayParametersWire {
    pub boosted_channel_id: i64,
    pub additional_channel_ids: Vec<i64>,
    pub only_new_subscribers: bool,
    pub winners_are_visible: bool,
    pub date: i32,
    pub country_codes: Vec<Vec<u8>>,
    pub prize_description: Vec<u8>,
}

fn fetch_channel_id(reader: &mut TlReader, version: i32) -> i64 {
    if version >= SUPPORT_64_BIT_IDS {
        reader.fetch_long()
    } else {
        reader.fetch_int() as i64
    }
}

fn fetch_channel_ids(reader: &mut TlReader, version: i32) -> Vec<i64> {
    let mut ids = Vec::new();
    if let Some(count) = reader.fetch_vector_len() {
        ids.reserve(count);
        for _ in 0..count {
            ids.push(fetch_channel_id(reader, version));
        }
    }
    ids
}

fn fetch_strings(reader: &mut TlReader) -> Vec<Vec<u8>> {
    let mut values = Vec::new();
    if let Some(count) = reader.fetch_vector_len() {
        values.reserve(count);
        for _ in 0..count {
            values.push(reader.fetch_string());
        }
    }
    values
}

impl GiveawayParametersWire {
    fn flags(&self) -> u32 {
        (self.only_new_subscribers as u32)
            | ((!self.additional_channel_ids.is_empty()) as u32) << 1
            | ((!self.country_codes.is_empty()) as u32) << 2
            | ((self.winners_are_visible as u32) << 3)
            | ((!self.prize_description.is_empty()) as u32) << 4
    }

    /// `GiveawayParameters::store` (`GiveawayParameters.hpp:14-36`).
    pub fn store(&self, writer: &mut TlWriter) {
        writer.store_uint(self.flags());
        writer.store_long(self.boosted_channel_id);
        if !self.additional_channel_ids.is_empty() {
            writer.store_vector_len(self.additional_channel_ids.len());
            for id in &self.additional_channel_ids {
                writer.store_long(*id);
            }
        }
        writer.store_int(self.date);
        if !self.country_codes.is_empty() {
            writer.store_vector_len(self.country_codes.len());
            for code in &self.country_codes {
                writer.store_string(code);
            }
        }
        if !self.prize_description.is_empty() {
            writer.store_string(&self.prize_description);
        }
    }

    /// `GiveawayParameters::parse` (`GiveawayParameters.hpp:39-63`): the flag
    /// word (bits above the fifth record an error and parsing continues on
    /// zeros), the boosted channel id by the version branch, the optional
    /// channel ids, `date`, then the optional country codes and prize.
    pub fn parse(reader: &mut TlReader, version: i32) -> Self {
        let flags = reader.fetch_uint();
        if flags & !0x1f != 0 {
            reader.set_error();
        }
        let boosted_channel_id = fetch_channel_id(reader, version);
        let additional_channel_ids =
            if flags & 2 != 0 { fetch_channel_ids(reader, version) } else { Vec::new() };
        let date = reader.fetch_int();
        let country_codes = if flags & 4 != 0 { fetch_strings(reader) } else { Vec::new() };
        let prize_description = if flags & 16 != 0 { reader.fetch_string() } else { Vec::new() };
        GiveawayParametersWire {
            boosted_channel_id,
            additional_channel_ids,
            only_new_subscribers: flags & 1 != 0,
            winners_are_visible: flags & 8 != 0,
            date,
            country_codes,
            prize_description,
        }
    }
}