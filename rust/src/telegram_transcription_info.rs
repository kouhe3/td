//! `td/telegram/TranscriptionInfo.hpp:14-26`: the `store`/`parse` templates.
//!
//! Wire: `transcription_id_` (a bare `int64`) and `text_` (one TL string) —
//! there is no flag word. `store` starts with `CHECK(is_transcribed())`;
//! `parse` sets the flag unconditionally, reads both fields and then
//! `CHECK(transcription_id_ != 0)`, so a wire whose id reads as 0 aborts the
//! process instead of failing softly. Both CHECKs are abort pairs, and no
//! script row may carry a zero id.

#![allow(dead_code)]

use crate::tl_binary::{TlReader, TlWriter};

/// `td/telegram/TranscriptionInfo.h:23-60`.
#[derive(Clone, Default)]
pub struct TranscriptionInfo {
    pub is_transcribed: bool,
    pub transcription_id: i64,
    pub text: Vec<u8>,
}

impl TranscriptionInfo {
    pub fn store(&self, writer: &mut TlWriter) {
        assert!(self.is_transcribed, "TranscriptionInfo::store CHECK(is_transcribed()) failed");
        writer.store_long(self.transcription_id);
        writer.store_string(&self.text);
    }

    pub fn parse(reader: &mut TlReader) -> TranscriptionInfo {
        let info = TranscriptionInfo {
            is_transcribed: true,
            transcription_id: reader.fetch_long(),
            text: reader.fetch_string(),
        };
        assert!(info.transcription_id != 0, "TranscriptionInfo::parse CHECK(transcription_id_ != 0) failed");
        info
    }
}