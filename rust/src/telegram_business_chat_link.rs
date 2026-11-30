//! `td/telegram/BusinessChatLink.cpp`: the `BusinessChatLink` constructor,
//! `is_valid`, the object getter and `operator<<`, plus the `BusinessChatLinks`
//! constructor (which drops invalid links), its object getter and `operator<<`.
//!
//!   * the constructor copies `link_` verbatim, builds `text_` through
//!     `get_message_text(..., skip_new_entities = true, skip_media_timestamps =
//!     true, send_date = 0, from_album = false, source)` -- whose
//!     `fix_formatted_text` arguments equal `get_formatted_text`'s -- then
//!     copies `title_` and `view_count_`;
//!   * `is_valid()` is `!link_.empty()` and nothing else;
//!   * the object getter never filters; the text goes through
//!     `get_formatted_text_object(user_manager, text_, true, -1)`;
//!   * the printer is `[<link> <title> <view_count>]` -- the text is NOT
//!     printed;
//!   * the list constructor drops invalid links in order, the list printer is
//!     the generic vector printer (`{item, item}`).

#![allow(dead_code)]

use crate::telegram_formatted_text::{get_formatted_text, Entity, FormattedText, FormattedTextObject};

/// `td::td_api::businessChatLink::ID`.
pub const BUSINESS_CHAT_LINK_ID: i32 = -1902539901;

#[derive(Clone, Default)]
pub struct BusinessChatLink {
    pub link: Vec<u8>,
    pub text: FormattedText,
    pub title: Vec<u8>,
    pub view_count: i32,
}

impl BusinessChatLink {
    /// The constructor, with the wire object's five fields passed in directly.
    pub fn from_wire(link: Vec<u8>, text: &[u8], entities: Vec<Entity>, title: Vec<u8>, view_count: i32) -> Self {
        Self { link, text: get_formatted_text(text, entities), title, view_count }
    }

    /// `is_valid()`: only `!link_.empty()`.
    pub fn is_valid(&self) -> bool {
        !self.link.is_empty()
    }

    /// `get_business_chat_link_object(nullptr)`.
    pub fn get_business_chat_link_object(&self) -> BusinessChatLinkObject {
        BusinessChatLinkObject {
            link: self.link.clone(),
            text: FormattedTextObject::from_formatted_text(&self.text),
            title: self.title.clone(),
            view_count: self.view_count,
        }
    }

    /// `operator<<`: `[<link> <title> <view_count>]`, raw bytes.
    pub fn print_bytes(&self) -> Vec<u8> {
        let mut out = Vec::with_capacity(self.link.len() + self.title.len() + 16);
        out.push(b'[');
        out.extend_from_slice(&self.link);
        out.push(b' ');
        out.extend_from_slice(&self.title);
        out.push(b' ');
        out.extend_from_slice(self.view_count.to_string().as_bytes());
        out.push(b']');
        out
    }
}

/// `td::td_api::businessChatLink`.
pub struct BusinessChatLinkObject {
    pub link: Vec<u8>,
    pub text: FormattedTextObject,
    pub title: Vec<u8>,
    pub view_count: i32,
}

impl BusinessChatLinkObject {
    pub fn get_id(&self) -> i32 {
        BUSINESS_CHAT_LINK_ID
    }
}

#[derive(Clone, Default)]
pub struct BusinessChatLinks {
    pub links: Vec<BusinessChatLink>,
}

impl BusinessChatLinks {
    /// The constructor: log and drop every invalid link, keeping order.
    pub fn from_wire(items: Vec<BusinessChatLink>) -> Self {
        Self { links: items.into_iter().filter(BusinessChatLink::is_valid).collect() }
    }

    /// `get_business_chat_links_object(nullptr)`.
    pub fn get_business_chat_links_object(&self) -> Vec<BusinessChatLinkObject> {
        self.links.iter().map(BusinessChatLink::get_business_chat_link_object).collect()
    }

    /// `operator<<`: the generic vector printer, `{item, item}`.
    pub fn print_bytes(&self) -> Vec<u8> {
        let mut out = Vec::new();
        out.push(b'{');
        for (index, link) in self.links.iter().enumerate() {
            if index > 0 {
                out.extend_from_slice(b", ");
            }
            out.extend_from_slice(&link.print_bytes());
        }
        out.push(b'}');
        out
    }
}