//! The `StarGiftAttributeRarity` TL wire
//! (`td/telegram/StarGiftAttributeRarity.hpp:14-46`): the `store`/`parse`
//! template pair.
//!
//! New wire (version >= 58): a `uint32` flag word with one **derived** bit
//! (`has_rarity_permille = rarity_permille >= 0`; parsing refuses a nonzero
//! higher bit but keeps reading), then `type_` (`Type : int32`,
//! `{Permille=0, Uncommon=1, Rare=2, Epic=3, Legendary=4}`, any `int32` kept
//! verbatim), then `rarity_permille` (`int32`) only when the flag is set.
//! The member defaults to `-1`, so a zero-flag wire parses back to `-1`.
//!
//! Old wire (version < `Version::AddStarGiftAttributeRarity`, 58): no flag
//! word and no type — `type_` is forced to `Permille` and a bare `int32` is
//! read into `rarity_permille`. `store` is version-independent and always
//! writes the new layout. Nothing CHECKs.

#![allow(dead_code)]

use crate::tl_binary::{TlReader, TlWriter};

/// `Version::AddStarGiftAttributeRarity` (`td/telegram/Version.h:74`, enum
/// ordinal 58).
pub const ADD_STAR_GIFT_ATTRIBUTE_RARITY: i32 = 58;

/// `StarGiftAttributeRarity::Type::Permille` (`StarGiftAttributeRarity.h:19`).
pub const RARITY_TYPE_PERMILLE: i32 = 0;

/// `td::StarGiftAttributeRarity` (`StarGiftAttributeRarity.h:19-20`).
#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub struct StarGiftAttributeRarityWire {
    /// The raw `Type` wire value; any `int32` is kept verbatim.
    pub type_: i32,
    /// Defaults to `-1`, the C++ member initializer.
    pub rarity_permille: i32,
}

impl Default for StarGiftAttributeRarityWire {
    fn default() -> Self {
        StarGiftAttributeRarityWire { type_: RARITY_TYPE_PERMILLE, rarity_permille: -1 }
    }
}

impl StarGiftAttributeRarityWire {
    /// `StarGiftAttributeRarity::store` (`StarGiftAttributeRarity.hpp:14-24`):
    /// the derived flag, the type, then the permille only when it is >= 0.
    pub fn store(&self, writer: &mut TlWriter) {
        let has_rarity_permille = self.rarity_permille >= 0;
        writer.store_uint(if has_rarity_permille { 1 } else { 0 });
        writer.store_int(self.type_);
        if has_rarity_permille {
            writer.store_int(self.rarity_permille);
        }
    }

    /// `StarGiftAttributeRarity::parse` (`StarGiftAttributeRarity.hpp:26-46`):
    /// before version 58 a bare `int32` into `rarity_permille` with the type
    /// forced to `Permille`; from 58 on the flag word, the type, then the
    /// optional permille (the member keeps `-1` when the flag is clear).
    pub fn parse(reader: &mut TlReader, version: i32) -> Self {
        if version < ADD_STAR_GIFT_ATTRIBUTE_RARITY {
            return StarGiftAttributeRarityWire {
                type_: RARITY_TYPE_PERMILLE,
                rarity_permille: reader.fetch_int(),
            };
        }
        let flags = reader.fetch_uint();
        let has_rarity_permille = flags & 1 != 0;
        if flags & !1 != 0 {
            reader.set_error();
        }
        let type_ = reader.fetch_int();
        let rarity_permille = if has_rarity_permille { reader.fetch_int() } else { -1 };
        StarGiftAttributeRarityWire { type_, rarity_permille }
    }

    /// `StarGiftAttributeRarity::is_valid`
    /// (`StarGiftAttributeRarity.h:31-33`): a `Permille` type must sit in
    /// `0..1000`; every other type is valid regardless of the permille.
    pub fn is_valid(&self) -> bool {
        self.type_ != RARITY_TYPE_PERMILLE || (0..=1000).contains(&self.rarity_permille)
    }
}