//! The `InputInvoice::Invoice` TL wire (`td/telegram/InputInvoice.hpp:20-94`):
//! the `store`/`parse` templates of the nested `Invoice` struct
//! (`td/telegram/InputInvoice.h:34-58`).
//!
//! A twelve-bit `uint32` flag word: bits 0..7 are the eight real booleans
//! (`is_test`, `need_name`, `need_phone_number`, `need_email_address`,
//! `need_shipping_address`, `is_flexible`, `send_phone_number_to_provider`,
//! `send_email_address_to_provider`); bits 8..11 are derived from
//! `max_tip_amount != 0`, a non-empty recurring URL, a non-empty terms URL and
//! `subscription_period != 0`. Then the always-written `currency` (a TL string)
//! and `price_parts` (an int32 count then, per element, a label TL string and an
//! int64 amount — `td/telegram/LabeledPricePart.h:40-49`), the optional tip
//! (int64 plus a `vector<int64>`), the two optional URLs and the optional int32
//! period.
//!
//! No version branch (`parse` never calls `parser.version()`), no `CHECK`, no
//! validation: negative amounts and periods are stored as-is. Unknown flag bits
//! (bit12 and above) record an error at offset 4 and parsing continues. A
//! `vector<T>` count is refused when the remaining **byte** count is smaller
//! (`tl_helpers.h:165-175`), leaving the vector empty.

#![allow(dead_code)]

use crate::tl_binary::{TlReader, TlWriter};

/// `td::LabeledPricePart` (`LabeledPricePart.h:20-49`).
#[derive(Clone, Default)]
pub struct LabeledPricePartWire {
    pub label: Vec<u8>,
    pub amount: i64,
}

impl LabeledPricePartWire {
    /// `LabeledPricePart::store` (`LabeledPricePart.h:40-44`).
    pub fn store(&self, writer: &mut TlWriter) {
        writer.store_string(&self.label);
        writer.store_long(self.amount);
    }

    /// `LabeledPricePart::parse` (`LabeledPricePart.h:46-49`).
    pub fn parse(reader: &mut TlReader) -> Self {
        LabeledPricePartWire { label: reader.fetch_string(), amount: reader.fetch_long() }
    }
}

/// `td::InputInvoice::Invoice` (`InputInvoice.h:34-58`).
#[derive(Clone, Default)]
pub struct InvoiceWire {
    pub currency: Vec<u8>,
    pub price_parts: Vec<LabeledPricePartWire>,
    pub subscription_period: i32,
    pub max_tip_amount: i64,
    pub suggested_tip_amounts: Vec<i64>,
    pub recurring_payment_terms_of_service_url: Vec<u8>,
    pub terms_of_service_url: Vec<u8>,
    pub is_test: bool,
    pub need_name: bool,
    pub need_phone_number: bool,
    pub need_email_address: bool,
    pub need_shipping_address: bool,
    pub is_flexible: bool,
    pub send_phone_number_to_provider: bool,
    pub send_email_address_to_provider: bool,
}

fn fetch_long_vector(reader: &mut TlReader) -> Vec<i64> {
    match reader.fetch_vector_len() {
        Some(size) => (0..size).map(|_| reader.fetch_long()).collect(),
        None => Vec::new(),
    }
}

impl InvoiceWire {
    /// `InputInvoice::Invoice::store` (`InputInvoice.hpp:20-57`).
    pub fn store(&self, writer: &mut TlWriter) {
        let has_tip = self.max_tip_amount != 0;
        let is_recurring = !self.recurring_payment_terms_of_service_url.is_empty();
        let has_terms_of_service = !self.terms_of_service_url.is_empty();
        let has_subscription_period = self.subscription_period != 0;
        let flags = (self.is_test as u32)
            | ((self.need_name as u32) << 1)
            | ((self.need_phone_number as u32) << 2)
            | ((self.need_email_address as u32) << 3)
            | ((self.need_shipping_address as u32) << 4)
            | ((self.is_flexible as u32) << 5)
            | ((self.send_phone_number_to_provider as u32) << 6)
            | ((self.send_email_address_to_provider as u32) << 7)
            | ((has_tip as u32) << 8)
            | ((is_recurring as u32) << 9)
            | ((has_terms_of_service as u32) << 10)
            | ((has_subscription_period as u32) << 11);
        writer.store_uint(flags);
        writer.store_string(&self.currency);
        writer.store_int(self.price_parts.len() as i32);
        for part in &self.price_parts {
            part.store(writer);
        }
        if has_tip {
            writer.store_long(self.max_tip_amount);
            writer.store_int(self.suggested_tip_amounts.len() as i32);
            for amount in &self.suggested_tip_amounts {
                writer.store_long(*amount);
            }
        }
        if is_recurring {
            writer.store_string(&self.recurring_payment_terms_of_service_url);
        }
        if has_terms_of_service {
            writer.store_string(&self.terms_of_service_url);
        }
        if has_subscription_period {
            writer.store_int(self.subscription_period);
        }
    }

    /// `InputInvoice::Invoice::parse` (`InputInvoice.hpp:59-94`).
    pub fn parse(reader: &mut TlReader) -> Self {
        let flags = reader.fetch_uint();
        if flags & !0xFFF != 0 {
            reader.set_error();
        }
        let currency = reader.fetch_string();
        let price_parts = match reader.fetch_vector_len() {
            Some(size) => (0..size).map(|_| LabeledPricePartWire::parse(reader)).collect(),
            None => Vec::new(),
        };
        let max_tip_amount = if flags & 0x100 != 0 { reader.fetch_long() } else { 0 };
        let suggested_tip_amounts = if flags & 0x100 != 0 { fetch_long_vector(reader) } else { Vec::new() };
        let recurring_payment_terms_of_service_url =
            if flags & 0x200 != 0 { reader.fetch_string() } else { Vec::new() };
        let terms_of_service_url = if flags & 0x400 != 0 { reader.fetch_string() } else { Vec::new() };
        let subscription_period = if flags & 0x800 != 0 { reader.fetch_int() } else { 0 };
        InvoiceWire {
            currency,
            price_parts,
            subscription_period,
            max_tip_amount,
            suggested_tip_amounts,
            recurring_payment_terms_of_service_url,
            terms_of_service_url,
            is_test: flags & 1 != 0,
            need_name: flags & 2 != 0,
            need_phone_number: flags & 4 != 0,
            need_email_address: flags & 8 != 0,
            need_shipping_address: flags & 16 != 0,
            is_flexible: flags & 32 != 0,
            send_phone_number_to_provider: flags & 64 != 0,
            send_email_address_to_provider: flags & 128 != 0,
        }
    }
}