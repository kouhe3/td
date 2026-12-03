//! `td/telegram/WebBrowserSettings.hpp:14-52`: the `store`/`parse` templates.
//!
//! Wire: a `uint32` of four flags — bit 0 `open_external_browser_`, bit 1
//! `display_close_button_` (both copied), bit 2 `has_external_exceptions`
//! (`!external_exceptions_.empty()`), bit 3 `has_inapp_exceptions` — then the
//! optional external vector, the optional inapp vector and the
//! **unconditional** `int64 hash_` at the tail. The empty object is therefore
//! 12 bytes. The nested `WebDomainException` uses its own judged pair.
//!
//! No CHECK: nothing here aborts.

#![allow(dead_code)]

use crate::telegram_web_domain_exception::WebDomainException;
use crate::tl_binary::{TlReader, TlWriter};

/// `td/telegram/WebBrowserSettings.h:19-53`.
#[derive(Clone, Default)]
pub struct WebBrowserSettings {
    pub external_exceptions: Vec<WebDomainException>,
    pub inapp_exceptions: Vec<WebDomainException>,
    pub open_external_browser: bool,
    pub display_close_button: bool,
    pub hash: i64,
}

impl WebBrowserSettings {
    pub fn store(&self, writer: &mut TlWriter) {
        let has_external_exceptions = !self.external_exceptions.is_empty();
        let has_inapp_exceptions = !self.inapp_exceptions.is_empty();
        let flags = u32::from(self.open_external_browser)
            | (u32::from(self.display_close_button) << 1)
            | (u32::from(has_external_exceptions) << 2)
            | (u32::from(has_inapp_exceptions) << 3);
        writer.store_uint(flags);
        if has_external_exceptions {
            writer.store_vector_len(self.external_exceptions.len());
            for exception in &self.external_exceptions {
                exception.store(writer);
            }
        }
        if has_inapp_exceptions {
            writer.store_vector_len(self.inapp_exceptions.len());
            for exception in &self.inapp_exceptions {
                exception.store(writer);
            }
        }
        writer.store_long(self.hash);
    }

    pub fn parse(reader: &mut TlReader) -> WebBrowserSettings {
        let flags = reader.fetch_uint();
        if flags & !0xF != 0 {
            reader.set_error();
        }
        let mut settings = WebBrowserSettings {
            open_external_browser: flags & 1 != 0,
            display_close_button: flags & 2 != 0,
            ..Default::default()
        };
        if flags & 4 != 0 {
            if let Some(size) = reader.fetch_vector_len() {
                settings.external_exceptions.reserve(size);
                for _ in 0..size {
                    settings.external_exceptions.push(WebDomainException::parse(reader));
                }
            }
        }
        if flags & 8 != 0 {
            if let Some(size) = reader.fetch_vector_len() {
                settings.inapp_exceptions.reserve(size);
                for _ in 0..size {
                    settings.inapp_exceptions.push(WebDomainException::parse(reader));
                }
            }
        }
        settings.hash = reader.fetch_long();
        settings
    }
}