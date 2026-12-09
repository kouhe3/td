//! The `ReactionManager::ReactionList` TL wire
//! (`td/telegram/ReactionManager.hpp:98-120`): the `store`/`parse` template
//! pair, with `ReactionType` as the nested string wire
//! (`ReactionType.hpp:16-25`).
//!
//! A `uint32` flag word with one **derived** bit (`!reaction_types_.empty()`);
//! when it is set, the int32 count and one TL string per `ReactionType`
//! follow, then the int64 `hash_` **inside the same branch**. The struct's
//! `is_loaded_from_database_` / `is_being_reloaded_` never enter the wire. The
//! default object is 4 bytes.
//!
//! Nothing validates on parse; `ReactionType::store` is
//! `CHECK(!is_empty())`, mirrored here as an assert, so an empty reaction
//! string parses but cannot be written back. The vector count guard is
//! `left_len() < size` in bytes (`tl_helpers.h:164-176`). No version branch.

#![allow(dead_code)]

use crate::tl_binary::{TlReader, TlWriter};

/// `td::ReactionManager::ReactionList` (`ReactionManager.h:134-140`); the two
/// runtime booleans are not part of the wire.
#[derive(Clone, Default, PartialEq, Eq, Debug)]
pub struct ReactionListWire {
    pub reaction_types: Vec<Vec<u8>>,
    pub hash: i64,
}

impl ReactionListWire {
    /// `ReactionList::store` (`ReactionManager.hpp:98-108`): the derived bit,
    /// then the vector and the hash inside the same branch.
    /// `ReactionType::store`'s `CHECK(!is_empty())` becomes an assert.
    pub fn store(&self, writer: &mut TlWriter) {
        let has_reaction_types = !self.reaction_types.is_empty();
        writer.store_uint(has_reaction_types as u32);
        if has_reaction_types {
            writer.store_vector_len(self.reaction_types.len());
            for reaction in &self.reaction_types {
                assert!(!reaction.is_empty(), "ReactionType is empty");
                writer.store_string(reaction);
            }
            writer.store_long(self.hash);
        }
    }

    /// `ReactionList::parse` (`ReactionManager.hpp:110-120`): the flag word
    /// (bits above the first record an error and parsing continues), then the
    /// vector and the hash when the bit is set.
    pub fn parse(reader: &mut TlReader) -> Self {
        let flags = reader.fetch_uint();
        if flags & !1 != 0 {
            reader.set_error();
        }
        let mut reaction_types = Vec::new();
        let mut hash = 0;
        if flags & 1 != 0 {
            let size = reader.fetch_int() as u32 as usize;
            if reader.left_len() < size {
                reader.set_error();
            } else {
                reaction_types.reserve(size);
                for _ in 0..size {
                    reaction_types.push(reader.fetch_string());
                }
            }
            hash = reader.fetch_long();
        }
        ReactionListWire { reaction_types, hash }
    }
}