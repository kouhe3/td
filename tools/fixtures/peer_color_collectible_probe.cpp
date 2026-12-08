// Oracle for `td::PeerColorCollectible` (`td/telegram/PeerColorCollectible.h:17-60`)
// and its `store`/`parse` templates (`td/telegram/PeerColorCollectible.hpp:18-61`).
//
// Wire: a `uint32` flag word with two bits, in this order —
//   bit0 `has_dark_accent_color = dark_accent_color_ != light_accent_color_`,
//   bit1 `has_dark_colors = dark_colors_ != light_colors_`
// (both derived: the store only compares), then the unconditional payload
// `unique_gift_id_` (int64), `gift_custom_emoji_id_` (int64),
// `background_custom_emoji_id_` (int64), `light_accent_color_` (int32) and
// `light_colors_` (int32 count plus 4 bytes each), then the optional
// `dark_accent_color_` (int32) and `dark_colors_` (the same vector shape).
// `parse` fills each missing dark field from its light counterpart, so the
// all-zero object is 4 + 8 + 8 + 8 + 4 + 4 = 36 bytes.
//
// `is_valid()` (both colour vectors non-empty) does not gate the store, there
// is no `CHECK` and no parse-time validation, and no field is versioned:
// nothing aborts and nothing is reset. Fields are private:
// `-fno-access-control` required. No `Td`, no actor.
//
// Commands (blank lines and '#' comments skipped):
//   st <unique-gift-id int64> <gift-emoji-id int64> <background-emoji-id int64> <light-accent int32>
//      <light-colors csv|-> <dark-accent int32> <dark-colors csv|->
//   p <wire-hex>
//
// Output (one line per command):
//   st len=<n> bytes=<hex>
//   p ok=<0|1> errpos=<n> left=<n> gift=<int64> emoji=<int64> bg=<int64> light=<int32> light_colors=<csv|-> dark=<int32> dark_colors=<csv|-> restore=<hex>
//
// Build from the repo root against a configured C:/projects/td/.td-build:
//   g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -fno-access-control -I . -I td/generate/auto
//   -I tdutils -I tdactor -I tdnet -I C:/projects/td/.td-build/tdutils tools/fixtures/peer_color_collectible_probe.cpp
//   -Wl,--start-group C:/projects/td/.td-build/libtdcore.a C:/projects/td/.td-build/libtdapi.a
//   C:/projects/td/.td-build/libtdmtproto.a C:/projects/td/.td-build/tdnet/libtdnet.a
//   C:/projects/td/.td-build/tdtl/libtdtl.a C:/projects/td/.td-build/tde2e/libtde2e.a
//   C:/projects/td/.td-build/tddb/libtddb.a C:/projects/td/.td-build/sqlite/libtdsqlite.a
//   C:/projects/td/.td-build/tdutils/libtdutils.a C:/projects/td/.td-build/tdactor/libtdactor.a
//   -Wl,--end-group -lssl -lcrypto -lz -lws2_32 -lpsapi -lcrypt32 -lsecur32
//   -lmswsock -liphlpapi -ldnsapi -o C:/projects/td/.td-probe/peer_color_collectible_probe.exe

#include "td/telegram/PeerColorCollectible.h"
#include "td/telegram/PeerColorCollectible.hpp"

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

vector<Slice> split_csv(Slice text) {
  vector<Slice> parts;
  if (text == "-") {
    return parts;
  }
  while (!text.empty()) {
    size_t i = 0;
    while (i < text.size() && text[i] != ',') {
      i++;
    }
    parts.push_back(text.substr(0, i));
    text.remove_prefix(i);
    if (!text.empty()) {
      text.remove_prefix(1);
    }
  }
  return parts;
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

vector<td::int32> parse_i32_list(Slice token) {
  vector<td::int32> values;
  for (auto part : split_csv(token)) {
    values.push_back(parse_i32(part));
  }
  return values;
}

string render_i32_list(const vector<td::int32> &values) {
  if (values.empty()) {
    return string("-");
  }
  string result;
  for (size_t i = 0; i < values.size(); i++) {
    if (i != 0) {
      result.push_back(',');
    }
    result += std::to_string(static_cast<long long>(values[i]));
  }
  return result;
}

td::PeerColorCollectible build_color(const vector<Slice> &tokens) {
  if (tokens.size() != 8) {
    std::fprintf(stderr, "st wants 7 arguments\n");
    std::exit(2);
  }
  td::PeerColorCollectible color;
  color.unique_gift_id_ = parse_i64(tokens[1]);
  color.gift_custom_emoji_id_ = td::CustomEmojiId(parse_i64(tokens[2]));
  color.background_custom_emoji_id_ = td::CustomEmojiId(parse_i64(tokens[3]));
  color.light_accent_color_ = parse_i32(tokens[4]);
  color.light_colors_ = parse_i32_list(tokens[5]);
  color.dark_accent_color_ = parse_i32(tokens[6]);
  color.dark_colors_ = parse_i32_list(tokens[7]);
  return color;
}

}  // namespace

int main(int argc, char **argv) {
  std::setvbuf(stdout, nullptr, _IONBF, 0);
  if (argc != 2) {
    std::fprintf(stderr, "usage: peer_color_collectible_probe <script.txt>\n");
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
      auto bytes = td::serialize(build_color(tokens));
      std::printf("st len=%zu bytes=%s\n", bytes.size(), hex_bytes(bytes).c_str());
    } else if (command == "p") {
      if (tokens.size() != 2) {
        std::fprintf(stderr, "p wants a wire\n");
        return 2;
      }
      auto raw = decode_hex(tokens[1]);
      td::TlParser parser{Slice(raw)};
      td::PeerColorCollectible color;
      td::parse(color, parser);
      parser.fetch_end();
      long long error_pos = parser.get_error() == nullptr ? -1 : static_cast<long long>(parser.get_error_pos());
      auto restore = td::serialize(color);
      std::printf(
          "p ok=%d errpos=%lld left=%zu gift=%lld emoji=%lld bg=%lld light=%d light_colors=%s dark=%d "
          "dark_colors=%s restore=%s\n",
          static_cast<int>(parser.get_error() == nullptr), error_pos, parser.get_left_len(),
          static_cast<long long>(color.unique_gift_id_),
          static_cast<long long>(color.gift_custom_emoji_id_.get()),
          static_cast<long long>(color.background_custom_emoji_id_.get()), color.light_accent_color_,
          render_i32_list(color.light_colors_).c_str(), color.dark_accent_color_,
          render_i32_list(color.dark_colors_).c_str(), hex_bytes(restore).c_str());
    } else {
      std::fprintf(stderr, "bad command\n");
      return 2;
    }
  }
  return 0;
}