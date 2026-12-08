// Oracle for `td::StarGiftSettings` (`td/telegram/StarGiftSettings.h:18-65`) and
// its `store`/`parse` templates (`td/telegram/StarGiftSettings.hpp:15-40`),
// which nest `td::DisallowedGiftsSettings`
// (`td/telegram/DisallowedGiftsSettings.hpp:14-40`).
//
// Wire: a `uint32` flag word with two bits —
//   bit0 `display_gifts_button_` (a real stored member),
//   bit1 `has_default_disallowed_gifts = disallowed_gifts_.is_default()`
//        (**derived** on every store: true iff all five disallow bits are false);
// then, only when bit1 is clear, the nested `DisallowedGiftsSettings` wire,
// which is itself a five-bit `uint32` flag word (unlimited, limited, unique,
// premium, gifts from channels).
//
// `parse` refuses nonzero unknown bits in both words but keeps reading; the
// outer check happens before the nested word is read. Nothing CHECKs; no `Td`,
// no actor. Fields are private: `-fno-access-control` required.
//
// Commands (blank lines and '#' comments skipped):
//   st <display 0|1> <unlimited> <limited> <unique> <premium> <channels>
//   p <wire-hex>
//
// Output (one line per command):
//   st len=<n> bytes=<hex>
//   p ok=<0|1> errpos=<n> left=<n> display=<0|1> d0=<0|1> d1=<0|1> d2=<0|1> d3=<0|1> d4=<0|1> restore=<hex>
//
// Build from the repo root against a configured C:/projects/td/.td-build:
//   g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -fno-access-control -I . -I td/generate/auto
//   -I tdutils -I tdactor -I tdnet -I C:/projects/td/.td-build/tdutils tools/fixtures/star_gift_settings_probe.cpp
//   -Wl,--start-group C:/projects/td/.td-build/libtdcore.a C:/projects/td/.td-build/libtdapi.a
//   C:/projects/td/.td-build/libtdmtproto.a C:/projects/td/.td-build/tdnet/libtdnet.a
//   C:/projects/td/.td-build/tdtl/libtdtl.a C:/projects/td/.td-build/tde2e/libtde2e.a
//   C:/projects/td/.td-build/tddb/libtddb.a C:/projects/td/.td-build/sqlite/libtdsqlite.a
//   C:/projects/td/.td-build/tdutils/libtdutils.a C:/projects/td/.td-build/tdactor/libtdactor.a
//   -Wl,--end-group -lssl -lcrypto -lz -lws2_32 -lpsapi -lcrypt32 -lsecur32
//   -lmswsock -liphlpapi -ldnsapi -o C:/projects/td/.td-probe/star_gift_settings_probe.exe

#include "td/telegram/DisallowedGiftsSettings.h"
#include "td/telegram/DisallowedGiftsSettings.hpp"
#include "td/telegram/StarGiftSettings.h"
#include "td/telegram/StarGiftSettings.hpp"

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

td::StarGiftSettings build_settings(const vector<Slice> &tokens) {
  if (tokens.size() != 7) {
    std::fprintf(stderr, "st wants 6 arguments\n");
    std::exit(2);
  }
  td::StarGiftSettings settings;
  settings.display_gifts_button_ = tokens[1] == "1";
  settings.disallowed_gifts_.disallow_unlimited_stargifts_ = tokens[2] == "1";
  settings.disallowed_gifts_.disallow_limited_stargifts_ = tokens[3] == "1";
  settings.disallowed_gifts_.disallow_unique_stargifts_ = tokens[4] == "1";
  settings.disallowed_gifts_.disallow_premium_gifts_ = tokens[5] == "1";
  settings.disallowed_gifts_.disallow_gifts_from_channels_ = tokens[6] == "1";
  return settings;
}

int flag(bool value) {
  return value ? 1 : 0;
}

}  // namespace

int main(int argc, char **argv) {
  std::setvbuf(stdout, nullptr, _IONBF, 0);
  if (argc != 2) {
    std::fprintf(stderr, "usage: star_gift_settings_probe <script.txt>\n");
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
      auto bytes = td::serialize(build_settings(tokens));
      std::printf("st len=%zu bytes=%s\n", bytes.size(), hex_bytes(bytes).c_str());
    } else if (command == "p") {
      if (tokens.size() != 2) {
        std::fprintf(stderr, "p wants a wire\n");
        return 2;
      }
      auto raw = decode_hex(tokens[1]);
      td::TlParser parser{Slice(raw)};
      td::StarGiftSettings settings;
      td::parse(settings, parser);
      parser.fetch_end();
      long long error_pos = parser.get_error() == nullptr ? -1 : static_cast<long long>(parser.get_error_pos());
      auto restore = td::serialize(settings);
      auto &disallowed = settings.disallowed_gifts_;
      std::printf(
          "p ok=%d errpos=%lld left=%zu display=%d d0=%d d1=%d d2=%d d3=%d d4=%d restore=%s\n",
          static_cast<int>(parser.get_error() == nullptr), error_pos, parser.get_left_len(),
          flag(settings.display_gifts_button_), flag(disallowed.disallow_unlimited_stargifts_),
          flag(disallowed.disallow_limited_stargifts_), flag(disallowed.disallow_unique_stargifts_),
          flag(disallowed.disallow_premium_gifts_), flag(disallowed.disallow_gifts_from_channels_),
          hex_bytes(restore).c_str());
    } else {
      std::fprintf(stderr, "bad command\n");
      return 2;
    }
  }
  return 0;
}