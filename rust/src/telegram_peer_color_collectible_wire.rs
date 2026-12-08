//! The `PeerColorCollectible` TL wire (`td/telegram/PeerColorCollectible.hpp:18-61`):
//! the `store`/`parse` template pair.
//!
//! A `uint32` flag word with two bits, both derived from a comparison against
//! the light fields: `dark_accent_color != light_accent_color` and
//! `dark_colors != light_colors`. Then the unconditional payload
//! `unique_gift_id` (`int64`), `gift_custom_emoji_id` (`int64`),
//! `background_custom_emoji_id` (`int64`), `light_accent_color` (`int32`) and
//! `light_colors` (`int32` count plus 4 bytes each), then the optional
//! `dark_accent_color` (`int32`) and `dark_colors` (the same vector shape).
//! `parse` fills each missing dark field from its light counterpart, so the
//! all-zero object is 36 bytes.
//!
//! `is_valid()` (both colour vectors non-empty) does not gate the store; there
//! is no CHECK, no parse-time validation and no versioned field.

#![allow(dead_code)]

use crate::tl_binary::{TlReader, TlWriter};

/// `td::PeerColorCollectible` (`PeerColorCollectible.h:17-60`).
#[derive(Clone, Default, PartialEq, Eq, Debug)]
pub struct PeerColorCollectibleWire {
    pub unique_gift_id: i64,
    pub gift_custom_emoji_id: i64,
    pub background_custom_emoji_id: i64,
    pub light_accent_color: i32,
    pub light_colors: Vec<i32>,
    pub dark_accent_color: i32,
    pub dark_colors: Vec<i32>,
}

fn fetch_i32_vector(reader: &mut TlReader) -> Vec<i32> {
    let mut values = Vec::new();
    if let Some(count) = reader.fetch_vector_len() {
        values.reserve(count);
        for _ in 0..count {
            values.push(reader.fetch_int());
        }
    }
    values
}

fn store_i32_vector(writer: &mut TlWriter, values: &[i32]) {
    writer.store_vector_len(values.len());
    for value in values {
        writer.store_int(*value);
    }
}

impl PeerColorCollectibleWire {
    fn flags(&self) -> u32 {
        ((self.dark_accent_color != self.light_accent_color) as u32)
            | ((self.dark_colors != self.light_colors) as u32) << 1
    }

    /// `PeerColorCollectible::store` (`PeerColorCollectible.hpp:18-36`).
    pub fn store(&self, writer: &mut TlWriter) {
        writer.store_uint(self.flags());
        writer.store_long(self.unique_gift_id);
        writer.store_long(self.gift_custom_emoji_id);
        writer.store_long(self.background_custom_emoji_id);
        writer.store_int(self.light_accent_color);
        store_i32_vector(writer, &self.light_colors);
        if self.dark_accent_color != self.light_accent_color {
            writer.store_int(self.dark_accent_color);
        }
        if self.dark_colors != self.light_colors {
            store_i32_vector(writer, &self.dark_colors);
        }
    }

    /// `PeerColorCollectible::parse` (`PeerColorCollectible.hpp:39-61`): the
    /// flag word (bits above the second record an error and parsing continues
    /// on zeros), the five unconditional fields, then each dark field by its
    /// bit, defaulting to the light one.
    pub fn parse(reader: &mut TlReader) -> Self {
        let flags = reader.fetch_uint();
        if flags & !0x3 != 0 {
            reader.set_error();
        }
        let unique_gift_id = reader.fetch_long();
        let gift_custom_emoji_id = reader.fetch_long();
        let background_custom_emoji_id = reader.fetch_long();
        let light_accent_color = reader.fetch_int();
        let light_colors = fetch_i32_vector(reader);
        let dark_accent_color = if flags & 1 != 0 { reader.fetch_int() } else { light_accent_color };
        let dark_colors = if flags & 2 != 0 { fetch_i32_vector(reader) } else { light_colors.clone() };
        PeerColorCollectibleWire {
            unique_gift_id,
            gift_custom_emoji_id,
            background_custom_emoji_id,
            light_accent_color,
            light_colors,
            dark_accent_color,
            dark_colors,
        }
    }
}