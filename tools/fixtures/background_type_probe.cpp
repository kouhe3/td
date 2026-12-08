// Oracle for `td::BackgroundType` (`td/telegram/BackgroundType.hpp:14-94`)
// limited to its `store`/`parse` templates, driven by a script. No `Td`, no actor.
//
// Wire layout (`BackgroundType.hpp:14-94`, `BackgroundType.h:19-70`):
//   `uint32 flags` -- seven bits in `STORE_FLAG` order: is_blurred, is_moving,
//   has_fill (`top_color_ != 0 || bottom_color_ != 0`), has_intensity
//   (`intensity_ != 0`), is_gradient (`fill_.get_type() == Gradient`),
//   is_freeform_gradient (`get_type() == FreeformGradient`), has_theme_name
//   (non-empty). Then `type_` (`int32`, cast, never validated), the fill colors
//   (four `int32`s for a freeform fill, otherwise `top_color_` and, for a
//   gradient, `bottom_color_` + `rotation_angle_`), the optional `intensity_`
//   (`int32`) and the optional theme name (string).
//   `BackgroundFill::get_type()` checks `third_color_ != -1` first (freeform),
//   then `top_color_ == bottom_color_` (solid), else gradient. On `parse` the
//   solid branch copies `top_color_` into `bottom_color_`, so a solid fill
//   stays solid, and a gradient bit that disagrees with the colors disappears.
//   There is no CHECK anywhere.
//
// Commands:
//   st <type> <blurred> <moving> <intensity> <top> <bottom> <rotation> <third> <fourth> <theme-hex>
//   p <wire-hex>
//
// `<type>` is the raw `Type` enum value (Wallpaper=0, Pattern=1, Fill=2,
// ChatTheme=3). `third`/`fourth` default to -1 in the C++ object, so pass `-1`
// for the non-freeform shapes. `<theme-hex>` is `-` for an empty string.
//
// Output (one line per command):
//   st len=<n> bytes=<hex>
//   p ok=<0|1> errpos=<n> left=<n> restore=<hex>
//
// Build from the repo root against a configured C:/projects/td/.td-build:
//   g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -fno-access-control -I . -I td/generate/auto
//   -I tdutils -I tdactor -I tdnet -I C:/projects/td/.td-build/tdutils tools/fixtures/background_type_probe.cpp
//   -Wl,--start-group C:/projects/td/.td-build/libtdcore.a C:/projects/td/.td-build/libtdapi.a
//   C:/projects/td/.td-build/libtdmtproto.a C:/projects/td/.td-build/tdnet/libtdnet.a
//   C:/projects/td/.td-build/tdtl/libtdtl.a C:/projects/td/.td-build/tde2e/libtde2e.a
//   C:/projects/td/.td-build/tddb/libtddb.a C:/projects/td/.td-build/sqlite/libtdsqlite.a
//   C:/projects/td/.td-build/tdutils/libtdutils.a C:/projects/td/.td-build/tdactor/libtdactor.a
//   -Wl,--end-group -lssl -lcrypto -lz -lws2_32 -lpsapi -lcrypt32 -lsecur32
//   -lmswsock -liphlpapi -ldnsapi -o C:/projects/td/.td-probe/background_type_probe.exe

#include "td/telegram/BackgroundType.h"
#include "td/telegram/BackgroundType.hpp"

#include "td/utils/Slice.h"
#include "td/utils/common.h"
#include "td/utils/misc.h"
#include "td/utils/tl_helpers.h"
#include "td/utils/tl_parsers.h"

#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <string>
#include <vector>

namespace {

using td::Slice;
using td::string;
using td::vector;

string read_all(const char *path) {
  std::ifstream in(path, std::ios::binary);
  if (!in) {
    std::fprintf(stderr, "cannot open %s\n", path);
    std::exit(2);
  }
  return string(std::string((std::istreambuf_iterator<char>(in)), std::istreambuf_iterator<char>()));
}

vector<Slice> split_tokens(Slice line) {
  vector<Slice> tokens;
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

td::int64 parse_i64(Slice token) {
  std::string text = token.str();
  char *end = nullptr;
  long long value = std::strtoll(text.c_str(), &end, 10);
  if (end == text.c_str() || *end != '\0') {
    std::fprintf(stderr, "bad integer token\n");
    std::exit(2);
  }
  return static_cast<td::int64>(value);
}

td::int32 parse_int(Slice token) {
  return static_cast<td::int32>(parse_i64(token));
}

string hex_bytes(const string &bytes) {
  static const char *digits = "0123456789abcdef";
  string result;
  result.reserve(bytes.size() * 2);
  for (auto byte : bytes) {
    auto value = static_cast<unsigned char>(byte);
    result.push_back(digits[value >> 4]);
    result.push_back(digits[value & 15]);
  }
  return result;
}

string decode_hex(Slice token) {
  if (token == "-") {
    return string();
  }
  if (token.size() % 2 != 0) {
    std::fprintf(stderr, "odd-length hex token\n");
    std::exit(2);
  }
  string result;
  result.reserve(token.size() / 2);
  for (size_t i = 0; i < token.size(); i += 2) {
    auto digit = [](char c) -> int {
      if (c >= '0' && c <= '9') {
        return c - '0';
      }
      if (c >= 'a' && c <= 'f') {
        return c - 'a' + 10;
      }
      std::fprintf(stderr, "bad hex digit\n");
      std::exit(2);
    };
    result.push_back(static_cast<char>((digit(token[i]) << 4) | digit(token[i + 1])));
  }
  return result;
}

td::BackgroundType build(const vector<Slice> &tokens) {
  if (tokens.size() != 11) {
    std::fprintf(stderr, "st wants 10 arguments, got %zu\n", tokens.size() - 1);
    std::exit(2);
  }
  td::BackgroundType background;
  background.type_ = static_cast<td::BackgroundType::Type>(parse_int(tokens[1]));
  background.is_blurred_ = parse_int(tokens[2]) != 0;
  background.is_moving_ = parse_int(tokens[3]) != 0;
  background.intensity_ = parse_int(tokens[4]);
  background.fill_.top_color_ = parse_int(tokens[5]);
  background.fill_.bottom_color_ = parse_int(tokens[6]);
  background.fill_.rotation_angle_ = parse_int(tokens[7]);
  background.fill_.third_color_ = parse_int(tokens[8]);
  background.fill_.fourth_color_ = parse_int(tokens[9]);
  background.theme_name_ = decode_hex(tokens[10]);
  return background;
}

}  // namespace

int main(int argc, char **argv) {
  std::setvbuf(stdout, nullptr, _IONBF, 0);
  if (argc != 2) {
    std::fprintf(stderr, "usage: background_type_probe <script.txt>\n");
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
    if (command == "st") {
      auto background = build(tokens);
      auto bytes = td::serialize(background);
      std::printf("st len=%zu bytes=%s\n", bytes.size(), hex_bytes(bytes).c_str());
    } else if (command == "p") {
      auto raw = decode_hex(tokens[1]);
      td::TlParser parser{raw};
      td::BackgroundType background;
      td::parse(background, parser);
      parser.fetch_end();
      long long error_pos = parser.get_error() == nullptr ? -1 : static_cast<long long>(parser.get_error_pos());
      auto restore = td::serialize(background);
      std::printf("p ok=%d errpos=%lld left=%zu restore=%s\n", static_cast<int>(parser.get_error() == nullptr),
                  error_pos, parser.get_left_len(), hex_bytes(restore).c_str());
    } else {
      std::fprintf(stderr, "bad command\n");
      return 2;
    }
  }
  return 0;
}