// Oracle for `td/telegram/UserPrivacySetting.cpp` (14-value Type + Size,
// four switch tables), driven by a script:
//
//   user_privacy_setting_probe <script.txt>
//   user_privacy_setting_probe --check <case>   one fixed case per process:
//     td_forged    get_user_privacy_setting on a UserPrivacySetting pointer
//                  that really holds userPrivacySettingRules -> default arm
//     wire_forged  UserPrivacySetting(const PrivacyKey &) on a reference that
//                  really holds inputPrivacyKeyStatusTimestamp -> default arm
//
// Commands:
//   td <0..13>    td_api class of that index -> get_user_privacy_setting ->
//                 get_input_privacy_key; prints type, td_api id, input id
//   wire <0..13>  telegram_api privacyKey subclass of that index -> Type
//   rt <0..13>    Type -> get_user_privacy_setting_object -> back through
//                 get_user_privacy_setting
//   null          get_user_privacy_setting(nullptr) -> Status code + message
//
// Class order (docs/facts.md F304): statusTimestamp, chatInvite, phoneCall,
// phoneP2P, forwards, profilePhoto, phoneNumber, addedByPhone, voiceMessages,
// about, birthday, starGiftsAutoSave, noPaidMessages, savedMusic.
//
// Build from the repo root against a configured C:/projects/td/.td-build:
//   g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -I . -I td/generate/auto -I tdutils
//   -I tdactor -I tdnet -I C:/projects/td/.td-build/tdutils tools/fixtures/user_privacy_setting_probe.cpp
//   -Wl,--start-group C:/projects/td/.td-build/libtdcore.a C:/projects/td/.td-build/libtdapi.a
//   C:/projects/td/.td-build/libtdmtproto.a C:/projects/td/.td-build/tdnet/libtdnet.a
//   C:/projects/td/.td-build/tdtl/libtdtl.a C:/projects/td/.td-build/tde2e/libtde2e.a
//   C:/projects/td/.td-build/tdutils/libtdutils.a C:/projects/td/.td-build/tdactor/libtdactor.a
//   -Wl,--end-group -lssl -lcrypto -lz -lws2_32 -lpsapi -lcrypt32 -lsecur32
//   -lmswsock -liphlpapi -ldnsapi -o C:/projects/td/.td-probe/user_privacy_setting_probe.exe

#include "td/telegram/UserPrivacySetting.h"

#include "td/telegram/td_api.h"
#include "td/telegram/telegram_api.h"

#include "td/utils/Slice.h"
#include "td/utils/Status.h"
#include "td/utils/misc.h"

#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <string>
#include <vector>

using td::Slice;

namespace {

using td::UserPrivacySetting;

std::string read_all(const char *path) {
  std::ifstream in(path, std::ios::binary);
  if (!in) {
    std::fprintf(stderr, "cannot open %s\n", path);
    std::exit(2);
  }
  return std::string((std::istreambuf_iterator<char>(in)), std::istreambuf_iterator<char>());
}

std::vector<Slice> split_tokens(Slice line) {
  std::vector<Slice> tokens;
  while (!line.empty()) {
    while (!line.empty() && line[0] == ' ') {
      line.remove_prefix(1);
    }
    if (line.empty()) {
      break;
    }
    size_t i = 0;
    while (i < line.size() && line[i] != ' ') {
      i++;
    }
    tokens.push_back(line.substr(0, i));
    line.remove_prefix(i);
  }
  return tokens;
}

Slice trim_line(Slice line) {
  while (!line.empty() && (line.back() == '\r' || line.back() == ' ' || line.back() == '\t')) {
    line.remove_suffix(1);
  }
  while (!line.empty() && (line[0] == ' ' || line[0] == '\t')) {
    line.remove_prefix(1);
  }
  return line;
}

td::td_api::object_ptr<td::td_api::UserPrivacySetting> make_td_api_setting(td::int32 index) {
  using namespace td::td_api;
  switch (index) {
    case 0:
      return make_object<userPrivacySettingShowStatus>();
    case 1:
      return make_object<userPrivacySettingAllowChatInvites>();
    case 2:
      return make_object<userPrivacySettingAllowCalls>();
    case 3:
      return make_object<userPrivacySettingAllowPeerToPeerCalls>();
    case 4:
      return make_object<userPrivacySettingShowLinkInForwardedMessages>();
    case 5:
      return make_object<userPrivacySettingShowProfilePhoto>();
    case 6:
      return make_object<userPrivacySettingShowPhoneNumber>();
    case 7:
      return make_object<userPrivacySettingAllowFindingByPhoneNumber>();
    case 8:
      return make_object<userPrivacySettingAllowPrivateVoiceAndVideoNoteMessages>();
    case 9:
      return make_object<userPrivacySettingShowBio>();
    case 10:
      return make_object<userPrivacySettingShowBirthdate>();
    case 11:
      return make_object<userPrivacySettingAutosaveGifts>();
    case 12:
      return make_object<userPrivacySettingAllowUnpaidMessages>();
    case 13:
      return make_object<userPrivacySettingShowProfileAudio>();
    default:
      std::fprintf(stderr, "bad td_api setting index\n");
      std::exit(2);
  }
}

td::telegram_api::object_ptr<td::telegram_api::PrivacyKey> make_wire_key(td::int32 index) {
  using namespace td::telegram_api;
  switch (index) {
    case 0:
      return td::make_tl_object<privacyKeyStatusTimestamp>();
    case 1:
      return td::make_tl_object<privacyKeyChatInvite>();
    case 2:
      return td::make_tl_object<privacyKeyPhoneCall>();
    case 3:
      return td::make_tl_object<privacyKeyPhoneP2P>();
    case 4:
      return td::make_tl_object<privacyKeyForwards>();
    case 5:
      return td::make_tl_object<privacyKeyProfilePhoto>();
    case 6:
      return td::make_tl_object<privacyKeyPhoneNumber>();
    case 7:
      return td::make_tl_object<privacyKeyAddedByPhone>();
    case 8:
      return td::make_tl_object<privacyKeyVoiceMessages>();
    case 9:
      return td::make_tl_object<privacyKeyAbout>();
    case 10:
      return td::make_tl_object<privacyKeyBirthday>();
    case 11:
      return td::make_tl_object<privacyKeyStarGiftsAutoSave>();
    case 12:
      return td::make_tl_object<privacyKeyNoPaidMessages>();
    case 13:
      return td::make_tl_object<privacyKeySavedMusic>();
    default:
      std::fprintf(stderr, "bad wire key index\n");
      std::exit(2);
  }
}

}  // namespace

int main(int argc, char **argv) {
  std::setvbuf(stdout, nullptr, _IONBF, 0);
  if (argc == 3 && std::strcmp(argv[1], "--check") == 0) {
    Slice check_case(argv[2]);
    std::printf("before\n");
    std::fflush(stdout);
    if (check_case == "td_forged") {
      // Hold a `userPrivacySettingRules` in a `UserPrivacySetting` pointer: the
      // td_api -> Type constructor falls into its default `UNREACHABLE()` arm.
      auto rules = td::td_api::make_object<td::td_api::userPrivacySettingRules>();
      td::td_api::object_ptr<td::td_api::UserPrivacySetting> forged(
          reinterpret_cast<td::td_api::UserPrivacySetting *>(rules.release()));
      auto result = UserPrivacySetting::get_user_privacy_setting(std::move(forged));
      std::printf("after=%d\n", static_cast<int>(result.ok().type()));
    } else if (check_case == "wire_forged") {
      // A `PrivacyKey` reference that really holds an `inputPrivacyKeyStatusTimestamp`:
      // the wire -> Type constructor falls into its default `UNREACHABLE()` arm.
      auto input = td::make_tl_object<td::telegram_api::inputPrivacyKeyStatusTimestamp>();
      const auto &key = *reinterpret_cast<const td::telegram_api::PrivacyKey *>(input.get());
      UserPrivacySetting setting(key);
      std::printf("after=%d\n", static_cast<int>(setting.type()));
    } else {
      std::fprintf(stderr, "unknown check case\n");
      return 2;
    }
    std::fflush(stdout);
    return 0;
  }
  if (argc != 2) {
    std::fprintf(stderr, "usage: user_privacy_setting_probe <script.txt>\n");
    return 2;
  }

  auto script = read_all(argv[1]);
  for (auto raw_line : td::full_split(Slice(script), '\n')) {
    auto line = trim_line(raw_line);
    if (line.empty() || line[0] == '#') {
      continue;
    }
    auto tokens = split_tokens(line);
    auto command = tokens[0];
    if (command == "td") {
      auto index = td::to_integer<td::int32>(tokens[1]);
      auto object = make_td_api_setting(index);
      auto object_id = object->get_id();
      auto setting = UserPrivacySetting::get_user_privacy_setting(std::move(object)).move_as_ok();
      auto input = setting.get_input_privacy_key();
      std::printf("td=%d type=%d objid=%d wireid=%d\n", static_cast<int>(index),
                  static_cast<int>(setting.type()), object_id, input->get_id());
    } else if (command == "wire") {
      auto index = td::to_integer<td::int32>(tokens[1]);
      auto key = make_wire_key(index);
      UserPrivacySetting setting(*key);
      std::printf("wire=%d type=%d\n", static_cast<int>(index), static_cast<int>(setting.type()));
    } else if (command == "rt") {
      auto index = td::to_integer<td::int32>(tokens[1]);
      auto key = make_wire_key(index);
      UserPrivacySetting setting(*key);
      auto object = setting.get_user_privacy_setting_object();
      auto again = UserPrivacySetting::get_user_privacy_setting(std::move(object)).move_as_ok();
      std::printf("rt=%d type2=%d\n", static_cast<int>(index), static_cast<int>(again.type()));
    } else if (command == "null") {
      auto result = UserPrivacySetting::get_user_privacy_setting(
          td::td_api::object_ptr<td::td_api::UserPrivacySetting>());
      auto status = result.move_as_error();
      std::printf("null code=%d msg=%s\n", status.code(), status.message().str().c_str());
    } else {
      std::fprintf(stderr, "unknown command %s\n", command.str().c_str());
      return 2;
    }
  }
  return 0;
}