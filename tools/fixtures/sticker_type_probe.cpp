// Oracle for `td/telegram/StickerType.{h,cpp}`, driven by a script.
// No Td, no actor, no clock -- the whole file is one if-chain and three
// switches over `enum class StickerType : int32 { Regular, Mask, CustomEmoji }`
// (MAX_STICKER_TYPE = 3).
//
//   sticker_type_probe <script.txt>
//   sticker_type_probe --check <case>   one fixed case per process:
//     obj_oor      get_sticker_type_object(3)                      UNREACHABLE
//     print_oor    operator<<(3)                                   UNREACHABLE
//     api_forged   get_sticker_type(object_ptr that holds a
//                  td_api::stickerFormatWebp)                      UNREACHABLE
//
// Commands:
//   pair <mask 0|1> <custom 0|1>   get_sticker_type(bool, bool)
//   api <0|1|2|null>               get_sticker_type(object_ptr): the three
//                                  td_api classes or nullptr
//   obj <0..2>                     get_sticker_type_object: type + td_api id
//   print <0..2>                   operator<<
//   rt <0..2>                      get_sticker_type(get_sticker_type_object(t))
//
// Measured behaviour this probe encodes:
//   * `get_sticker_type(is_mask, is_custom_emoji)` tests is_custom_emoji first,
//     so (1, 1) is CustomEmoji and a mask flag is ignored;
//   * the td_api overload's nullptr arm is Regular, and its three arms are
//     stickerTypeRegular/Mask/CustomEmoji::ID;
//   * an out-of-range StickerType hits `UNREACHABLE` in
//     get_sticker_type_object and in operator<<, while a forged td_api object
//     (a stickerFormatWebp vtable behind an object_ptr<StickerType>, so
//     get_id() returns -2123043040) hits the td_api overload's `default:`.
//
// Build from the repo root against a configured C:/projects/td/.td-build:
//   g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -I . -I td/generate/auto -I tdutils
//   -I tdactor -I tdnet -I C:/projects/td/.td-build/tdutils tools/fixtures/sticker_type_probe.cpp
//   -Wl,--start-group C:/projects/td/.td-build/libtdcore.a C:/projects/td/.td-build/libtdapi.a
//   C:/projects/td/.td-build/libtdmtproto.a C:/projects/td/.td-build/tdnet/libtdnet.a
//   C:/projects/td/.td-build/tdtl/libtdtl.a C:/projects/td/.td-build/tde2e/libtde2e.a
//   C:/projects/td/.td-build/tdutils/libtdutils.a C:/projects/td/.td-build/tdactor/libtdactor.a
//   -Wl,--end-group -lssl -lcrypto -lz -lws2_32 -lpsapi -lcrypt32 -lsecur32
//   -lmswsock -liphlpapi -ldnsapi -o C:/projects/td/.td-probe/sticker_type_probe.exe

#include "td/telegram/StickerType.h"
#include "td/telegram/td_api.h"

#include "td/utils/Slice.h"
#include "td/utils/StringBuilder.h"
#include "td/utils/misc.h"

#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <string>
#include <vector>

using td::Slice;

namespace {

using Type = td::StickerType;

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

Type parse_type(Slice token) {
  return static_cast<Type>(td::to_integer<td::int32>(token));
}

std::string render_type(Type sticker_type) {
  td::StringBuilder sb;
  sb << sticker_type;
  return sb.as_cslice().str();
}

td::td_api::object_ptr<td::td_api::StickerType> make_type_object(Slice token) {
  using namespace td::td_api;
  if (token == "0") {
    return make_object<stickerTypeRegular>();
  }
  if (token == "1") {
    return make_object<stickerTypeMask>();
  }
  if (token == "2") {
    return make_object<stickerTypeCustomEmoji>();
  }
  if (token == "null") {
    return object_ptr<StickerType>();
  }
  std::fprintf(stderr, "bad api token\n");
  std::exit(2);
}

}  // namespace

int main(int argc, char **argv) {
  std::setvbuf(stdout, nullptr, _IONBF, 0);
  if (argc == 3 && std::strcmp(argv[1], "--check") == 0) {
    Slice check_case(argv[2]);
    std::printf("before\n");
    std::fflush(stdout);
    if (check_case == "obj_oor") {
      std::printf("after=%d\n", td::get_sticker_type_object(static_cast<Type>(3))->get_id());
    } else if (check_case == "print_oor") {
      std::printf("after=%s\n", render_type(static_cast<Type>(3)).c_str());
    } else if (check_case == "api_forged") {
      // An object_ptr<StickerType> whose vtable is `stickerFormatWebp`:
      // get_id() is a generated id no arm of get_sticker_type knows.
      auto webp = td::td_api::make_object<td::td_api::stickerFormatWebp>();
      td::td_api::object_ptr<td::td_api::StickerType> forged(
          reinterpret_cast<td::td_api::StickerType *>(webp.release()));
      std::printf("after=%d\n", static_cast<int>(td::get_sticker_type(forged)));
    } else {
      std::fprintf(stderr, "unknown check case\n");
      return 2;
    }
    std::fflush(stdout);
    return 0;
  }
  if (argc != 2) {
    std::fprintf(stderr, "usage: sticker_type_probe <script.txt>\n");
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
    if (command == "pair") {
      bool is_mask = tokens[1] == "1";
      bool is_custom_emoji = tokens[2] == "1";
      auto type = td::get_sticker_type(is_mask, is_custom_emoji);
      std::printf("pair mask=%d custom=%d type=%d\n", static_cast<int>(is_mask),
                  static_cast<int>(is_custom_emoji), static_cast<int>(type));
    } else if (command == "api") {
      auto object = make_type_object(tokens[1]);
      std::printf("api type=%d\n", static_cast<int>(td::get_sticker_type(object)));
    } else if (command == "obj") {
      auto type = parse_type(tokens[1]);
      std::printf("obj type=%d id=%d\n", static_cast<int>(type), td::get_sticker_type_object(type)->get_id());
    } else if (command == "print") {
      auto type = parse_type(tokens[1]);
      std::printf("print=%s\n", render_type(type).c_str());
    } else if (command == "rt") {
      auto type = parse_type(tokens[1]);
      auto back = td::get_sticker_type(td::get_sticker_type_object(type));
      std::printf("rt type=%d back=%d\n", static_cast<int>(type), static_cast<int>(back));
    } else {
      std::fprintf(stderr, "bad command\n");
      return 2;
    }
  }
  std::fflush(stdout);
  return 0;
}