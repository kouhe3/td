// Oracle for `td/telegram/StickerFormat.{h,cpp}`, driven by a script.
// No Td, no actor, no clock -- the whole header is nine switch/if chains over
// `enum class StickerFormat : int32 { Unknown, Webp, Tgs, Webm }`.
//
//   sticker_format_probe <script.txt>
//   sticker_format_probe --check <case>   one fixed case per process:
//     obj_oor         get_sticker_format_object(4)                  UNREACHABLE
//     mime_oor        get_sticker_format_mime_type(4)               UNREACHABLE
//     ext_oor         get_sticker_format_extension(4)               UNREACHABLE
//     photo_oor       get_sticker_format_photo_format(4)            UNREACHABLE
//     anim_oor        is_sticker_format_animated(4)                 UNREACHABLE
//     vec_oor         is_sticker_format_vector(4)                   UNREACHABLE
//     size_oor        get_max_sticker_file_size(4, Regular, false)  UNREACHABLE
//     print_oor       operator<<(4)                                 UNREACHABLE
//     fromapi_forged  get_sticker_format(object_ptr that holds a
//                     td_api::stickerTypeMask)                      UNREACHABLE
//
// Commands:
//   fmt <0..3>        one row: objid (td_api get_id), mime, dotted extension +
//                     its length, PhotoFormat, animated, vector, operator<<
//   mimehex <hex>     get_sticker_format_by_mime_type(raw Slice bytes), `-` empty
//   exthex <hex>      get_sticker_format_by_extension(raw Slice bytes), `-` empty
//   fromapi <0..2|null>  get_sticker_format over stickerFormatWebp/Tgs/Webm/null
//   size <0..3> <0..2> <0|1>   get_max_sticker_file_size
//   rt <0..3>         by_extension(extension(f)) -- the dot quirk
//
// Measured behaviour this probe encodes (docs/facts.md F302/F303):
//   * `get_sticker_format_extension` returns `.webp`/`.tgs`/`.webm` WITH a
//     leading dot while `get_sticker_format_by_extension` accepts only the
//     dot-less `webp`/`tgs`/`webm`, so the round trip is `Unknown` for all four;
//   * `get_sticker_format_object(Unknown)` is `stickerFormatWebp` (after a
//     LOG(ERROR)), not nullptr, and Unknown's mime and PhotoFormat also fold
//     onto Webp -- so `objid` 0 and 1 coincide and the `size` table's Unknown
//     column equals its Webp column.
//
// Build from the repo root against a configured C:/projects/td/.td-build:
//   g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -I . -I td/generate/auto -I tdutils
//   -I tdactor -I tdnet -I C:/projects/td/.td-build/tdutils tools/fixtures/sticker_format_probe.cpp
//   -Wl,--start-group C:/projects/td/.td-build/libtdcore.a C:/projects/td/.td-build/libtdapi.a
//   C:/projects/td/.td-build/libtdmtproto.a C:/projects/td/.td-build/tdnet/libtdnet.a
//   C:/projects/td/.td-build/tdtl/libtdtl.a C:/projects/td/.td-build/tde2e/libtde2e.a
//   C:/projects/td/.td-build/tdutils/libtdutils.a C:/projects/td/.td-build/tdactor/libtdactor.a
//   -Wl,--end-group -lssl -lcrypto -lz -lws2_32 -lpsapi -lcrypt32 -lsecur32
//   -lmswsock -liphlpapi -ldnsapi -o C:/projects/td/.td-probe/sticker_format_probe.exe

#include "td/telegram/PhotoFormat.h"
#include "td/telegram/StickerFormat.h"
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

using Format = td::StickerFormat;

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

Format parse_format(Slice token) {
  return static_cast<Format>(td::to_integer<td::int32>(token));
}

std::string render_format(Format format) {
  td::StringBuilder sb;
  sb << format;
  return sb.as_cslice().str();
}

// `-` is the empty Slice; anything else must be an even number of hex digits.
bool parse_hex(Slice token, std::string &out) {
  out.clear();
  if (token == "-") {
    return true;
  }
  if (token.size() % 2 != 0) {
    return false;
  }
  for (size_t i = 0; i < token.size(); i += 2) {
    auto nibble = [](char c) -> int {
      if (c >= '0' && c <= '9') {
        return c - '0';
      }
      if (c >= 'a' && c <= 'f') {
        return c - 'a' + 10;
      }
      return -1;
    };
    int hi = nibble(token[i]);
    int lo = nibble(token[i + 1]);
    if (hi < 0 || lo < 0) {
      return false;
    }
    out.push_back(static_cast<char>((hi << 4) | lo));
  }
  return true;
}

td::td_api::object_ptr<td::td_api::StickerFormat> make_format_object(Slice token) {
  using namespace td::td_api;
  if (token == "0") {
    return make_object<stickerFormatWebp>();
  }
  if (token == "1") {
    return make_object<stickerFormatTgs>();
  }
  if (token == "2") {
    return make_object<stickerFormatWebm>();
  }
  if (token == "null") {
    return object_ptr<StickerFormat>();
  }
  std::fprintf(stderr, "bad fromapi token\n");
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
      std::printf("after=%d\n", td::get_sticker_format_object(static_cast<Format>(4))->get_id());
    } else if (check_case == "mime_oor") {
      std::printf("after=%s\n", td::get_sticker_format_mime_type(static_cast<Format>(4)).c_str());
    } else if (check_case == "ext_oor") {
      std::printf("after=%.*s\n", static_cast<int>(td::get_sticker_format_extension(static_cast<Format>(4)).size()),
                  td::get_sticker_format_extension(static_cast<Format>(4)).begin());
    } else if (check_case == "photo_oor") {
      std::printf("after=%d\n", static_cast<int>(td::get_sticker_format_photo_format(static_cast<Format>(4))));
    } else if (check_case == "anim_oor") {
      std::printf("after=%d\n", static_cast<int>(td::is_sticker_format_animated(static_cast<Format>(4))));
    } else if (check_case == "vec_oor") {
      std::printf("after=%d\n", static_cast<int>(td::is_sticker_format_vector(static_cast<Format>(4))));
    } else if (check_case == "size_oor") {
      std::printf("after=%lld\n", static_cast<long long>(td::get_max_sticker_file_size(
                                      static_cast<Format>(4), td::StickerType::Regular, false)));
    } else if (check_case == "print_oor") {
      std::printf("after=%s\n", render_format(static_cast<Format>(4)).c_str());
    } else if (check_case == "fromapi_forged") {
      // An object_ptr<StickerFormat> whose vtable is `stickerTypeMask`: get_id()
      // is a generated id no arm of get_sticker_format knows.
      auto mask = td::td_api::make_object<td::td_api::stickerTypeMask>();
      td::td_api::object_ptr<td::td_api::StickerFormat> forged(
          reinterpret_cast<td::td_api::StickerFormat *>(mask.release()));
      std::printf("after=%d\n", static_cast<int>(td::get_sticker_format(forged)));
    } else {
      std::fprintf(stderr, "unknown check case\n");
      return 2;
    }
    std::fflush(stdout);
    return 0;
  }
  if (argc != 2) {
    std::fprintf(stderr, "usage: sticker_format_probe <script.txt>\n");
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
    if (command == "fmt") {
      auto format = parse_format(tokens[1]);
      auto extension = td::get_sticker_format_extension(format);
      std::printf("fmt=%d objid=%d mime=%s ext=%.*s extlen=%d photo=%d anim=%d vec=%d print=%s\n",
                  static_cast<int>(format), td::get_sticker_format_object(format)->get_id(),
                  td::get_sticker_format_mime_type(format).c_str(), static_cast<int>(extension.size()),
                  extension.begin(), static_cast<int>(extension.size()),
                  static_cast<int>(td::get_sticker_format_photo_format(format)),
                  static_cast<int>(td::is_sticker_format_animated(format)),
                  static_cast<int>(td::is_sticker_format_vector(format)), render_format(format).c_str());
    } else if (command == "mimehex") {
      std::string bytes;
      if (!parse_hex(tokens[1], bytes)) {
        std::fprintf(stderr, "bad hex\n");
        return 2;
      }
      std::printf("mimehex fmt=%d\n",
                  static_cast<int>(td::get_sticker_format_by_mime_type(Slice(bytes))));
    } else if (command == "exthex") {
      std::string bytes;
      if (!parse_hex(tokens[1], bytes)) {
        std::fprintf(stderr, "bad hex\n");
        return 2;
      }
      std::printf("exthex fmt=%d\n", static_cast<int>(td::get_sticker_format_by_extension(Slice(bytes))));
    } else if (command == "fromapi") {
      auto object = make_format_object(tokens[1]);
      std::printf("fromapi fmt=%d\n", static_cast<int>(td::get_sticker_format(object)));
    } else if (command == "size") {
      auto format = parse_format(tokens[1]);
      auto sticker_type = static_cast<td::StickerType>(td::to_integer<td::int32>(tokens[2]));
      bool for_thumbnail = tokens[3] == "1";
      std::printf("size fmt=%d st=%d th=%d bytes=%lld\n", static_cast<int>(format),
                  static_cast<int>(sticker_type), static_cast<int>(for_thumbnail),
                  static_cast<long long>(td::get_max_sticker_file_size(format, sticker_type, for_thumbnail)));
    } else if (command == "rt") {
      auto format = parse_format(tokens[1]);
      auto back = td::get_sticker_format_by_extension(td::get_sticker_format_extension(format));
      std::printf("rt fmt=%d back=%d\n", static_cast<int>(format), static_cast<int>(back));
    } else {
      std::fprintf(stderr, "unknown command %s\n", command.str().c_str());
      return 2;
    }
  }
  return 0;
}