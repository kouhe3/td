//! `td/telegram/TonNft.hpp:24-38`: the `store`/`parse` templates of
//! `TonNftAttribute`.
//!
//! Wire: a `uint32` flag word with **zero** declared bits (the macro pair still
//! writes it, so `store` always emits 0 and `parse` rejects any set bit), then
//! `trait_type_` and `value_` (two TL strings), neither validated. No CHECK.
//! `TonNft` itself reads `storer.context()` and stays out of this lane.

#![allow(dead_code)]

use crate::tl_binary::{TlReader, TlWriter};

/// `td/telegram/TonNft.h:22-40`.
#[derive(Clone, Default)]
pub struct TonNftAttribute {
    pub trait_type: Vec<u8>,
    pub value: Vec<u8>,
}

impl TonNftAttribute {
    pub fn store(&self, writer: &mut TlWriter) {
        // `BEGIN_STORE_FLAGS`/`END_STORE_FLAGS` with no `STORE_FLAG` between them.
        writer.store_uint(0);
        writer.store_string(&self.trait_type);
        writer.store_string(&self.value);
    }

    pub fn parse(reader: &mut TlReader) -> TonNftAttribute {
        let flags = reader.fetch_uint();
        if flags != 0 {
            reader.set_error();
        }
        TonNftAttribute { trait_type: reader.fetch_string(), value: reader.fetch_string() }
    }
}