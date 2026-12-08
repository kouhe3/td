// Oracle for `td::WebBrowserSettings` (`td/telegram/WebBrowserSettings.hpp:14-52`)
// limited to its `store`/`parse` templates, over the nested (already judged)
// `td::WebDomainException`. No `Td`, no actor.
//
// Wire layout:
//   uint32 flags — bit 0 `open_external_browser_`, bit 1 `display_close_button_`
//   (both copied), bit 2 `has_external_exceptions`, bit 3 `has_inapp_exceptions`
//   (both `!empty()`) — then the optional external vector, the optional inapp
//   vector and the **unconditional** `int64 hash_` at the tail. The empty object
//   is therefore 12 bytes. No CHECK.
//
// Commands:
//   st <bools4> <external> <inapp>
//   p <wire-hex>
//
// `<bools4>` is four `0`/`1` in flag order. Each vector is `-` or
// `<domain-hex>,<url-hex>,<title-hex>,<emoji>` items separated by `;`; `-` is the
// empty string and `<emoji>` is the raw int64 (`0` = none).
//
// Output (one line per command):
//   st len=<n> bytes=<hex>
//   p ok=<0|1> errpos=<n> left=<n> restore=<hex>
//
// Build from the repo root against a configured C:/projects/td/.td-build:
//   g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -fno-access-control -I . -I td/generate/auto
//   -I tdutils -I tdactor -I tdnet -I C:/projects/td/.td-build/tdutils tools/fixtures/web_browser_settings_probe.cpp
//   -Wl,--start-group C:/projects/td/.td-build/libtdcore.a C:/projects/td/.td-build/libtdapi.a
//   C:/projects/td/.td-build/libtdmtproto.a C:/projects/td/.td-build/tdnet/libtdnet.a
//   C:/projects/td/.td-build/tdtl/libtdtl.a C:/projects/td/.td-build/tde2e/libtde2e.a
//   C:/projects/td/.td-build/tddb/libtddb.a C:/projects/td/.td-build/sqlite/libtdsqlite.a
//   C:/projects/td/.td-build/tdutils/libtdutils.a C:/projects/td/.td-build/tdactor/libtdactor.a
//   -Wl,--end-group -lssl -lcrypto -lz -lws2_32 -lpsapi -lcrypt32 -lsecur32
//   -lmswsock -liphlpapi -ldnsapi -o C:/projects/td/.td-probe/web_browser_settings_probe.exe

#include "td/telegram/WebBrowserSettings.h"
#include "td/telegram/WebBrowserSettings.hpp"
#include "td/telegram/WebDomainException.h"
#include "td/telegram/WebDomainException.hpp"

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

vector<Slice> split_on(Slice text, char separator) {
  vector<Slice> parts;
  while (true) {
    size_t index = 0;
    while (index < text.size() && text[index] != separator) {
      index++;
    }
    parts.push_back(text.substr(0, index));
    if (index == text.size()) {
      return parts;
    }
    text.remove_prefix(index + 1);
  }
}

vector<td::WebDomainException> make_exceptions(Slice token) {
  vector<td::WebDomainException> result;
  if (token == "-") {
    return result;
  }
  for (auto part : split_on(token, ';')) {
    auto fields = split_on(part, ',');
    if (fields.size() != 4) {
      std::fprintf(stderr, "bad exception token\n");
      std::exit(2);
    }
    td::WebDomainException exception;
    exception.domain_ = decode_hex(fields[0]);
    exception.url_ = decode_hex(fields[1]);
    exception.title_ = decode_hex(fields[2]);
    exception.favicon_custom_emoji_id_ = td::CustomEmojiId(parse_i64(fields[3]));
    result.push_back(std::move(exception));
  }
  return result;
}

td::WebBrowserSettings build(const vector<Slice> &tokens) {
  if (tokens.size() != 4) {
    std::fprintf(stderr, "st wants 3 arguments, got %zu\n", tokens.size() - 1);
    std::exit(2);
  }
  auto bools = tokens[1];
  if (bools.size() != 4) {
    std::fprintf(stderr, "expected 4 bools\n");
    std::exit(2);
  }
  td::WebBrowserSettings settings;
  settings.open_external_browser_ = bools[0] == '1';
  settings.display_close_button_ = bools[1] == '1';
  settings.external_exceptions_ = make_exceptions(tokens[2]);
  settings.inapp_exceptions_ = make_exceptions(tokens[3]);
  return settings;
}

}  // namespace

int main(int argc, char **argv) {
  std::setvbuf(stdout, nullptr, _IONBF, 0);
  if (argc != 2) {
    std::fprintf(stderr, "usage: web_browser_settings_probe <script.txt>\n");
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
      auto settings = build(tokens);
      auto bytes = td::serialize(settings);
      std::printf("st len=%zu bytes=%s\n", bytes.size(), hex_bytes(bytes).c_str());
    } else if (command == "p") {
      auto raw = decode_hex(tokens[1]);
      td::TlParser parser{Slice(raw)};
      td::WebBrowserSettings settings;
      td::parse(settings, parser);
      parser.fetch_end();
      long long error_pos = parser.get_error() == nullptr ? -1 : static_cast<long long>(parser.get_error_pos());
      auto restore = td::serialize(settings);
      std::printf("p ok=%d errpos=%lld left=%zu restore=%s\n", static_cast<int>(parser.get_error() == nullptr),
                  error_pos, parser.get_left_len(), hex_bytes(restore).c_str());
    } else {
      std::fprintf(stderr, "bad command\n");
      return 2;
    }
  }
  return 0;
}