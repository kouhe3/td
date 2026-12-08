// Oracle for `td/telegram/JsonValue.cpp`'s two converters, driven by a script.
//
//   json_value_convert_probe <script.txt>
//   json_value_convert_probe --check <case>   one fixed case per process, only
//                                             to see whether the implementation
//                                             aborts on a null object_ptr
//
// The face:
//
//   td_api::object_ptr<td_api::JsonValue> convert_json_value_object(
//       const tl_object_ptr<telegram_api::JSONValue> &json_value)          // wire -> td_api
//   tl_object_ptr<telegram_api::JSONValue> convert_json_value(
//       td_api::object_ptr<td_api::JsonValue> &&json_value)                // td_api -> wire
//   static convert_json_value_member(td_api::object_ptr<td_api::jsonObjectMember> &&)
//
// `convert_json_value_object` `CHECK`s that its argument is not null and then
// copies every leaf: `jsonString.value_` -> `jsonValueString.value_` byte for
// byte (no UTF-8 check, no `clean_input_string`), `jsonNumber.value_` kept as
// the same double. `convert_json_value` maps a null pointer to `jsonNull`, and
// runs `clean_input_string` on every string *value* and on every object
// *key* (through `convert_json_value_member`), clearing the string when
// `clean_input_string` fails (invalid UTF-8).
//
// Script lines (blank lines and '#' comments ignored; every command prints
// exactly one output line):
//
//   wire <spec>   build telegram_api::JSONValue, convert_json_value_object:
//                 w2t json=<hex of get_json_string> dump=<dump of td_api value>
//   tdo <spec>    build td_api::JsonValue, convert_json_value:
//                 t2w dump=<dump of wire value>
//   rt <spec>     td_api -> wire -> td_api:
//                 rt before=<hex> after=<hex>     (get_json_string on both)
//   tnull         convert_json_value(nullptr):
//                 tnull dump=<dump of wire value>
//   tnullelem     td_api jsonValueArray with one null element -> convert:
//                 tnullelem dump=<dump of wire value>
//
// `--check` cases (one process each, both sides must abort before the second
// line): `null_object` (convert_json_value_object(nullptr)), `null_member`
// (wire jsonObject holding a null jsonObjectValue), `null_array_element` (wire
// jsonArray holding a null JSONValue), `null_td_member` (td_api
// jsonValueObject holding a null jsonObjectMember).
//
// Spec grammar (unambiguous, no whitespace inside a spec):
//
//   value  := "null" | "true" | "false" | "d:" HEX16 | "s:" HEX
//           | "a[" [value ("," value)*] "]"
//           | "o{" [member ("," member)*] "}"
//   member := "k:" HEX ":" value
//
// HEX is lowercase hex bytes, HEX16 is exactly 16 lowercase hex digits feeding
// the IEEE754 bit pattern of a double (never a decimal literal, so no
// string-to-double rounding enters). `s:` with no digits is the empty string.
//
// Dump grammar (identical on both sides, byte-exact, no JSON escaping):
//
//   N | B0 | B1 | D<16 hex digits of the double bits> | S<hex> | A[<dump>,...]
//   | O{k<hex key>=<dump>,...} | M (a null pointer, unreachable in the corpus)
//
// stdout is unbuffered and switched to binary mode, and every line is one
// `fwrite`: the 35000-byte rows would otherwise be split by a `printf("%s")` of
// ~70 KB, and text mode would turn every '\n' into "\r\n" while the Rust side
// writes a bare '\n'.
//
// Build (`JsonValue.cpp` lives in libtdcore.a; same command shape as
// json_value_accessors_probe.cpp, only the source name and the exe change):
//
//   g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -I . -I td/generate/auto -I tdutils
//   -I C:/projects/td/.td-build/tdutils tools/fixtures/json_value_convert_probe.cpp
//   -Wl,--start-group C:/projects/td/.td-build/libtdcore.a C:/projects/td/.td-build/libtdapi.a
//   C:/projects/td/.td-build/tdutils/libtdutils.a C:/projects/td/.td-build/tdactor/libtdactor.a
//   -Wl,--end-group -lssl -lcrypto -lz -lws2_32 -lpsapi
//   -o C:/projects/td/.td-probe/json_value_convert_probe.exe

#include "td/telegram/JsonValue.h"

#include "td/telegram/td_api.h"
#include "td/telegram/telegram_api.h"

#include "td/utils/Slice.h"
#include "td/utils/common.h"
#include "td/utils/misc.h"

#include <cstdio>
#include <cstring>
#include <fstream>
#include <string>
#include <utility>
#include <vector>

#ifdef _WIN32
#include <fcntl.h>
#include <io.h>
#endif

namespace {

using td::Slice;
using td::string;
using td::uint64;
using td::vector;
namespace td_api = td::td_api;
namespace telegram_api = td::telegram_api;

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

string from_hex(Slice hex) {
  if (hex.size() % 2 != 0) {
    std::fprintf(stderr, "odd hex length\n");
    std::exit(2);
  }
  string result;
  result.reserve(hex.size() / 2);
  for (size_t i = 0; i < hex.size(); i += 2) {
    result.push_back(static_cast<char>(hex_digit(hex[i]) * 16 + hex_digit(hex[i + 1])));
  }
  return result;
}

string to_hex(Slice data) {
  static const char digits[] = "0123456789abcdef";
  string result;
  result.reserve(data.size() * 2);
  for (auto c : data) {
    auto byte = static_cast<unsigned char>(c);
    result.push_back(digits[byte >> 4]);
    result.push_back(digits[byte & 15]);
  }
  return result;
}

uint64 double_bits(double value) {
  uint64 bits = 0;
  std::memcpy(&bits, &value, sizeof(bits));
  return bits;
}

double bits_double(uint64 bits) {
  double value = 0;
  std::memcpy(&value, &bits, sizeof(value));
  return value;
}

string bits_token(double value) {
  static const char digits[] = "0123456789abcdef";
  auto bits = double_bits(value);
  string result(17, 'D');
  for (int i = 0; i < 16; i++) {
    result[16 - i] = digits[(bits >> (4 * i)) & 15];
  }
  return result;
}

// --- spec parser -----------------------------------------------------------

class SpecParser {
 public:
  explicit SpecParser(Slice data) : data_(data) {
  }

  [[noreturn]] void fail(const char *message) const {
    std::fprintf(stderr, "bad spec: %s at %zu in %s\n", message, pos_, string(data_.str()).c_str());
    std::exit(2);
  }

  bool eof() const {
    return pos_ >= data_.size();
  }

  char peek() const {
    return eof() ? '\0' : data_[pos_];
  }

  bool try_skip(char c) {
    if (peek() == c && !eof()) {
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
    if (data_.size() - pos_ < literal.size() || data_.substr(pos_, literal.size()) != literal) {
      fail("unexpected literal");
    }
    pos_ += literal.size();
  }

  // A run of lowercase hex bytes; stops at the first non-hex byte (',' ']' '}'
  // ':' or the end), so a string or key never needs a length prefix.
  string read_hex_run() {
    size_t start = pos_;
    while (pos_ < data_.size()) {
      char c = data_[pos_];
      if ((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f')) {
        pos_++;
      } else {
        break;
      }
    }
    return from_hex(data_.substr(start, pos_ - start));
  }

  uint64 read_bits16() {
    if (data_.size() - pos_ < 16) {
      fail("bits want 16 hex digits");
    }
    uint64 value = 0;
    for (int i = 0; i < 16; i++) {
      value = value * 16 + static_cast<uint64>(hex_digit(data_[pos_ + i]));
    }
    pos_ += 16;
    return value;
  }

 private:
  Slice data_;
  size_t pos_ = 0;
};

telegram_api::object_ptr<telegram_api::JSONValue> parse_wire(SpecParser &p) {
  char c = p.peek();
  if (c == 'n') {
    p.expect_literal("null");
    return telegram_api::make_object<telegram_api::jsonNull>();
  }
  if (c == 't') {
    p.expect_literal("true");
    return telegram_api::make_object<telegram_api::jsonBool>(true);
  }
  if (c == 'f') {
    p.expect_literal("false");
    return telegram_api::make_object<telegram_api::jsonBool>(false);
  }
  if (c == 'd') {
    p.expect_literal("d:");
    return telegram_api::make_object<telegram_api::jsonNumber>(bits_double(p.read_bits16()));
  }
  if (c == 's') {
    p.expect_literal("s:");
    return telegram_api::make_object<telegram_api::jsonString>(p.read_hex_run());
  }
  if (c == 'a') {
    p.expect_literal("a[");
    telegram_api::array<telegram_api::object_ptr<telegram_api::JSONValue>> values;
    if (!p.try_skip(']')) {
      do {
        values.push_back(parse_wire(p));
      } while (p.try_skip(','));
      p.expect(']');
    }
    return telegram_api::make_object<telegram_api::jsonArray>(std::move(values));
  }
  if (c == 'o') {
    p.expect_literal("o{");
    telegram_api::array<telegram_api::object_ptr<telegram_api::jsonObjectValue>> values;
    if (!p.try_skip('}')) {
      do {
        p.expect_literal("k:");
        auto key = p.read_hex_run();
        p.expect(':');
        values.push_back(telegram_api::make_object<telegram_api::jsonObjectValue>(key, parse_wire(p)));
      } while (p.try_skip(','));
      p.expect('}');
    }
    return telegram_api::make_object<telegram_api::jsonObject>(std::move(values));
  }
  p.fail("unknown value");
  return nullptr;
}

td_api::object_ptr<td_api::JsonValue> parse_td(SpecParser &p) {
  char c = p.peek();
  if (c == 'n') {
    p.expect_literal("null");
    return td_api::make_object<td_api::jsonValueNull>();
  }
  if (c == 't') {
    p.expect_literal("true");
    return td_api::make_object<td_api::jsonValueBoolean>(true);
  }
  if (c == 'f') {
    p.expect_literal("false");
    return td_api::make_object<td_api::jsonValueBoolean>(false);
  }
  if (c == 'd') {
    p.expect_literal("d:");
    return td_api::make_object<td_api::jsonValueNumber>(bits_double(p.read_bits16()));
  }
  if (c == 's') {
    p.expect_literal("s:");
    return td_api::make_object<td_api::jsonValueString>(p.read_hex_run());
  }
  if (c == 'a') {
    p.expect_literal("a[");
    vector<td_api::object_ptr<td_api::JsonValue>> values;
    if (!p.try_skip(']')) {
      do {
        values.push_back(parse_td(p));
      } while (p.try_skip(','));
      p.expect(']');
    }
    return td_api::make_object<td_api::jsonValueArray>(std::move(values));
  }
  if (c == 'o') {
    p.expect_literal("o{");
    vector<td_api::object_ptr<td_api::jsonObjectMember>> values;
    if (!p.try_skip('}')) {
      do {
        p.expect_literal("k:");
        auto key = p.read_hex_run();
        p.expect(':');
        values.push_back(td_api::make_object<td_api::jsonObjectMember>(key, parse_td(p)));
      } while (p.try_skip(','));
      p.expect('}');
    }
    return td_api::make_object<td_api::jsonValueObject>(std::move(values));
  }
  p.fail("unknown value");
  return nullptr;
}

// --- canonical dumps -------------------------------------------------------

string dump_td(const td_api::JsonValue *value) {
  if (value == nullptr) {
    return "M";
  }
  switch (value->get_id()) {
    case td_api::jsonValueNull::ID:
      return "N";
    case td_api::jsonValueBoolean::ID:
      return static_cast<const td_api::jsonValueBoolean *>(value)->value_ ? "B1" : "B0";
    case td_api::jsonValueNumber::ID:
      return bits_token(static_cast<const td_api::jsonValueNumber *>(value)->value_);
    case td_api::jsonValueString::ID:
      return "S" + to_hex(static_cast<const td_api::jsonValueString *>(value)->value_);
    case td_api::jsonValueArray::ID: {
      string out = "A[";
      bool first = true;
      for (auto &child : static_cast<const td_api::jsonValueArray *>(value)->values_) {
        if (!first) {
          out.push_back(',');
        }
        first = false;
        out += dump_td(child.get());
      }
      out.push_back(']');
      return out;
    }
    case td_api::jsonValueObject::ID: {
      string out = "O{";
      bool first = true;
      for (auto &member : static_cast<const td_api::jsonValueObject *>(value)->members_) {
        if (!first) {
          out.push_back(',');
        }
        first = false;
        out.push_back('k');
        out += to_hex(member == nullptr ? Slice() : Slice(member->key_));
        out.push_back('=');
        out += dump_td(member == nullptr ? nullptr : member->value_.get());
      }
      out.push_back('}');
      return out;
    }
    default:
      return "?";
  }
}

string dump_wire(const telegram_api::JSONValue *value) {
  if (value == nullptr) {
    return "M";
  }
  switch (value->get_id()) {
    case telegram_api::jsonNull::ID:
      return "N";
    case telegram_api::jsonBool::ID:
      return static_cast<const telegram_api::jsonBool *>(value)->value_ ? "B1" : "B0";
    case telegram_api::jsonNumber::ID:
      return bits_token(static_cast<const telegram_api::jsonNumber *>(value)->value_);
    case telegram_api::jsonString::ID:
      return "S" + to_hex(static_cast<const telegram_api::jsonString *>(value)->value_);
    case telegram_api::jsonArray::ID: {
      string out = "A[";
      bool first = true;
      for (auto &child : static_cast<const telegram_api::jsonArray *>(value)->value_) {
        if (!first) {
          out.push_back(',');
        }
        first = false;
        out += dump_wire(child.get());
      }
      out.push_back(']');
      return out;
    }
    case telegram_api::jsonObject::ID: {
      string out = "O{";
      bool first = true;
      for (auto &member : static_cast<const telegram_api::jsonObject *>(value)->value_) {
        if (!first) {
          out.push_back(',');
        }
        first = false;
        out.push_back('k');
        out += to_hex(member == nullptr ? Slice() : Slice(member->key_));
        out.push_back('=');
        out += dump_wire(member == nullptr ? nullptr : member->value_.get());
      }
      out.push_back('}');
      return out;
    }
    default:
      return "?";
  }
}

// Every output line goes out through one unbuffered `fwrite`.
void emit(string line) {
  line.push_back('\n');
  std::fwrite(line.data(), 1, line.size(), stdout);
}

int run_check(Slice check_case) {
  std::printf("before=null\n");
  std::fflush(stdout);
  telegram_api::object_ptr<telegram_api::JSONValue> null_wire;
  td_api::object_ptr<td_api::JsonValue> null_td;
  if (check_case == "null_object") {
    td::convert_json_value_object(null_wire);
  } else if (check_case == "null_member") {
    telegram_api::array<telegram_api::object_ptr<telegram_api::jsonObjectValue>> members;
    members.push_back(nullptr);
    td::convert_json_value_object(telegram_api::make_object<telegram_api::jsonObject>(std::move(members)));
  } else if (check_case == "null_array_element") {
    telegram_api::array<telegram_api::object_ptr<telegram_api::JSONValue>> values;
    values.push_back(nullptr);
    td::convert_json_value_object(telegram_api::make_object<telegram_api::jsonArray>(std::move(values)));
  } else if (check_case == "null_td_member") {
    vector<td_api::object_ptr<td_api::jsonObjectMember>> members;
    members.push_back(nullptr);
    td::convert_json_value(td_api::make_object<td_api::jsonValueObject>(std::move(members)));
  } else {
    std::fprintf(stderr, "unknown check case\n");
    return 2;
  }
  std::printf("survived=1\n");
  return 0;
}

}  // namespace

int main(int argc, char **argv) {
#ifdef _WIN32
  _setmode(_fileno(stdout), _O_BINARY);
#endif
  std::setvbuf(stdout, nullptr, _IONBF, 0);
  if (argc == 3 && std::strcmp(argv[1], "--check") == 0) {
    return run_check(Slice(argv[2]));
  }
  if (argc != 2) {
    std::fprintf(stderr, "usage: json_value_convert_probe <script.txt>\n");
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
    if (command == "wire" || command == "tdo" || command == "rt") {
      if (tokens.size() != 2) {
        std::fprintf(stderr, "%.*s wants exactly one spec\n", static_cast<int>(command.size()), command.data());
        return 2;
      }
      SpecParser parser(tokens[1]);
      if (command == "wire") {
        auto wire = parse_wire(parser);
        auto value = td::convert_json_value_object(wire);
        auto json = td::get_json_string(value.get());
        emit("w2t json=" + to_hex(json) + " dump=" + dump_td(value.get()));
      } else if (command == "tdo") {
        auto value = parse_td(parser);
        auto wire = td::convert_json_value(std::move(value));
        emit("t2w dump=" + dump_wire(wire.get()));
      } else {
        auto value = parse_td(parser);
        auto before = td::get_json_string(value.get());
        auto wire = td::convert_json_value(std::move(value));
        auto back = td::convert_json_value_object(wire);
        auto after = td::get_json_string(back.get());
        emit("rt before=" + to_hex(before) + " after=" + to_hex(after));
      }
      if (!parser.eof()) {
        std::fprintf(stderr, "trailing spec bytes\n");
        return 2;
      }
    } else if (command == "tnull") {
      auto wire = td::convert_json_value(nullptr);
      emit("tnull dump=" + dump_wire(wire.get()));
    } else if (command == "tnullelem") {
      vector<td_api::object_ptr<td_api::JsonValue>> values;
      values.push_back(nullptr);
      auto wire = td::convert_json_value(td_api::make_object<td_api::jsonValueArray>(std::move(values)));
      emit("tnullelem dump=" + dump_wire(wire.get()));
    } else {
      std::fprintf(stderr, "unknown command\n");
      return 2;
    }
  }
  return 0;
}