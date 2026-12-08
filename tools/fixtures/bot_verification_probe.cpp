// Oracle for `td/telegram/BotVerification.{h,cpp}` and the `store`/`parse`
// templates in `td/telegram/BotVerification.hpp`, driven by a script.
// No `Td`, no actor, no clock: the constructor, `get_bot_verification`'s
// validity filter, `is_valid`, `operator==`, `operator<<` and the TL wire.
// The object getter needs a live `Td` (`td->user_manager_->get_user_id_object`)
// and `add_dependencies` only touches a private `Dependencies` set.
//
// The real log-event call sites are `LogEventStorerCalcLength`,
// `LogEventStorerUnsafe` and `LogEventParser`, but **all three constructors call
// `set_context(G())`**, and `G_impl` is a `LOG_CHECK` that the current actor is
// a live `Global` (`td/telegram/Global.h:914-919`) -- a standalone probe would
// abort. So `st`/`p` use `td::serialize` over `TlStorerCalcLength` +
// `TlStorerUnsafe` (which write the object payload only) and a bare `TlParser`
// plus the `version()` shim below (`UserId::parse` branches on
// `Version::Support64BitIds`, `td/telegram/UserId.h:55`). The version int32 and
// the `Global` context that the log-event wrappers add are out of scope.
//
// What the .cpp does:
//   * the constructor returns a default object for a null pointer, otherwise
//     copies `bot_id_` into `UserId` and `icon_` into `CustomEmojiId` without
//     validation and builds `description_` through
//     `get_formatted_text(nullptr, ..., true, false, "BotVerification")`;
//   * `get_bot_verification` returns null for a null pointer and for an invalid
//     result (one `LOG(ERROR)`);
//   * `is_valid()` is `0 < bot_id <= 2^40-1 && icon != 0` -- `CustomEmojiId`
//     has NO upper bound, so negative icons are valid;
//   * `operator<<` is `verified by user <bot> with custom emoji <icon> and
//     "<text>" with entities {[Bold, offset = 0, length = 3], ...}`.
//
// Commands (blank lines and '#' comments skipped):
//   bv <bot> <icon> <text-hex> <entity-spec>
//   bvnull
//   get <bot> <icon> <text-hex> <entity-spec>
//   eq <four tokens> ;; <four tokens>
//   st <bot> <icon> <text-hex> <entity-spec>
//   p <wire-hex>
//
// Output (one line per command):
//   bv valid=<0|1> print=<hex> bot=<d> icon=<d> text=<hex> ents=<Type:o:l,...>
//   get null=1
//   get null=0 ...same fields...
//   eq eq=<0|1>
//   st len=<n> bytes=<hex>
//   p ok=<0|1> errpos=<n> left=<n> bot=<d> icon=<d> text=<hex> ents=<...>
//
// Build from the repo root against a configured C:/projects/td/.td-build:
//   g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -fno-access-control -I . -I td/generate/auto -I tdutils
//   -I tdactor -I tdnet -I C:/projects/td/.td-build/tdutils tools/fixtures/bot_verification_probe.cpp
//   -Wl,--start-group C:/projects/td/.td-build/libtdcore.a C:/projects/td/.td-build/libtdapi.a
//   C:/projects/td/.td-build/libtdmtproto.a C:/projects/td/.td-build/tdnet/libtdnet.a
//   C:/projects/td/.td-build/tdtl/libtdtl.a C:/projects/td/.td-build/tde2e/libtde2e.a
//   C:/projects/td/.td-build/tddb/libtddb.a C:/projects/td/.td-build/sqlite/libtdsqlite.a
//   C:/projects/td/.td-build/tdutils/libtdutils.a C:/projects/td/.td-build/tdactor/libtdactor.a
//   -Wl,--end-group -lssl -lcrypto -lz -lws2_32 -lpsapi -lcrypt32 -lsecur32
//   -lmswsock -liphlpapi -ldnsapi -o C:/projects/td/.td-probe/bot_verification_probe.exe

#include "td/telegram/CustomEmojiId.h"
#include "td/telegram/MessageEntity.h"
#include "td/telegram/UserId.h"
#include "td/telegram/Version.h"
#include "td/telegram/td_api.h"
#include "td/telegram/telegram_api.h"

#include "td/tl/tl_object_parse.h"
#include "td/utils/Slice.h"
#include "td/utils/StringBuilder.h"
#include "td/utils/buffer.h"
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

// `-fno-access-control`, not `#define private public`: the .hpp pulls std
// headers, and the templates in it are what actually get instantiated.
#include "td/telegram/BotVerification.h"
#include "td/telegram/BotVerification.hpp"

namespace {

using td::Slice;

// `LogEventParser` without the `Global` context: `UserId::parse` needs
// `version()` to pick the 8-byte branch (`UserId.h:55`), and the log-event
// storers write `Version::Next - 1` ahead of the payload.
struct VersionedParser : td::TlParser {
  using td::TlParser::TlParser;
  td::int32 version() const {
    return static_cast<td::int32>(td::Version::Next) - 1;
  }
};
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

std::string render_hex(Slice data) {
  if (data.empty()) {
    return "-";
  }
  static const char *digits = "0123456789abcdef";
  std::string out;
  for (auto c : data) {
    auto byte = static_cast<unsigned char>(c);
    out.push_back(digits[byte >> 4]);
    out.push_back(digits[byte & 15]);
  }
  return out;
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

// `botVerification` has only the `TlBufferParser` constructor; fetch an
// all-default object from a hand-built TL buffer and then write the fields.
td::telegram_api::object_ptr<td::telegram_api::botVerification> make_wire(td::int64 bot_id, td::int64 icon,
                                                                          Slice text, Slice entity_spec) {
  std::string raw;
  auto put_i64 = [&raw](td::int64 value) { raw.append(reinterpret_cast<const char *>(&value), 8); };
  auto put_i32 = [&raw](td::int32 value) { raw.append(reinterpret_cast<const char *>(&value), 4); };
  put_i64(0);                              // bot_id_
  put_i64(0);                              // icon_
  put_i32(td::telegram_api::textWithEntities::ID);
  put_i32(0);                              // empty string
  put_i32(481674261);                      // vector constructor
  put_i32(0);                              // zero entities
  td::BufferSlice buffer(raw);
  td::TlBufferParser parser(&buffer);
  auto object = td::telegram_api::botVerification::fetch(parser);
  if (parser.get_error() != nullptr || object == nullptr) {
    std::fprintf(stderr, "cannot build botVerification\n");
    std::exit(2);
  }
  object->bot_id_ = bot_id;
  object->icon_ = icon;
  object->description_ = td::make_tl_object<td::telegram_api::textWithEntities>(decode_hex(text), parse_entities(entity_spec));
  return object;
}

std::string render_print(const td::BotVerification &verification) {
  td::StringBuilder sb;
  sb << verification;
  return sb.as_cslice().str();
}

std::string render_entities(const std::vector<td::MessageEntity> &entities) {
  if (entities.empty()) {
    return "-";
  }
  std::string out;
  for (const auto &entity : entities) {
    if (!out.empty()) {
      out.push_back(',');
    }
    out += std::to_string(static_cast<int>(entity.type));
    out.push_back(':');
    out += std::to_string(entity.offset);
    out.push_back(':');
    out += std::to_string(entity.length);
  }
  return out;
}

void print_verification(const char *prefix, const td::BotVerification &verification) {
  std::printf("%s valid=%d print=%s bot=%lld icon=%lld text=%s ents=%s\n", prefix,
              static_cast<int>(verification.is_valid()), render_hex(render_print(verification)).c_str(),
              static_cast<long long>(verification.bot_user_id_.get()),
              static_cast<long long>(verification.icon_.get()), render_hex(verification.description_.text).c_str(),
              render_entities(verification.description_.entities).c_str());
}

}  // namespace

int main(int argc, char **argv) {
  std::setvbuf(stdout, nullptr, _IONBF, 0);
  if (argc != 2) {
    std::fprintf(stderr, "usage: bot_verification_probe <script.txt>\n");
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
    if (command == "bv") {
      td::BotVerification verification(make_wire(parse_i64(tokens[1]), parse_i64(tokens[2]), tokens[3], tokens[4]));
      print_verification("bv", verification);
    } else if (command == "bvnull") {
      td::telegram_api::object_ptr<td::telegram_api::botVerification> null_wire;
      td::BotVerification verification(std::move(null_wire));
      print_verification("bvnull", verification);
    } else if (command == "get") {
      auto result =
          td::BotVerification::get_bot_verification(make_wire(parse_i64(tokens[1]), parse_i64(tokens[2]), tokens[3], tokens[4]));
      if (result == nullptr) {
        std::printf("get null=1\n");
      } else {
        print_verification("get", *result);
      }
    } else if (command == "eq") {
      size_t separator = tokens.size();
      for (size_t i = 1; i < tokens.size(); i++) {
        if (tokens[i] == ";;") {
          separator = i;
          break;
        }
      }
      if (separator == tokens.size()) {
        std::fprintf(stderr, "eq needs a ;; separator\n");
        return 2;
      }
      auto make = [](const Slice *spec) {
        return td::BotVerification(make_wire(parse_i64(spec[0]), parse_i64(spec[1]), spec[2], spec[3]));
      };
      auto lhs = make(&tokens[1]);
      auto rhs = make(&tokens[separator + 1]);
      std::printf("eq eq=%d\n", static_cast<int>(lhs == rhs));
    } else if (command == "st") {
      td::BotVerification verification(make_wire(parse_i64(tokens[1]), parse_i64(tokens[2]), tokens[3], tokens[4]));
      auto bytes = td::serialize(verification);
      std::printf("st len=%zu bytes=%s\n", bytes.size(), render_hex(bytes).c_str());
    } else if (command == "p") {
      auto raw = decode_hex(tokens[1]);
      VersionedParser parser{td::Slice(raw)};
      td::BotVerification verification;
      td::parse(verification, parser);
      parser.fetch_end();
      long long error_pos = parser.get_error() == nullptr ? -1 : static_cast<long long>(parser.get_error_pos());
      std::printf("p ok=%d errpos=%lld left=%zu bot=%lld icon=%lld text=%s ents=%s\n",
                  static_cast<int>(parser.get_error() == nullptr), error_pos, parser.get_left_len(),
                  static_cast<long long>(verification.bot_user_id_.get()),
                  static_cast<long long>(verification.icon_.get()),
                  render_hex(verification.description_.text).c_str(),
                  render_entities(verification.description_.entities).c_str());
    } else {
      std::fprintf(stderr, "bad command\n");
      return 2;
    }
  }
  std::fflush(stdout);
  return 0;
}