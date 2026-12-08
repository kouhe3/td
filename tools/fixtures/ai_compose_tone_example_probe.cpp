// Oracle for `td/telegram/AiComposeToneExample.{h,cpp}`, driven by a script.
// No Td, no actor, no clock -- the face is two `FormattedText`s and three rules:
//
//   1. the object constructor runs `example->from_` and `example->to_` (both
//      `object_ptr<textWithEntities>`) independently through
//      `get_formatted_text(nullptr, ..., skip_media_timestamps = true,
//      skip_trim = false, "AiComposeToneExample from"/"... to")`; a nullptr
//      example leaves both `FormattedText`s default (empty text, no entities);
//   2. `is_empty()` is `from_text_.is_empty() && to_text_.is_empty()` -- an
//      AND, so `from` empty with `to` non-empty is NOT empty and the object is
//      still built with an empty source text;
//   3. `get_text_composition_style_example_object()` returns nullptr iff
//      `is_empty()`, otherwise `td_api::textCompositionStyleExample(
//      get_formatted_text_object(nullptr, from, true, -1),
//      get_formatted_text_object(nullptr, to, true, -1))`;
//   4. `operator==` is `from_text_ == rhs.from_text_ && to_text_ == rhs.to_text_`,
//      and `FormattedText::operator==` compares the text bytes AND the entity
//      vectors, so equal texts with different entities are different examples.
//
// The `UserManager` argument is nullptr on every call. That is safe on the
// paths this grammar reaches: `get_message_entities` only dereferences it for
// `messageEntityMentionName`, and `MessageEntity::get_text_entity_object` has
// the same explicit nullptr branch (`MessageEntity.cpp:3995`, `:180`). The
// grammar cannot build a mention-name or custom-emoji entity, so no other
// UserManager use is reachable.
//
// Commands (stdin via a script file, one command per line; `#` and blank lines
// are skipped):
//   ace <from> <fents> <to> <tents>
//       build `telegram_api::aiComposeToneExample` with a `textWithEntities`
//       on each side, construct `td::AiComposeToneExample` from it and print
//       the results
//   acenull
//       the default constructor `AiComposeToneExample()`
//   cmp <fromA> <fentsA> <toA> <tentsA> <fromB> <fentsB> <toB> <tentsB>
//       build two examples and print `operator==` / `operator!=`
//
// Payload tokens (`<from>`, `<to>`): `-` is the empty byte string, `hex-<hex>`
// is the hex digits after the prefix, and a bare even-length hex string is the
// same bytes without the prefix -- the `hex-` convention `rust/src/script_tokens.rs`
// documents, kept both ways because a hex token can never begin with `hex-`
// (no `x` digit).
//
// Both `textWithEntities` fields are always present (`from_` and `to_` are
// non-optional TL fields, and an empty payload builds an empty text rather than
// a nullptr), so `get_formatted_text`'s `text_with_entities == nullptr` early
// return is unreachable for this grammar.
//
// Entity tokens (`<fents>`, `<tents>`): `-` for no entities, or a comma list of
// `<kind>:<offset>:<length>`, where `<kind>` is one of `bold`, `italic`,
// `underline`, `strikethrough`, `spoiler`, `code` and the numbers are parsed
// with strtoll (INT32_MIN/MAX survive). The offset and length are the TL
// fields, i.e. UTF-16 units with the same int32 range the server sends; the
// probe builds the matching `telegram_api::messageEntity*` object, so
// `get_message_entities` performs its real generic work.
//
// Output (one line per command, stdout only; the `LOG(ERROR)` text of the
// invalid-UTF-8 / invalid-entity fallbacks goes to stderr and is not part of
// the criteria):
//   ace empty=<0|1> obj=null
//       the object getter returned nullptr; `empty` is the public `is_empty()`
//       read back on the same instance
//   ace empty=0 obj=<int32 class id> from=<hex> fent=<n> to=<hex> tent=<n>
//       read back through the returned `textCompositionStyleExample`: the two
//       inner `formattedText` texts are printed as hex (exact bytes, so NUL,
//       non-ASCII and invalid UTF-8 survive) together with their entity
//       counts, which is what `get_formatted_text_object` hands out
//   cmp eq=<0|1> ne=<0|1>
//
// Two measurement notes:
//   * the entity *contents* (offsets, lengths, kinds) are only observable
//     through `cmp`, because the criteria's narration line prints counts. That
//     is deliberate: the face's object exposes a `formattedText` vector and
//     nothing else, and `cmp` compares `FormattedText` vectors element by
//     element, so `bold:0:2` vs `bold:0:3` and `bold:0:2` vs `italic:0:2` are
//     distinguishable rows.
//   * `get_formatted_text`'s error fallback (a rejected entity) re-scans the
//     text with `find_entities(text, true, true)`. That scan is NOT mirrored by
//     this lane; its corpus rows keep the fallback texts free of every pattern
//     the scan recognises (no `@`, `#`, `$`, `+`, no URL/date/digit run), so a
//     found entity there would show up as a `fent`/`tent` mismatch against the
//     Rust side instead of being papered over. A text that *does* contain a
//     recognisable pattern together with a rejected entity is `unmeasured`.
//   * `clean_input_string_with_entities` has two `CHECK`-abort paths (an entity
//     beginning or ending in the middle of a UTF-16 surrogate pair). The corpus
//     never places an entity boundary between the halves of a 4-byte symbol, so
//     there is no abort pair (`CHECK_CASES` is empty).
//
// Build from the repo root against a configured C:/projects/td/.td-build (the same
// library group `terms_of_service_probe.cpp` documents; tddb + sqlite are
// needed because MessageEntity.cpp pulls the binlog/SQLite subsystems):
//   g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -I . -I td/generate/auto -I tdutils
//   -I tdactor -I tdnet -I C:/projects/td/.td-build/tdutils tools/fixtures/ai_compose_tone_example_probe.cpp
//   -Wl,--start-group C:/projects/td/.td-build/libtdcore.a C:/projects/td/.td-build/libtdapi.a
//   C:/projects/td/.td-build/libtdmtproto.a C:/projects/td/.td-build/tdnet/libtdnet.a
//   C:/projects/td/.td-build/tdtl/libtdtl.a C:/projects/td/.td-build/tde2e/libtde2e.a
//   C:/projects/td/.td-build/tddb/libtddb.a C:/projects/td/.td-build/sqlite/libtdsqlite.a
//   C:/projects/td/.td-build/tdutils/libtdutils.a C:/projects/td/.td-build/tdactor/libtdactor.a
//   -Wl,--end-group -lssl -lcrypto -lz -lws2_32 -lpsapi -lcrypt32 -lsecur32
//   -lmswsock -liphlpapi -ldnsapi -o C:/projects/td/.td-probe/ai_compose_tone_example_probe.exe

#include "td/telegram/AiComposeToneExample.hpp"

#include "td/telegram/td_api.h"
#include "td/telegram/telegram_api.h"

#include "td/utils/Slice.h"
#include "td/utils/Buffer.h"
#include "td/utils/misc.h"
#include "td/utils/tl_parsers.h"

#include <cstdio>
#include <cstdlib>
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

// strtoll, not to_integer: the corpus contains INT32_MIN/MAX offsets, whose
// magnitude does not fit in a positive 32-bit accumulator.
td::int32 parse_i32(Slice token) {
  std::string text = token.str();
  errno = 0;
  char *end = nullptr;
  long long value = std::strtoll(text.c_str(), &end, 10);
  if (end == text.c_str() || *end != '\0') {
    std::fprintf(stderr, "bad integer token\n");
    std::exit(2);
  }
  return static_cast<td::int32>(value);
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

// `-` is empty, `hex-<digits>` is the bytes after the prefix, and a bare hex
// string is the same bytes: a hex token can never start with `hex-`, so the
// two forms cannot be confused.
std::string decode_hex(Slice token) {
  if (token == "-") {
    return std::string();
  }
  if (token.size() > 4 && token.substr(0, 4) == "hex-") {
    token.remove_prefix(4);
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

// The grammar's entity list, straight into the TL objects the server would
// send; `get_message_entities` then does its real conversion.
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

td::telegram_api::object_ptr<td::telegram_api::aiComposeToneExample> make_example(std::string from, Slice fents,
                                                                                 std::string to, Slice tents) {
  // `aiComposeToneExample` is generated without a field-taking or default
  // constructor (only `fetch` and the move constructor), so the two
  // `textWithEntities` fields are assigned after parsing an empty skeleton.
  // `fetch` does not consume the outer constructor id (its caller does), so
  // the skeleton is two boxed texts: `textWithEntities::ID`, an empty string,
  // the TL vector constructor `481674261` and a zero count. The payloads
  // never go through `TlBufferParser`, whose `fetch_string` sanitizes NUL bytes
  // and invalid UTF-8 -- both are exactly what this lane feeds in.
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
  example->from_ = make_text(std::move(from), fents);
  example->to_ = make_text(std::move(to), tents);
  return example;
}

void print_hex(const std::string &bytes) {
  for (char c : bytes) {
    std::printf("%02x", static_cast<unsigned>(static_cast<unsigned char>(c)));
  }
}

void print_ace(const td::AiComposeToneExample &example) {
  auto object = example.get_text_composition_style_example_object();
  if (object == nullptr) {
    std::printf("ace empty=%d obj=null\n", static_cast<int>(example.is_empty()));
    return;
  }
  // The generated `get_id()` override is private; call the public TlObject one
  // so the printed id is the virtual, dynamic one.
  std::printf("ace empty=%d obj=%d from=", static_cast<int>(example.is_empty()),
              static_cast<int>(static_cast<const td::TlObject &>(*object).get_id()));
  print_hex(object->source_text_->text_);
  std::printf(" fent=%d to=", static_cast<int>(object->source_text_->entities_.size()));
  print_hex(object->result_text_->text_);
  std::printf(" tent=%d\n", static_cast<int>(object->result_text_->entities_.size()));
}

}  // namespace

int main(int argc, char **argv) {
  std::setvbuf(stdout, nullptr, _IONBF, 0);
  if (argc != 2) {
    std::fprintf(stderr, "usage: ai_compose_tone_example_probe <script.txt>\n");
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
    if (command == "ace") {
      if (tokens.size() != 5) {
        std::fprintf(stderr, "bad ace command\n");
        return 2;
      }
      auto from = decode_hex(tokens[1]);
      auto to = decode_hex(tokens[3]);
      td::AiComposeToneExample example(make_example(std::move(from), tokens[2], std::move(to), tokens[4]));
      print_ace(example);
    } else if (command == "acenull") {
      if (tokens.size() != 1) {
        std::fprintf(stderr, "bad acenull command\n");
        return 2;
      }
      td::AiComposeToneExample example;
      print_ace(example);
    } else if (command == "cmp") {
      if (tokens.size() != 9) {
        std::fprintf(stderr, "bad cmp command\n");
        return 2;
      }
      auto from_a = decode_hex(tokens[1]);
      auto to_a = decode_hex(tokens[3]);
      auto from_b = decode_hex(tokens[5]);
      auto to_b = decode_hex(tokens[7]);
      td::AiComposeToneExample lhs(make_example(std::move(from_a), tokens[2], std::move(to_a), tokens[4]));
      td::AiComposeToneExample rhs(make_example(std::move(from_b), tokens[6], std::move(to_b), tokens[8]));
      std::printf("cmp eq=%d ne=%d\n", static_cast<int>(lhs == rhs), static_cast<int>(lhs != rhs));
    } else {
      std::fprintf(stderr, "bad command\n");
      return 2;
    }
  }
  std::fflush(stdout);
  return 0;
}