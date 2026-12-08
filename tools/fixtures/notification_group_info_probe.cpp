// Oracle for `td::NotificationGroupInfo`
// (`td/telegram/NotificationGroupInfo.h:18-92`) and its `store`/`parse`
// templates (`td/telegram/NotificationGroupInfo.hpp:14-34`).
//
// Wire layout: no flag word at all. Five scalars in order:
//   `group_id_` (`NotificationGroupId`, int32),
//   `last_notification_date_` (int32),
//   `last_notification_id_` (`NotificationId`, int32),
//   `max_removed_notification_id_` (`NotificationId`, int32),
//   `max_removed_object_id_` (`NotificationObjectId`, int64).
// `store` writes all five unconditionally; `parse` reads the last field only
// when `parser.version() >= Version::AddNotificationGroupInfoMaxRemovedMessageId`
// (enum value 19), so the old layout is 16 bytes and the new one 24.
// `is_key_changed_` / `try_reuse_` are runtime flags, never stored.
//
// The fields are in the implicit private section: `-fno-access-control`
// required. `NotificationObjectId` has no int64 constructor, so the probe
// writes its private `id` directly. Nothing CHECKs, no `Td`, no actor.
//
// Commands (blank lines and '#' comments skipped):
//   st <group> <date> <last-id> <max-removed-id> <object-id>
//   p <version> <wire-hex>
//
// Output (one line per command):
//   st len=<n> bytes=<hex>
//   p ok=<0|1> errpos=<n> left=<n> group=<n> date=<n> last=<n> maxremoved=<n> object=<int64> restore=<hex>
//
// Build from the repo root against a configured C:/projects/td/.td-build:
//   g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -fno-access-control -I . -I td/generate/auto
//   -I tdutils -I tdactor -I tdnet -I C:/projects/td/.td-build/tdutils tools/fixtures/notification_group_info_probe.cpp
//   -Wl,--start-group C:/projects/td/.td-build/libtdcore.a C:/projects/td/.td-build/libtdapi.a
//   C:/projects/td/.td-build/libtdmtproto.a C:/projects/td/.td-build/tdnet/libtdnet.a
//   C:/projects/td/.td-build/tdtl/libtdtl.a C:/projects/td/.td-build/tde2e/libtde2e.a
//   C:/projects/td/.td-build/tddb/libtddb.a C:/projects/td/.td-build/sqlite/libtdsqlite.a
//   C:/projects/td/.td-build/tdutils/libtdutils.a C:/projects/td/.td-build/tdactor/libtdactor.a
//   -Wl,--end-group -lssl -lcrypto -lz -lws2_32 -lpsapi -lcrypt32 -lsecur32
//   -lmswsock -liphlpapi -ldnsapi -o C:/projects/td/.td-probe/notification_group_info_probe.exe

#include "td/telegram/NotificationGroupInfo.h"
#include "td/telegram/NotificationGroupInfo.hpp"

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

}  // namespace

int main(int argc, char **argv) {
  std::setvbuf(stdout, nullptr, _IONBF, 0);
  if (argc != 2) {
    std::fprintf(stderr, "usage: notification_group_info_probe <script.txt>\n");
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
      if (tokens.size() != 6) {
        std::fprintf(stderr, "st wants 5 arguments\n");
        return 2;
      }
      td::NotificationGroupInfo info;
      info.group_id_ = td::NotificationGroupId(parse_i32(tokens[1]));
      info.last_notification_date_ = parse_i32(tokens[2]);
      info.last_notification_id_ = td::NotificationId(parse_i32(tokens[3]));
      info.max_removed_notification_id_ = td::NotificationId(parse_i32(tokens[4]));
      info.max_removed_object_id_.id = parse_i64(tokens[5]);
      auto bytes = td::serialize(info);
      std::printf("st len=%zu bytes=%s\n", bytes.size(), hex_bytes(bytes).c_str());
    } else if (command == "p") {
      if (tokens.size() != 3) {
        std::fprintf(stderr, "p wants a version and a wire\n");
        return 2;
      }
      auto raw = decode_hex(tokens[2]);
      VersionedParser parser{Slice(raw), parse_i32(tokens[1])};
      td::NotificationGroupInfo info;
      td::parse(info, parser);
      parser.fetch_end();
      long long error_pos = parser.get_error() == nullptr ? -1 : static_cast<long long>(parser.get_error_pos());
      auto restore = td::serialize(info);
      std::printf("p ok=%d errpos=%lld left=%zu group=%d date=%d last=%d maxremoved=%d object=%lld restore=%s\n",
                  static_cast<int>(parser.get_error() == nullptr), error_pos, parser.get_left_len(),
                  info.group_id_.get(), info.last_notification_date_, info.last_notification_id_.get(),
                  info.max_removed_notification_id_.get(), static_cast<long long>(info.max_removed_object_id_.get()),
                  hex_bytes(restore).c_str());
    } else {
      std::fprintf(stderr, "bad command\n");
      return 2;
    }
  }
  return 0;
}