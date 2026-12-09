//! The `ReactionManager::ActiveEffects` TL wire
//! (`td/telegram/ReactionManager.hpp:188-224`): the `store`/`parse` template
//! pair.
//!
//! A `uint32` flag word with two **derived** bits: `!reaction_effects_.empty()`
//! and `!sticker_effects_.empty()`. Each nonempty vector is an int32 count
//! followed by the bare int64 `MessageEffectId`s (`MessageEffectId.h:44-52`),
//! the reaction vector first. The default object is 4 bytes.
//!
//! Nothing validates; a set bit with a zero count consumes the count and drops
//! the bit on restore. The `vector` count guard is `left_len() < size` in
//! **bytes** (`tl_helpers.h:164-176`), so a count above the remaining byte
//! count records the error right after the count, while a smaller count
//! continues and fails at the first truncated element. No CHECK and no version
//! branch.

#![allow(dead_code)]

use crate::tl_binary::{TlReader, TlWriter};

/// `td::ReactionManager::ActiveEffects` (`ReactionManager.h:236-240`).
#[derive(Clone, Default, PartialEq, Eq, Debug)]
pub struct ActiveEffectsWire {
    pub reaction_effects: Vec<i64>,
    pub sticker_effects: Vec<i64>,
}

/// `td::parse(vector<MessageEffectId>)` (`tl_helpers.h:164-176`): the count
/// guard is the remaining byte count, then one `fetch_long` per element.
fn parse_ids(reader: &mut TlReader) -> Vec<i64> {
    let size = reader.fetch_int() as u32 as usize;
    if reader.left_len() < size {
        reader.set_error();
        return Vec::new();
    }
    let mut ids = Vec::with_capacity(size);
    for _ in 0..size {
        ids.push(reader.fetch_long());
    }
    ids
}

/// `td::store(vector<MessageEffectId>)` (`tl_helpers.h:154-160`).
fn store_ids(writer: &mut TlWriter, ids: &[i64]) {
    writer.store_vector_len(ids.len());
    for id in ids {
        writer.store_long(*id);
    }
}

impl ActiveEffectsWire {
    /// `ActiveEffects::is_empty` (`ReactionManager.h:242-244`).
    pub fn is_empty(&self) -> bool {
        self.reaction_effects.is_empty() && self.sticker_effects.is_empty()
    }

    /// `ActiveEffects::store` (`ReactionManager.hpp:188-204`): the two derived
    /// bits, then each nonempty vector in order.
    pub fn store(&self, writer: &mut TlWriter) {
        let has_reaction_effects = !self.reaction_effects.is_empty();
        let has_sticker_effects = !self.sticker_effects.is_empty();
        let mut flags = 0u32;
        if has_reaction_effects {
            flags |= 1;
        }
        if has_sticker_effects {
            flags |= 2;
        }
        writer.store_uint(flags);
        if has_reaction_effects {
            store_ids(writer, &self.reaction_effects);
        }
        if has_sticker_effects {
            store_ids(writer, &self.sticker_effects);
        }
    }

    /// `ActiveEffects::parse` (`ReactionManager.hpp:206-224`): the flag word
    /// (bits above the second record an error and parsing continues), then
    /// each vector whose bit is set.
    pub fn parse(reader: &mut TlReader) -> Self {
        let flags = reader.fetch_uint();
        if flags & !0x3 != 0 {
            reader.set_error();
        }
        let reaction_effects = if flags & 1 != 0 { parse_ids(reader) } else { Vec::new() };
        let sticker_effects = if flags & 2 != 0 { parse_ids(reader) } else { Vec::new() };
        ActiveEffectsWire { reaction_effects, sticker_effects }
    }
}