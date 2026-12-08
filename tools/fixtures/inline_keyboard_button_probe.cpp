// Oracle for `td::InlineKeyboardButton` (`td/telegram/InlineKeyboardButton.hpp`)
// limited to its `store`/`parse` templates, driven by a script. No `Td`, no actor.
//
// Wire layout (`InlineKeyboardButton.hpp:18-100`, `KeyboardButtonStyle.hpp:14-46`):
//   store always writes a `uint32` of five flags (`STORE_FLAG` order: has_id,
//   has_user_id, has_forward_text, has_data, has_style) and then `type_`
//   (`int32`), the optional `id_` (`int64`), the optional `user_id_` (`int64`),
//   `text_` (string), the optional `forward_text_` / `data_` strings and the
//   optional style (its own `uint32` of two flags, an optional `int32` type and
//   an optional `int64` custom emoji id).
//   `parse` has **two layouts**: at `Version::AddKeyboardButtonFlags` (35) and
//   above it reads the flag word and the optional fields; below 35 it reads
//   `type_`, an `id_` only for `Type::UrlAuth` (`int64` at `Support64BitIds`
//   (33) and above, `int32` below), then `text_` and `data_` unconditionally.
//   No CHECK anywhere, so invalid values are simply not re-stored.
//
// Commands:
//   st <type> <id> <user> <text-hex> <forward-hex> <data-hex> <style-type> <style-emoji>
//   p <wire-hex>              parse with `Version::Next - 1` (61)
//   pv <version> <wire-hex>   same parse, with `parser.version()` forced
//
// `<type>` is the raw `Type` enum value (Url=0 .. Disabled=11) and `<style-type>`
// the raw style `Type` (Default=0 .. Success=3); they are cast, never validated.
// `<*-hex>` is `-` for an empty string.
//
// Output (one line per command):
//   st len=<n> bytes=<hex>
//   p ok=<0|1> errpos=<n> left=<n> restore=<hex>
//
// Build from the repo root against a configured C:/projects/td/.td-build:
//   g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -fno-access-control -I . -I td/generate/auto
//   -I tdutils -I tdactor -I tdnet -I C:/projects/td/.td-build/tdutils tools/fixtures/inline_keyboard_button_probe.cpp
//   -Wl,--start-group C:/projects/td/.td-build/libtdcore.a C:/projects/td/.td-build/libtdapi.a
//   C:/projects/td/.td-build/libtdmtproto.a C:/projects/td/.td-build/tdnet/libtdnet.a
//   C:/projects/td/.td-build/tdtl/libtdtl.a C:/projects/td/.td-build/tde2e/libtde2e.a
//   C:/projects/td/.td-build/tddb/libtddb.a C:/projects/td/.td-build/sqlite/libtdsqlite.a
//   C:/projects/td/.td-build/tdutils/libtdutils.a C:/projects/td/.td-build/tdactor/libtdactor.a
//   -Wl,--end-group -lssl -lcrypto -lz -lws2_32 -lpsapi -lcrypt32 -lsecur32
//   -lmswsock -liphlpapi -ldnsapi -o C:/projects/td/.td-probe/inline_keyboard_button_probe.exe

#include "td/telegram/InlineKeyboardButton.h"
#include "td/telegram/InlineKeyboardButton.hpp"
#include "td/telegram/KeyboardButtonStyle.h"
#include "td/telegram/KeyboardButtonStyle.hpp"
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

// `parse` branches on `parser.version()`, so the probe pins it explicitly.
struct VersionedParser : td::TlParser {
  td::int32 fixed_version;

  VersionedParser(Slice data, td::int32 version) : td::TlParser(data), fixed_version(version) {
  }

  td::int32 version() const {
    return fixed_version;
  }
};

constexpr td::int32 CURRENT_VERSION = static_cast<td::int32>(td::Version::Next) - 1;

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

td::InlineKeyboardButton build(const vector<Slice> &tokens) {
  if (tokens.size() != 9) {
    std::fprintf(stderr, "st wants 8 arguments, got %zu\n", tokens.size() - 1);
    std::exit(2);
  }
  td::InlineKeyboardButton button;
  button.type_ = static_cast<td::InlineKeyboardButton::Type>(parse_int(tokens[1]));
  button.id_ = parse_i64(tokens[2]);
  button.user_id_ = td::UserId(parse_i64(tokens[3]));
  button.text_ = decode_hex(tokens[4]);
  button.forward_text_ = decode_hex(tokens[5]);
  button.data_ = decode_hex(tokens[6]);
  button.style_.type_ = static_cast<td::KeyboardButtonStyle::Type>(parse_int(tokens[7]));
  button.style_.icon_custom_emoji_id_ = td::CustomEmojiId(parse_i64(tokens[8]));
  return button;
}

void parse_and_print(Slice raw, td::int32 version) {
  VersionedParser parser{raw, version};
  td::InlineKeyboardButton button;
  td::parse(button, parser);
  parser.fetch_end();
  long long error_pos = parser.get_error() == nullptr ? -1 : static_cast<long long>(parser.get_error_pos());
  auto restore = td::serialize(button);
  std::printf("p ok=%d errpos=%lld left=%zu restore=%s\n", static_cast<int>(parser.get_error() == nullptr),
              error_pos, parser.get_left_len(), hex_bytes(restore).c_str());
}

}  // namespace

int main(int argc, char **argv) {
  std::setvbuf(stdout, nullptr, _IONBF, 0);
  if (argc != 2) {
    std::fprintf(stderr, "usage: inline_keyboard_button_probe <script.txt>\n");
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
      auto button = build(tokens);
      auto bytes = td::serialize(button);
      std::printf("st len=%zu bytes=%s\n", bytes.size(), hex_bytes(bytes).c_str());
    } else if (command == "p") {
      parse_and_print(decode_hex(tokens[1]), CURRENT_VERSION);
    } else if (command == "pv") {
      parse_and_print(decode_hex(tokens[2]), static_cast<td::int32>(parse_i64(tokens[1])));
    } else {
      std::fprintf(stderr, "bad command\n");
      return 2;
    }
  }
  return 0;
}