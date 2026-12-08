// Oracle for `td::BusinessAwayMessage` (`td/telegram/BusinessAwayMessage.h:22-64`)
// and `td::BusinessAwayMessageSchedule`
// (`td/telegram/BusinessAwayMessageSchedule.h:19-52`), limited to their
// `store`/`parse` templates (`BusinessAwayMessage.hpp:14-40`,
// `BusinessAwayMessageSchedule.hpp:14-47`).
//
// Wire layouts:
//   `BusinessAwayMessage`: a `uint32` flag word with one bit (`offline_only_`,
//   a real stored member; parse refuses a nonzero higher bit), then the
//   `shortcut_id_` (`int32`, no validation), then the nested
//   `BusinessRecipients` wire (seven flag bits, two optional `vector<UserId>`),
//   then the nested `BusinessAwayMessageSchedule` wire.
//   `BusinessAwayMessageSchedule`: a `uint32` flag word with two **derived**
//   bits (`has_start_date = start_date_ != 0`,
//   `has_end_date = end_date_ != 0`), then `type_` (`Type : int32`,
//   `{Always=0, OutsideOfWorkHours=1, Custom=2}`, any `int32` kept verbatim),
//   then the two optional `int32` dates.
//
// `BusinessRecipients::parse` and the nested `vector<UserId>` parse call
// `parser.version()`, so the probe uses a `VersionedParser` shim pinned to
// `Version::Next - 1` (the 8-byte-user-id branch), same as the
// `business_recipients` fixture. The fields are private: `-fno-access-control`
// required. Nothing CHECKs, no `Td`, no actor.
//
// Commands (blank lines and '#' comments skipped):
//   msg <shortcut> <offline 0|1> <recipients-flags 0..31> <n-users> [ids...]
//       <n-excluded> [ids...] <schedule-type> <start> <end>
//   sched <schedule-type> <start> <end>
//   p <message-wire-hex>
//   ps <schedule-wire-hex>
//
// Output (one line per command):
//   msg len=<n> bytes=<hex>
//   sched len=<n> bytes=<hex>
//   p ok=<0|1> errpos=<n> left=<n> shortcut=<n> offline=<0|1> rf=<n> users=<ids|-> excl=<ids|-> stype=<n> start=<n> end=<n> restore=<hex>
//   ps ok=<0|1> errpos=<n> left=<n> stype=<n> start=<n> end=<n> restore=<hex>
//
// Build from the repo root against a configured C:/projects/td/.td-build:
//   g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -fno-access-control -I . -I td/generate/auto
//   -I tdutils -I tdactor -I tdnet -I C:/projects/td/.td-build/tdutils tools/fixtures/business_away_message_probe.cpp
//   -Wl,--start-group C:/projects/td/.td-build/libtdcore.a C:/projects/td/.td-build/libtdapi.a
//   C:/projects/td/.td-build/libtdmtproto.a C:/projects/td/.td-build/tdnet/libtdnet.a
//   C:/projects/td/.td-build/tdtl/libtdtl.a C:/projects/td/.td-build/tde2e/libtde2e.a
//   C:/projects/td/.td-build/tddb/libtddb.a C:/projects/td/.td-build/sqlite/libtdsqlite.a
//   C:/projects/td/.td-build/tdutils/libtdutils.a C:/projects/td/.td-build/tdactor/libtdactor.a
//   -Wl,--end-group -lssl -lcrypto -lz -lws2_32 -lpsapi -lcrypt32 -lsecur32
//   -lmswsock -liphlpapi -ldnsapi -o C:/projects/td/.td-probe/business_away_message_probe.exe

#include "td/telegram/BusinessAwayMessage.h"
#include "td/telegram/BusinessAwayMessage.hpp"
#include "td/telegram/BusinessAwayMessageSchedule.h"
#include "td/telegram/BusinessAwayMessageSchedule.hpp"
#include "td/telegram/BusinessRecipients.h"
#include "td/telegram/BusinessRecipients.hpp"
#include "td/telegram/QuickReplyShortcutId.h"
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

using td::Slice;

namespace {

// `LogEventParser` without the `Global` context: `UserId::parse` needs
// `version()` to pick the 8-byte branch.
struct VersionedParser : td::TlParser {
  using td::TlParser::TlParser;
  td::int32 version() const {
    return static_cast<td::int32>(td::Version::Next) - 1;
  }
};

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

std::string hex_bytes(const std::string &bytes) {
  static const char *digits = "0123456789abcdef";
  std::string result;
  result.reserve(bytes.size() * 2);
  for (auto byte : bytes) {
    auto value = static_cast<unsigned char>(byte);
    result.push_back(digits[value >> 4]);
    result.push_back(digits[value & 15]);
  }
  return result;
}

std::string decode_hex(Slice token) {
  if (token == "-") {
    return std::string();
  }
  if (token.size() % 2 != 0) {
    std::fprintf(stderr, "odd-length hex token\n");
    std::exit(2);
  }
  std::string result;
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

std::string ids_text(const std::vector<td::UserId> &ids) {
  if (ids.empty()) {
    return "-";
  }
  std::string result;
  for (size_t i = 0; i < ids.size(); i++) {
    if (i > 0) {
      result.push_back(',');
    }
    result += std::to_string(ids[i].get());
  }
  return result;
}

int recipients_flags(const td::BusinessRecipients &recipients) {
  int flags = 0;
  if (recipients.existing_chats_) {
    flags |= 1;
  }
  if (recipients.new_chats_) {
    flags |= 2;
  }
  if (recipients.contacts_) {
    flags |= 4;
  }
  if (recipients.non_contacts_) {
    flags |= 8;
  }
  if (recipients.exclude_selected_) {
    flags |= 16;
  }
  return flags;
}

Slice at(const std::vector<Slice> &tokens, size_t index) {
  if (index >= tokens.size()) {
    std::fprintf(stderr, "missing argument\n");
    std::exit(2);
  }
  return tokens[index];
}

td::BusinessAwayMessage build_message(const std::vector<Slice> &tokens) {
  if (tokens.size() < 9) {
    std::fprintf(stderr, "msg wants at least 8 arguments\n");
    std::exit(2);
  }
  size_t i = 1;
  td::BusinessAwayMessage message;
  message.shortcut_id_ = td::QuickReplyShortcutId(parse_i32(at(tokens, i++)));
  message.offline_only_ = at(tokens, i++) == "1";
  auto flags = parse_i32(at(tokens, i++));
  message.recipients_.existing_chats_ = (flags & 1) != 0;
  message.recipients_.new_chats_ = (flags & 2) != 0;
  message.recipients_.contacts_ = (flags & 4) != 0;
  message.recipients_.non_contacts_ = (flags & 8) != 0;
  message.recipients_.exclude_selected_ = (flags & 16) != 0;
  auto user_count = parse_i64(at(tokens, i++));
  for (td::int64 k = 0; k < user_count; k++) {
    message.recipients_.user_ids_.emplace_back(parse_i64(at(tokens, i++)));
  }
  auto excluded_count = parse_i64(at(tokens, i++));
  for (td::int64 k = 0; k < excluded_count; k++) {
    message.recipients_.excluded_user_ids_.emplace_back(parse_i64(at(tokens, i++)));
  }
  message.schedule_.type_ = static_cast<td::BusinessAwayMessageSchedule::Type>(parse_i32(at(tokens, i++)));
  message.schedule_.start_date_ = parse_i32(at(tokens, i++));
  message.schedule_.end_date_ = parse_i32(at(tokens, i++));
  if (i != tokens.size()) {
    std::fprintf(stderr, "msg has trailing arguments\n");
    std::exit(2);
  }
  return message;
}

td::BusinessAwayMessageSchedule build_schedule(const std::vector<Slice> &tokens) {
  if (tokens.size() != 4) {
    std::fprintf(stderr, "sched wants 3 arguments\n");
    std::exit(2);
  }
  td::BusinessAwayMessageSchedule schedule;
  schedule.type_ = static_cast<td::BusinessAwayMessageSchedule::Type>(parse_i32(tokens[1]));
  schedule.start_date_ = parse_i32(tokens[2]);
  schedule.end_date_ = parse_i32(tokens[3]);
  return schedule;
}

}  // namespace

int main(int argc, char **argv) {
  std::setvbuf(stdout, nullptr, _IONBF, 0);
  if (argc != 2) {
    std::fprintf(stderr, "usage: business_away_message_probe <script.txt>\n");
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
    if (command == "msg") {
      auto bytes = td::serialize(build_message(tokens));
      std::printf("msg len=%zu bytes=%s\n", bytes.size(), hex_bytes(bytes).c_str());
    } else if (command == "sched") {
      auto bytes = td::serialize(build_schedule(tokens));
      std::printf("sched len=%zu bytes=%s\n", bytes.size(), hex_bytes(bytes).c_str());
    } else if (command == "p") {
      auto raw = decode_hex(tokens[1]);
      VersionedParser parser{Slice(raw)};
      td::BusinessAwayMessage message;
      td::parse(message, parser);
      parser.fetch_end();
      long long error_pos = parser.get_error() == nullptr ? -1 : static_cast<long long>(parser.get_error_pos());
      auto restore = td::serialize(message);
      std::printf(
          "p ok=%d errpos=%lld left=%zu shortcut=%d offline=%d rf=%d users=%s excl=%s "
          "stype=%d start=%d end=%d restore=%s\n",
          static_cast<int>(parser.get_error() == nullptr), error_pos, parser.get_left_len(),
          message.shortcut_id_.get(), static_cast<int>(message.offline_only_),
          recipients_flags(message.recipients_), ids_text(message.recipients_.user_ids_).c_str(),
          ids_text(message.recipients_.excluded_user_ids_).c_str(), static_cast<int>(message.schedule_.type_),
          message.schedule_.start_date_, message.schedule_.end_date_, hex_bytes(restore).c_str());
    } else if (command == "ps") {
      auto raw = decode_hex(tokens[1]);
      VersionedParser parser{Slice(raw)};
      td::BusinessAwayMessageSchedule schedule;
      td::parse(schedule, parser);
      parser.fetch_end();
      long long error_pos = parser.get_error() == nullptr ? -1 : static_cast<long long>(parser.get_error_pos());
      auto restore = td::serialize(schedule);
      std::printf("ps ok=%d errpos=%lld left=%zu stype=%d start=%d end=%d restore=%s\n",
                  static_cast<int>(parser.get_error() == nullptr), error_pos, parser.get_left_len(),
                  static_cast<int>(schedule.type_), schedule.start_date_, schedule.end_date_,
                  hex_bytes(restore).c_str());
    } else {
      std::fprintf(stderr, "bad command\n");
      return 2;
    }
  }
  return 0;
}