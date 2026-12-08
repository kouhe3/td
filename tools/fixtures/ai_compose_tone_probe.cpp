// Oracle for `td/telegram/AiComposeTone.{h,cpp}`, driven by a script.
// No Td, no actor, no clock -- the face is one two-arm constructor, three
// accessors, the input getter and the two `operator==`s:
//
//   * `AiComposeTone(telegram_api::object_ptr<AiComposeTone> &&)` switches on
//     the dynamic id: `aiComposeTone` -> `Type::Custom` and copies all eleven
//     server fields, `aiComposeToneDefault` -> `Type::Default` and copies only
//     `tone_`/`emoji_id_`/`title_`; anything else is `UNREACHABLE`, and a
//     nullptr is a `CHECK(tone_ptr != nullptr)`;
//   * `has_name(name)` is `name == slug_` and nothing else -- the title never
//     enters it; `has_id(id)` is `type_ == Custom && id_ == id`, so a Default
//     tone answers false for every id, its own `id_` (0) included;
//   * `get_input_ai_compose_tone()` maps Default -> `inputAiComposeToneDefault(
//     slug_)` and Custom -> `inputAiComposeToneID(id_, access_hash_)`: the
//     custom slug, title, prompt, installs, author and example are all dropped,
//     and an empty custom slug still sends the ID;
//   * the two clamps in the constructor: `UserId::is_valid()` is
//     `0 < id <= (1 << 40) - 1`, so `-1`, `2^40` and `2^62` are cleared while
//     `2^30` and `2^31` are kept; `CustomEmojiId::is_valid()` is only
//     `id != 0`, so that clamp can never fire (every non-zero emoji id is
//     "valid", `-1` and `2^47` included);
//   * `operator==(AiComposeTone)` compares all eleven data members *including*
//     `type_`, so a Custom and a Default that agree on every other field are
//     unequal -- `eqm` builds exactly that pair;
//   * `AiComposeTones::get_input_ai_compose_tone(name)` over an empty container
//     is the pure name rule: empty -> nullptr, all-base64url characters
//     (`A-Za-z0-9-_`, no length limit, no padding) -> `inputAiComposeToneSlug`,
//     anything else -> 400 "Style not found";
//   * `get_tone_name(id)` over an empty container is always the empty string,
//     and `AiComposeTones() == AiComposeTones()` holds (hash 0, no tones).
//
// Commands (stdin via a script file, one command per line; `#` and blank lines
// are skipped):
//   empty
//       `AiComposeTone()`
//   def <slug> <emoji> <title>
//       from `telegram_api::aiComposeToneDefault` (`tone_`/`emoji_id_`/
//       `title_`)
//   custom <author> <emoji> <slug> <title> <creator> <id> <hash> <installs>
//          <prompt> <from> <fents> <to> <tents>
//       from `telegram_api::aiComposeTone` (thirteen fields, in this order)
//   eqd <slug1> <emoji1> <title1> <slug2> <emoji2> <title2>
//       equality of two Default tones
//   eqc <13 fields> <13 fields>
//       equality of two Custom tones
//   eqm <13 fields>
//       equality of the Custom tone against the Default tone built from the
//       same spec's slug/emoji/title -- the pair that differs in `type_` (and
//       in whatever else the spec leaves non-default)
//   tones_input <name>
//       `AiComposeTones().get_input_ai_compose_tone(name)`
//   tones_name <i64>
//       `AiComposeTones().get_tone_name(id)`
//   tones_eq
//       `AiComposeTones() == AiComposeTones()` and `get_hash()`
//
// Tokens: every string field is `-` (empty), `hex-<hex digits>` (the bytes
// after the prefix) or any other token taken as its own bytes --
// `rust/src/script_tokens.rs`'s `parse_name`, so `hello` is the five letters
// and a title that happens to look like hex is not decoded. Integers are
// decimal and parsed with strtoll (int64); `creator` is `0|1`; `installs` is
// narrowed to int32 by the generated field type, exactly as the constructor
// reads it. Entity lists are the `ai_compose_tone_example` grammar: `-` or a
// comma list of `<kind>:<offset>:<length>` with `<kind>` in bold/italic/
// underline/strikethrough/spoiler/code.
//
// Output (one line per command, stdout only; the constructor's `LOG(ERROR)`
// lines for clamped ids go to stderr and are not part of the criteria):
//   tone <default|custom> slug=<hex> name_slug=<0|1> name_title=<0|1>
//        has_own=<0|1> has_plus=<0|1> name=<hex> in=default:<hex>|id:<i64>:<i64>
//        ctor=<8 hex digits>
//       `name_slug` is `has_name(slug_)`, `name_title` is `has_name(title_)`
//       (false unless title == slug), `has_own` is `has_id` on the tone's own
//       id (0 for Default), `has_plus` on `id + 1`, `name` is `get_name()`;
//       `in=` is the input getter's payload and `ctor=` its dynamic class id.
//       `<hex>` is the raw bytes, `-` when empty.
//   eq=<0|1> ne=<0|1>
//   ti null | ti slug=<hex> ctor=<8 hex digits> | ti error code=<n> msg=<text>
//   tn <hex>
//   teq=<0|1> hash=<i64>
//
// Build from the repo root against a configured C:/projects/td/.td-build (the same
// library group `ai_compose_tone_example_probe.cpp` documents):
//   g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -I . -I td/generate/auto -I tdutils
//   -I tdactor -I tdnet -I C:/projects/td/.td-build/tdutils tools/fixtures/ai_compose_tone_probe.cpp
//   -Wl,--start-group C:/projects/td/.td-build/libtdcore.a C:/projects/td/.td-build/libtdapi.a
//   C:/projects/td/.td-build/libtdmtproto.a C:/projects/td/.td-build/tdnet/libtdnet.a
//   C:/projects/td/.td-build/tdtl/libtdtl.a C:/projects/td/.td-build/tde2e/libtde2e.a
//   C:/projects/td/.td-build/tddb/libtddb.a C:/projects/td/.td-build/sqlite/libtdsqlite.a
//   C:/projects/td/.td-build/tdutils/libtdutils.a C:/projects/td/.td-build/tdactor/libtdactor.a
//   -Wl,--end-group -lssl -lcrypto -lz -lws2_32 -lpsapi -lcrypt32 -lsecur32
//   -lmswsock -liphlpapi -ldnsapi -o C:/projects/td/.td-probe/ai_compose_tone_probe.exe

#include "td/telegram/AiComposeTone.h"

#include "td/telegram/td_api.h"
#include "td/telegram/telegram_api.h"

#include "td/utils/Slice.h"
#include "td/utils/Buffer.h"
#include "td/utils/misc.h"
#include "td/utils/tl_parsers.h"

#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <string>
#include <utility>
#include <vector>

using td::Slice;

namespace {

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

// strtoll, not to_integer: the grammar's integers are int64 decades and the
// corpus carries values whose magnitude does not fit a 32-bit accumulator.
td::int64 parse_i64(Slice token) {
  std::string text = token.str();
  errno = 0;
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

int hex_digit(char c) {
  if (c >= '0' && c <= '9') {
    return c - '0';
  }
  if (c >= 'a' && c <= 'f') {
    return c - 'a' + 10;
  }
  return -1;
}

// `-` is empty, `hex-<digits>` is the bytes after the prefix, and every other
// token is its own bytes (`script_tokens::parse_name`).
std::string parse_name(Slice token) {
  if (token == "-") {
    return std::string();
  }
  if (token.size() > 4 && token.substr(0, 4) == "hex-") {
    token.remove_prefix(4);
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
  return token.str();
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
    // the server's strikethrough entity is `messageEntityStrike`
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

td::telegram_api::object_ptr<td::telegram_api::textWithEntities> make_text(const std::string &text, Slice entity_spec) {
  return td::make_tl_object<td::telegram_api::textWithEntities>(text, parse_entities(entity_spec));
}

td::telegram_api::object_ptr<td::telegram_api::aiComposeToneExample> make_example(const std::string &from,
                                                                                 Slice fents, const std::string &to,
                                                                                 Slice tents) {
  // `aiComposeToneExample` is generated without a field-taking or default
  // constructor (only `fetch` and the move constructor), so the two
  // `textWithEntities` fields are assigned after parsing an empty skeleton.
  // `fetch` does not consume the outer constructor id (its caller does), so
  // the skeleton is two boxed texts: `textWithEntities::ID`, an empty string,
  // the TL vector constructor `481674261` and a zero count.
  const td::int32 parts[4] = {td::telegram_api::textWithEntities::ID, 0, 481674261, 0};
  std::string skeleton(reinterpret_cast<const char *>(parts), sizeof(parts));
  skeleton.append(skeleton);
  td::BufferSlice buffer(skeleton);
  td::TlBufferParser parser(&buffer);
  auto example = td::telegram_api::aiComposeToneExample::fetch(parser);
  parser.fetch_end();
  if (parser.get_error() != nullptr) {
    std::fprintf(stderr, "skeleton parse error: %s\n", parser.get_error());
    std::exit(2);
  }
  example->from_ = make_text(from, fents);
  example->to_ = make_text(to, tents);
  return example;
}

// `aiComposeToneDefault` has no default constructor either, so it is parsed
// from a skeleton too: empty string (length byte 1 + terminator, padded to
// four), a zero int64 and another empty string. Its fields are then assigned.
td::telegram_api::object_ptr<td::telegram_api::aiComposeToneDefault> make_default(const std::string &slug,
                                                                                 td::int64 emoji_id,
                                                                                 const std::string &title) {
  std::string skeleton;
  skeleton.reserve(16);
  skeleton.push_back(1);
  skeleton.append(3, '\0');
  skeleton.append(8, '\0');
  skeleton.push_back(1);
  skeleton.append(3, '\0');
  td::BufferSlice buffer(skeleton);
  td::TlBufferParser parser(&buffer);
  auto tone = td::telegram_api::aiComposeToneDefault::fetch(parser);
  parser.fetch_end();
  if (parser.get_error() != nullptr) {
    std::fprintf(stderr, "skeleton parse error: %s\n", parser.get_error());
    std::exit(2);
  }
  auto result = td::telegram_api::move_object_as<td::telegram_api::aiComposeToneDefault>(tone);
  result->tone_ = slug;
  result->emoji_id_ = emoji_id;
  result->title_ = title;
  return result;
}

td::telegram_api::object_ptr<td::telegram_api::aiComposeTone> make_custom(td::int64 author_id, td::int64 emoji_id,
                                                                         const std::string &slug,
                                                                         const std::string &title, bool creator,
                                                                         td::int64 id, td::int64 access_hash,
                                                                         td::int64 installs,
                                                                         const std::string &prompt,
                                                                         const std::string &from, Slice fents,
                                                                         const std::string &to, Slice tents) {
  auto tone = td::make_tl_object<td::telegram_api::aiComposeTone>();
  tone->creator_ = creator;
  tone->id_ = id;
  tone->access_hash_ = access_hash;
  tone->slug_ = slug;
  tone->title_ = title;
  tone->emoji_id_ = emoji_id;
  tone->prompt_ = prompt;
  tone->installs_count_ = static_cast<td::int32>(installs);
  tone->author_id_ = author_id;
  tone->example_english_ = make_example(from, fents, to, tents);
  return tone;
}

struct CustomSpec {
  td::int64 author_id;
  td::int64 emoji_id;
  std::string slug;
  std::string title;
  bool creator;
  td::int64 id;
  td::int64 access_hash;
  td::int64 installs;
  std::string prompt;
  std::string from;
  Slice fents;
  std::string to;
  Slice tents;
};

void require_token_count(const std::vector<Slice> &tokens, size_t count) {
  if (tokens.size() != count) {
    std::fprintf(stderr, "bad token count %zu for %s\n", tokens.size(), tokens[0].str().c_str());
    std::exit(2);
  }
}

// The thirteen-field spec, in the documented order.
CustomSpec read_custom(const std::vector<Slice> &tokens, size_t base) {
  return CustomSpec{parse_i64(tokens[base]),
                    parse_i64(tokens[base + 1]),
                    parse_name(tokens[base + 2]),
                    parse_name(tokens[base + 3]),
                    parse_i64(tokens[base + 4]) != 0,
                    parse_i64(tokens[base + 5]),
                    parse_i64(tokens[base + 6]),
                    parse_i64(tokens[base + 7]),
                    parse_name(tokens[base + 8]),
                    parse_name(tokens[base + 9]),
                    tokens[base + 10],
                    parse_name(tokens[base + 11]),
                    tokens[base + 12]};
}

td::AiComposeTone build_custom(const CustomSpec &spec) {
  return td::AiComposeTone(make_custom(spec.author_id, spec.emoji_id, spec.slug, spec.title, spec.creator, spec.id,
                                       spec.access_hash, spec.installs, spec.prompt, spec.from, spec.fents, spec.to,
                                       spec.tents));
}

td::AiComposeTone build_default(const CustomSpec &spec) {
  return td::AiComposeTone(make_default(spec.slug, spec.emoji_id, spec.title));
}

std::string hex_or_dash(const std::string &bytes) {
  if (bytes.empty()) {
    return "-";
  }
  std::string out;
  out.reserve(bytes.size() * 2);
  const char *digits = "0123456789abcdef";
  for (char c : bytes) {
    auto byte = static_cast<unsigned char>(c);
    out.push_back(digits[byte >> 4]);
    out.push_back(digits[byte & 15]);
  }
  return out;
}

int object_id(const td::TlObject *object) {
  return object == nullptr ? 0 : static_cast<int>(object->get_id());
}

void print_tone(const char *kind, const td::AiComposeTone &tone, td::int64 own_id, td::int64 plus_id,
                const std::string &slug, const std::string &title) {
  auto input = tone.get_input_ai_compose_tone();
  int ctor = object_id(input.get());
  std::string in;
  if (ctor == td::telegram_api::inputAiComposeToneDefault::ID) {
    in = "default:" + hex_or_dash(static_cast<const td::telegram_api::inputAiComposeToneDefault &>(*input).tone_);
  } else if (ctor == td::telegram_api::inputAiComposeToneID::ID) {
    const auto &by_id = static_cast<const td::telegram_api::inputAiComposeToneID &>(*input);
    in = "id:" + std::to_string(by_id.id_) + ":" + std::to_string(by_id.access_hash_);
  } else {
    in = "other";
  }
  std::printf("tone %s slug=%s name_slug=%d name_title=%d has_own=%d has_plus=%d name=%s in=%s ctor=%08x\n", kind,
              hex_or_dash(slug).c_str(), static_cast<int>(tone.has_name(slug)),
              static_cast<int>(tone.has_name(title)), static_cast<int>(tone.has_id(own_id)),
              static_cast<int>(tone.has_id(plus_id)), hex_or_dash(tone.get_name()).c_str(), in.c_str(),
              static_cast<unsigned>(ctor));
}

void print_tones_input(const std::string &name) {
  td::AiComposeTones tones;
  auto result = tones.get_input_ai_compose_tone(name);
  if (result.is_error()) {
    std::printf("ti error code=%d msg=%s\n", result.error().code(), result.error().message().c_str());
    return;
  }
  auto input = result.move_as_ok();
  if (input == nullptr) {
    std::printf("ti null\n");
    return;
  }
  int ctor = object_id(input.get());
  if (ctor == td::telegram_api::inputAiComposeToneSlug::ID) {
    std::printf("ti slug=%s ctor=%08x\n",
                hex_or_dash(static_cast<const td::telegram_api::inputAiComposeToneSlug &>(*input).slug_).c_str(),
                static_cast<unsigned>(ctor));
    return;
  }
  std::printf("ti other ctor=%08x\n", static_cast<unsigned>(ctor));
}

}  // namespace

int main(int argc, char **argv) {
  std::setvbuf(stdout, nullptr, _IONBF, 0);
  if (argc == 3 && std::strcmp(argv[1], "--check") == 0) {
    Slice check_case(argv[2]);
    if (check_case == "null") {
      // the constructor's CHECK(tone_ptr != nullptr)
      td::AiComposeTone tone{td::telegram_api::object_ptr<td::telegram_api::AiComposeTone>()};
      std::printf("survived in=%d\n", object_id(tone.get_input_ai_compose_tone().get()));
      std::fflush(stdout);
      return 0;
    }
    std::fprintf(stderr, "unknown check case\n");
    return 2;
  }
  if (argc != 2) {
    std::fprintf(stderr, "usage: ai_compose_tone_probe <script.txt>\n");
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
    if (command == "empty") {
      require_token_count(tokens, 1);
      td::AiComposeTone tone;
      print_tone("default", tone, 0, 1, std::string(), std::string());
    } else if (command == "def") {
      require_token_count(tokens, 4);
      auto slug = parse_name(tokens[1]);
      auto emoji_id = parse_i64(tokens[2]);
      auto title = parse_name(tokens[3]);
      td::AiComposeTone tone(make_default(slug, emoji_id, title));
      print_tone("default", tone, 0, 1, slug, title);
    } else if (command == "custom") {
      require_token_count(tokens, 14);
      auto spec = read_custom(tokens, 1);
      auto tone = build_custom(spec);
      print_tone("custom", tone, spec.id, spec.id + 1, spec.slug, spec.title);
    } else if (command == "eqd") {
      require_token_count(tokens, 7);
      auto left = td::AiComposeTone(make_default(parse_name(tokens[1]), parse_i64(tokens[2]), parse_name(tokens[3])));
      auto right =
          td::AiComposeTone(make_default(parse_name(tokens[4]), parse_i64(tokens[5]), parse_name(tokens[6])));
      std::printf("eq=%d ne=%d\n", static_cast<int>(left == right), static_cast<int>(left != right));
    } else if (command == "eqc") {
      require_token_count(tokens, 27);
      auto left = build_custom(read_custom(tokens, 1));
      auto right = build_custom(read_custom(tokens, 14));
      std::printf("eq=%d ne=%d\n", static_cast<int>(left == right), static_cast<int>(left != right));
    } else if (command == "eqm") {
      require_token_count(tokens, 14);
      auto spec = read_custom(tokens, 1);
      auto custom = build_custom(spec);
      auto def = build_default(spec);
      std::printf("eq=%d ne=%d\n", static_cast<int>(custom == def), static_cast<int>(custom != def));
    } else if (command == "tones_input") {
      require_token_count(tokens, 2);
      print_tones_input(parse_name(tokens[1]));
    } else if (command == "tones_name") {
      require_token_count(tokens, 2);
      td::AiComposeTones tones;
      std::printf("tn %s\n", hex_or_dash(tones.get_tone_name(parse_i64(tokens[1]))).c_str());
    } else if (command == "tones_eq") {
      require_token_count(tokens, 1);
      td::AiComposeTones left;
      td::AiComposeTones right;
      std::printf("teq=%d hash=%lld\n", static_cast<int>(left == right),
                  static_cast<long long>(left.get_hash()));
    } else {
      std::fprintf(stderr, "unknown command %s\n", command.str().c_str());
      return 2;
    }
  }
  return 0;
}