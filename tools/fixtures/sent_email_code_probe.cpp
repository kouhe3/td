// Oracle for `td/telegram/SentEmailCode.{h,cpp}`, driven by a script.
// No Td, no actor, no clock -- the face is two fields, one range check and one
// emptiness rule:
//
//   1. the object constructor copies `email_pattern_` verbatim and takes
//      `length_`, then clamps `code_length_ < 0 || code_length_ >= 100` to 0
//      with `LOG(ERROR)` (window is [0, 100): 99 survives, 100 is reset);
//   2. `is_empty()` is ONLY `email_address_pattern_.empty()` -- the code length
//      never enters it;
//   3. `get_email_address_authentication_code_info_object()` returns nullptr
//      when empty, otherwise `emailAddressAuthenticationCodeInfo(pattern,
//      length)`.
//
// There is no CHECK/UNREACHABLE on any of these paths: an out-of-window length
// is logged and reset, so `--check` has no abort pair to compare and the
// channel is deliberately empty in the instrument.
//
// Commands (stdin via a script file, one command per line; `#` and blank lines
// are skipped):
//   sec <hex pattern> <length>   build telegram_api::account_sentEmailCode with
//                                exactly those bytes and that length, then
//                                construct td::SentEmailCode from it
//   def                          the default constructor `SentEmailCode()`
//
// `<hex pattern>` is lowercase hex, one byte per two digits; `-` is the empty
// pattern. The pattern is printed back as hex so non-ASCII, NUL and invalid
// UTF-8 bytes are exact.
//
// Output (one line per command, stdout only; the LOG(ERROR) text goes to
// stderr and is not part of the criteria):
//   len=<v> empty=<0|1> obj=null                      (the object is nullptr)
//   obj=<int32 class id> pattern=<hex> length=<v>      (the object, read back)
//
// Two measurement notes:
//   * `len=` in the nullptr line is the code length the constructor stored,
//     read back through the public `store` template (td::tl_calc_length +
//     td::tl_store_unsafe) and decoded with the plain, byte-exact `TlParser`.
//     Without it the clamp would be invisible whenever the pattern is empty.
//   * `telegram_api::account_sentEmailCode` is `final` and generated with only
//     a `TlBufferParser` constructor (no field-taking one), so the probe
//     fetches an all-default object from an 8-byte dummy TL buffer (empty
//     string + int32 0) and then assigns the two public fields the face reads.
//     The `TlBufferParser` string sanitizing (NUL -> space, invalid UTF-8
//     truncated) therefore never touches the pattern bytes under test; the
//     read-back goes through `TlParser`, which does not sanitize.
//
// Build from the repo root against a configured C:/projects/td/.td-build:
//   g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -I . -I td/generate/auto -I tdutils
//   -I tdactor -I tdnet -I C:/projects/td/.td-build/tdutils tools/fixtures/sent_email_code_probe.cpp
//   -Wl,--start-group C:/projects/td/.td-build/libtdcore.a C:/projects/td/.td-build/libtdapi.a
//   C:/projects/td/.td-build/libtdmtproto.a C:/projects/td/.td-build/tdnet/libtdnet.a
//   C:/projects/td/.td-build/tdtl/libtdtl.a C:/projects/td/.td-build/tde2e/libtde2e.a
//   C:/projects/td/.td-build/tdutils/libtdutils.a C:/projects/td/.td-build/tdactor/libtdactor.a
//   -Wl,--end-group -lssl -lcrypto -lz -lws2_32 -lpsapi -lcrypt32 -lsecur32
//   -lmswsock -liphlpapi -ldnsapi -o C:/projects/td/.td-probe/sent_email_code_probe.exe

#include "td/telegram/SentEmailCode.h"

#include "td/telegram/td_api.h"
#include "td/telegram/telegram_api.h"

#include "td/tl/tl_object_parse.h"
#include "td/utils/Slice.h"
#include "td/utils/buffer.h"
#include "td/utils/misc.h"
#include "td/utils/tl_parsers.h"
#include "td/utils/tl_storers.h"

#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <string>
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

// strtoll, not to_integer: the corpus contains INT32_MAX, whose magnitude does
// not fit in a positive 32-bit accumulator.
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
    std::fprintf(stderr, "odd-length hex pattern\n");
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

td::telegram_api::object_ptr<td::telegram_api::account_sentEmailCode> make_api_code(const std::string &pattern,
                                                                                    td::int32 length) {
  // 8-byte all-default payload: TL string "" (0x00 + 3 pad bytes) and int32 0.
  static const char dummy[8] = {0, 0, 0, 0, 0, 0, 0, 0};
  td::BufferSlice buffer(dummy, sizeof(dummy));
  td::TlBufferParser parser(&buffer);
  auto code = td::telegram_api::account_sentEmailCode::fetch(parser);
  if (parser.get_error() != nullptr || code == nullptr) {
    std::fprintf(stderr, "cannot build account_sentEmailCode: %s\n",
                 parser.get_error() == nullptr ? "null" : parser.get_error());
    std::exit(2);
  }
  code->email_pattern_ = pattern;
  code->length_ = length;
  return code;
}

struct StoredCode {
  std::string pattern;
  td::int32 length = 0;
};

// Read `email_address_pattern_` / `code_length_` back through the public
// `store` template. `TlParser` (not `TlBufferParser`) decodes it, so the bytes
// come back untouched.
StoredCode read_back(const td::SentEmailCode &code) {
  size_t size = td::tl_calc_length(code);
  std::string bytes(size, '\0');
  auto written = td::tl_store_unsafe(code, reinterpret_cast<unsigned char *>(&bytes[0]));
  if (written != size) {
    std::fprintf(stderr, "store size mismatch %zu != %zu\n", written, size);
    std::exit(2);
  }
  td::TlParser parser{td::Slice(bytes)};
  StoredCode result;
  result.pattern = td::TlFetchString<std::string>::parse(parser);
  result.length = td::TlFetchInt::parse(parser);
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

void print_code(const td::SentEmailCode &code) {
  auto object = code.get_email_address_authentication_code_info_object();
  if (object == nullptr) {
    auto stored = read_back(code);
    std::printf("len=%d empty=%d obj=null\n", static_cast<int>(stored.length),
                static_cast<int>(code.is_empty()));
    return;
  }
  // The generated `get_id()` override is private; call the public TlObject one
  // so the printed id is the virtual, dynamic one.
  std::printf("obj=%d pattern=", static_cast<int>(static_cast<const td::TlObject &>(*object).get_id()));
  print_hex(object->email_address_pattern_);
  std::printf(" length=%d\n", static_cast<int>(object->length_));
}

}  // namespace

int main(int argc, char **argv) {
  std::setvbuf(stdout, nullptr, _IONBF, 0);
  if (argc != 2) {
    std::fprintf(stderr, "usage: sent_email_code_probe <script.txt>\n");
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
    if (command == "sec") {
      if (tokens.size() != 3) {
        std::fprintf(stderr, "bad sec command\n");
        return 2;
      }
      auto pattern = decode_hex(tokens[1]);
      auto length = parse_i32(tokens[2]);
      auto api_code = make_api_code(pattern, length);
      td::SentEmailCode code(std::move(api_code));
      print_code(code);
    } else if (command == "def") {
      if (tokens.size() != 1) {
        std::fprintf(stderr, "bad def command\n");
        return 2;
      }
      td::SentEmailCode code;
      print_code(code);
    } else {
      std::fprintf(stderr, "bad command\n");
      return 2;
    }
  }
  std::fflush(stdout);
  return 0;
}