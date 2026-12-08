// Oracle for `td/telegram/GroupCallMessageLimit.{h,cpp}`, driven by a script.
// No `Td`, no actor, no clock: the whole file is two plain structs over
// `telegram_api::JSONValue` data. Every constructor argument is built here from
// a compact spec, so the file's only inputs are wire JSON objects:
//
//   1. `GroupCallMessageLimit(object_ptr<JSONValue>&&)`: a non-object is
//      LOG(ERROR)-ed and leaves the seven fields at their defaults (all zero,
//      so `is_valid()` is false); inside an object each recognised key is read
//      in the order the members appear -- duplicate keys therefore let the last
//      one win; `stars` goes string -> `to_integer<int64>` or number ->
//      `static_cast<int64>`, then through `StarManager::get_star_count`
//      (clamp to +-2^51, negative -> 0), the three int fields are
//      `static_cast<int32>` of a number, and the three colors are a hex string
//      through `hex_to_integer_safe<uint32>` (`0` for a bad hex or > 0xFFFFFF);
//   2. `basic()`: text 30, colors 9788635/9788635/4786075, every other field 0;
//   3. `is_valid()`: stars >= 0, pin >= 0, text > 0, emoji >= 0 and all three
//      colors in [0, 0xFFFFFF];
//   4. `get_group_call_message_level_object()`: `td_api::groupCallMessageLevel`
//      (class id 994685918) with the seven fields in declaration order;
//   5. `operator==` compares the seven fields; `operator<` compares ONLY
//      `star_count_` and is reversed (`lhs.star_count_ > rhs.star_count_`);
//   6. `GroupCallMessageLimits(object_ptr<JSONValue>&&)`: a non-array (null
//      included) returns with an EMPTY vector; an array keeps the objects that
//      are valid and strictly decreasing in `star_count_` (`!(back < limit)`),
//      then appends `basic()` unless the last entry already has star 0;
//   7. `get_level(star_count)`: the first level with `star >= its stars`,
//      returned as `size - index - 1`; no match is `UNREACHABLE`;
//   8. `get_update_group_call_message_levels_object()`:
//      `td_api::updateGroupCallMessageLevels` (class id -882998951) with the
//      levels in vector order; `operator==` compares the vectors elementwise.
//
// Commands (blank lines and '#' comments are skipped):
//   lim <field>...             an object of `<key>:<spec>` fields; a single
//                              atom (`null`/`true`/`false`/`number`/`string`/
//                              `array`/`object`) is the top-level non-object
//   basic                      GroupCallMessageLimit::basic()
//   cmp <field>... ;; <field>...  operator==/< on two constructed limits
//   limits <elem>[,<elem>...]  an array; the whole argument is a single atom
//                              when it has no ':'/','/'+' (null, number, ...)
//                              elem = '-' null | '!' bool | '?' number |
//                              '#' string | '{}' empty object |
//                              `<key>:<spec>[+<key>:<spec>...]`
//   lvl <star_count>           get_level on the limits built by the last
//                              `limits` (a default empty one before that)
//   lvln <star_count>          prints the value and then compares that same
//                              limits object with itself again (state reuse)
//
//   --check <case>             one fixed case per process, only to see whether
//                              the implementation aborts:
//                              null_limit   -> CHECK(limit != nullptr)
//                              lvl_negative -> basic() then get_level(-1)
//                              lvl_empty    -> default limits then get_level(0)
//                              lvl_null     -> GroupCallMessageLimits(nullptr)
//                                              then get_level(0)
//
// Output (one line per command):
//   lim valid=<d> obj=<id> min=<d> pin=<d> text=<d> emoji=<d> c1=<d> c2=<d> cb=<d>
//   basic valid=... (same shape)
//   cmp eq=<0|1> lt=<0|1> gt=<0|1>
//   limits obj=<id> n=<d>
//   lvl i=<d> min=<d> pin=<d> text=<d> emoji=<d> c1=<d> c2=<d> cb=<d>
//   lvln n=<d> value=<d>
//
// Build from the repo root against a configured C:/projects/td/.td-build:
//   g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -I . -I td/generate/auto -I tdutils
//   -I tdactor -I tdnet -I C:/projects/td/.td-build/tdutils tools/fixtures/group_call_message_limit_probe.cpp
//   -Wl,--start-group C:/projects/td/.td-build/libtdcore.a C:/projects/td/.td-build/libtdapi.a
//   C:/projects/td/.td-build/libtdmtproto.a C:/projects/td/.td-build/tdnet/libtdnet.a
//   C:/projects/td/.td-build/tdtl/libtdtl.a C:/projects/td/.td-build/tde2e/libtde2e.a
//   C:/projects/td/.td-build/tddb/libtddb.a C:/projects/td/.td-build/sqlite/libtdsqlite.a
//   C:/projects/td/.td-build/tdutils/libtdutils.a C:/projects/td/.td-build/tdactor/libtdactor.a
//   -Wl,--end-group -lssl -lcrypto -lz -lws2_32 -lpsapi -lcrypt32 -lsecur32
//   -lmswsock -liphlpapi -ldnsapi -o C:/projects/td/.td-probe/group_call_message_limit_probe.exe

#include "td/telegram/GroupCallMessageLimit.h"

#include "td/telegram/JsonValue.h"
#include "td/telegram/td_api.h"
#include "td/telegram/telegram_api.h"

#include "td/utils/Slice.h"
#include "td/utils/misc.h"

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
  errno = 0;
  char *end = nullptr;
  long long value = std::strtoll(text.c_str(), &end, 10);
  if (end == text.c_str() || *end != '\0') {
    std::fprintf(stderr, "bad integer token\n");
    std::exit(2);
  }
  return value;
}

using JsonPtr = td::telegram_api::object_ptr<td::telegram_api::JSONValue>;

// One value spec: an atom keyword, or `<type>:<payload>`.
JsonPtr parse_value(Slice spec) {
  using namespace td;
  if (spec == "null") {
    return telegram_api::make_object<telegram_api::jsonNull>();
  }
  if (spec == "true") {
    return telegram_api::make_object<telegram_api::jsonBool>(true);
  }
  if (spec == "false") {
    return telegram_api::make_object<telegram_api::jsonBool>(false);
  }
  if (spec == "number") {
    return telegram_api::make_object<telegram_api::jsonNumber>(0.0);
  }
  if (spec == "string") {
    return telegram_api::make_object<telegram_api::jsonString>(string());
  }
  if (spec == "array") {
    return telegram_api::make_object<telegram_api::jsonArray>(vector<telegram_api::object_ptr<telegram_api::JSONValue>>());
  }
  if (spec == "object") {
    return telegram_api::make_object<telegram_api::jsonObject>(
        vector<telegram_api::object_ptr<telegram_api::jsonObjectValue>>());
  }
  if (spec.size() >= 2 && spec[1] == ':') {
    auto type = spec[0];
    auto payload = spec.substr(2);
    if (type == 'n') {
      return telegram_api::make_object<telegram_api::jsonNumber>(
          std::strtod(payload.str().c_str(), nullptr));
    }
    if (type == 's') {
      return telegram_api::make_object<telegram_api::jsonString>(payload.str());
    }
    if (type == 'b') {
      return telegram_api::make_object<telegram_api::jsonBool>(payload != "0");
    }
    if (type == 'z') {
      return telegram_api::make_object<telegram_api::jsonNull>();
    }
    if (type == 'o') {
      return telegram_api::make_object<telegram_api::jsonObject>(
          vector<telegram_api::object_ptr<telegram_api::jsonObjectValue>>());
    }
    if (type == 'a') {
      return telegram_api::make_object<telegram_api::jsonArray>(
          vector<telegram_api::object_ptr<telegram_api::JSONValue>>());
    }
  }
  std::fprintf(stderr, "bad value spec\n");
  std::exit(2);
}

// A member token is `<key>:<value-spec>`.
void add_member(td::vector<td::telegram_api::object_ptr<td::telegram_api::jsonObjectValue>> &members, Slice token) {
  auto colon = token.find(':');
  if (colon == Slice::npos || colon == 0) {
    std::fprintf(stderr, "bad member token\n");
    std::exit(2);
  }
  members.push_back(td::telegram_api::make_object<td::telegram_api::jsonObjectValue>(
      token.substr(0, colon).str(), parse_value(token.substr(colon + 1))));
}

JsonPtr parse_object(const vector<Slice> &field_tokens, size_t begin) {
  using namespace td;
  vector<telegram_api::object_ptr<telegram_api::jsonObjectValue>> members;
  for (size_t i = begin; i < field_tokens.size(); i++) {
    add_member(members, field_tokens[i]);
  }
  return telegram_api::make_object<telegram_api::jsonObject>(std::move(members));
}

// `-` null, `!` bool, `?` number, `#` string, `{}` empty object, else an
// object of `+`-joined `key:spec` fields.
JsonPtr parse_element(Slice spec) {
  using namespace td;
  if (spec == "-") {
    return telegram_api::make_object<telegram_api::jsonNull>();
  }
  if (spec == "!") {
    return telegram_api::make_object<telegram_api::jsonBool>(true);
  }
  if (spec == "?") {
    return telegram_api::make_object<telegram_api::jsonNumber>(0.0);
  }
  if (spec == "#") {
    return telegram_api::make_object<telegram_api::jsonString>(string());
  }
  if (spec == "{}") {
    return telegram_api::make_object<telegram_api::jsonObject>(
        vector<telegram_api::object_ptr<telegram_api::jsonObjectValue>>());
  }
  vector<telegram_api::object_ptr<telegram_api::jsonObjectValue>> members;
  for (auto part : full_split(spec, '+')) {
    add_member(members, part);
  }
  return telegram_api::make_object<telegram_api::jsonObject>(std::move(members));
}

void print_limit(const char *prefix, const td::GroupCallMessageLimit &limit) {
  auto object = limit.get_group_call_message_level_object();
  const td::td_api::Object *base = object.get();
  std::printf("%s valid=%d obj=%d min=%lld pin=%d text=%d emoji=%d c1=%d c2=%d cb=%d\n", prefix,
              static_cast<int>(limit.is_valid()), static_cast<int>(base->get_id()),
              static_cast<long long>(object->min_star_count_), static_cast<int>(object->pin_duration_),
              static_cast<int>(object->max_text_length_), static_cast<int>(object->max_custom_emoji_count_),
              static_cast<int>(object->first_color_), static_cast<int>(object->second_color_),
              static_cast<int>(object->background_color_));
}

void print_limits(const td::GroupCallMessageLimits &limits) {
  auto update = limits.get_update_group_call_message_levels_object();
  const td::td_api::Object *base = update.get();
  std::printf("limits obj=%d n=%d\n", static_cast<int>(base->get_id()),
              static_cast<int>(update->levels_.size()));
  for (size_t i = 0; i < update->levels_.size(); i++) {
    const auto &level = update->levels_[i];
    std::printf("lvl i=%d min=%lld pin=%d text=%d emoji=%d c1=%d c2=%d cb=%d\n", static_cast<int>(i),
                static_cast<long long>(level->min_star_count_), static_cast<int>(level->pin_duration_),
                static_cast<int>(level->max_text_length_), static_cast<int>(level->max_custom_emoji_count_),
                static_cast<int>(level->first_color_), static_cast<int>(level->second_color_),
                static_cast<int>(level->background_color_));
  }
}

void flush_stdout() {
  std::fflush(stdout);
}

}  // namespace

int main(int argc, char **argv) {
  std::setvbuf(stdout, nullptr, _IONBF, 0);
  if (argc == 3 && std::strcmp(argv[1], "--check") == 0) {
    Slice check_case(argv[2]);
    if (check_case == "null_limit") {
      std::printf("before=null\n");
      flush_stdout();
      td::GroupCallMessageLimit limit(nullptr);
      std::printf("after=%d\n", static_cast<int>(limit.is_valid()));
      return 0;
    }
    if (check_case == "lvl_negative") {
      auto limits = td::GroupCallMessageLimits::basic();
      std::printf("before=basic\n");
      flush_stdout();
      std::printf("value=%d\n", static_cast<int>(limits.get_level(-1)));
      return 0;
    }
    if (check_case == "lvl_empty") {
      td::GroupCallMessageLimits limits;
      std::printf("before=empty\n");
      flush_stdout();
      std::printf("value=%d\n", static_cast<int>(limits.get_level(0)));
      return 0;
    }
    if (check_case == "lvl_null") {
      td::GroupCallMessageLimits limits(nullptr);
      std::printf("before=null\n");
      flush_stdout();
      std::printf("value=%d\n", static_cast<int>(limits.get_level(0)));
      return 0;
    }
    std::fprintf(stderr, "unknown check case\n");
    return 2;
  }

  if (argc != 2) {
    std::fprintf(stderr, "usage: group_call_message_limit_probe <script.txt>\n");
    return 2;
  }

  auto script = read_all(argv[1]);
  td::GroupCallMessageLimits current_limits;
  for (auto raw_line : td::full_split(Slice(script), '\n')) {
    auto line = trim_line(raw_line);
    if (line.empty() || line[0] == '#') {
      continue;
    }
    auto tokens = split_tokens(line);
    auto command = tokens[0];
    if (command == "lim") {
      bool atom = tokens.size() == 2 && tokens[1].find(':') == Slice::npos;
      auto limit = atom ? td::GroupCallMessageLimit(parse_value(tokens[1]))
                        : td::GroupCallMessageLimit(parse_object(tokens, 1));
      print_limit("lim", limit);
    } else if (command == "basic") {
      print_limit("basic", td::GroupCallMessageLimit::basic());
    } else if (command == "cmp") {
      size_t separator = tokens.size();
      for (size_t i = 1; i < tokens.size(); i++) {
        if (tokens[i] == ";;") {
          separator = i;
          break;
        }
      }
      if (separator == tokens.size()) {
        std::fprintf(stderr, "cmp needs a ;; separator\n");
        return 2;
      }
      vector<Slice> lhs_tokens(tokens.begin() + 1, tokens.begin() + separator);
      vector<Slice> rhs_tokens(tokens.begin() + separator + 1, tokens.end());
      td::GroupCallMessageLimit lhs(parse_object(lhs_tokens, 0));
      td::GroupCallMessageLimit rhs(parse_object(rhs_tokens, 0));
      std::printf("cmp eq=%d lt=%d gt=%d\n", static_cast<int>(lhs == rhs), static_cast<int>(lhs < rhs),
                  static_cast<int>(rhs < lhs));
    } else if (command == "limits") {
      bool atom = tokens.size() == 2 && tokens[1].find(':') == Slice::npos &&
                  tokens[1].find(',') == Slice::npos && tokens[1].find('+') == Slice::npos;
      if (atom) {
        current_limits = td::GroupCallMessageLimits(parse_value(tokens[1]));
      } else {
        vector<td::telegram_api::object_ptr<td::telegram_api::JSONValue>> elements;
        for (auto part : td::full_split(tokens[1], ',')) {
          elements.push_back(parse_element(part));
        }
        current_limits = td::GroupCallMessageLimits(
            td::telegram_api::make_object<td::telegram_api::jsonArray>(std::move(elements)));
      }
      print_limits(current_limits);
    } else if (command == "lvl") {
      std::printf("lvl n=%lld value=%d\n", static_cast<long long>(parse_i64(tokens[1])),
                  static_cast<int>(current_limits.get_level(parse_i64(tokens[1]))));
    } else if (command == "lvln") {
      auto value = current_limits.get_level(parse_i64(tokens[1]));
      std::printf("lvln n=%lld value=%d\n", static_cast<long long>(parse_i64(tokens[1])),
                  static_cast<int>(value));
    } else {
      std::fprintf(stderr, "bad command\n");
      return 2;
    }
  }
  std::fflush(stdout);
  return 0;
}