//! The `StarGiftAttributeBackdrop` TL wire
//! (`td/telegram/StarGiftAttribute.hpp:45-77`): the `store`/`parse` template
//! pair.
//!
//! Wire: a `uint32` flag word with one **derived** bit (`has_id = id != 0`;
//! parsing refuses a nonzero higher bit but keeps reading), then `name` (TL
//! string), the four colors (`int32` each, not validated on the wire), then the
//! nested `StarGiftAttributeRarity` wire (version-dependent: before version 58
//! it is a bare `int32`), then `id` (`int32`) only when the flag is set.
//!
//! `store` starts with `CHECK(is_valid())` (`StarGiftAttribute.hpp:46`), where
//! `is_valid() = rarity.is_valid() && is_valid_color(all four)` and
//! `is_valid_color(c) = 0 <= c <= 0xFFFFFF` (`misc.h:68`). The default object
//! is therefore invalid and storing it aborts; the Rust side mirrors that with
//! an `assert!`. `parse` never validates.

#![allow(dead_code)]

use crate::telegram_star_gift_attribute_rarity_wire::StarGiftAttributeRarityWire;
use crate::tl_binary::{TlReader, TlWriter};

/// `td::StarGiftAttributeBackdrop` (`StarGiftAttribute.h:68-75`).
#[derive(Clone, Default, PartialEq, Eq)]
pub struct StarGiftAttributeBackdropWire {
    pub name: Vec<u8>,
    pub id: i32,
    pub center_color: i32,
    pub edge_color: i32,
    pub pattern_color: i32,
    pub text_color: i32,
    pub rarity: StarGiftAttributeRarityWire,
}

impl StarGiftAttributeBackdropWire {
    /// `StarGiftAttributeBackdrop::is_valid`
    /// (`StarGiftAttribute.cpp:77-80`): the rarity predicate and
    /// `is_valid_color` (`0..0xFFFFFF`) on all four colors.
    pub fn is_valid(&self) -> bool {
        self.rarity.is_valid()
            && [self.center_color, self.edge_color, self.pattern_color, self.text_color]
                .iter()
                .all(|&color| (0..=0xFFFFFF).contains(&color))
    }

    /// `StarGiftAttributeBackdrop::store` (`StarGiftAttribute.hpp:45-60`): the
    /// `CHECK(is_valid())`, the derived id flag, the name, the four colors, the
    /// nested rarity and the optional id.
    pub fn store(&self, writer: &mut TlWriter) {
        assert!(self.is_valid(), "StarGiftAttributeBackdrop must be valid");
        writer.store_uint(if self.id != 0 { 1 } else { 0 });
        writer.store_string(&self.name);
        writer.store_int(self.center_color);
        writer.store_int(self.edge_color);
        writer.store_int(self.pattern_color);
        writer.store_int(self.text_color);
        self.rarity.store(writer);
        if self.id != 0 {
            writer.store_int(self.id);
        }
    }

    /// `StarGiftAttributeBackdrop::parse` (`StarGiftAttribute.hpp:62-77`): the
    /// flag word (refused above bit 0, but the bit is read first and parsing
    /// continues), the name, the four colors, the version-dependent rarity and
    /// the optional id. No validation.
    pub fn parse(reader: &mut TlReader, version: i32) -> Self {
        let flags = reader.fetch_uint();
        let has_id = flags & 1 != 0;
        if flags & !1 != 0 {
            reader.set_error();
        }
        let name = reader.fetch_string();
        let center_color = reader.fetch_int();
        let edge_color = reader.fetch_int();
        let pattern_color = reader.fetch_int();
        let text_color = reader.fetch_int();
        let rarity = StarGiftAttributeRarityWire::parse(reader, version);
        let id = if has_id { reader.fetch_int() } else { 0 };
        StarGiftAttributeBackdropWire {
            name,
            id,
            center_color,
            edge_color,
            pattern_color,
            text_color,
            rarity,
        }
    }
}