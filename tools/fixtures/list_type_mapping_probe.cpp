// Oracle for `td/telegram/ReactionListType.{h,cpp}`,
// `td/telegram/StickerListType.{h,cpp}` and `td/telegram/EmojiGroupType.{h,cpp}`,
// driven by a script:
//
//   list_type_mapping_probe <script.txt>
//   list_type_mapping_probe --check <case>   one fixed case per process:
//     rkey_oor   get_reaction_list_type_database_key(3)   UNREACHABLE
//     rprint_oor operator<<(ReactionListType(3))          UNREACHABLE
//     skey_oor   get_sticker_list_type_database_key(4)    UNREACHABLE
//     sprint_oor operator<<(StickerListType(4))           UNREACHABLE
//     eprint_oor operator<<(EmojiGroupType(4))            UNREACHABLE
//
// Commands: `max` / `rkey <0..2>` / `ekey <0..3>` / `rprint <0..2>` /
// `sprint <0..3>` / `eprint <0..3>` / `ecat <td_api name>` / `ecatnull`.
//
// Build:
//
//   g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -I . -I td/generate/auto -I tdutils
//   -I tdactor -I tdnet -I C:/projects/td/.td-build/tdutils tools/fixtures/list_type_mapping_probe.cpp
//   -Wl,--start-group C:/projects/td/.td-build/libtdcore.a C:/projects/td/.td-build/libtdapi.a
//   C:/projects/td/.td-build/libtdmtproto.a C:/projects/td/.td-build/tdnet/libtdnet.a
//   C:/projects/td/.td-build/tdtl/libtdtl.a C:/projects/td/.td-build/tde2e/libtde2e.a
//   C:/projects/td/.td-build/tddb/libtddb.a C:/projects/td/.td-build/tdutils/libtdutils.a
//   C:/projects/td/.td-build/tdactor/libtdactor.a C:/projects/td/.td-build/sqlite/libtdsqlite.a
//   -Wl,--end-group -lssl -lcrypto -lz -lws2_32 -lpsapi -lcrypt32 -lsecur32
//   -lmswsock -liphlpapi -ldnsapi -o C:/projects/td/.td-probe/list_type_mapping_probe.exe
//
// Facts this probe encodes (docs/facts.md F386): the three `MAX_*` constants are
// array lengths (`StickersManager.h:1208-1215`), not the largest enumerator;
// `EmojiGroupType::ProfilePhoto` prints as "ChatPhoto"; a null category is
// `Default`, and every `default` arm is UNREACHABLE.

#include "td/telegram/EmojiGroupType.h"
#include "td/telegram/ReactionListType.h"
#include "td/telegram/StickerListType.h"
#include "td/telegram/td_api.h"

#include "td/utils/Slice.h"
#include "td/utils/StringBuilder.h"
#include "td/utils/misc.h"

#include <cstdio>
#include <cstring>
#include <fstream>
#include <string>
#include <vector>

using td::Slice;

namespace {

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

td::int32 parse_int(Slice token) {
  return td::to_integer<td::int32>(token);
}

template <class Enum>
std::string render(Enum value) {
  td::StringBuilder sb;
  sb << value;
  return sb.as_cslice().str();
}

std::string render_emoji_group(td::EmojiGroupType value) {
  return render(value);
}

td::td_api::object_ptr<td::td_api::EmojiCategoryType> make_category(Slice name) {
  using namespace td::td_api;
  if (name == "default") return make_object<emojiCategoryTypeDefault>();
  if (name == "status") return make_object<emojiCategoryTypeEmojiStatus>();
  if (name == "chatphoto") return make_object<emojiCategoryTypeChatPhoto>();
  if (name == "regular") return make_object<emojiCategoryTypeRegularStickers>();
  std::fprintf(stderr, "bad emoji category name\n");
  std::exit(2);
}

}  // namespace

int main(int argc, char **argv) {
  std::setvbuf(stdout, nullptr, _IONBF, 0);
  if (argc == 3 && std::strcmp(argv[1], "--check") == 0) {
    Slice check_case(argv[2]);
    std::printf("before\n");
    std::fflush(stdout);
    if (check_case == "rkey_oor") {
      std::printf("after=%s\n", td::get_reaction_list_type_database_key(static_cast<td::ReactionListType>(3)).c_str());
    } else if (check_case == "rprint_oor") {
      std::printf("after=%s\n", render(static_cast<td::ReactionListType>(3)).c_str());
    } else if (check_case == "skey_oor") {
      std::printf("after=%s\n", td::get_sticker_list_type_database_key(static_cast<td::StickerListType>(4)).c_str());
    } else if (check_case == "sprint_oor") {
      std::printf("after=%s\n", render(static_cast<td::StickerListType>(4)).c_str());
    } else if (check_case == "eprint_oor") {
      std::printf("after=%s\n", render_emoji_group(static_cast<td::EmojiGroupType>(4)).c_str());
    } else {
      std::fprintf(stderr, "unknown check case\n");
      return 2;
    }
    std::fflush(stdout);
    return 0;
  }
  if (argc != 2) {
    std::fprintf(stderr, "usage: list_type_mapping_probe <script.txt>\n");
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
    if (command == "max") {
      std::printf("max reaction=%d sticker=%d emoji_group=%d\n", td::MAX_REACTION_LIST_TYPE,
                  td::MAX_STICKER_LIST_TYPE, td::MAX_EMOJI_GROUP_TYPE);
    } else if (command == "rkey") {
      auto value = static_cast<td::ReactionListType>(parse_int(tokens[1]));
      std::printf("rkey=%d key=%s\n", static_cast<int>(value),
                  td::get_reaction_list_type_database_key(value).c_str());
    } else if (command == "ekey") {
      auto value = static_cast<td::StickerListType>(parse_int(tokens[1]));
      std::printf("ekey=%d key=%s\n", static_cast<int>(value),
                  td::get_sticker_list_type_database_key(value).c_str());
    } else if (command == "rprint") {
      auto value = static_cast<td::ReactionListType>(parse_int(tokens[1]));
      std::printf("rprint=%d print=%s\n", static_cast<int>(value), render(value).c_str());
    } else if (command == "sprint") {
      auto value = static_cast<td::StickerListType>(parse_int(tokens[1]));
      std::printf("sprint=%d print=%s\n", static_cast<int>(value), render(value).c_str());
    } else if (command == "eprint") {
      auto value = static_cast<td::EmojiGroupType>(parse_int(tokens[1]));
      std::printf("eprint=%d print=%s\n", static_cast<int>(value), render_emoji_group(value).c_str());
    } else if (command == "ecat") {
      auto object = make_category(tokens[1]);
      auto value = td::get_emoji_group_type(object);
      std::printf("ecat=%.*s id=%d enum=%d print=%s\n", static_cast<int>(tokens[1].size()), tokens[1].begin(),
                  object->get_id(), static_cast<int>(value), render_emoji_group(value).c_str());
    } else if (command == "ecatnull") {
      td::td_api::object_ptr<td::td_api::EmojiCategoryType> object;
      auto value = td::get_emoji_group_type(object);
      std::printf("ecatnull=enum=%d print=%s\n", static_cast<int>(value), render_emoji_group(value).c_str());
    } else {
      std::fprintf(stderr, "unknown command %s\n", command.str().c_str());
      return 2;
    }
  }
  return 0;
}