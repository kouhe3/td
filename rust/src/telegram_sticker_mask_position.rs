//! `td/telegram/StickerMaskPosition.hpp:14-28`: the `store`/`parse` templates.
//!
//! Wire: `point_` (`int32`) then `x_shift_`, `y_shift_`, `scale_` (`double`) —
//! there is no flag word, so the empty object is 28 bytes. A `double` is
//! `store_binary`, the raw 8-byte IEEE-754 pattern in host order, and
//! `fetch_double` is the same `memcpy`, so NaN, infinities, `-0.0` and
//! subnormals all round-trip bit-exactly. No CHECK.

#![allow(dead_code)]

use crate::tl_binary::{TlReader, TlWriter};

/// `td/telegram/StickerMaskPosition.h:17-43`.
#[derive(Clone, Default)]
pub struct StickerMaskPosition {
    pub point: i32,
    pub x_shift: f64,
    pub y_shift: f64,
    pub scale: f64,
}

impl StickerMaskPosition {
    pub fn store(&self, writer: &mut TlWriter) {
        writer.store_int(self.point);
        writer.store_double(self.x_shift);
        writer.store_double(self.y_shift);
        writer.store_double(self.scale);
    }

    pub fn parse(reader: &mut TlReader) -> StickerMaskPosition {
        StickerMaskPosition {
            point: reader.fetch_int(),
            x_shift: reader.fetch_double(),
            y_shift: reader.fetch_double(),
            scale: reader.fetch_double(),
        }
    }

    /// The three doubles as their 64-bit patterns, for comparing bits rather
    /// than formatted numbers.
    pub fn bits(&self) -> [u64; 3] {
        [self.x_shift.to_bits(), self.y_shift.to_bits(), self.scale.to_bits()]
    }
}