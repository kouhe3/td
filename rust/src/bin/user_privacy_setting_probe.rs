// (Unofficial) Rust side of the `user_privacy_setting` lane; the oracle is
// `tools/fixtures/user_privacy_setting_probe.cpp` over the real
// `td/telegram/UserPrivacySetting.{h,cpp}`.
//
// Build: cargo build --release --target x86_64-pc-windows-gnu --bin user_privacy_setting_probe
// Run:   rust/target/x86_64-pc-windows-gnu/release/user_privacy_setting_probe.exe <script.txt>
//        ... --check td_forged | wire_forged
//
// Rules this side reproduces (docs/facts.md F304/F305): `Type` is a 14-value
// enum (`Size` = 14, unreachable through the public API because `type_` is
// private and there is no default constructor); the three tables are
// bijections; the wire `privacyKey*` ids and the `inputPrivacyKey*` ids are two
// disjoint generated id spaces; a null td_api setting is
// `Status::Error(400, "UserPrivacySetting must be non-empty")`; and both forged
// inputs land in a `default: UNREACHABLE()` arm.
//
// The numeric ids below are transcribed from the generated headers
// `td/generate/auto/td/telegram/td_api.h` and
// `td/generate/auto/td/telegram/telegram_api.h` (the `ID` constants of each
// class), NOT from oracle stdout.

use std::io::Write;

#[allow(dead_code)]
#[path = "../script_tokens.rs"]
mod script_tokens;

use script_tokens::{split_tokens, trim_line};

/// `td::UserPrivacySetting::Type`; `Size` is the end marker.
#[derive(Clone, Copy, PartialEq, Eq)]
enum Setting {
    UserStatus = 0,
    ChatInvite = 1,
    Call = 2,
    PeerToPeerCall = 3,
    LinkInForwardedMessages = 4,
    UserProfilePhoto = 5,
    UserPhoneNumber = 6,
    FindByPhoneNumber = 7,
    VoiceMessages = 8,
    UserBio = 9,
    UserBirthdate = 10,
    StarGiftAutosave = 11,
    NoPaidMessages = 12,
    SavedMusic = 13,
}

/// `td_api::userPrivacySetting*::ID`, indexed by `Type`.
const TD_API_IDS: [i32; 14] = [
    1862829310,   // userPrivacySettingShowStatus
    1271668007,   // userPrivacySettingAllowChatInvites
    -906967291,   // userPrivacySettingAllowCalls
    352500032,    // userPrivacySettingAllowPeerToPeerCalls
    592688870,    // userPrivacySettingShowLinkInForwardedMessages
    1408485877,   // userPrivacySettingShowProfilePhoto
    -791567831,   // userPrivacySettingShowPhoneNumber
    -1846645423,  // userPrivacySettingAllowFindingByPhoneNumber
    338112060,    // userPrivacySettingAllowPrivateVoiceAndVideoNoteMessages
    959981409,    // userPrivacySettingShowBio
    1167504607,   // userPrivacySettingShowBirthdate
    1889167821,   // userPrivacySettingAutosaveGifts
    1430051047,   // userPrivacySettingAllowUnpaidMessages
    610353549,    // userPrivacySettingShowProfileAudio
];

/// `telegram_api::inputPrivacyKey*::ID`, indexed by `Type`.
const INPUT_PRIVACY_KEY_IDS: [i32; 14] = [
    1335282456,   // inputPrivacyKeyStatusTimestamp
    -1107622874,  // inputPrivacyKeyChatInvite
    -88417185,    // inputPrivacyKeyPhoneCall
    -610373422,   // inputPrivacyKeyPhoneP2P
    -1529000952,  // inputPrivacyKeyForwards
    1461304012,   // inputPrivacyKeyProfilePhoto
    55761658,     // inputPrivacyKeyPhoneNumber
    -786326563,   // inputPrivacyKeyAddedByPhone
    -1360618136,  // inputPrivacyKeyVoiceMessages
    941870144,    // inputPrivacyKeyAbout
    -698740276,   // inputPrivacyKeyBirthday
    -512548031,   // inputPrivacyKeyStarGiftsAutoSave
    -1111124044,  // inputPrivacyKeyNoPaidMessages
    1304334886,   // inputPrivacyKeySavedMusic
];

/// `telegram_api::privacyKey*::ID`, indexed by `Type` (the wire side of the
/// asymmetry: a second generated id space, disjoint from the input one).
const PRIVACY_KEY_IDS: [i32; 14] = [
    -1137792208,  // privacyKeyStatusTimestamp
    1343122938,   // privacyKeyChatInvite
    1030105979,   // privacyKeyPhoneCall
    961092808,    // privacyKeyPhoneP2P
    1777096355,   // privacyKeyForwards
    -1777000467,  // privacyKeyProfilePhoto
    -778378131,   // privacyKeyPhoneNumber
    1124062251,   // privacyKeyAddedByPhone
    110621716,    // privacyKeyVoiceMessages
    -1534675103,  // privacyKeyAbout
    536913176,    // privacyKeyBirthday
    749010424,    // privacyKeyStarGiftsAutoSave
    399722706,    // privacyKeyNoPaidMessages
    -8759525,     // privacyKeySavedMusic
];

/// `td_api::userPrivacySettingRules::ID`: what `td_forged` really holds.
const USER_PRIVACY_SETTING_RULES_ID: i32 = 322477541;

impl Setting {
    fn value(self) -> i32 {
        self as i32
    }

    /// The index of the scripted class, as a `Type`.
    fn from_index(index: i32) -> Setting {
        match index {
            0 => Setting::UserStatus,
            1 => Setting::ChatInvite,
            2 => Setting::Call,
            3 => Setting::PeerToPeerCall,
            4 => Setting::LinkInForwardedMessages,
            5 => Setting::UserProfilePhoto,
            6 => Setting::UserPhoneNumber,
            7 => Setting::FindByPhoneNumber,
            8 => Setting::VoiceMessages,
            9 => Setting::UserBio,
            10 => Setting::UserBirthdate,
            11 => Setting::StarGiftAutosave,
            12 => Setting::NoPaidMessages,
            13 => Setting::SavedMusic,
            other => panic!("UserPrivacySetting::Type: bad index {}", other),
        }
    }

    /// `UserPrivacySetting(const telegram_api::PrivacyKey &)`: dispatch on the
    /// wire class id, `default: UNREACHABLE()`.
    fn from_wire_id(id: i32) -> Setting {
        match id {
            -1137792208 => Setting::UserStatus,
            1343122938 => Setting::ChatInvite,
            1030105979 => Setting::Call,
            961092808 => Setting::PeerToPeerCall,
            1777096355 => Setting::LinkInForwardedMessages,
            -1777000467 => Setting::UserProfilePhoto,
            -778378131 => Setting::UserPhoneNumber,
            1124062251 => Setting::FindByPhoneNumber,
            110621716 => Setting::VoiceMessages,
            -1534675103 => Setting::UserBio,
            536913176 => Setting::UserBirthdate,
            749010424 => Setting::StarGiftAutosave,
            399722706 => Setting::NoPaidMessages,
            -8759525 => Setting::SavedMusic,
            other => panic!(
                "UserPrivacySetting(PrivacyKey): UNREACHABLE, wire id {}",
                other
            ),
        }
    }

    /// `UserPrivacySetting(const td_api::UserPrivacySetting &)`: dispatch on the
    /// td_api class id, `default: UNREACHABLE()`.
    fn from_td_api_id(id: i32) -> Setting {
        match id {
            1862829310 => Setting::UserStatus,
            1271668007 => Setting::ChatInvite,
            -906967291 => Setting::Call,
            352500032 => Setting::PeerToPeerCall,
            592688870 => Setting::LinkInForwardedMessages,
            1408485877 => Setting::UserProfilePhoto,
            -791567831 => Setting::UserPhoneNumber,
            -1846645423 => Setting::FindByPhoneNumber,
            338112060 => Setting::VoiceMessages,
            959981409 => Setting::UserBio,
            1167504607 => Setting::UserBirthdate,
            1889167821 => Setting::StarGiftAutosave,
            1430051047 => Setting::NoPaidMessages,
            610353549 => Setting::SavedMusic,
            other => panic!(
                "get_user_privacy_setting(td_api): UNREACHABLE, td_api id {}",
                other
            ),
        }
    }

    /// `get_user_privacy_setting_object().get_id()`.
    fn object_id(self) -> i32 {
        TD_API_IDS[self.value() as usize]
    }

    /// `get_input_privacy_key().get_id()`.
    fn input_id(self) -> i32 {
        INPUT_PRIVACY_KEY_IDS[self.value() as usize]
    }

    /// The wire class id the oracle constructs for this row.
    fn wire_id(self) -> i32 {
        PRIVACY_KEY_IDS[self.value() as usize]
    }
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    let mut out = std::io::stdout();
    if args.len() == 3 && args[1] == "--check" {
        let _ = writeln!(out, "before");
        out.flush().unwrap();
        match args[2].as_str() {
            "td_forged" => {
                let setting = Setting::from_td_api_id(USER_PRIVACY_SETTING_RULES_ID);
                let _ = writeln!(out, "after={}", setting.value());
            }
            "wire_forged" => {
                let setting = Setting::from_wire_id(INPUT_PRIVACY_KEY_IDS[0]);
                let _ = writeln!(out, "after={}", setting.value());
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
        eprintln!("usage: user_privacy_setting_probe <script.txt>");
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
        match tokens[0] {
            b"td" => {
                let index: i32 = text(tokens[1]).parse().unwrap();
                let setting = Setting::from_index(index);
                let object_id = setting.object_id();
                let wireid = Setting::from_td_api_id(object_id).input_id();
                let _ = writeln!(
                    out,
                    "td={} type={} objid={} wireid={}",
                    index,
                    setting.value(),
                    object_id,
                    wireid
                );
            }
            b"wire" => {
                let index: i32 = text(tokens[1]).parse().unwrap();
                let setting = Setting::from_wire_id(Setting::from_index(index).wire_id());
                let _ = writeln!(out, "wire={} type={}", index, setting.value());
            }
            b"rt" => {
                let index: i32 = text(tokens[1]).parse().unwrap();
                let setting = Setting::from_index(index);
                let back = Setting::from_td_api_id(setting.object_id());
                let _ = writeln!(out, "rt={} type2={}", index, back.value());
            }
            b"null" => {
                let _ = writeln!(
                    out,
                    "null code=400 msg=UserPrivacySetting must be non-empty"
                );
            }
            other => {
                eprintln!("unknown command {}", String::from_utf8_lossy(other));
                std::process::exit(2);
            }
        }
    }
}