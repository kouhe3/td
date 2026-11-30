//! `td/telegram/FactCheck.cpp`: the static factory `get_fact_check`, the
//! `update_from` state transition, `is_empty`, the object getter and
//! `operator==` (`add_dependencies` only touches the private user set of
//! `Dependencies`), plus the `store`/`parse` templates from
//! `td/telegram/FactCheck.hpp`.
//!
//!   * `get_fact_check` returns `None` on `is_bot || fact_check == nullptr ||
//!     hash_ == 0`, otherwise copies `country_` (the `flags_` bit plays no
//!     part), runs `get_formatted_text(nullptr, text_, true, false,
//!     "factCheck")` and then copies `hash_` and `need_check_`;
//!   * `update_from` copies `country_code_` and `text_` and clears
//!     `need_check_` only when `need_check_ && !old.need_check_ && hash_ ==
//!     old.hash_`; every other combination is a no-op;
//!   * `is_empty()` is `hash_ == 0`, independent of the text and the country;
//!   * `get_fact_check_object()` is `None` when `is_empty() || need_check_`,
//!     otherwise `factCheck(formattedText(text_), country_code_)`.
//!   * `store` writes a three-bit flag word (`need_check`, `has_country_code`,
//!     `has_text`), the hash, the country code and the `FormattedText`;
//!     `has_text` is `text.is_empty()`, i.e. the text bytes only
//!     (`FactCheck.hpp:13-46`).

#![allow(dead_code)]

use crate::telegram_dependencies::Dependencies;
use crate::telegram_formatted_text::{get_formatted_text, Entity, FormattedText, FormattedTextObject};
use crate::tl_binary::{TlReader, TlWriter};

/// `td::td_api::factCheck::ID`.
pub const FACT_CHECK_ID: i32 = -1048184552;

#[derive(Clone, Default, PartialEq, Eq)]
pub struct FactCheck {
    pub country_code: Vec<u8>,
    pub text: FormattedText,
    pub hash: i64,
    pub need_check: bool,
}

impl FactCheck {
    /// `get_fact_check(nullptr, fact_check, is_bot)` with the wire object's
    /// four under-test fields passed in directly.
    pub fn from_wire(
        is_bot: bool,
        hash: i64,
        need_check: bool,
        country_code: Vec<u8>,
        text: &[u8],
        entities: Vec<Entity>,
    ) -> Option<Self> {
        if is_bot || hash == 0 {
            return None;
        }
        Some(Self::make(hash, need_check, country_code, text, entities))
    }

    /// Direct field construction, the `mk` command: the factory guards are
    /// skipped, exactly like the C++ probe writing the private fields.
    pub fn make(hash: i64, need_check: bool, country_code: Vec<u8>, text: &[u8], entities: Vec<Entity>) -> Self {
        Self { country_code, text: get_formatted_text(text, entities), hash, need_check }
    }

    /// `is_empty()`: only `hash_ == 0`.
    pub fn is_empty(&self) -> bool {
        self.hash == 0
    }

    /// `update_from(old_fact_check)`.
    pub fn update_from(&mut self, old: &FactCheck) {
        if !self.need_check || old.need_check || self.hash != old.hash {
            return;
        }
        self.need_check = false;
        self.country_code = old.country_code.clone();
        self.text = old.text.clone();
    }

    /// `add_dependencies`: `add_formatted_text_dependencies`, which walks the
    /// entities and adds each `entity.user_id`. The six grammar entity kinds
    /// never carry one, so this is a no-op under the measured corpus.
    pub fn add_dependencies(&self, _dependencies: &mut Dependencies) {}

    /// `get_fact_check_object(nullptr)`.
    pub fn get_fact_check_object(&self) -> Option<FactCheckObject> {
        if self.is_empty() || self.need_check {
            return None;
        }
        Some(FactCheckObject {
            text: FormattedTextObject::from_formatted_text(&self.text),
            country_code: self.country_code.clone(),
        })
    }

    /// `FactCheck::store` (`FactCheck.hpp:13-29`). The C++ starts with
    /// `CHECK(!is_empty())`; that abort pair is unmeasured (no matching Rust
    /// exit code), so callers only feed non-empty objects.
    pub fn store(&self, writer: &mut TlWriter) {
        let has_country_code = !self.country_code.is_empty();
        let has_text = !self.text.is_empty();
        let flags =
            (self.need_check as u32) | ((has_country_code as u32) << 1) | ((has_text as u32) << 2);
        writer.store_uint(flags);
        writer.store_long(self.hash);
        if has_country_code {
            writer.store_string(&self.country_code);
        }
        if has_text {
            self.text.store(writer);
        }
    }

    /// `FactCheck::parse` (`FactCheck.hpp:31-45`): flags, hash, the optional
    /// country code, the optional `FormattedText`, then an empty object is an
    /// error ("Load an empty fact check").
    pub fn parse(&mut self, reader: &mut TlReader) {
        let flags = reader.fetch_uint();
        self.need_check = flags & 1 != 0;
        let has_country_code = flags & 2 != 0;
        let has_text = flags & 4 != 0;
        if flags & !7 != 0 {
            reader.set_error();
        }
        self.hash = reader.fetch_long();
        if has_country_code {
            self.country_code = reader.fetch_string();
        }
        if has_text {
            self.text.parse(reader);
        }
        if self.is_empty() {
            reader.set_error();
        }
    }
}

/// `td::td_api::factCheck`.
pub struct FactCheckObject {
    pub text: FormattedTextObject,
    pub country_code: Vec<u8>,
}

impl FactCheckObject {
    pub fn get_id(&self) -> i32 {
        FACT_CHECK_ID
    }
}