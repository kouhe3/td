//! The `GroupCallMessageLimit` / `GroupCallMessageLimits` TL wires
//! (`td/telegram/GroupCallMessageLimit.hpp:15-57`): both `store`/`parse`
//! template pairs.
//!
//! `GroupCallMessageLimit` is a `uint32` flag word with no declared bits (the
//! zero word is still written), the int64 `star_count_` and six int32 fields:
//! `pin_duration_`, `max_text_length_`, `max_emoji_count_`, `color1_`,
//! `color2_`, `color_bg_`. Always 36 bytes, nothing validates.
//!
//! `GroupCallMessageLimits` is the same zero flag word, then the int32 count
//! (written even when empty) and the elements; the default object is 8 bytes.
//! The count guard is `left_len() < size` in bytes
//! (`tl_helpers.h:164-176`). Neither parse validates, neither has a version
//! branch and neither CHECKs.

#![allow(dead_code)]

use crate::tl_binary::{TlReader, TlWriter};

/// `td::GroupCallMessageLimit` (`GroupCallMessageLimit.h:17-23`).
#[derive(Clone, Copy, Default, PartialEq, Eq, Debug)]
pub struct GroupCallMessageLimitWire {
    pub star_count: i64,
    pub pin_duration: i32,
    pub max_text_length: i32,
    pub max_emoji_count: i32,
    pub color1: i32,
    pub color2: i32,
    pub color_bg: i32,
}

impl GroupCallMessageLimitWire {
    /// `GroupCallMessageLimit::store` (`GroupCallMessageLimit.hpp:15-27`).
    pub fn store(&self, writer: &mut TlWriter) {
        writer.store_uint(0);
        writer.store_long(self.star_count);
        writer.store_int(self.pin_duration);
        writer.store_int(self.max_text_length);
        writer.store_int(self.max_emoji_count);
        writer.store_int(self.color1);
        writer.store_int(self.color2);
        writer.store_int(self.color_bg);
    }

    /// `GroupCallMessageLimit::parse` (`GroupCallMessageLimit.hpp:29-41`): the
    /// zero flag word (any set bit records an error and parsing continues),
    /// then the fields. Nothing validates.
    pub fn parse(reader: &mut TlReader) -> Self {
        let flags = reader.fetch_uint();
        if flags != 0 {
            reader.set_error();
        }
        GroupCallMessageLimitWire {
            star_count: reader.fetch_long(),
            pin_duration: reader.fetch_int(),
            max_text_length: reader.fetch_int(),
            max_emoji_count: reader.fetch_int(),
            color1: reader.fetch_int(),
            color2: reader.fetch_int(),
            color_bg: reader.fetch_int(),
        }
    }
}

/// `td::GroupCallMessageLimits` (`GroupCallMessageLimit.h:55-56`).
#[derive(Clone, Default, PartialEq, Eq, Debug)]
pub struct GroupCallMessageLimitsWire {
    pub limits: Vec<GroupCallMessageLimitWire>,
}

impl GroupCallMessageLimitsWire {
    /// `GroupCallMessageLimits::store` (`GroupCallMessageLimit.hpp:43-49`): the
    /// zero flag word, the count and the elements.
    pub fn store(&self, writer: &mut TlWriter) {
        writer.store_uint(0);
        writer.store_vector_len(self.limits.len());
        for limit in &self.limits {
            limit.store(writer);
        }
    }

    /// `GroupCallMessageLimits::parse` (`GroupCallMessageLimit.hpp:51-57`): the
    /// zero flag word, then the vector with its byte-count guard.
    pub fn parse(reader: &mut TlReader) -> Self {
        let flags = reader.fetch_uint();
        if flags != 0 {
            reader.set_error();
        }
        let size = reader.fetch_int() as u32 as usize;
        let mut limits = Vec::new();
        if reader.left_len() < size {
            reader.set_error();
        } else {
            limits.reserve(size);
            for _ in 0..size {
                limits.push(GroupCallMessageLimitWire::parse(reader));
            }
        }
        GroupCallMessageLimitsWire { limits }
    }
}