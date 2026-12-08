// Oracle for `td/telegram/FactCheck.{h,cpp}` and the `store`/`parse` templates
// in `td/telegram/FactCheck.hpp`, driven by a script.
// No `Td`, no actor, no clock for the judged half: the static factory
// `get_fact_check`, the `update_from` state transition, `is_empty`, the object
// getter, `operator==` and the TL wire. `add_dependencies` only touches the
// private user set of `Dependencies`.
//
// The real call sites are `LogEventStorer*`/`LogEventParser`, but all three
// constructors call `G()`, which CHECKs for a live `Global` actor
// (`td/telegram/Global.h:914-919`) -- a standalone probe would abort. `st`/`p`
// therefore use `td::serialize` over the bare storers and a `TlParser` with the
// `version()` shim below; `FactCheck::store`/`parse` themselves never consult
// the version, but `FormattedText` may in other objects, so the shim stays.
// `store` starts with `CHECK(!is_empty())`, which is an abort pair and is not
// driven here.
//
// What the .cpp does:
//   * `get_fact_check` returns nullptr on `is_bot || fact_check == nullptr ||
//     fact_check->hash_ == 0`, otherwise copies `country_` (the `flags_` bit
//     plays no part), runs `get_formatted_text(user_manager, text_, true,
//     false, "factCheck")`, then copies `hash_` and `need_check_`;
//   * `update_from` copies `country_code_` and `text_` and clears `need_check_`
//     only when `need_check_ && !old_fact_check.need_check_ && hash_ ==
//     old_fact_check.hash_`; otherwise it does nothing;
//   * `is_empty()` is `hash_ == 0`, independent of text and country;
//   * `get_fact_check_object()` is nullptr when `is_empty() || need_check_`,
//     otherwise `factCheck(formattedText(text_), country_code_)`;
//   * `operator==` conjoins `country_code_`, `text_`, `hash_` and `need_check_`
//     (and `FormattedText::operator==` compares both text bytes and entities).
//
// Commands (blank lines and '#' comments skipped):
//   get <is_bot> <hash> <need_check> <country-hex> <text-hex> <entity-spec>
//   getnull <is_bot>
//   mk <hash> <need_check> <country-hex> <text-hex> <entity-spec>
//   upd <five tokens> ;; <five tokens>        # first `update_from(second)`
//   eq <five tokens> ;; <five tokens>
//   st <hash> <need_check> <country-hex> <text-hex> <entity-spec>
//   p <wire-hex>
//
// Payloads are `-` (empty) or a bare even-length hex string; entity lists are
// `-` or `<kind>:<offset>:<length>` comma lists with the six kinds the shared
// grammar can build (`bold`, `italic`, `underline`, `strikethrough`, `spoiler`,
// `code`), exactly as `ai_compose_tone_example_probe.cpp` feeds them.
//
// Output (one line per command):
//   get null=1
//   get null=0 empty=<0|1> need=<0|1> hash=<d> country=<hex> text=<hex>
//       ents=<type:int>:<off>:<len>,... obj=null
//   get ... obj=<int32 class id> ocountry=<hex> otext=<hex> oent=<n>
//   (same for mk, with the command name as prefix; upd prints the five fields
//    of the left object after `update_from`; eq prints `eq eq=<0|1>`;
//    st prints `st len=<n> bytes=<hex>`;
//    p prints `p ok=<0|1> errpos=<n> left=<n> need=<0|1> hash=<d> country=<hex>
//    text=<hex> ents=<...>`)
//
// Build from the repo root against a configured C:/projects/td/.td-build:
//   g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -fno-access-control -I . -I td/generate/auto -I tdutils
//   -I tdactor -I tdnet -I C:/projects/td/.td-build/tdutils tools/fixtures/fact_check_probe.cpp
//   -Wl,--start-group C:/projects/td/.td-build/libtdcore.a C:/projects/td/.td-build/libtdapi.a
//   C:/projects/td/.td-build/libtdmtproto.a C:/projects/td/.td-build/tdnet/libtdnet.a
//   C:/projects/td/.td-build/tdtl/libtdtl.a C:/projects/td/.td-build/tde2e/libtde2e.a
//   C:/projects/td/.td-build/tddb/libtddb.a C:/projects/td/.td-build/sqlite/libtdsqlite.a
//   C:/projects/td/.td-build/tdutils/libtdutils.a C:/projects/td/.td-build/tdactor/libtdactor.a
//   -Wl,--end-group -lssl -lcrypto -lz -lws2_32 -lpsapi -lcrypt32 -lsecur32
//   -lmswsock -liphlpapi -ldnsapi -o C:/projects/td/.td-probe/fact_check_probe.exe

#include "td/telegram/MessageEntity.h"
#include "td/telegram/MessageEntity.hpp"
#include "td/telegram/Version.h"
#include "td/telegram/td_api.h"
#include "td/telegram/telegram_api.h"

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

// `FactCheck` keeps its fields in the implicit private section of the class
// (there is no `private:` keyword), so `#define private public` cannot reach
// them and `#define class struct` would break the `template <class StorerT>`
// lines. The probe is built with `-fno-access-control` instead.
#include "td/telegram/FactCheck.h"
#include "td/telegram/FactCheck.hpp"

namespace {

using td::Slice;
using td::string;
using td::vector;

// `LogEventParser` without the `Global` context: the storer/parser wrappers all
// call `G()`, and `UserId::parse` (reached through `FormattedText`) needs
// `version()` to pick the 8-byte branch.
struct VersionedParser : td::TlParser {
  using td::TlParser::TlParser;
  td::int32 version() const {
    return static_cast<td::int32>(td::Version::Next) - 1;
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

bool parse_bool(Slice token) {
  if (token == "0" || token == "1") {
    return token == "1";
  }
  std::fprintf(stderr, "expected 0 or 1\n");
  std::exit(2);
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

td::telegram_api::object_ptr<td::telegram_api::textWithEntities> make_text(std::string text, Slice entity_spec) {
  return td::make_tl_object<td::telegram_api::textWithEntities>(text, parse_entities(entity_spec));
}

struct Spec {
  td::int64 hash = 0;
  bool need_check = false;
  std::string country;
  std::string text;
  std::string entities;  // kept as the raw spec token
};

Spec parse_spec(const Slice *tokens) {
  Spec spec;
  spec.hash = parse_i64(tokens[0]);
  spec.need_check = parse_bool(tokens[1]);
  spec.country = decode_hex(tokens[2]);
  spec.text = decode_hex(tokens[3]);
  spec.entities = tokens[4].str();
  return spec;
}

td::FactCheck make_fact_check(const Spec &spec) {
  td::FactCheck result;
  result.hash_ = spec.hash;
  result.need_check_ = spec.need_check;
  result.country_code_ = spec.country;
  result.text_ = td::get_formatted_text(nullptr, make_text(spec.text, spec.entities), true, false, "factCheck");
  return result;
}

td::telegram_api::object_ptr<td::telegram_api::factCheck> make_wire_object(const Spec &spec) {
  auto object = td::make_tl_object<td::telegram_api::factCheck>();
  object->flags_ = 0;
  object->need_check_ = spec.need_check;
  object->country_ = spec.country;
  object->text_ = make_text(spec.text, spec.entities);
  object->hash_ = spec.hash;
  return object;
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

// Print the five readable fields, then the object getter result.
void print_fact_check(const char *prefix, const td::FactCheck &fact_check) {
  std::printf("%s null=0 empty=%d need=%d hash=%lld country=%s text=%s ents=%s", prefix,
              static_cast<int>(fact_check.is_empty()), static_cast<int>(fact_check.need_check_),
              static_cast<long long>(fact_check.hash_), render_hex(fact_check.country_code_).c_str(),
              render_hex(fact_check.text_.text).c_str(), render_entities(fact_check.text_.entities).c_str());
  auto object = fact_check.get_fact_check_object(nullptr);
  if (object == nullptr) {
    std::printf(" obj=null\n");
    return;
  }
  std::printf(" obj=%d ocountry=%s otext=%s oent=%zu\n",
              static_cast<int>(static_cast<const td::TlObject &>(*object).get_id()),
              render_hex(object->country_code_).c_str(),
              render_hex(object->text_ == nullptr ? Slice() : Slice(object->text_->text_)).c_str(),
              object->text_ == nullptr ? 0 : object->text_->entities_.size());
}

size_t find_separator(const vector<Slice> &tokens) {
  for (size_t i = 1; i < tokens.size(); i++) {
    if (tokens[i] == ";;") {
      return i;
    }
  }
  std::fprintf(stderr, "needs a ;; separator\n");
  std::exit(2);
}

}  // namespace

int main(int argc, char **argv) {
  std::setvbuf(stdout, nullptr, _IONBF, 0);
  if (argc != 2) {
    std::fprintf(stderr, "usage: fact_check_probe <script.txt>\n");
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
    if (command == "get") {
      bool is_bot = parse_bool(tokens[1]);
      Spec spec;
      spec.hash = parse_i64(tokens[2]);
      spec.need_check = parse_bool(tokens[3]);
      spec.country = decode_hex(tokens[4]);
      spec.text = decode_hex(tokens[5]);
      spec.entities = tokens[6].str();
      auto fact_check = td::FactCheck::get_fact_check(nullptr, make_wire_object(spec), is_bot);
      if (fact_check == nullptr) {
        std::printf("get null=1\n");
      } else {
        print_fact_check("get", *fact_check);
      }
    } else if (command == "getnull") {
      bool is_bot = parse_bool(tokens[1]);
      auto fact_check = td::FactCheck::get_fact_check(nullptr, nullptr, is_bot);
      std::printf("getnull null=%d\n", static_cast<int>(fact_check == nullptr));
    } else if (command == "mk") {
      auto fact_check = make_fact_check(parse_spec(&tokens[1]));
      print_fact_check("mk", fact_check);
    } else if (command == "upd") {
      auto separator = find_separator(tokens);
      auto lhs = make_fact_check(parse_spec(&tokens[1]));
      auto rhs = make_fact_check(parse_spec(&tokens[separator + 1]));
      lhs.update_from(rhs);
      std::printf("upd need=%d hash=%lld country=%s text=%s ents=%s\n", static_cast<int>(lhs.need_check_),
                  static_cast<long long>(lhs.hash_), render_hex(lhs.country_code_).c_str(),
                  render_hex(lhs.text_.text).c_str(), render_entities(lhs.text_.entities).c_str());
    } else if (command == "eq") {
      auto separator = find_separator(tokens);
      auto lhs = make_fact_check(parse_spec(&tokens[1]));
      auto rhs = make_fact_check(parse_spec(&tokens[separator + 1]));
      std::printf("eq eq=%d\n", static_cast<int>(lhs == rhs));
    } else if (command == "st") {
      auto fact_check = make_fact_check(parse_spec(&tokens[1]));
      auto bytes = td::serialize(fact_check);
      std::printf("st len=%zu bytes=%s\n", bytes.size(), render_hex(bytes).c_str());
    } else if (command == "p") {
      auto raw = decode_hex(tokens[1]);
      VersionedParser parser{td::Slice(raw)};
      td::FactCheck fact_check;
      td::parse(fact_check, parser);
      parser.fetch_end();
      long long error_pos = parser.get_error() == nullptr ? -1 : static_cast<long long>(parser.get_error_pos());
      std::printf("p ok=%d errpos=%lld left=%zu need=%d hash=%lld country=%s text=%s ents=%s\n",
                  static_cast<int>(parser.get_error() == nullptr), error_pos, parser.get_left_len(),
                  static_cast<int>(fact_check.need_check_), static_cast<long long>(fact_check.hash_),
                  render_hex(fact_check.country_code_).c_str(), render_hex(fact_check.text_.text).c_str(),
                  render_entities(fact_check.text_.entities).c_str());
    } else {
      std::fprintf(stderr, "bad command\n");
      return 2;
    }
  }
  std::fflush(stdout);
  return 0;
}