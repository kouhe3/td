// Oracle for `td::LastForwardedMessageInfo` (`td/telegram/MessageForwardInfo.h:29-53`)
// and its `store`/`parse` templates (`td/telegram/MessageForwardInfo.hpp:18-56`).
//
// Wire: a `uint32` flag word with four bits, in this order —
//   bit0 `has_sender_dialog_id = sender_dialog_id_.is_valid()`,
//   bit1 `has_sender_name = !sender_name_.empty()`,
//   bit2 `has_date = date_ > 0`,
//   bit3 `is_outgoing_` (a real stored flag, no payload);
// then `dialog_id_` (int64) and `message_id_` (int64), both unconditional,
// then the conditional payload in that same order: `sender_dialog_id_` (int64),
// `sender_name_` (TL string) and `date_` (int32).
//
// `parse` ends with `validate()`, which is not on the wire: when
//   `dialog_id_.is_valid() != message_id_.is_valid()`, or
//   `sender_dialog_id_ != DialogId() && !sender_dialog_id_.is_valid()`, or
//   `(sender_dialog_id_ != DialogId() || !sender_name_.empty()) && date_ <= 0`,
// the whole object is reset to `{}` -- still `ok`, no error position, but the
// restore becomes twenty zero bytes. `MessageId::is_valid()` is
// `MessageId.cpp:115-124`: `id > 0 && id <= (INT32_MAX << 20)` and the low
// twenty bits are zero or the low three bits are `TYPE_YET_UNSENT`/`TYPE_LOCAL`.
// `DialogId::is_valid()` is `DialogId.cpp:16-51` (the ranges F591 recorded).
//
// `store` has no `CHECK`: every int64 id is writable, so there is no abort pair.
// Fields are private: `-fno-access-control` required. No `Td`, no actor.
//
// Commands (blank lines and '#' comments skipped):
//   st <dialog-id int64> <message-id int64> <sender-dialog-id int64> <sender-name-hex|-> <date int32> <is-outgoing 0|1>
//   p <wire-hex>
//
// Output (one line per command):
//   st len=<n> bytes=<hex>
//   p ok=<0|1> errpos=<n> left=<n> dialog=<int64> message=<int64> sender=<int64> name=<hex|-> date=<int32> outgoing=<0|1> restore=<hex>
//
// Build from the repo root against a configured C:/projects/td/.td-build:
//   g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -fno-access-control -I . -I td/generate/auto
//   -I tdutils -I tdactor -I tdnet -I C:/projects/td/.td-build/tdutils tools/fixtures/last_forwarded_message_info_probe.cpp
//   -Wl,--start-group C:/projects/td/.td-build/libtdcore.a C:/projects/td/.td-build/libtdapi.a
//   C:/projects/td/.td-build/libtdmtproto.a C:/projects/td/.td-build/tdnet/libtdnet.a
//   C:/projects/td/.td-build/tdtl/libtdtl.a C:/projects/td/.td-build/tde2e/libtde2e.a
//   C:/projects/td/.td-build/tddb/libtddb.a C:/projects/td/.td-build/sqlite/libtdsqlite.a
//   C:/projects/td/.td-build/tdutils/libtdutils.a C:/projects/td/.td-build/tdactor/libtdactor.a
//   -Wl,--end-group -lssl -lcrypto -lz -lws2_32 -lpsapi -lcrypt32 -lsecur32
//   -lmswsock -liphlpapi -ldnsapi -o C:/projects/td/.td-probe/last_forwarded_message_info_probe.exe

#include "td/telegram/MessageForwardInfo.h"
#include "td/telegram/MessageForwardInfo.hpp"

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

string hex_or_dash(const string &bytes) {
  return bytes.empty() ? string("-") : hex_bytes(bytes);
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

td::LastForwardedMessageInfo build_info(const vector<Slice> &tokens) {
  if (tokens.size() != 7) {
    std::fprintf(stderr, "st wants 6 arguments\n");
    std::exit(2);
  }
  td::LastForwardedMessageInfo info;
  info.dialog_id_ = td::DialogId(parse_i64(tokens[1]));
  info.message_id_ = td::MessageId(parse_i64(tokens[2]));
  info.sender_dialog_id_ = td::DialogId(parse_i64(tokens[3]));
  info.sender_name_ = decode_hex(tokens[4]);
  info.date_ = parse_i32(tokens[5]);
  info.is_outgoing_ = tokens[6] == "1";
  return info;
}

}  // namespace

int main(int argc, char **argv) {
  std::setvbuf(stdout, nullptr, _IONBF, 0);
  if (argc != 2) {
    std::fprintf(stderr, "usage: last_forwarded_message_info_probe <script.txt>\n");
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
      auto bytes = td::serialize(build_info(tokens));
      std::printf("st len=%zu bytes=%s\n", bytes.size(), hex_bytes(bytes).c_str());
    } else if (command == "p") {
      if (tokens.size() != 2) {
        std::fprintf(stderr, "p wants a wire\n");
        return 2;
      }
      auto raw = decode_hex(tokens[1]);
      td::TlParser parser{Slice(raw)};
      td::LastForwardedMessageInfo info;
      td::parse(info, parser);
      parser.fetch_end();
      long long error_pos = parser.get_error() == nullptr ? -1 : static_cast<long long>(parser.get_error_pos());
      auto restore = td::serialize(info);
      std::printf(
          "p ok=%d errpos=%lld left=%zu dialog=%lld message=%lld sender=%lld name=%s date=%d outgoing=%d "
          "restore=%s\n",
          static_cast<int>(parser.get_error() == nullptr), error_pos, parser.get_left_len(),
          static_cast<long long>(info.dialog_id_.get()), static_cast<long long>(info.message_id_.get()),
          static_cast<long long>(info.sender_dialog_id_.get()), hex_or_dash(info.sender_name_).c_str(), info.date_,
          static_cast<int>(info.is_outgoing_), hex_bytes(restore).c_str());
    } else {
      std::fprintf(stderr, "bad command\n");
      return 2;
    }
  }
  return 0;
}