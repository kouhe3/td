//! `td/telegram/WebDomainException.hpp:14-40`: the `store`/`parse` templates.
//!
//! Wire: a `uint32` flags word with a single **computed** bit
//! `has_favicon_custom_emoji_id` (`CustomEmojiId::is_valid()`, i.e. `id != 0`,
//! so `-1` counts), then the three TL strings `domain_`, `url_`, `title_` and
//! the optional custom emoji id (a bare `int64`).
//!
//! No CHECK: the empty object is four 4-byte headers (16 bytes).

#![allow(dead_code)]

use crate::tl_binary::{TlReader, TlWriter};

/// `td/telegram/WebDomainException.h:23-62`.
#[derive(Clone, Default)]
pub struct WebDomainException {
    pub domain: Vec<u8>,
    pub url: Vec<u8>,
    pub title: Vec<u8>,
    pub favicon_custom_emoji_id: i64,
}

impl WebDomainException {
    pub fn store(&self, writer: &mut TlWriter) {
        let has_favicon_custom_emoji_id = self.favicon_custom_emoji_id != 0;
        writer.store_uint(u32::from(has_favicon_custom_emoji_id));
        writer.store_string(&self.domain);
        writer.store_string(&self.url);
        writer.store_string(&self.title);
        if has_favicon_custom_emoji_id {
            writer.store_long(self.favicon_custom_emoji_id);
        }
    }

    pub fn parse(reader: &mut TlReader) -> WebDomainException {
        let flags = reader.fetch_uint();
        if flags & !1 != 0 {
            reader.set_error();
        }
        let mut exception = WebDomainException {
            domain: reader.fetch_string(),
            url: reader.fetch_string(),
            title: reader.fetch_string(),
            ..Default::default()
        };
        if flags & 1 != 0 {
            exception.favicon_custom_emoji_id = reader.fetch_long();
        }
        exception
    }
}