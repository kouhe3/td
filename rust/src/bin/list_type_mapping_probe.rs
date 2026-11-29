// (Unofficial) Rust side of the `list_type_mapping` lane; the oracle is
// `tools/fixtures/list_type_mapping_probe.cpp` over the real
// `td/telegram/ReactionListType.{h,cpp}`, `StickerListType.{h,cpp}` and
// `EmojiGroupType.{h,cpp}`.
//
// Build: cargo build --release --target x86_64-pc-windows-gnu --bin list_type_mapping_probe
// Run:   rust/target/x86_64-pc-windows-gnu/release/list_type_mapping_probe.exe <script.txt>
//        ... --check rkey_oor | rprint_oor | skey_oor | sprint_oor | eprint_oor
//
// Rules this side reproduces (docs/facts.md F386):
//   * `MAX_REACTION_LIST_TYPE=3`, `MAX_STICKER_LIST_TYPE=4`,
//     `MAX_EMOJI_GROUP_TYPE=4` are array lengths, not the largest enumerator;
//   * `EmojiGroupType::ProfilePhoto` prints as "ChatPhoto";
//   * a null `EmojiCategoryType` is `Default`, and every `default` arm of the
//     five switches is UNREACHABLE.

use std::io::Write;

#[allow(dead_code)]
#[path = "../script_tokens.rs"]
mod script_tokens;

use script_tokens::{split_tokens, trim_line};

/// `td::ReactionListType`.
#[derive(Clone, Copy)]
enum ReactionListType {
    Recent = 0,
    Top = 1,
    DefaultTag = 2,
}

/// `td::StickerListType`.
#[derive(Clone, Copy)]
enum StickerListType {
    DialogPhoto = 0,
    UserProfilePhoto = 1,
    Background = 2,
    DisallowedChannelEmojiStatus = 3,
}

/// `td::EmojiGroupType`.
#[derive(Clone, Copy)]
enum EmojiGroupType {
    Default = 0,
    EmojiStatus = 1,
    ProfilePhoto = 2,
    RegularStickers = 3,
}

const MAX_REACTION_LIST_TYPE: i32 = 3;
const MAX_STICKER_LIST_TYPE: i32 = 4;
const MAX_EMOJI_GROUP_TYPE: i32 = 4;

impl ReactionListType {
    fn from_int(value: i32) -> ReactionListType {
        match value {
            0 => ReactionListType::Recent,
            1 => ReactionListType::Top,
            2 => ReactionListType::DefaultTag,
            other => panic!("ReactionListType: bad value {}", other),
        }
    }

    /// `get_reaction_list_type_database_key`.
    fn database_key(self) -> &'static str {
        match self {
            ReactionListType::Recent => "recent_reactions",
            ReactionListType::Top => "top_reactions",
            ReactionListType::DefaultTag => "default_tag_reactions",
        }
    }

    /// `operator<<`.
    fn print(self) -> &'static str {
        match self {
            ReactionListType::Recent => "recent reactions",
            ReactionListType::Top => "top reactions",
            ReactionListType::DefaultTag => "default tag reactions",
        }
    }
}

impl StickerListType {
    fn from_int(value: i32) -> StickerListType {
        match value {
            0 => StickerListType::DialogPhoto,
            1 => StickerListType::UserProfilePhoto,
            2 => StickerListType::Background,
            3 => StickerListType::DisallowedChannelEmojiStatus,
            other => panic!("StickerListType: bad value {}", other),
        }
    }

    /// `get_sticker_list_type_database_key`.
    fn database_key(self) -> &'static str {
        match self {
            StickerListType::DialogPhoto => "default_dialog_photo_custom_emoji_ids",
            StickerListType::UserProfilePhoto => "default_profile_photo_custom_emoji_ids",
            StickerListType::Background => "default_background_custom_emoji_ids",
            StickerListType::DisallowedChannelEmojiStatus => {
                "disallowed_channel_emoji_status_custom_emoji_ids"
            }
        }
    }

    /// `operator<<`.
    fn print(self) -> &'static str {
        match self {
            StickerListType::DialogPhoto => "default chat photo custom emoji identifiers",
            StickerListType::UserProfilePhoto => {
                "default user profile photo custom emoji identifiers"
            }
            StickerListType::Background => "default background custom emoji identifiers",
            StickerListType::DisallowedChannelEmojiStatus => {
                "disallowed chat emoji status custom emoji identifiers"
            }
        }
    }
}

impl EmojiGroupType {
    fn value(self) -> i32 {
        self as i32
    }

    fn from_int(value: i32) -> EmojiGroupType {
        match value {
            0 => EmojiGroupType::Default,
            1 => EmojiGroupType::EmojiStatus,
            2 => EmojiGroupType::ProfilePhoto,
            3 => EmojiGroupType::RegularStickers,
            other => panic!("EmojiGroupType: bad value {}", other),
        }
    }

    /// `get_emoji_group_type(td_api object)`: dispatch on the object id.
    fn from_object(token: &[u8]) -> (i32, EmojiGroupType) {
        match token {
            b"default" => (1188782699, EmojiGroupType::Default),
            b"status" => (1381282631, EmojiGroupType::EmojiStatus),
            b"chatphoto" => (1059063081, EmojiGroupType::ProfilePhoto),
            b"regular" => (-1337484846, EmojiGroupType::RegularStickers),
            other => panic!(
                "bad emoji category name {}",
                String::from_utf8_lossy(other)
            ),
        }
    }

    /// `operator<<`: `ProfilePhoto` prints as "ChatPhoto".
    fn print(self) -> &'static str {
        match self {
            EmojiGroupType::Default => "Default",
            EmojiGroupType::EmojiStatus => "EmojiStatus",
            EmojiGroupType::ProfilePhoto => "ChatPhoto",
            EmojiGroupType::RegularStickers => "RegularStickers",
        }
    }
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    let mut out = std::io::stdout();
    if args.len() == 3 && args[1] == "--check" {
        let _ = writeln!(out, "before");
        out.flush().unwrap();
        match args[2].as_str() {
            "rkey_oor" => {
                let _ = writeln!(out, "after={}", ReactionListType::from_int(3).database_key());
            }
            "rprint_oor" => {
                let _ = writeln!(out, "after={}", ReactionListType::from_int(3).print());
            }
            "skey_oor" => {
                let _ = writeln!(out, "after={}", StickerListType::from_int(4).database_key());
            }
            "sprint_oor" => {
                let _ = writeln!(out, "after={}", StickerListType::from_int(4).print());
            }
            "eprint_oor" => {
                let _ = writeln!(out, "after={}", EmojiGroupType::from_int(4).print());
            }
            other => {
                eprintln!("unknown check case {}", other);
                std::process::exit(2);
            }
        }
        out.flush().unwrap();
        return;
    }
    if args.len() != 2 {
        eprintln!("usage: list_type_mapping_probe <script.txt>");
        std::process::exit(2);
    }

    let script = std::fs::read(&args[1]).expect("cannot read script");
    for raw_line in script.split(|c| *c == b'\n') {
        let line = trim_line(raw_line);
        if line.is_empty() || line[0] == b'#' {
            continue;
        }
        let tokens = split_tokens(line);
        let text = |token: &[u8]| std::str::from_utf8(token).unwrap().to_string();
        let number = |token: &[u8]| -> i32 { text(token).parse().unwrap() };
        match tokens[0] {
            b"max" => {
                let _ = writeln!(
                    out,
                    "max reaction={} sticker={} emoji_group={}",
                    MAX_REACTION_LIST_TYPE, MAX_STICKER_LIST_TYPE, MAX_EMOJI_GROUP_TYPE
                );
            }
            b"rkey" => {
                let value = number(tokens[1]);
                let _ = writeln!(
                    out,
                    "rkey={} key={}",
                    value,
                    ReactionListType::from_int(value).database_key()
                );
            }
            b"ekey" => {
                let value = number(tokens[1]);
                let _ = writeln!(
                    out,
                    "ekey={} key={}",
                    value,
                    StickerListType::from_int(value).database_key()
                );
            }
            b"rprint" => {
                let value = number(tokens[1]);
                let _ = writeln!(
                    out,
                    "rprint={} print={}",
                    value,
                    ReactionListType::from_int(value).print()
                );
            }
            b"sprint" => {
                let value = number(tokens[1]);
                let _ = writeln!(
                    out,
                    "sprint={} print={}",
                    value,
                    StickerListType::from_int(value).print()
                );
            }
            b"eprint" => {
                let value = number(tokens[1]);
                let _ = writeln!(
                    out,
                    "eprint={} print={}",
                    value,
                    EmojiGroupType::from_int(value).print()
                );
            }
            b"ecat" => {
                let (id, group_type) = EmojiGroupType::from_object(tokens[1]);
                let _ = writeln!(
                    out,
                    "ecat={} id={} enum={} print={}",
                    text(tokens[1]),
                    id,
                    group_type.value(),
                    group_type.print()
                );
            }
            b"ecatnull" => {
                // A null `EmojiCategoryType` is `Default`, not an abort.
                let group_type = EmojiGroupType::Default;
                let _ = writeln!(
                    out,
                    "ecatnull=enum={} print={}",
                    group_type.value(),
                    group_type.print()
                );
            }
            other => {
                eprintln!("unknown command {}", String::from_utf8_lossy(other));
                std::process::exit(2);
            }
        }
    }
}