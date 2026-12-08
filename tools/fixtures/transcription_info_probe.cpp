// Oracle for `td::TranscriptionInfo` (`td/telegram/TranscriptionInfo.hpp:14-26`)
// limited to its `store`/`parse` templates. No `Td`, no actor.
//
// Wire layout:
//   `transcription_id_` (a bare `int64`) and `text_` (one TL string) — no flag
//   word. `store` starts with `CHECK(is_transcribed())`; `parse` sets the flag
//   unconditionally, reads both fields and then `CHECK(transcription_id_ != 0)`,
//   so a wire with id 0 **aborts** instead of failing softly — that is the
//   second abort pair, and no script row may carry it.
//
// Commands:
//   st <id> <text-hex>            (id must be non-zero; `-` is the empty text)
//   p <wire-hex>                  (id 0 would abort the whole script)
//   --check store_empty           store a default state (aborts)
//   --check parse_zero            parse id 0 + empty text (aborts)
//
// Output (one line per command):
//   st len=<n> bytes=<hex>
//   p ok=<0|1> errpos=<n> left=<n> restore=<hex>
//
// Build from the repo root against a configured C:/projects/td/.td-build:
//   g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -fno-access-control -I . -I tddb -I td/generate/auto
//   -I tdutils -I tdactor -I tdnet -I C:/projects/td/.td-build/tdutils tools/fixtures/transcription_info_probe.cpp
//   -Wl,--start-group C:/projects/td/.td-build/libtdcore.a C:/projects/td/.td-build/libtdapi.a
//   C:/projects/td/.td-build/libtdmtproto.a C:/projects/td/.td-build/tdnet/libtdnet.a
//   C:/projects/td/.td-build/tdtl/libtdtl.a C:/projects/td/.td-build/tde2e/libtde2e.a
//   C:/projects/td/.td-build/tddb/libtddb.a C:/projects/td/.td-build/sqlite/libtdsqlite.a
//   C:/projects/td/.td-build/tdutils/libtdutils.a C:/projects/td/.td-build/tdactor/libtdactor.a
//   -Wl,--end-group -lssl -lcrypto -lz -lws2_32 -lpsapi -lcrypt32 -lsecur32
//   -lmswsock -liphlpapi -ldnsapi -o C:/projects/td/.td-probe/transcription_info_probe.exe

#include "td/telegram/TranscriptionInfo.h"
#include "td/telegram/TranscriptionInfo.hpp"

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

td::TranscriptionInfo build(const vector<Slice> &tokens) {
  if (tokens.size() != 3) {
    std::fprintf(stderr, "st wants 2 arguments, got %zu\n", tokens.size() - 1);
    std::exit(2);
  }
  td::TranscriptionInfo info;
  info.is_transcribed_ = true;
  info.transcription_id_ = parse_i64(tokens[1]);
  info.text_ = decode_hex(tokens[2]);
  return info;
}

int check_case(Slice name) {
  if (name == "store_empty") {
    td::TranscriptionInfo info;
    std::printf("before\n");
    std::fflush(stdout);
    auto bytes = td::serialize(info);
    std::printf("after len=%zu\n", bytes.size());
    return 0;
  }
  if (name == "parse_zero") {
    td::TranscriptionInfo info;
    auto raw = decode_hex(Slice("000000000000000000000000"));
    td::TlParser parser{Slice(raw)};
    std::printf("before\n");
    std::fflush(stdout);
    td::parse(info, parser);
    std::printf("after id=%lld\n", static_cast<long long>(info.transcription_id_));
    return 0;
  }
  std::fprintf(stderr, "unknown check case\n");
  return 2;
}

}  // namespace

int main(int argc, char **argv) {
  std::setvbuf(stdout, nullptr, _IONBF, 0);
#ifdef _WIN32
  // The `--check` cases abort on purpose; a Windows error dialog would stall
  // the harness.
  SetErrorMode(SEM_FAILCRITICALERRORS | SEM_NOGPFAULTERRORBOX | SEM_NOALIGNMENTFAULTEXCEPT | SEM_NOOPENFILEERRORBOX);
#endif
  if (argc == 3 && std::strcmp(argv[1], "--check") == 0) {
    return check_case(Slice(argv[2]));
  }
  if (argc != 2) {
    std::fprintf(stderr, "usage: transcription_info_probe <script.txt> | --check <case>\n");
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
      auto info = build(tokens);
      auto bytes = td::serialize(info);
      std::printf("st len=%zu bytes=%s\n", bytes.size(), hex_bytes(bytes).c_str());
    } else if (command == "p") {
      auto raw = decode_hex(tokens[1]);
      td::TlParser parser{Slice(raw)};
      td::TranscriptionInfo info;
      td::parse(info, parser);
      parser.fetch_end();
      long long error_pos = parser.get_error() == nullptr ? -1 : static_cast<long long>(parser.get_error_pos());
      auto restore = td::serialize(info);
      std::printf("p ok=%d errpos=%lld left=%zu restore=%s\n", static_cast<int>(parser.get_error() == nullptr),
                  error_pos, parser.get_left_len(), hex_bytes(restore).c_str());
    } else {
      std::fprintf(stderr, "bad command\n");
      return 2;
    }
  }
  return 0;
}