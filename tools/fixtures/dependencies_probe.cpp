// Oracle for the four `add_dependencies` implementations, and the machine
// trigger point for the `store`/`parse` templates of the same classes.
//
// Judged (all read `Dependencies::user_ids`, which is private -- hence
// `-fno-access-control` -- and print the ids **sorted**, because a
// `FlatHashSet` has no defined iteration order):
//   * `td/telegram/FactCheck.cpp`        `add_dependencies`
//   * `td/telegram/BotVerification.cpp`  `add_dependencies`
//   * `td/telegram/ChatTheme.cpp`        `add_dependencies`
//   * `td/telegram/BusinessRecipients.cpp` `add_dependencies`
//
// What the .cpp files do:
//   * `Dependencies::add(UserId)` inserts only `0 < id <= 2^40-1`;
//   * `FactCheck::add_dependencies` is `add_formatted_text_dependencies`, which
//     walks the entities and adds `entity.user_id` -- the six grammar entity
//     kinds never carry one, so the set stays empty;
//   * `BotVerification::add_dependencies` adds `bot_user_id_` (and the same
//     entity walk, also empty here);
//   * `ChatTheme::add_dependencies` only touches a Gift theme, which needs a
//     live `Td` to construct, so it always stays empty here;
//   * `BusinessRecipients::add_dependencies` unions `user_ids_` and
//     `excluded_user_ids_`, both filtered through `add`.
//
// NOT judged, and not linkable either: `FactCheck`, `BotVerification` and
// `ChatTheme` declare `template <class StorerT> void store(...)` / `parse(...)`
// in their headers but define neither in their .cpp files, and
// `BusinessChatLink` does not declare them at all. Any instantiation fails to
// link. Machine trigger point (run again if upstream adds the definitions):
//   nm C:/projects/td/.td-build/libtdcore.a | grep -E 'FactCheck|BotVerification|ChatTheme' | grep -E 'store|parse'
// which prints nothing today.
//
// Commands (blank lines and '#' comments skipped):
//   fc <bot> <icon> <text-hex> <entity-spec>     FactCheck::add_dependencies
//   bv <bot> <icon> <text-hex> <entity-spec>     BotVerification::add_dependencies
//   ct <def|emoji-hex>                           ChatTheme::add_dependencies
//   br <user-csv|-> <exclude-csv|->              BusinessRecipients::add_dependencies
//
// Output (one line per command):
//   <cmd> users=<id,id|->   sorted ascending
//
// Build from the repo root against a configured C:/projects/td/.td-build:
//   g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -fno-access-control -I . -I td/generate/auto
//   -I tdutils -I tdactor -I tdnet -I C:/projects/td/.td-build/tdutils tools/fixtures/dependencies_probe.cpp
//   -Wl,--start-group C:/projects/td/.td-build/libtdcore.a C:/projects/td/.td-build/libtdapi.a
//   C:/projects/td/.td-build/libtdmtproto.a C:/projects/td/.td-build/tdnet/libtdnet.a
//   C:/projects/td/.td-build/tdtl/libtdtl.a C:/projects/td/.td-build/tde2e/libtde2e.a
//   C:/projects/td/.td-build/tddb/libtddb.a C:/projects/td/.td-build/sqlite/libtdsqlite.a
//   C:/projects/td/.td-build/tdutils/libtdutils.a C:/projects/td/.td-build/tdactor/libtdactor.a
//   -Wl,--end-group -lssl -lcrypto -lz -lws2_32 -lpsapi -lcrypt32 -lsecur32
//   -lmswsock -liphlpapi -ldnsapi -o C:/projects/td/.td-probe/dependencies_probe.exe

#include "td/telegram/BotVerification.h"
#include "td/telegram/BusinessRecipients.h"
#include "td/telegram/ChatTheme.h"
#include "td/telegram/Dependencies.h"
#include "td/telegram/FactCheck.h"
#include "td/telegram/MessageEntity.h"
#include "td/telegram/UserId.h"
#include "td/telegram/td_api.h"
#include "td/telegram/telegram_api.h"

#include "td/tl/tl_object_parse.h"
#include "td/utils/Slice.h"
#include "td/utils/buffer.h"
#include "td/utils/common.h"
#include "td/utils/misc.h"
#include "td/utils/tl_parsers.h"

#include <algorithm>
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

Slice trim_line(Slice line) {
  while (!line.empty() && (line.back() == '\r' || line.back() == ' ' || line.back() == '\t')) {
    line.remove_suffix(1);
  }
  while (!line.empty() && (line[0] == ' ' || line[0] == '\t')) {
    line.remove_prefix(1);
  }
  return line;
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

td::int64 parse_i64(Slice token) {
  std::string text = token.str();
  char *end = nullptr;
  long long value = std::strtoll(text.c_str(), &end, 10);
  if (end == text.c_str() || *end != '\0') {
    std::fprintf(stderr, "bad integer\n");
    std::exit(2);
  }
  return value;
}

td::int32 parse_i32(Slice token) {
  return static_cast<td::int32>(parse_i64(token));
}

int hex_digit(char c) {
  if (c >= '0' && c <= '9') {
    return c - '0';
  }
  if (c >= 'a' && c <= 'f') {
    return c - 'a' + 10;
  }
  return -1;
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
    int hi = hex_digit(token[i]);
    int lo = hex_digit(token[i + 1]);
    if (hi < 0 || lo < 0) {
      std::fprintf(stderr, "bad hex digit\n");
      std::exit(2);
    }
    result.push_back(static_cast<char>((hi << 4) | lo));
  }
  return result;
}

td::telegram_api::object_ptr<td::telegram_api::MessageEntity> make_entity(Slice spec) {
  auto parts = td::full_split(spec, ':');
  if (parts.size() != 3) {
    std::fprintf(stderr, "bad entity spec\n");
    std::exit(2);
  }
  auto kind = parts[0];
  auto offset = parse_i32(parts[1]);
  auto length = parse_i32(parts[2]);
  if (kind == "bold") {
    return td::make_tl_object<td::telegram_api::messageEntityBold>(offset, length);
  }
  if (kind == "italic") {
    return td::make_tl_object<td::telegram_api::messageEntityItalic>(offset, length);
  }
  if (kind == "underline") {
    return td::make_tl_object<td::telegram_api::messageEntityUnderline>(offset, length);
  }
  if (kind == "strikethrough") {
    return td::make_tl_object<td::telegram_api::messageEntityStrike>(offset, length);
  }
  if (kind == "spoiler") {
    return td::make_tl_object<td::telegram_api::messageEntitySpoiler>(offset, length);
  }
  if (kind == "code") {
    return td::make_tl_object<td::telegram_api::messageEntityCode>(offset, length);
  }
  std::fprintf(stderr, "bad entity kind\n");
  std::exit(2);
}

td::vector<td::telegram_api::object_ptr<td::telegram_api::MessageEntity>> parse_entities(Slice token) {
  td::vector<td::telegram_api::object_ptr<td::telegram_api::MessageEntity>> entities;
  if (token == "-") {
    return entities;
  }
  for (auto spec : td::full_split(token, ',')) {
    entities.push_back(make_entity(spec));
  }
  return entities;
}

void put_i32(std::string &out, td::int32 value) {
  out.append(reinterpret_cast<const char *>(&value), 4);
}

void put_i64(std::string &out, td::int64 value) {
  out.append(reinterpret_cast<const char *>(&value), 8);
}

void put_string(std::string &out, Slice value) {
  auto size = static_cast<td::int32>(value.size());
  out.push_back(static_cast<char>(size));
  out.append(value.data(), value.size());
  size_t total = 1 + value.size();
  out.append((4 - total % 4) % 4, '\0');
}

// `botVerification` has only the `TlBufferParser` constructor.
td::telegram_api::object_ptr<td::telegram_api::botVerification> make_wire_bot_verification(
    td::int64 bot_id, td::int64 icon, Slice text, Slice entity_spec) {
  std::string raw;
  put_i64(raw, 0);                    // bot_id_
  put_i64(raw, 0);                    // icon_
  put_i32(raw, td::telegram_api::textWithEntities::ID);
  put_i32(raw, 0);                    // empty string
  put_i32(raw, 481674261);            // vector constructor
  put_i32(raw, 0);                    // zero entities
  td::BufferSlice buffer(raw);
  td::TlBufferParser parser(&buffer);
  auto object = td::telegram_api::botVerification::fetch(parser);
  if (parser.get_error() != nullptr || object == nullptr) {
    std::fprintf(stderr, "cannot build botVerification\n");
    std::exit(2);
  }
  object->bot_id_ = bot_id;
  object->icon_ = icon;
  object->description_ =
      td::make_tl_object<td::telegram_api::textWithEntities>(decode_hex(text), parse_entities(entity_spec));
  return object;
}

void print_dependencies(const char *prefix, const td::Dependencies &dependencies) {
  vector<td::int64> ids;
  for (auto user_id : dependencies.user_ids) {
    ids.push_back(user_id.get());
  }
  std::sort(ids.begin(), ids.end());
  std::printf("%s users=", prefix);
  if (ids.empty()) {
    std::printf("-\n");
    return;
  }
  for (size_t i = 0; i < ids.size(); i++) {
    std::printf("%s%lld", i == 0 ? "" : ",", static_cast<long long>(ids[i]));
  }
  std::printf("\n");
}

}  // namespace

int main(int argc, char **argv) {
  std::setvbuf(stdout, nullptr, _IONBF, 0);
  if (argc != 2) {
    std::fprintf(stderr, "usage: dependencies_probe <script.txt>\n");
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
    td::Dependencies dependencies;
    if (command == "fc") {
      td::FactCheck fact_check;
      fact_check.hash_ = 1;
      fact_check.need_check_ = false;
      fact_check.text_ = td::get_formatted_text(
          nullptr, td::make_tl_object<td::telegram_api::textWithEntities>(decode_hex(tokens[3]),
                                                                         parse_entities(tokens[4])),
          true, false, "probe");
      fact_check.add_dependencies(dependencies);
      print_dependencies("fc", dependencies);
    } else if (command == "bv") {
      td::BotVerification verification(
          make_wire_bot_verification(parse_i64(tokens[1]), parse_i64(tokens[2]), tokens[3], tokens[4]));
      verification.add_dependencies(dependencies);
      print_dependencies("bv", dependencies);
    } else if (command == "ct") {
      td::ChatTheme theme =
          tokens[1] == "def" ? td::ChatTheme() : td::ChatTheme::emoji(decode_hex(tokens[1]));
      theme.add_dependencies(dependencies);
      print_dependencies("ct", dependencies);
    } else if (command == "br") {
      auto wire = td::make_tl_object<td::telegram_api::businessBotRecipients>();
      wire->flags_ = 0;
      wire->existing_chats_ = false;
      wire->new_chats_ = false;
      wire->contacts_ = false;
      wire->non_contacts_ = false;
      wire->exclude_selected_ = false;
      if (tokens[1] != "-") {
        for (auto part : td::full_split(tokens[1], ',')) {
          wire->users_.push_back(parse_i64(part));
        }
      }
      if (tokens[2] != "-") {
        for (auto part : td::full_split(tokens[2], ',')) {
          wire->exclude_users_.push_back(parse_i64(part));
        }
      }
      td::BusinessRecipients recipients(std::move(wire));
      recipients.add_dependencies(dependencies);
      print_dependencies("br", dependencies);
    } else {
      std::fprintf(stderr, "bad command\n");
      return 2;
    }
  }
  std::fflush(stdout);
  return 0;
}