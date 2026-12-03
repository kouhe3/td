//! `td/telegram/BusinessWorkHours.hpp:14-45` plus the private nested
//! `td/telegram/BusinessWorkHours.h:44-62`: the `store`/`parse` templates.
//!
//! Wire: a `uint32` flag word with **zero** declared bits — the macro pair still
//! writes it, so `store` always emits 0, while `parse`'s `END_PARSE_FLAGS` sees
//! `bit_offset_parse == 0` and rejects any set bit ("Invalid flags", offset 4).
//! Then `vector<WorkHoursInterval>` (`int32` count, each interval two `int32`)
//! and the `time_zone_id` TL string.
//!
//! `sanitize_work_hours`/`combine_work_hour_intervals` only run in the
//! constructors, so this path preserves negative, out-of-order and overlapping
//! intervals. The vector reader checks the count against the remaining **byte**
//! count (`tl_helpers.h:165-175`), not against `count * 8`.
//!
//! No CHECK is reachable: `END_{STORE,PARSE}_FLAGS` see `bit_offset = 0`.

#![allow(dead_code)]

use crate::tl_binary::{TlReader, TlWriter};

/// `td/telegram/BusinessWorkHours.h:44-62`.
#[derive(Clone, Default)]
pub struct WorkHoursInterval {
    pub start_minute: i32,
    pub end_minute: i32,
}

impl WorkHoursInterval {
    pub fn store(&self, writer: &mut TlWriter) {
        writer.store_int(self.start_minute);
        writer.store_int(self.end_minute);
    }

    pub fn parse(reader: &mut TlReader) -> WorkHoursInterval {
        WorkHoursInterval { start_minute: reader.fetch_int(), end_minute: reader.fetch_int() }
    }
}

/// `td/telegram/BusinessWorkHours.h:18-71`.
#[derive(Clone, Default)]
pub struct BusinessWorkHours {
    pub work_hours: Vec<WorkHoursInterval>,
    pub time_zone_id: Vec<u8>,
}

impl BusinessWorkHours {
    pub fn store(&self, writer: &mut TlWriter) {
        // `BEGIN_STORE_FLAGS`/`END_STORE_FLAGS` with no `STORE_FLAG` between them.
        writer.store_uint(0);
        writer.store_vector_len(self.work_hours.len());
        for interval in &self.work_hours {
            interval.store(writer);
        }
        writer.store_string(&self.time_zone_id);
    }

    pub fn parse(reader: &mut TlReader) -> BusinessWorkHours {
        let flags = reader.fetch_uint();
        if flags != 0 {
            reader.set_error();
        }
        let mut work_hours = Vec::new();
        if let Some(size) = reader.fetch_vector_len() {
            work_hours.reserve(size);
            for _ in 0..size {
                work_hours.push(WorkHoursInterval::parse(reader));
            }
        }
        BusinessWorkHours { work_hours, time_zone_id: reader.fetch_string() }
    }
}