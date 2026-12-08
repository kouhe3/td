// Oracle for the parse/encode face of td/telegram/JsonValue.cpp:
// `get_json_value(MutableSlice)` (line 46), `get_input_json_value(MutableSlice)`
// (line 51) and `get_json_string(const td_api::JsonValue *)` (line 196), which
// between them carry `td::json_decode` (JsonBuilder.cpp:296), the in-place
// string decoder `json_string_decode` (JsonBuilder.cpp:138), the encoder
// primitives `JsonString`/`JsonOneChar` (JsonBuilder.cpp:60) and
// `StringBuilder::operator<<(FixedDouble)` (StringBuilder.cpp:194).
//
//   json_value_parse_probe <script.txt>
//
// Script lines (blank lines and '#' comments ignored):
//   parse <hex|->    get_json_value(raw); raw is the JSON text in hex, "-" is
//                    the empty input. Prints the error, or the class id plus
//                    `get_json_string` of the parsed value.
//   input <hex|->    get_input_json_value(raw); prints the error, or the
//                    canonical wire dump of the telegram_api::JSONValue tree.
//   str <spec>       builds a td_api::JsonValue from a spec and prints
//                    `get_json_string` of it (never parses any JSON text).
//   strnull          get_json_string(nullptr).
//   round <hex>      parse -> encode -> parse the encoding -> encode again.
//
// One line per command, always:
//
//   err code=<n> msg=<hex message>                       (any failing command)
//   ok cls=<8 hex> json=<hex|->                          (parse)
//   ok dump=<n|t|f|num:<16 hex>|str:<hex|->|arr:[...]|obj:{<keyhex>=<value>,..}>
//                                                        (input)
//   ok json=<hex|->                                      (str, strnull)
//   ok same=<0|1> e1=<hex|-> e2=<hex|->|err:<hex>        (round)
//
// `json` is the encoded bytes, byte for byte, so `1e400` shows up as the 316
// bytes of a fixed-format DBL_MAX and every control byte as its escape. `dump`
// is the recursive wire tree: numbers keep their IEEE754 bit pattern (`num:` +
// 16 hex, never a decimal), strings their bytes after `clean_input_string`, and
// object members keep parse order and duplicates.
//
// Spec grammar for `str`, the same one `json_value_convert_probe.cpp` uses for
// its `tdo` command (no whitespace inside a spec):
//
//   value  := "null" | "true" | "false" | "d:" HEX16 | "s:" HEX
//           | "a[" [value ("," value)*] "]"
//           | "o{" [member ("," member)*] "}"
//   member := "k:" HEX ":" value
//
// HEX is lower-case hex bytes and HEX16 is exactly 16 lower-case hex digits
// feeding an IEEE754 bit pattern, so no decimal rounding enters. `s:` with no
// digits is the empty string.
//
// Build (JsonValue.cpp lives in libtdcore.a):
//
//   g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -I . -I td/generate/auto -I tdutils
//   -I C:/projects/td/.td-build/tdutils tools/fixtures/json_value_parse_probe.cpp
//   -Wl,--start-group C:/projects/td/.td-build/libtdcore.a C:/projects/td/.td-build/libtdapi.a
//   C:/projects/td/.td-build/tdutils/libtdutils.a C:/projects/td/.td-build/tdactor/libtdactor.a
//   -Wl,--end-group -lssl -lcrypto -lz -lws2_32 -lpsapi
//   -o C:/projects/td/.td-probe/json_value_parse_probe.exe
//
// Measured quirks this probe encodes (see docs/facts.md):
//   * numbers are re-encoded through `to_double` and a fixed 6-digit format, so
//     the text of `1e5` comes back as `100000.000000` and `1e-7` as
//     `0.000000`; the JSON text is not preserved anywhere;
//   * `to_double` (a `stringstream >>`) fails the whole extraction on an `e`
//     with no digits, so `1e` is 0 rather than 1, while trailing bytes that
//     cannot continue the number are left in the stream (`1.2.3` is 1.2); its
//     overflow is clamped by libstdc++ to `+-DBL_MAX`, so `1e400` prints 309
//     digits and never `inf`;
//   * `JsonObject` is a vector of (Slice, JsonValue), so duplicate keys and key
//     order survive parse and encode;
//   * `get_json_string` drops an object member whose key is not valid UTF-8 and
//     encodes a non-UTF-8 string value as `""`;
//   * `\u` decoding has no surrogate validation: a lone `\uD800` becomes
//     `ed a0 80`, which is invalid UTF-8 and therefore prints as `""`;
//   * `get_input_json_value` runs `clean_input_string` on every string and key,
//     which turns control bytes into spaces, drops `\r`, drops U+2028..U+202E,
//     keeps `\n`, and clears a string that is not valid UTF-8.

#include "td/telegram/JsonValue.h"

#include "td/telegram/td_api.h"
#include "td/telegram/telegram_api.h"

#include "td/utils/JsonBuilder.h"
#include "td/utils/Slice.h"
#include "td/utils/common.h"
#include "td/utils/misc.h"

#include <cstdint>
#include <cstdio>
#include <cstring>
#include <fcntl.h>
#include <io.h>
#include <string>
#include <utility>
#include <vector>

namespace {

using td::MutableSlice;
using td::Slice;
using td::string;
namespace telegram_api = td::telegram_api;
namespace td_api = td::td_api;

const char *HEX = "0123456789abcdef";

string hex_encode(const char *data, size_t size) {
  string result;
  result.reserve(size * 2);
  for (size_t i = 0; i < size; i++) {
    auto byte = static_cast<unsigned char>(data[i]);
    result.push_back(HEX[byte >> 4]);
    result.push_back(HEX[byte & 15]);
  }
  return result;
}

// `-` for the empty byte string, so every field stays non-empty.
string hex_field(const char *data, size_t size) {
  if (size == 0) {
    return string("-");
  }
  return hex_encode(data, size);
}

string hex_field(Slice slice) {
  return hex_field(slice.begin(), slice.size());
}

int hex_digit(char c) {
  if ('0' <= c && c <= '9') {
    return c - '0';
  }
  if ('a' <= c && c <= 'f') {
    return c - 'a' + 10;
  }
  return -1;
}

bool parse_hex(const string &token, string &result) {
  if (token == "-") {
    result.clear();
    return true;
  }
  if (token.size() % 2 != 0) {
    return false;
  }
  result.clear();
  result.reserve(token.size() / 2);
  for (size_t i = 0; i < token.size(); i += 2) {
    int high = hex_digit(token[i]);
    int low = hex_digit(token[i + 1]);
    if (high < 0 || low < 0) {
      return false;
    }
    result.push_back(static_cast<char>((high << 4) | low));
  }
  return true;
}

uint64_t double_bits(double value) {
  uint64_t bits = 0;
  std::memcpy(&bits, &value, sizeof(bits));
  return bits;
}

double bits_double(uint64_t bits) {
  double value = 0;
  std::memcpy(&value, &bits, sizeof(value));
  return value;
}

// The decoder rewrites its input in place, so every command needs its own copy.
MutableSlice mutable_slice(string &buffer) {
  if (buffer.empty()) {
    return MutableSlice();
  }
  return MutableSlice(&buffer[0], buffer.size());
}

string print_error(const td::Status &status) {
  auto message = status.message();
  return "err code=" + std::to_string(status.code()) + " msg=" + hex_field(message);
}

string dump_line(const telegram_api::JSONValue *value);

string dump_members(const std::vector<td::tl_object_ptr<telegram_api::jsonObjectValue>> &members) {
  string result = "obj:{";
  bool first = true;
  for (auto &member : members) {
    if (!first) {
      result.push_back(',');
    }
    first = false;
    result += hex_field(Slice(member->key_));
    result.push_back('=');
    result += dump_line(member->value_.get());
  }
  result.push_back('}');
  return result;
}

string dump_line(const telegram_api::JSONValue *value) {
  switch (value->get_id()) {
    case telegram_api::jsonNull::ID:
      return "n";
    case telegram_api::jsonBool::ID:
      return static_cast<const telegram_api::jsonBool *>(value)->value_ ? "t" : "f";
    case telegram_api::jsonNumber::ID: {
      char buf[32];
      auto bits = double_bits(static_cast<const telegram_api::jsonNumber *>(value)->value_);
      std::snprintf(buf, sizeof(buf), "num:%016llx", static_cast<unsigned long long>(bits));
      return buf;
    }
    case telegram_api::jsonString::ID:
      return "str:" + hex_field(Slice(static_cast<const telegram_api::jsonString *>(value)->value_));
    case telegram_api::jsonArray::ID: {
      string result = "arr:[";
      bool first = true;
      for (auto &item : static_cast<const telegram_api::jsonArray *>(value)->value_) {
        if (!first) {
          result.push_back(',');
        }
        first = false;
        result += dump_line(item.get());
      }
      result.push_back(']');
      return result;
    }
    case telegram_api::jsonObject::ID:
      return dump_members(static_cast<const telegram_api::jsonObject *>(value)->value_);
    default:
      return "?";
  }
}

// --- the `str` spec grammar ------------------------------------------------
//
// The same grammar `tools/fixtures/json_value_convert_probe.cpp` uses for its
// `tdo` command, so the two JSON fixtures of this round share one spec syntax.

class SpecParser {
 public:
  explicit SpecParser(const string &spec) : spec_(spec), pos_(0) {
  }

  td_api::object_ptr<td_api::JsonValue> parse_value() {
    char kind = peek();
    if (kind == 'n') {
      expect_literal("null");
      return td_api::make_object<td_api::jsonValueNull>();
    }
    if (kind == 't') {
      expect_literal("true");
      return td_api::make_object<td_api::jsonValueBoolean>(true);
    }
    if (kind == 'f') {
      expect_literal("false");
      return td_api::make_object<td_api::jsonValueBoolean>(false);
    }
    if (kind == 'd') {
      expect_literal("d:");
      return td_api::make_object<td_api::jsonValueNumber>(bits_double(read_bits16()));
    }
    if (kind == 's') {
      expect_literal("s:");
      return td_api::make_object<td_api::jsonValueString>(read_hex_run());
    }
    if (kind == 'a') {
      expect_literal("a[");
      td_api::array<td_api::object_ptr<td_api::JsonValue>> values;
      if (!try_skip(']')) {
        do {
          values.push_back(parse_value());
        } while (try_skip(','));
        expect(']');
      }
      return td_api::make_object<td_api::jsonValueArray>(std::move(values));
    }
    if (kind == 'o') {
      expect_literal("o{");
      td_api::array<td_api::object_ptr<td_api::jsonObjectMember>> members;
      if (!try_skip('}')) {
        do {
          expect_literal("k:");
          auto key = read_hex_run();
          expect(':');
          members.push_back(td_api::make_object<td_api::jsonObjectMember>(key, parse_value()));
        } while (try_skip(','));
        expect('}');
      }
      return td_api::make_object<td_api::jsonValueObject>(std::move(members));
    }
    fail("unknown value");
    return nullptr;
  }

  bool at_end() const {
    return pos_ == spec_.size();
  }

 private:
  char peek() const {
    return pos_ < spec_.size() ? spec_[pos_] : '\0';
  }

  void fail(const char *message) {
    std::fprintf(stderr, "bad spec: %s at %zu in %s\n", message, pos_, spec_.c_str());
    std::exit(2);
  }

  bool try_skip(char c) {
    if (pos_ < spec_.size() && spec_[pos_] == c) {
      pos_++;
      return true;
    }
    return false;
  }

  void expect(char c) {
    if (!try_skip(c)) {
      fail("unexpected character");
    }
  }

  void expect_literal(Slice literal) {
    if (spec_.size() - pos_ < literal.size() || Slice(spec_).substr(pos_, literal.size()) != literal) {
      fail("unexpected literal");
    }
    pos_ += literal.size();
  }

  // A hex run ends at the first byte outside [0-9a-f].
  string read_hex_run() {
    size_t start = pos_;
    while (pos_ < spec_.size()) {
      char c = spec_[pos_];
      if (('0' <= c && c <= '9') || ('a' <= c && c <= 'f')) {
        pos_++;
      } else {
        break;
      }
    }
    string result;
    if (pos_ > start) {
      if ((pos_ - start) % 2 != 0) {
        fail("odd hex run");
      }
      parse_hex(spec_.substr(start, pos_ - start), result);
    }
    return result;
  }

  uint64_t read_bits16() {
    if (spec_.size() - pos_ < 16) {
      fail("bits want 16 hex digits");
    }
    uint64_t bits = 0;
    for (int i = 0; i < 16; i++) {
      int digit = hex_digit(spec_[pos_++]);
      if (digit < 0) {
        fail("bad hex digit");
      }
      bits = (bits << 4) | static_cast<uint64_t>(digit);
    }
    return bits;
  }

  const string &spec_;
  size_t pos_;
};

// --- commands ---------------------------------------------------------------

string command_parse(const string &raw) {
  auto buffer = raw;
  auto result = td::get_json_value(mutable_slice(buffer));
  if (result.is_error()) {
    return print_error(result.error());
  }
  auto &value = result.ok();
  char buf[16];
  std::snprintf(buf, sizeof(buf), "%08x", static_cast<unsigned>(value->get_id()));
  auto json = td::get_json_string(value.get());
  return "ok cls=" + string(buf) + " json=" + hex_field(Slice(json));
}

string command_input(const string &raw) {
  auto buffer = raw;
  auto result = td::get_input_json_value(mutable_slice(buffer));
  if (result.is_error()) {
    return print_error(result.error());
  }
  return "ok dump=" + dump_line(result.ok().get());
}

string command_str(const string &spec) {
  SpecParser parser(spec);
  auto value = parser.parse_value();
  if (value == nullptr || !parser.at_end()) {
    return "err code=0 msg=" + hex_field("bad spec");
  }
  auto json = td::get_json_string(value.get());
  return "ok json=" + hex_field(Slice(json));
}

string command_strnull() {
  auto json = td::get_json_string(nullptr);
  return "ok json=" + hex_field(Slice(json));
}

string command_round(const string &raw) {
  auto first_buffer = raw;
  auto first = td::get_json_value(mutable_slice(first_buffer));
  if (first.is_error()) {
    return print_error(first.error());
  }
  auto e1 = td::get_json_string(first.ok().get());

  auto second_buffer = e1;
  auto second = td::get_json_value(mutable_slice(second_buffer));
  if (second.is_error()) {
    return "ok same=0 e1=" + hex_field(Slice(e1)) + " e2=err:" + hex_field(second.error().message());
  }
  auto e2 = td::get_json_string(second.ok().get());
  return "ok same=" + string(e1 == e2 ? "1" : "0") + " e1=" + hex_field(Slice(e1)) + " e2=" + hex_field(Slice(e2));
}

std::vector<string> split_tokens(const string &line) {
  std::vector<string> tokens;
  size_t pos = 0;
  while (pos < line.size()) {
    while (pos < line.size() && line[pos] == ' ') {
      pos++;
    }
    if (pos == line.size()) {
      break;
    }
    size_t end = pos;
    while (end < line.size() && line[end] != ' ') {
      end++;
    }
    tokens.push_back(line.substr(pos, end - pos));
    pos = end;
  }
  return tokens;
}

string trim(const string &line) {
  size_t begin = 0;
  size_t end = line.size();
  while (begin < end && (line[begin] == ' ' || line[begin] == '\t' || line[begin] == '\r')) {
    begin++;
  }
  while (end > begin && (line[end - 1] == ' ' || line[end - 1] == '\t' || line[end - 1] == '\r')) {
    end--;
  }
  return line.substr(begin, end - begin);
}

}  // namespace

int main(int argc, char **argv) {
  if (argc != 2) {
    std::fprintf(stderr, "usage: json_value_parse_probe <script.txt>\n");
    return 2;
  }
  _setmode(_fileno(stdout), _O_BINARY);
  std::setvbuf(stdout, nullptr, _IONBF, 0);

  FILE *file = std::fopen(argv[1], "rb");
  if (file == nullptr) {
    std::fprintf(stderr, "cannot open %s\n", argv[1]);
    return 2;
  }
  string text;
  char chunk[4096];
  while (true) {
    size_t read = std::fread(chunk, 1, sizeof(chunk), file);
    text.append(chunk, read);
    if (read < sizeof(chunk)) {
      break;
    }
  }
  std::fclose(file);

  size_t pos = 0;
  while (pos <= text.size()) {
    size_t end = text.find('\n', pos);
    if (end == string::npos) {
      end = text.size();
    }
    auto line = trim(text.substr(pos, end - pos));
    pos = end + 1;
    if (line.empty() || line[0] == '#') {
      continue;
    }
    auto tokens = split_tokens(line);
    auto command = tokens[0];
    string output;
    if (command == "parse") {
      string raw;
      if (tokens.size() != 2 || !parse_hex(tokens[1], raw)) {
        output = "err code=0 msg=" + hex_field("bad hex");
      } else {
        output = command_parse(raw);
      }
    } else if (command == "input") {
      string raw;
      if (tokens.size() != 2 || !parse_hex(tokens[1], raw)) {
        output = "err code=0 msg=" + hex_field("bad hex");
      } else {
        output = command_input(raw);
      }
    } else if (command == "str") {
      output = command_str(tokens.size() == 2 ? tokens[1] : string());
    } else if (command == "strnull") {
      output = command_strnull();
    } else if (command == "round") {
      string raw;
      if (tokens.size() != 2 || !parse_hex(tokens[1], raw)) {
        output = "err code=0 msg=" + hex_field("bad hex");
      } else {
        output = command_round(raw);
      }
    } else {
      output = "err code=0 msg=" + hex_field("bad command");
    }
    std::fwrite(output.data(), 1, output.size(), stdout);
    std::fputc('\n', stdout);
  }
  return 0;
}