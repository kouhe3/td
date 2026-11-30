//! `td/telegram/Dependencies.{h,cpp}`: the user-id half that the four
//! `add_dependencies` implementations under test touch.
//!
//! `Dependencies::add(UserId)` inserts only `0 < id <= 2^40-1` and dedupes.
//! The C++ container is a `FlatHashSet` with no defined iteration order, so the
//! criterion is the **sorted** id list, never the insertion order.

#![allow(dead_code)]

/// `td::UserId::MAX_USER_ID`.
pub const MAX_USER_ID: i64 = (1i64 << 40) - 1;

#[derive(Clone, Default, Debug)]
pub struct Dependencies {
    pub user_ids: Vec<i64>,
}

impl Dependencies {
    /// `void add(UserId)`.
    pub fn add_user_id(&mut self, user_id: i64) {
        if 0 < user_id && user_id <= MAX_USER_ID && !self.user_ids.contains(&user_id) {
            self.user_ids.push(user_id);
        }
    }

    /// The criterion's projection: ascending, matching the C++ probe's sort.
    pub fn sorted_user_ids(&self) -> Vec<i64> {
        let mut ids = self.user_ids.clone();
        ids.sort_unstable();
        ids
    }
}