//! The TL wire subset that `store`/`parse` templates need: `TlStorerUnsafe`
//! (`TlStorerCalcLength` is `len()`), `TlParser` and the `td::store`/`td::parse`
//! shapes from `tdutils/td/utils/{tl_storers.h,tl_parsers.h,tl_helpers.h}`.
//!
//! Shapes: `int32`/`uint32` are 4 bytes LE and `int64` 8 bytes LE; a string is a
//! 1-byte length (< 254) or `fe` plus a 3-byte length (or `ff` plus a 4-byte
//! length), the bytes, then zero padding to a 4-byte total
//! (`tl_storers.h:47-88`); a vector is an `int32` count followed by the
//! elements (`tl_helpers.h:155-176`).
//!
//! `double` is not a TL scalar: `store(double)` falls back to
//! `store_binary` (`tl_helpers.h:125-127`, `tl_storers.h:29-32`), a raw 8-byte
//! `memcpy`, and `fetch_double` is the same `memcpy` behind `check_len`
//! (`tl_parsers.h:98-107`). The bytes are the IEEE-754 pattern in host order.
//!
//! A `vector<T>` is an `int32` count then the elements (`tl_helpers.h:154-160`).
//! Its reader is not a plain count: `td::parse(vector)` reads the count as
//! `uint32` and refuses it when the remaining **byte** count is smaller
//! (`tl_helpers.h:165-175`), leaving the vector untouched.
//!
//! The reader mirrors `TlParser`'s state after an error: the first failure
//! records the offset, zeroes `left_len` and points `data` at a static zero
//! block (`tl_parsers.cpp:21-34`), so a truncated wire keeps parsing
//! deterministically on zeros instead of reading out of bounds.

#![allow(dead_code)]

/// `TlStorerUnsafe` (`tl_storers.h:16-92`); `len()` is `TlStorerCalcLength`.
pub struct TlWriter {
    buf: Vec<u8>,
}

impl TlWriter {
    pub fn new() -> Self {
        Self { buf: Vec::new() }
    }

    pub fn len(&self) -> usize {
        self.buf.len()
    }

    pub fn is_empty(&self) -> bool {
        self.buf.is_empty()
    }

    pub fn into_bytes(self) -> Vec<u8> {
        self.buf
    }

    pub fn store_int(&mut self, value: i32) {
        self.buf.extend_from_slice(&value.to_le_bytes());
    }

    pub fn store_uint(&mut self, value: u32) {
        self.buf.extend_from_slice(&value.to_le_bytes());
    }

    pub fn store_long(&mut self, value: i64) {
        self.buf.extend_from_slice(&value.to_le_bytes());
    }

    /// `store(double)`: `store_binary`, i.e. the 8-byte pattern as-is.
    pub fn store_double(&mut self, value: f64) {
        self.buf.extend_from_slice(&value.to_le_bytes());
    }

    /// `store(vector)`: the `int32` count; the caller writes the elements.
    pub fn store_vector_len(&mut self, len: usize) {
        self.store_int(len as i32);
    }

    /// `store_string` (`tl_storers.h:47-88`): the prefix is 1 byte below 254,
    /// `fe` plus 3 bytes below `1 << 24`, `ff` plus 4 bytes below `1 << 32`, and
    /// the prefix-plus-bytes total is padded to a multiple of 4.
    pub fn store_string(&mut self, value: &[u8]) {
        let len = value.len();
        let mut stored = len;
        if len < 254 {
            self.buf.push(len as u8);
            stored += 1;
        } else if len < (1 << 24) {
            self.buf.extend_from_slice(&[254, len as u8, (len >> 8) as u8, (len >> 16) as u8]);
            stored += 4;
        } else {
            assert!((len as u64) < (1u64 << 32), "string size {len} is too big to be stored");
            self.buf.extend_from_slice(&[
                255,
                len as u8,
                (len >> 8) as u8,
                (len >> 16) as u8,
                (len >> 24) as u8,
                0,
                0,
                0,
            ]);
            stored += 8;
        }
        self.buf.extend_from_slice(value);
        while stored % 4 != 0 {
            self.buf.push(0);
            stored += 1;
        }
    }
}

/// `TlParser` (`tl_parsers.h:114-171`).
pub struct TlReader<'a> {
    data: &'a [u8],
    pos: usize,
    error_pos: Option<usize>,
}

impl<'a> TlReader<'a> {
    pub fn new(data: &'a [u8]) -> Self {
        Self { data, pos: 0, error_pos: None }
    }

    pub fn ok(&self) -> bool {
        self.error_pos.is_none()
    }

    /// `get_error_pos()`: the offset of the first failure, `None` while clean.
    pub fn error_pos(&self) -> Option<usize> {
        self.error_pos
    }

    /// `get_left_len()`: zero once an error was recorded.
    pub fn left_len(&self) -> usize {
        if self.error_pos.is_some() {
            0
        } else {
            self.data.len() - self.pos
        }
    }

    /// `set_error`: record the offset and make every later fetch read zeros.
    pub fn set_error(&mut self) {
        if self.error_pos.is_none() {
            self.error_pos = Some(self.pos);
        }
        self.pos = self.data.len();
    }

    /// `check_len`: consume `len` bytes or record the failure.
    fn check_len(&mut self, len: usize) -> bool {
        if self.error_pos.is_some() {
            return false;
        }
        if self.data.len() - self.pos < len {
            self.set_error();
            return false;
        }
        self.pos += len;
        true
    }

    pub fn fetch_int(&mut self) -> i32 {
        if !self.check_len(4) {
            return 0;
        }
        i32::from_le_bytes(self.data[self.pos - 4..self.pos].try_into().unwrap())
    }

    pub fn fetch_uint(&mut self) -> u32 {
        self.fetch_int() as u32
    }

    pub fn fetch_long(&mut self) -> i64 {
        if !self.check_len(8) {
            return 0;
        }
        i64::from_le_bytes(self.data[self.pos - 8..self.pos].try_into().unwrap())
    }

    /// `fetch_double` (`tl_parsers.h:105-107`): `check_len` then a `memcpy`, so
    /// a short read yields `0.0` instead of an error value.
    pub fn fetch_double(&mut self) -> f64 {
        if !self.check_len(8) {
            return 0.0;
        }
        f64::from_le_bytes(self.data[self.pos - 8..self.pos].try_into().unwrap())
    }

    /// `parse(vector)`'s prefix: the count is read as `uint32` and refused when
    /// the byte remainder is smaller than it, so a corrupt count cannot allocate
    /// a huge vector.
    pub fn fetch_vector_len(&mut self) -> Option<usize> {
        let size = self.fetch_int() as u32 as usize;
        if self.left_len() < size {
            self.set_error();
            return None;
        }
        Some(size)
    }

    /// `fetch_string`, without `TlBufferParser`'s UTF-8 rewriting. The short
    /// form consumes `4 + (len >> 2 << 2)` (the header chunk eats the padding),
    /// the long forms `prefix + ((len + 3) & !3)` (`tl_parsers.h:143-171`).
    pub fn fetch_string(&mut self) -> Vec<u8> {
        if !self.check_len(4) {
            return Vec::new();
        }
        let header = self.pos - 4;
        let (len, data_start, aligned) = match self.data[header] {
            254 => {
                let len = self.data[header + 1] as usize
                    | (self.data[header + 2] as usize) << 8
                    | (self.data[header + 3] as usize) << 16;
                (len, header + 4, (len + 3) & !3)
            }
            255 => {
                if !self.check_len(4) {
                    return Vec::new();
                }
                let mut len = 0u64;
                for (index, byte) in self.data[header + 1..header + 8].iter().enumerate() {
                    len |= (*byte as u64) << (8 * index);
                }
                let len = len as usize;
                (len, header + 8, (len + 3) & !3)
            }
            first => (first as usize, header + 1, (first as usize >> 2) << 2),
        };
        if !self.check_len(aligned) {
            return Vec::new();
        }
        self.data[data_start..data_start + len].to_vec()
    }

    /// `fetch_end`: any unread byte is an error.
    pub fn fetch_end(&mut self) {
        if self.error_pos.is_none() && self.pos != self.data.len() {
            self.set_error();
        }
    }
}