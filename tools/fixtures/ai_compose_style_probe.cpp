// Oracle for `td::AiComposeStyle` (`td/telegram/AiComposeStyle.h:16-64`)
// and its `store`/`parse` templates (`td/telegram/AiComposeStyle.hpp:16-72`).
//
// Wire: a `uint32` flag word with six bits, in this order —
//   bit0 `has_tone_name = !tone_name_.empty()`,
//   bit1 `has_tone_id = tone_id_ != 0`,
//   bit2 `has_tone_access_hash = tone_access_hash_ != 0`,
//   bit3 `has_to_language_code = !to_language_code_.empty()`,
//   bit4 `emojify_` and bit5 `proofread_` (the two real flags);
// then `tone_type_` (the raw `int32` of the private `ToneType` enum, not
// validated), then the four optional payloads in order: the TL string
// `tone_name_`, the int64 `tone_id_`, the int64 `tone_access_hash_` and the TL
// string `to_language_code_`.
//
// The default object is 8 bytes (flags + tone_type). `store` recomputes the
// four derived bits, so a set bit with an empty string or a zero integer
// re-stores without its payload and the parse still succeeds; the two boolean
// bits always round-trip by value. Nothing CHECKs and there is no version
// branch, so no abort pair and a bare `td::TlParser` is enough. Fields are
// private: `-fno-access-control` required. No `Td`, no actor. `is_empty()` is
// printed as a derived column: `tone_type == None && language empty && neither
// boolean`, so the tone name, id and access hash never enter it.
//
// Commands (blank lines and '#' comments skipped):
//   st <tone-type int32> <name> <tone-id int64> <access-hash int64> <lang> <emojify 0|1> <proofread 0|1>
//   p <wire-hex>
//
// `<name>`/`<lang>` are plain text or `hex-<bytes>`; `-` is the empty string.
//
// Output (one line per command):
//   st len=<n> bytes=<hex>
//   p ok=<0|1> errpos=<n> left=<n> tone=<n> name=<hex> id=<n> access=<n> lang=<hex> emojify=<0|1> proofread=<0|1> empty=<0|1> restore=<hex>
//
// Build from the repo root against a configured C:/projects/td/.td-build:
//   g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -fno-access-control -I . -I td/generate/auto
//   -I tdutils -I tdactor -I tdnet -I C:/projects/td/.td-build/tdutils tools/fixtures/ai_compose_style_probe.cpp
//   -Wl,--start-group C:/projects/td/.td-build/libtdcore.a C:/projects/td/.td-build/libtdapi.a
//   C:/projects/td/.td-build/libtdmtproto.a C:/projects/td/.td-build/tdnet/libtdnet.a
//   C:/projects/td/.td-build/tdtl/libtdtl.a C:/projects/td/.td-build/tde2e/libtde2e.a
//   C:/projects/td/.td-build/tddb/libtddb.a C:/projects/td/.td-build/sqlite/libtdsqlite.a
//   C:/projects/td/.td-build/tdutils/libtdutils.a C:/projects/td/.td-build/tdactor/libtdactor.a
//   -Wl,--end-group -lssl -lcrypto -lz -lws2_32 -lpsapi -lcrypt32 -lsecur32
//   -lmswsock -liphlpapi -ldnsapi -o C:/projects/td/.td-probe/ai_compose_style_probe.exe

#include "td/telegram/AiComposeStyle.h"
#include "td/telegram/AiComposeStyle.hpp"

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

// `rust/src/script_tokens.rs`'s `parse_name`: plain bytes or `hex-<bytes>`.
std::string parse_name(Slice token) {
  if (token == "-") {
    return std::string();
  }
  if (token.size() > 4 && token.substr(0, 4) == "hex-") {
    auto hex = token.substr(4);
    if (hex.size() % 2 != 0) {
      std::fprintf(stderr, "odd-length hex token\n");
      std::exit(2);
    }
    std::string result;
    result.reserve(hex.size() / 2);
    for (size_t i = 0; i < hex.size(); i += 2) {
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
      result.push_back(static_cast<char>((digit(hex[i]) << 4) | digit(hex[i + 1])));
    }
    return result;
  }
  return token.str();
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

td::AiComposeStyle build_style(const vector<Slice> &tokens) {
  if (tokens.size() != 8) {
    std::fprintf(stderr, "st wants 7 arguments, got %zu\n", tokens.size() - 1);
    std::exit(2);
  }
  td::AiComposeStyle style;
  style.tone_type_ = static_cast<td::AiComposeStyle::ToneType>(parse_i32(tokens[1]));
  style.tone_name_ = parse_name(tokens[2]);
  style.tone_id_ = parse_i64(tokens[3]);
  style.tone_access_hash_ = parse_i64(tokens[4]);
  style.to_language_code_ = parse_name(tokens[5]);
  style.emojify_ = tokens[6] == "1";
  style.proofread_ = tokens[7] == "1";
  return style;
}

void parse_and_print(Slice raw) {
  td::TlParser parser{raw};
  td::AiComposeStyle style;
  td::parse(style, parser);
  parser.fetch_end();
  long long error_pos = parser.get_error() == nullptr ? -1 : static_cast<long long>(parser.get_error_pos());
  auto restore = td::serialize(style);
  std::printf(
      "p ok=%d errpos=%lld left=%zu tone=%d name=%s id=%lld access=%lld lang=%s emojify=%d proofread=%d empty=%d "
      "restore=%s\n",
      static_cast<int>(parser.get_error() == nullptr), error_pos, parser.get_left_len(),
      static_cast<int>(style.tone_type_), hex_bytes(style.tone_name_).c_str(),
      static_cast<long long>(style.tone_id_), static_cast<long long>(style.tone_access_hash_),
      hex_bytes(style.to_language_code_).c_str(), static_cast<int>(style.emojify_), static_cast<int>(style.proofread_),
      static_cast<int>(style.is_empty()), hex_bytes(restore).c_str());
}

}  // namespace

int main(int argc, char **argv) {
  std::setvbuf(stdout, nullptr, _IONBF, 0);
  if (argc != 2) {
    std::fprintf(stderr, "usage: ai_compose_style_probe <script.txt>\n");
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
      auto bytes = td::serialize(build_style(tokens));
      std::printf("st len=%zu bytes=%s\n", bytes.size(), hex_bytes(bytes).c_str());
    } else if (command == "p") {
      if (tokens.size() != 2) {
        std::fprintf(stderr, "p wants a wire\n");
        return 2;
      }
      parse_and_print(decode_hex(tokens[1]));
    } else {
      std::fprintf(stderr, "bad command\n");
      return 2;
    }
  }
  return 0;
}