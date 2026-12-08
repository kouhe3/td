// Oracle for `td/telegram/TermsOfService.{h,cpp}`, driven by a script.
// No Td, no actor, no clock -- the face is four fields and one emptiness rule:
//
//   1. the object constructor copies `id_ = terms->id_->data_` -- the **raw
//      `data_` bytes** of the `dataJSON` object, not any parsed JSON -- then
//      runs the text through `get_formatted_text(nullptr, ...)`;
//   2. when the resulting `FormattedText::is_empty()` (which is ONLY
//      `text.empty()`, entities never enter it) the constructor clears the id
//      with `id_.clear()`; so a non-empty id with empty text loses its id;
//   3. `min_user_age_ = terms->min_age_confirm_` with **no**
//      `MIN_AGE_CONFIRM_MASK` check, and `show_popup_ = terms->popup_`;
//   4. `get_terms_of_service_object()` returns nullptr iff `id_` is empty,
//      otherwise `td_api::termsOfService(formatted_text_object, min_user_age,
//      show_popup)`.
//
// The `UserManager` argument is nullptr on both calls. That is safe on every
// path reachable with empty server entities: `get_message_entities` only
// dereferences it for `messageEntityMentionName` (guarded by an explicit
// `user_manager == nullptr` branch, MessageEntity.cpp:3995) and
// `MessageEntity::get_text_entity_object` has the same nullptr branch for
// `MentionName` (MessageEntity.cpp:180). `throwaway` run
// `work/terms_of_service/tos_null_user_manager_check.cpp` exercised text,
// empty text, non-ASCII, a NUL byte and invalid UTF-8 with no crash.
//
// The script grammar has no flags token. To pin rule 3 the probe derives the
// TL flag the way the server does when the field is present:
// `flags_ = min_age > 0 ? MIN_AGE_CONFIRM_MASK : 0`. A positive min age thus
// carries bit 1, a zero or negative one leaves it clear, and `-42` is a non-zero
// `min_age_confirm_` with the mask clear -- if the constructor honoured the
// mask, that row's `minage` would come out 0.
//
// Commands (stdin via a script file, one command per line; `#` and blank lines
// are skipped):
//   tos <hex id> <hex text> <minage> <popup>
//       build telegram_api::help_termsOfService with exactly those bytes and
//       fields, construct td::TermsOfService from it, print the results
//   tosnull
//       the default constructor `TermsOfService()`
//
// `<hex ...>` is lowercase hex, one byte per two digits; `-` is empty. `<popup>`
// is `0` or `1`. The id and text are printed back as hex, so non-ASCII, NUL and
// invalid UTF-8 bytes are exact.
//
// Output (one line per command, stdout only; the LOG(ERROR) text of the
// invalid-UTF-8 fallback goes to stderr and is not part of the criteria):
//   tos id=<hex> minage=<v> popup=<0|1> empty=<0|1> obj=null      (no object)
//   tos obj=<int32 class id> id=<hex> text=<hex> entities=<n>
//       minage=<v> popup=<0|1> [et=<off>,<len>,<type class id>]...
//
// Two measurement notes:
//   * the nullptr line still reports `minage`/`popup`/`empty`: they are read
//     back through the public `store` template (td::tl_calc_length +
//     td::tl_store_unsafe) and decoded with the byte-exact `TlParser`, the same
//     way TDLib persists the object. Without it the null rows would hide rules
//     2 and 3 entirely. `MessageEntity::parse` needs a `TlBufferParser::version`
//     that `TlParser` does not have, so the entity vector is decoded by hand:
//     this lane can never store an entity (server entities are empty and
//     `fix_formatted_text` runs with `skip_new_entities = true`), so a non-zero
//     read-back count is a probe error, not something to paper over.
//   * `telegram_api::help_termsOfService` is `final` and generated without a
//     field-taking constructor, so the probe default-constructs it and then
//     assigns the six public fields the face reads; `dataJSON` does have a
//     `(string)` constructor, so the id bytes are never routed through a TL
//     parser.
//
// Build from the repo root against a configured C:/projects/td/.td-build:
//   g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -I . -I td/generate/auto -I tdutils
//   -I tdactor -I tdnet -I C:/projects/td/.td-build/tdutils tools/fixtures/terms_of_service_probe.cpp
//   -Wl,--start-group C:/projects/td/.td-build/libtdcore.a C:/projects/td/.td-build/libtdapi.a
//   C:/projects/td/.td-build/libtdmtproto.a C:/projects/td/.td-build/tdnet/libtdnet.a
//   C:/projects/td/.td-build/tdtl/libtdtl.a C:/projects/td/.td-build/tde2e/libtde2e.a
//   C:/projects/td/.td-build/tddb/libtddb.a C:/projects/td/.td-build/sqlite/libtdsqlite.a
//   C:/projects/td/.td-build/tdutils/libtdutils.a C:/projects/td/.td-build/tdactor/libtdactor.a
//   -Wl,--end-group -lssl -lcrypto -lz -lws2_32 -lpsapi -lcrypt32 -lsecur32
//   -lmswsock -liphlpapi -ldnsapi -o C:/projects/td/.td-probe/terms_of_service_probe.exe
//
// (tddb + sqlite are needed because TermsOfService pulls MessageEntity.cpp,
// which in turn references the SQLite/binlog subsystems of libtdcore.a.)

#include "td/telegram/TermsOfService.hpp"

#include "td/telegram/td_api.h"
#include "td/telegram/telegram_api.h"

#include "td/utils/Slice.h"
#include "td/utils/misc.h"
#include "td/utils/tl_helpers.h"
#include "td/utils/tl_parsers.h"
#include "td/utils/tl_storers.h"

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

// strtoll, not to_integer: the corpus contains INT32_MIN/MAX, whose magnitude
// does not fit in a positive 32-bit accumulator.
long long parse_i64(Slice token) {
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

td::telegram_api::object_ptr<td::telegram_api::help_termsOfService> make_terms(const std::string &id,
                                                                               std::string text, td::int32 min_age,
                                                                               bool popup) {
  auto terms = td::make_tl_object<td::telegram_api::help_termsOfService>();
  // The script has no flags token: a positive min age carries the mask bit the
  // server would set, otherwise the bit stays clear.
  terms->flags_ = min_age > 0 ? td::telegram_api::help_termsOfService::MIN_AGE_CONFIRM_MASK : 0;
  terms->popup_ = popup;
  terms->id_ = td::make_tl_object<td::telegram_api::dataJSON>(id);
  terms->text_ = std::move(text);
  terms->min_age_confirm_ = min_age;
  return terms;
}

struct StoredState {
  std::string id;
  td::FormattedText text;
  td::int32 min_age = 0;
  bool popup = true;
};

// Read `id_` / `text_` / `min_user_age_` / `show_popup_` back through the
// public `store` template, decoded with the byte-exact `TlParser`.
StoredState read_back(const td::TermsOfService &tos) {
  size_t size = td::tl_calc_length(tos);
  std::string bytes(size, '\0');
  auto written = td::tl_store_unsafe(tos, reinterpret_cast<unsigned char *>(&bytes[0]));
  if (written != size) {
    std::fprintf(stderr, "store size mismatch %zu != %zu\n", written, size);
    std::exit(2);
  }
  td::TlParser parser{td::Slice(bytes)};
  StoredState result;
  result.popup = (parser.fetch_int() & 1) != 0;
  td::parse(result.id, parser);
  td::parse(result.text.text, parser);
  auto entity_count = parser.fetch_int();
  if (entity_count != 0) {
    std::fprintf(stderr, "unexpected %d stored entities\n", static_cast<int>(entity_count));
    std::exit(2);
  }
  td::parse(result.min_age, parser);
  parser.fetch_end();
  if (parser.get_error() != nullptr) {
    std::fprintf(stderr, "read-back error: %s\n", parser.get_error());
    std::exit(2);
  }
  return result;
}

void print_hex(const std::string &bytes) {
  for (char c : bytes) {
    std::printf("%02x", static_cast<unsigned>(static_cast<unsigned char>(c)));
  }
}

void print_terms(const td::TermsOfService &tos) {
  auto object = tos.get_terms_of_service_object();
  if (object == nullptr) {
    auto stored = read_back(tos);
    std::printf("tos id=");
    print_hex(stored.id);
    std::printf(" minage=%d popup=%d empty=%d obj=null\n", static_cast<int>(stored.min_age),
                static_cast<int>(stored.popup), static_cast<int>(stored.text.text.empty()));
    return;
  }
  // The generated `get_id()` override is private; call the public TlObject one
  // so the printed id is the virtual, dynamic one.
  std::printf("tos obj=%d id=",
              static_cast<int>(static_cast<const td::TlObject &>(*object).get_id()));
  print_hex(tos.get_id().str());
  std::printf(" text=");
  print_hex(object->text_->text_);
  std::printf(" entities=%d", static_cast<int>(object->text_->entities_.size()));
  for (auto &entity : object->text_->entities_) {
    std::printf(" et=%d,%d,%d", static_cast<int>(entity->offset_), static_cast<int>(entity->length_),
                static_cast<int>(static_cast<const td::TlObject &>(*entity->type_).get_id()));
  }
  std::printf(" minage=%d popup=%d\n", static_cast<int>(object->min_user_age_),
              static_cast<int>(object->show_popup_));
}

}  // namespace

int main(int argc, char **argv) {
  std::setvbuf(stdout, nullptr, _IONBF, 0);
  if (argc != 2) {
    std::fprintf(stderr, "usage: terms_of_service_probe <script.txt>\n");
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
    if (command == "tos") {
      if (tokens.size() != 5) {
        std::fprintf(stderr, "bad tos command\n");
        return 2;
      }
      auto id = decode_hex(tokens[1]);
      auto text = decode_hex(tokens[2]);
      auto min_age = parse_i32(tokens[3]);
      if (tokens[4] != "0" && tokens[4] != "1") {
        std::fprintf(stderr, "bad popup token\n");
        return 2;
      }
      bool popup = tokens[4] == "1";
      td::TermsOfService tos(make_terms(id, std::move(text), min_age, popup));
      print_terms(tos);
    } else if (command == "tosnull") {
      if (tokens.size() != 1) {
        std::fprintf(stderr, "bad tosnull command\n");
        return 2;
      }
      td::TermsOfService tos;
      print_terms(tos);
    } else {
      std::fprintf(stderr, "bad command\n");
      return 2;
    }
  }
  std::fflush(stdout);
  return 0;
}