// Oracle for `td::StarGiftAttributeBackdrop`
// (`td/telegram/StarGiftAttribute.h:68-101`), limited to its `store`/`parse`
// templates (`td/telegram/StarGiftAttribute.hpp:45-77`).
//
// Wire: a `uint32` flag word with one **derived** bit (`has_id = id_ != 0`;
// parse refuses a nonzero higher bit but keeps reading), then `name_` (TL
// string), the four colors `center_color_`/`edge_color_`/`pattern_color_`/
// `text_color_` (`int32` each, no validation on the wire), then the nested
// `StarGiftAttributeRarity` wire (version-dependent: before version 58 it is a
// bare `int32`), then `id_` (`int32`) only when the flag is set.
//
// `store` starts with `CHECK(is_valid())` where
// `is_valid() = rarity_.is_valid() && is_valid_color(all four)` and
// `is_valid_color(c) = 0 <= c <= 0xFFFFFF` (`misc.h:68`). The default object is
// therefore INVALID and storing it aborts — that is the abort pair. `parse`
// never validates, so `p` prints `valid=` and only restores valid objects.
//
// Fields are private: `-fno-access-control` required. No `Td`, no actor.
//
// Commands (blank lines and '#' comments skipped):
//   st <id> <name-hex|-> <center> <edge> <pattern> <text> <rarity-type> <rarity-permille>
//   p <version> <wire-hex>
//   --check store <id> <name-hex|-> <c1> <c2> <c3> <c4> <rtype> <rperm>
//
// Output (one line per command):
//   st len=<n> bytes=<hex>
//   p ok=<0|1> errpos=<n> left=<n> valid=<0|1> id=<n> name=<hex|-> c1=<n> c2=<n> c3=<n> c4=<n> rtype=<n> rperm=<n> restore=<hex|->
//
// Build from the repo root against a configured C:/projects/td/.td-build:
//   g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -fno-access-control -I . -I td/generate/auto
//   -I tdutils -I tdactor -I tdnet -I C:/projects/td/.td-build/tdutils tools/fixtures/star_gift_attribute_backdrop_probe.cpp
//   -Wl,--start-group C:/projects/td/.td-build/libtdcore.a C:/projects/td/.td-build/libtdapi.a
//   C:/projects/td/.td-build/libtdmtproto.a C:/projects/td/.td-build/tdnet/libtdnet.a
//   C:/projects/td/.td-build/tdtl/libtdtl.a C:/projects/td/.td-build/tde2e/libtde2e.a
//   C:/projects/td/.td-build/tddb/libtddb.a C:/projects/td/.td-build/sqlite/libtdsqlite.a
//   C:/projects/td/.td-build/tdutils/libtdutils.a C:/projects/td/.td-build/tdactor/libtdactor.a
//   -Wl,--end-group -lssl -lcrypto -lz -lws2_32 -lpsapi -lcrypt32 -lsecur32
//   -lmswsock -liphlpapi -ldnsapi -o C:/projects/td/.td-probe/star_gift_attribute_backdrop_probe.exe

#include "td/telegram/StarGiftAttribute.h"
#include "td/telegram/StarGiftAttribute.hpp"

#include "td/telegram/Version.h"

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

struct VersionedParser : td::TlParser {
  td::int32 parsed_version;

  VersionedParser(td::Slice slice, td::int32 version) : td::TlParser(slice), parsed_version(version) {
  }

  td::int32 version() const {
    return parsed_version;
  }
};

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

td::int32 parse_i32(Slice token) {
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

// st: <id> <name> <c1> <c2> <c3> <c4> <rtype> <rperm>, starting at `tokens[first]`.
td::StarGiftAttributeBackdrop build_backdrop(const vector<Slice> &tokens, size_t first) {
  if (tokens.size() != first + 8) {
    std::fprintf(stderr, "backdrop spec wants 8 arguments\n");
    std::exit(2);
  }
  td::StarGiftAttributeBackdrop backdrop;
  backdrop.id_ = parse_i32(tokens[first]);
  backdrop.name_ = decode_hex(tokens[first + 1]);
  backdrop.center_color_ = parse_i32(tokens[first + 2]);
  backdrop.edge_color_ = parse_i32(tokens[first + 3]);
  backdrop.pattern_color_ = parse_i32(tokens[first + 4]);
  backdrop.text_color_ = parse_i32(tokens[first + 5]);
  backdrop.rarity_.type_ = static_cast<td::StarGiftAttributeRarity::Type>(parse_i32(tokens[first + 6]));
  backdrop.rarity_.rarity_permille_ = parse_i32(tokens[first + 7]);
  return backdrop;
}

}  // namespace

int main(int argc, char **argv) {
  std::setvbuf(stdout, nullptr, _IONBF, 0);
  if (argc == 4 && std::strcmp(argv[1], "--check") == 0) {
    if (std::strcmp(argv[2], "store") != 0) {
      std::fprintf(stderr, "unknown check\n");
      return 2;
    }
    vector<Slice> tokens;
    Slice rest(argv[3]);
    tokens.push_back(rest.substr(0, 0));
    while (!rest.empty()) {
      size_t i = 0;
      while (i < rest.size() && rest[i] != ' ') {
        i++;
      }
      tokens.push_back(rest.substr(0, i));
      rest.remove_prefix(i);
      while (!rest.empty() && rest[0] == ' ') {
        rest.remove_prefix(1);
      }
    }
    auto bytes = td::serialize(build_backdrop(tokens, 1));
    std::printf("survived len=%zu\n", bytes.size());
    return 0;
  }
  if (argc != 2) {
    std::fprintf(stderr, "usage: star_gift_attribute_backdrop_probe <script.txt>\n");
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
      auto bytes = td::serialize(build_backdrop(tokens, 1));
      std::printf("st len=%zu bytes=%s\n", bytes.size(), hex_bytes(bytes).c_str());
    } else if (command == "p") {
      if (tokens.size() != 3) {
        std::fprintf(stderr, "p wants a version and a wire\n");
        return 2;
      }
      auto raw = decode_hex(tokens[2]);
      VersionedParser parser{Slice(raw), parse_i32(tokens[1])};
      td::StarGiftAttributeBackdrop backdrop;
      td::parse(backdrop, parser);
      parser.fetch_end();
      long long error_pos = parser.get_error() == nullptr ? -1 : static_cast<long long>(parser.get_error_pos());
      bool valid = backdrop.is_valid();
      string restore;
      if (valid) {
        restore = hex_bytes(td::serialize(backdrop));
      } else {
        restore = "-";
      }
      auto name_text = backdrop.name_.empty() ? string("-") : hex_bytes(backdrop.name_);
      std::printf(
          "p ok=%d errpos=%lld left=%zu valid=%d id=%d name=%s c1=%d c2=%d c3=%d c4=%d rtype=%d rperm=%d "
          "restore=%s\n",
          static_cast<int>(parser.get_error() == nullptr), error_pos, parser.get_left_len(), static_cast<int>(valid),
          backdrop.id_, name_text.c_str(), backdrop.center_color_, backdrop.edge_color_, backdrop.pattern_color_,
          backdrop.text_color_, static_cast<int>(backdrop.rarity_.type_), backdrop.rarity_.rarity_permille_,
          restore.c_str());
    } else {
      std::fprintf(stderr, "bad command\n");
      return 2;
    }
  }
  return 0;
}