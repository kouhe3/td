// Oracle for `td::AiComposeToneExample` (`td/telegram/AiComposeToneExample.h:20-38`)
// and `td::AiComposeTone` / `td::AiComposeTones` (`td/telegram/AiComposeTone.h:25-98`),
// limited to their `store`/`parse` templates (`AiComposeToneExample.hpp:16-27`,
// `AiComposeTone.hpp:16-100` and `:102-117`). No `Td`, no actor.
//
// `AiComposeToneExample` wire: a zero-bit `uint32` flag word (the macros still
// write the word), then two `FormattedText` values -- the TL string `text`, the
// `vector<MessageEntity>` count and the elements. `FormattedText::parse` runs
// `remove_empty_entities`, `store` does not. `is_empty()` is
// `from_text_.is_empty() && to_text_.is_empty()` and `FormattedText::is_empty()`
// is only `text.empty()`, so entities on an empty text do not count.
//
// `AiComposeTone` wire: one `uint32` flag word with eight bits -- bit0
// `is_creator_` (stored as-is), bit1 `custom_emoji_id_ != 0`, bit2 `id_ != 0`,
// bit3 `access_hash_ != 0`, bit4 `install_count_ != 0`, bit5
// `author_user_id_ != UserId()`, bit6 `!prompt_.empty()`, bit7
// `!english_example_.is_empty()` -- then the raw `int32` of the private `Type`
// enum, the slug string, the optional int64 custom emoji id, the title string,
// and the optional int64 id, int64 access hash, int32 install count, int64
// author user id (`UserId::parse` takes the 8-byte branch at
// `Version::Support64BitIds`), prompt string and example. The default object is
// 16 bytes. `store` recomputes every derived bit, so a non-canonical flag bit
// parsed from a hand-written wire (say `has_id` with id 0) is dropped on
// restore. Nothing validates, no CHECK, no abort pair.
//
// `AiComposeTones` wire: the zero-bit flag word, then the
// `vector<AiComposeTone>` (an int32 count written even when empty, the count
// guard compares it with the remaining byte count) and the trailing int64
// `hash_`. The default container is 16 bytes.
//
// Fields are private: `-fno-access-control` required.
//
// Commands (blank lines and '#' comments skipped):
//   e <from> <to>            one example
//   ep <wire-hex>            parse one example
//   t <type> <slug> <emoji> <title> <creator 0|1> <id> <access> <install> <author> <prompt> <from> <to>
//   tp <wire-hex>            parse one tone
//   ts <tones>               `<tones>` is `-` or tone specs joined by ';'
//   tps <wire-hex>           parse one container
//
// A `<from>`/`<to>` token is `<text>|<entities>`: `<text>` is `-` (empty) or a
// bare even-length hex string; `<entities>` is `-` or the comma list of
// `type:offset:length` plus the type's trailing fields, in `store` order
// (PreCode(9)/TextUrl(10) `:argument-hex`, MentionName(11) `:user_id`,
// MediaTimestamp(18) `:media_timestamp`, CustomEmoji(20) `:custom_emoji_id`,
// FormattedDate(22) `:date:date_flags`).
//
// A tone spec joins twelve fields with '/': the tokens of `t` in order, the
// last two being `<from>` and `<to>`. Name tokens (`slug`/`title`/`prompt`) are
// `-` (empty), `hex-<bytes>` or plain text.
//
// Output (one line per command):
//   e len=<n> bytes=<hex>
//   ep ok=<0|1> errpos=<n> left=<n> empty=<0|1> ftext=<hex|-> fents=<spec|-> ttext=<hex|-> tents=<spec|-> restore=<hex>
//   t len=<n> bytes=<hex>
//   tp ok=<0|1> errpos=<n> left=<n> type=<n> slug=<hex|-> emoji=<n> title=<hex|-> creator=<0|1> id=<n> access=<n> inst=<n> author=<n> prompt=<hex|-> ftext=<hex|-> fents=<spec|-> ttext=<hex|-> tents=<spec|-> restore=<hex>
//   ts len=<n> bytes=<hex>
//   tps ok=<0|1> errpos=<n> left=<n> n=<count> hash=<n> tones=<spec|-> restore=<hex>
//
// Build from the repo root against a configured C:/projects/td/.td-build:
//   g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -fno-access-control -I . -I td/generate/auto
//   -I tdutils -I tdactor -I tdnet -I C:/projects/td/.td-build/tdutils tools/fixtures/ai_compose_tone_wires_probe.cpp
//   -Wl,--start-group C:/projects/td/.td-build/libtdcore.a C:/projects/td/.td-build/libtdapi.a
//   C:/projects/td/.td-build/libtdmtproto.a C:/projects/td/.td-build/tdnet/libtdnet.a
//   C:/projects/td/.td-build/tdtl/libtdtl.a C:/projects/td/.td-build/tde2e/libtde2e.a
//   C:/projects/td/.td-build/tddb/libtddb.a C:/projects/td/.td-build/sqlite/libtdsqlite.a
//   C:/projects/td/.td-build/tdutils/libtdutils.a C:/projects/td/.td-build/tdactor/libtdactor.a
//   -Wl,--end-group -lssl -lcrypto -lz -lws2_32 -lpsapi -lcrypt32 -lsecur32
//   -lmswsock -liphlpapi -ldnsapi -o C:/projects/td/.td-probe/ai_compose_tone_wires_probe.exe

#include "td/telegram/AiComposeTone.hpp"

#include "td/telegram/MessageEntity.h"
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

// The probe parser reports the last version before `Next`, which is
// `>= Version::Support64BitIds`, so `UserId::parse` takes the 8-byte branch.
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

vector<Slice> split(Slice line, char sep) {
  vector<Slice> out;
  if (line.empty()) {
    return out;
  }
  while (true) {
    size_t i = 0;
    while (i < line.size() && line[i] != sep) {
      i++;
    }
    out.push_back(line.substr(0, i));
    if (i == line.size()) {
      break;
    }
    line.remove_prefix(i + 1);
  }
  return out;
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

int hex_digit(char c) {
  if (c >= '0' && c <= '9') {
    return c - '0';
  }
  if (c >= 'a' && c <= 'f') {
    return c - 'a' + 10;
  }
  std::fprintf(stderr, "bad hex digit\n");
  std::exit(2);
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
    result.push_back(static_cast<char>((hex_digit(token[i]) << 4) | hex_digit(token[i + 1])));
  }
  return result;
}

// `rust/src/script_tokens.rs`'s `parse_name`: plain bytes or `hex-<bytes>`.
string decode_name(Slice token) {
  if (token == "-") {
    return string();
  }
  if (token.size() > 4 && token.substr(0, 4) == "hex-") {
    return decode_hex(token.substr(4));
  }
  return token.str();
}

string render_text(const string &bytes) {
  return bytes.empty() ? string("-") : hex_bytes(bytes);
}

td::MessageEntity parse_entity(Slice token) {
  auto parts = split(token, ':');
  td::MessageEntity entity;
  entity.type = static_cast<td::MessageEntity::Type>(parse_i32(parts[0]));
  entity.offset = parse_i32(parts[1]);
  entity.length = parse_i32(parts[2]);
  auto type = entity.type;
  if (type == td::MessageEntity::Type::PreCode || type == td::MessageEntity::Type::TextUrl) {
    entity.argument = decode_hex(parts[3]);
  } else if (type == td::MessageEntity::Type::MentionName) {
    entity.user_id = td::UserId(parse_i64(parts[3]));
  } else if (type == td::MessageEntity::Type::MediaTimestamp) {
    entity.media_timestamp = parse_i32(parts[3]);
  } else if (type == td::MessageEntity::Type::CustomEmoji) {
    entity.custom_emoji_id = td::CustomEmojiId(parse_i64(parts[3]));
  } else if (type == td::MessageEntity::Type::FormattedDate) {
    entity.date = td::FormattedDate(parse_i32(parts[3]), parse_i32(parts[4]));
  }
  return entity;
}

vector<td::MessageEntity> parse_entities(Slice token) {
  vector<td::MessageEntity> entities;
  if (token == "-") {
    return entities;
  }
  for (auto part : split(token, ',')) {
    entities.push_back(parse_entity(part));
  }
  return entities;
}

string format_entity(const td::MessageEntity &entity) {
  auto type = static_cast<td::int32>(entity.type);
  string out = PSTRING() << type << ':' << entity.offset << ':' << entity.length;
  if (entity.type == td::MessageEntity::Type::PreCode || entity.type == td::MessageEntity::Type::TextUrl) {
    out.push_back(':');
    out += entity.argument.empty() ? string("-") : hex_bytes(entity.argument);
  } else if (entity.type == td::MessageEntity::Type::MentionName) {
    out += PSTRING() << ':' << entity.user_id.get();
  } else if (entity.type == td::MessageEntity::Type::MediaTimestamp) {
    out += PSTRING() << ':' << entity.media_timestamp;
  } else if (entity.type == td::MessageEntity::Type::CustomEmoji) {
    out += PSTRING() << ':' << entity.custom_emoji_id.get();
  } else if (entity.type == td::MessageEntity::Type::FormattedDate) {
    out += PSTRING() << ':' << entity.date.date_ << ':' << entity.date.date_flags_;
  }
  return out;
}

string format_entities(const vector<td::MessageEntity> &entities) {
  if (entities.empty()) {
    return string("-");
  }
  string out;
  bool first = true;
  for (auto &entity : entities) {
    if (!first) {
      out.push_back(',');
    }
    first = false;
    out += format_entity(entity);
  }
  return out;
}

td::FormattedText parse_formatted_text(Slice token) {
  auto parts = split(token, '|');
  if (parts.size() != 2) {
    std::fprintf(stderr, "formatted text wants <text>|<entities>\n");
    std::exit(2);
  }
  td::FormattedText text;
  text.text = decode_hex(parts[0]);
  text.entities = parse_entities(parts[1]);
  return text;
}

string format_formatted_text(const td::FormattedText &text) {
  return render_text(text.text) + "|" + format_entities(text.entities);
}

void print_formatted_text(const char *prefix, const td::FormattedText &text) {
  std::printf(" %stext=%s %sents=%s", prefix, render_text(text.text).c_str(), prefix,
              format_entities(text.entities).c_str());
}

td::AiComposeTone build_tone_fields(const vector<Slice> &fields) {
  if (fields.size() != 12) {
    std::fprintf(stderr, "a tone wants 12 fields, got %zu\n", fields.size());
    std::exit(2);
  }
  td::AiComposeTone tone;
  tone.type_ = static_cast<td::AiComposeTone::Type>(parse_i32(fields[0]));
  tone.slug_ = decode_name(fields[1]);
  tone.custom_emoji_id_ = td::CustomEmojiId(parse_i64(fields[2]));
  tone.title_ = decode_name(fields[3]);
  tone.is_creator_ = fields[4] == "1";
  tone.id_ = parse_i64(fields[5]);
  tone.access_hash_ = parse_i64(fields[6]);
  tone.install_count_ = parse_i32(fields[7]);
  tone.author_user_id_ = td::UserId(parse_i64(fields[8]));
  tone.prompt_ = decode_name(fields[9]);
  tone.english_example_.from_text_ = parse_formatted_text(fields[10]);
  tone.english_example_.to_text_ = parse_formatted_text(fields[11]);
  return tone;
}

td::AiComposeTone build_tone(Slice spec) {
  if (spec == "-") {
    return td::AiComposeTone();
  }
  return build_tone_fields(split(spec, '/'));
}

td::AiComposeTones build_tones(Slice token) {
  td::AiComposeTones tones;
  if (token == "-") {
    return tones;
  }
  for (auto part : split(token, ';')) {
    tones.tones_.push_back(build_tone(part));
  }
  return tones;
}

string format_tone(const td::AiComposeTone &tone) {
  return PSTRING() << static_cast<td::int32>(tone.type_) << '/' << render_text(tone.slug_) << '/'
                   << tone.custom_emoji_id_.get() << '/' << render_text(tone.title_) << '/'
                   << static_cast<int>(tone.is_creator_) << '/' << tone.id_ << '/' << tone.access_hash_ << '/'
                   << tone.install_count_ << '/' << tone.author_user_id_.get() << '/'
                   << render_text(tone.prompt_) << '/' << format_formatted_text(tone.english_example_.from_text_)
                   << '/' << format_formatted_text(tone.english_example_.to_text_);
}

string format_tones(const vector<td::AiComposeTone> &tones) {
  if (tones.empty()) {
    return string("-");
  }
  string out;
  bool first = true;
  for (auto &tone : tones) {
    if (!first) {
      out.push_back(';');
    }
    first = false;
    out += format_tone(tone);
  }
  return out;
}

long long error_pos(const td::TlParser &parser) {
  return parser.get_error() == nullptr ? -1 : static_cast<long long>(parser.get_error_pos());
}

void parse_example(Slice raw) {
  VersionedParser parser{raw};
  td::AiComposeToneExample value;
  td::parse(value, parser);
  parser.fetch_end();
  auto restore = td::serialize(value);
  std::printf("ep ok=%d errpos=%lld left=%zu empty=%d", static_cast<int>(parser.get_error() == nullptr),
              error_pos(parser), parser.get_left_len(), static_cast<int>(value.is_empty()));
  print_formatted_text("f", value.from_text_);
  print_formatted_text("t", value.to_text_);
  std::printf(" restore=%s\n", hex_bytes(restore).c_str());
}

void parse_tone(Slice raw) {
  VersionedParser parser{raw};
  td::AiComposeTone value;
  td::parse(value, parser);
  parser.fetch_end();
  auto restore = td::serialize(value);
  std::printf(
      "tp ok=%d errpos=%lld left=%zu type=%d slug=%s emoji=%lld title=%s creator=%d id=%lld access=%lld inst=%d "
      "author=%lld prompt=%s",
      static_cast<int>(parser.get_error() == nullptr), error_pos(parser), parser.get_left_len(),
      static_cast<int>(value.type_), render_text(value.slug_).c_str(),
      static_cast<long long>(value.custom_emoji_id_.get()), render_text(value.title_).c_str(),
      static_cast<int>(value.is_creator_), static_cast<long long>(value.id_),
      static_cast<long long>(value.access_hash_), value.install_count_,
      static_cast<long long>(value.author_user_id_.get()), render_text(value.prompt_).c_str());
  print_formatted_text("f", value.english_example_.from_text_);
  print_formatted_text("t", value.english_example_.to_text_);
  std::printf(" restore=%s\n", hex_bytes(restore).c_str());
}

void parse_tones(Slice raw) {
  VersionedParser parser{raw};
  td::AiComposeTones value;
  td::parse(value, parser);
  parser.fetch_end();
  auto restore = td::serialize(value);
  std::printf("tps ok=%d errpos=%lld left=%zu n=%zu hash=%lld tones=%s restore=%s\n",
              static_cast<int>(parser.get_error() == nullptr), error_pos(parser), parser.get_left_len(),
              value.tones_.size(), static_cast<long long>(value.hash_), format_tones(value.tones_).c_str(),
              hex_bytes(restore).c_str());
}

}  // namespace

int main(int argc, char **argv) {
  std::setvbuf(stdout, nullptr, _IONBF, 0);
  if (argc != 2) {
    std::fprintf(stderr, "usage: ai_compose_tone_wires_probe <script.txt>\n");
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
    if (command == "e") {
      if (tokens.size() != 3) {
        std::fprintf(stderr, "e wants <from> <to>\n");
        return 2;
      }
      td::AiComposeToneExample value;
      value.from_text_ = parse_formatted_text(tokens[1]);
      value.to_text_ = parse_formatted_text(tokens[2]);
      auto bytes = td::serialize(value);
      std::printf("e len=%zu bytes=%s\n", bytes.size(), hex_bytes(bytes).c_str());
    } else if (command == "ep") {
      if (tokens.size() != 2) {
        std::fprintf(stderr, "ep wants a wire\n");
        return 2;
      }
      parse_example(decode_hex(tokens[1]));
    } else if (command == "t") {
      if (tokens.size() != 13) {
        std::fprintf(stderr, "t wants 12 arguments, got %zu\n", tokens.size() - 1);
        return 2;
      }
      auto bytes = td::serialize(build_tone_fields(vector<Slice>(tokens.begin() + 1, tokens.end())));
      std::printf("t len=%zu bytes=%s\n", bytes.size(), hex_bytes(bytes).c_str());
    } else if (command == "tp") {
      if (tokens.size() != 2) {
        std::fprintf(stderr, "tp wants a wire\n");
        return 2;
      }
      parse_tone(decode_hex(tokens[1]));
    } else if (command == "ts") {
      if (tokens.size() != 2) {
        std::fprintf(stderr, "ts wants a tone list\n");
        return 2;
      }
      auto bytes = td::serialize(build_tones(tokens[1]));
      std::printf("ts len=%zu bytes=%s\n", bytes.size(), hex_bytes(bytes).c_str());
    } else if (command == "tps") {
      if (tokens.size() != 2) {
        std::fprintf(stderr, "tps wants a wire\n");
        return 2;
      }
      parse_tones(decode_hex(tokens[1]));
    } else {
      std::fprintf(stderr, "bad command\n");
      return 2;
    }
  }
  return 0;
}
