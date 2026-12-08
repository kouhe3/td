// Oracle for the five `get_json_value_*` accessors of td/telegram/JsonValue.cpp
// (lines 199-246) driven by a script.
//
//   json_value_accessors_probe <script.txt>
//   json_value_accessors_probe --check <case>   one fixed case per process, only
//                                               to see whether the implementation
//                                               aborts on a null JSONValue
//
// The face is five accessors over `telegram_api::JSONValue`: each one CHECKs
// that the pointer is not null, then dispatches on `get_id()`:
//
//   bool   jsonBool.value_                      -> otherwise false  + LOG(ERROR)
//   int    static_cast<int32>(jsonNumber.value_) -> otherwise 0      + LOG(ERROR)
//   long   jsonString.value_ through to_integer<int64>
//          jsonNumber.value_ through static_cast<int64>
//                                               -> otherwise 0      + LOG(ERROR)
//   double jsonNumber.value_                     -> otherwise 0.0    + LOG(ERROR)
//   string jsonString.value_ (moved out)         -> otherwise ""     + LOG(ERROR)
//
// Every command builds a fresh `JSONValue` for each of the five calls (the
// accessors take `object_ptr&&`, so they consume their argument) and prints one
// line:
//
//   bv=<0|1> iv=<int32> lv=<int64> dv=<16 hex digits> sv=<hex|->      ("-" = empty)
//
// `dv` is the IEEE754 bit pattern of the returned double, so `-0.0`, `inf`,
// NaN payloads and denormals survive the trip; a string result is hex-encoded
// byte for byte, which keeps invalid UTF-8 and embedded NULs visible.
//
// Script lines (blank lines and '#' comments ignored):
//   bool <0|1>        jsonBool
//   bits <16 hex>     jsonNumber built from an IEEE754 bit pattern (never a
//                     decimal literal, so no string-to-double rounding enters)
//   str <hex|->       jsonString ("-" is the empty string)
//   arr | obj         empty jsonArray / jsonObject
//
// Build (`JsonValue.cpp` lives in libtdcore.a):
//
//   g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -I . -I td/generate/auto -I tdutils
//   -I C:/projects/td/.td-build/tdutils tools/fixtures/json_value_accessors_probe.cpp
//   -Wl,--start-group C:/projects/td/.td-build/libtdcore.a C:/projects/td/.td-build/libtdapi.a
//   C:/projects/td/.td-build/tdutils/libtdutils.a C:/projects/td/.td-build/tdactor/libtdactor.a
//   -Wl,--end-group -lssl -lcrypto -lz -lws2_32 -lpsapi
//   -o C:/projects/td/.td-probe/json_value_accessors_probe.exe
//
// Measured quirks this probe encodes: `_int` and `_long` static_cast a double
// outside the target range or NaN, which the compiler turns into `cvttsd2si`;
// the hardware result (the INT_MIN/INT64_MIN sentinel) is what the corpus
// records, and the Rust side has to spell it out because Rust's `as` saturates.

#include "td/telegram/JsonValue.h"

#include "td/telegram/telegram_api.h"

#include "td/utils/common.h"
#include "td/utils/misc.h"
#include "td/utils/Slice.h"

#include <cstdio>
#include <cstring>
#include <fstream>
#include <string>
#include <utility>
#include <vector>

namespace {

using td::int32;
using td::int64;
using td::Slice;
using td::string;
using td::uint64;
using td::vector;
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
  if (c >= 'A' && c <= 'F') {
    return c - 'A' + 10;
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

uint64 parse_bits(Slice token) {
  if (token.size() != 16) {
    std::fprintf(stderr, "bits wants 16 hex digits\n");
    std::exit(2);
  }
  uint64 value = 0;
  for (auto c : token) {
    value = value * 16 + static_cast<uint64>(hex_digit(c));
  }
  return value;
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

enum class Kind { Bool, Number, String, Array, Object };

struct Value {
  Kind kind = Kind::Bool;
  bool boolean = false;
  double number = 0.0;
  string text;
};

telegram_api::object_ptr<telegram_api::JSONValue> make_value(const Value &value) {
  switch (value.kind) {
    case Kind::Bool:
      return telegram_api::make_object<telegram_api::jsonBool>(value.boolean);
    case Kind::Number:
      return telegram_api::make_object<telegram_api::jsonNumber>(value.number);
    case Kind::String:
      return telegram_api::make_object<telegram_api::jsonString>(value.text);
    case Kind::Array:
      return telegram_api::make_object<telegram_api::jsonArray>(
          telegram_api::array<telegram_api::object_ptr<telegram_api::JSONValue>>());
    case Kind::Object:
      return telegram_api::make_object<telegram_api::jsonObject>(
          telegram_api::array<telegram_api::object_ptr<telegram_api::jsonObjectValue>>());
  }
  std::fprintf(stderr, "unreachable kind\n");
  std::exit(2);
}

void dump_line(const Value &value) {
  auto bv = td::get_json_value_bool(make_value(value), "bv");
  auto iv = td::get_json_value_int(make_value(value), "iv");
  auto lv = td::get_json_value_long(make_value(value), "lv");
  auto dv = td::get_json_value_double(make_value(value), "dv");
  auto sv = td::get_json_value_string(make_value(value), "sv");
  std::printf("bv=%d iv=%d lv=%lld dv=%016llx sv=%s\n", static_cast<int>(bv), static_cast<int>(iv),
              static_cast<long long>(lv), static_cast<unsigned long long>(double_bits(dv)),
              sv.empty() ? "-" : to_hex(sv).c_str());
}

}  // namespace

int main(int argc, char **argv) {
  if (argc == 3 && std::strcmp(argv[1], "--check") == 0) {
    Slice check_case(argv[2]);
    telegram_api::object_ptr<telegram_api::JSONValue> null_value;
    std::printf("before=null\n");
    std::fflush(stdout);
    if (check_case == "null_bool") {
      std::printf("survived=%d\n", static_cast<int>(td::get_json_value_bool(std::move(null_value), "bv")));
    } else if (check_case == "null_int") {
      std::printf("survived=%d\n", static_cast<int>(td::get_json_value_int(std::move(null_value), "iv")));
    } else if (check_case == "null_long") {
      std::printf("survived=%lld\n", static_cast<long long>(td::get_json_value_long(std::move(null_value), "lv")));
    } else if (check_case == "null_double") {
      std::printf("survived=%016llx\n",
                  static_cast<unsigned long long>(double_bits(td::get_json_value_double(std::move(null_value), "dv"))));
    } else if (check_case == "null_string") {
      std::printf("survived=%s\n", to_hex(td::get_json_value_string(std::move(null_value), "sv")).c_str());
    } else {
      std::fprintf(stderr, "unknown check case\n");
      return 2;
    }
    return 0;
  }

  if (argc != 2) {
    std::fprintf(stderr, "usage: json_value_accessors_probe <script.txt>\n");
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
    Value value;
    if (command == "bool") {
      value.kind = Kind::Bool;
      value.boolean = tokens[1] == "1";
    } else if (command == "bits") {
      value.kind = Kind::Number;
      value.number = bits_double(parse_bits(tokens[1]));
    } else if (command == "str") {
      value.kind = Kind::String;
      value.text = tokens[1] == "-" ? string() : from_hex(tokens[1]);
    } else if (command == "arr") {
      value.kind = Kind::Array;
    } else if (command == "obj") {
      value.kind = Kind::Object;
    } else {
      std::fprintf(stderr, "unknown command\n");
      return 2;
    }
    dump_line(value);
  }
  return 0;
}