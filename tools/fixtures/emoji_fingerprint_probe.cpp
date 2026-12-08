// Oracle for `td/telegram/misc.cpp` lines 323-388: `get_emoji_fingerprint
// (uint64)` and `get_emoji_fingerprints(const unsigned char *)`, driven by a
// script.
//
//   emoji_fingerprint_probe <script.txt>
//
// Commands (one per line; blank lines and lines starting with `#` are skipped):
//
//   fp <n>      `n` is a decimal or `0x`-hex uint64
//               -> `fp n=<decimal n> len=<byte count> hex=<lowercase hex>`
//   fps <hex>   exactly 64 hex chars = the 32 raw bytes, `memcpy`'d as-is
//               -> four lines `fps i=<0..3> n=<big-endian uint64> len=.. hex=..`
//
// Measured behaviour (docs/facts.md F309/F310): the static table holds 333
// `u8""` literals (the `// comment for clang-format` line inside the
// initializer is not an entry), the index is
// `(num & 0x7FFFFFFFFFFFFFFF) % 333`, and `get_emoji_fingerprints` reads four
// big-endian `uint64` from `buffer + 8 * i` without any length check.
//
// `get_emoji_fingerprint` has no declaration in `td/telegram/misc.h` (only the
// plural form is exposed there), so it is redeclared here; the definition is
// the non-static one in `libtdcore.a` (`misc.cpp.obj`).
//
// Build:
//
//   g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -I . -I td/generate/auto
//   -I tdutils -I tdactor -I tdnet -I C:/projects/td/.td-build/tdutils
//   tools/fixtures/emoji_fingerprint_probe.cpp
//   -Wl,--start-group C:/projects/td/.td-build/libtdcore.a C:/projects/td/.td-build/libtdapi.a
//   C:/projects/td/.td-build/libtdmtproto.a C:/projects/td/.td-build/tdnet/libtdnet.a
//   C:/projects/td/.td-build/tdtl/libtdtl.a C:/projects/td/.td-build/tde2e/libtde2e.a
//   C:/projects/td/.td-build/tdutils/libtdutils.a C:/projects/td/.td-build/tdactor/libtdactor.a
//   -Wl,--end-group -lssl -lcrypto -lz -lws2_32 -lpsapi -lcrypt32 -lsecur32
//   -lmswsock -liphlpapi -ldnsapi -o C:/projects/td/.td-probe/emoji_fingerprint_probe.exe

#include "td/telegram/misc.h"

#include "td/utils/Slice.h"
#include "td/utils/common.h"

#include <cstdio>
#include <cstring>
#include <fstream>
#include <string>
#include <vector>

using td::Slice;
using td::uint64;

namespace td {
// Defined in `td/telegram/misc.cpp` but absent from `td/telegram/misc.h`.
string get_emoji_fingerprint(uint64 num);
}  // namespace td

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

bool hex_digit(char c, unsigned int &value) {
  if ('0' <= c && c <= '9') {
    value = static_cast<unsigned int>(c - '0');
    return true;
  }
  if ('a' <= c && c <= 'f') {
    value = static_cast<unsigned int>(c - 'a' + 10);
    return true;
  }
  if ('A' <= c && c <= 'F') {
    value = static_cast<unsigned int>(c - 'A' + 10);
    return true;
  }
  return false;
}

// `n` is a decimal or `0x`/`0X`-prefixed hexadecimal uint64.
uint64 parse_uint64(Slice token) {
  uint64 value = 0;
  unsigned int base = 10;
  if (token.size() > 2 && token[0] == '0' && (token[1] == 'x' || token[1] == 'X')) {
    base = 16;
    token = token.substr(2);
  }
  for (auto c : token) {
    unsigned int digit = 0;
    if (!hex_digit(c, digit) || digit >= base) {
      std::fprintf(stderr, "bad uint64 token\n");
      std::exit(2);
    }
    value = value * base + digit;
  }
  return value;
}

// Exactly 32 bytes from 64 hex characters.
void parse_hex32(Slice token, unsigned char *out) {
  if (token.size() != 64) {
    std::fprintf(stderr, "fps needs exactly 64 hex chars\n");
    std::exit(2);
  }
  for (size_t i = 0; i < 32; i++) {
    unsigned int hi = 0;
    unsigned int lo = 0;
    if (!hex_digit(token[2 * i], hi) || !hex_digit(token[2 * i + 1], lo)) {
      std::fprintf(stderr, "bad hex digit\n");
      std::exit(2);
    }
    out[i] = static_cast<unsigned char>((hi << 4) | lo);
  }
}

std::string hex_of(const char *data, size_t size) {
  static const char DIGITS[] = "0123456789abcdef";
  std::string result;
  result.reserve(2 * size);
  for (size_t i = 0; i < size; i++) {
    auto byte = static_cast<unsigned char>(data[i]);
    result.push_back(DIGITS[byte >> 4]);
    result.push_back(DIGITS[byte & 15]);
  }
  return result;
}

void print_fp(const char *prefix, uint64 num, const std::string &emoji) {
  std::printf("%s n=%llu len=%zu hex=%s\n", prefix, static_cast<unsigned long long>(num), emoji.size(),
              hex_of(emoji.data(), emoji.size()).c_str());
}

std::string read_emoji_fingerprint(uint64 num) {
  return td::get_emoji_fingerprint(num);
}

}  // namespace

int main(int argc, char **argv) {
  std::setvbuf(stdout, nullptr, _IONBF, 0);
  if (argc != 2) {
    std::fprintf(stderr, "usage: emoji_fingerprint_probe <script.txt>\n");
    return 2;
  }

  auto script = read_all(argv[1]);
  size_t pos = 0;
  while (pos <= script.size()) {
    size_t end = script.find('\n', pos);
    if (end == std::string::npos) {
      end = script.size();
    }
    auto line = trim_line(Slice(script).substr(pos, end - pos));
    pos = end + 1;
    if (line.empty() || line[0] == '#') {
      continue;
    }
    auto tokens = split_tokens(line);
    auto command = tokens[0];
    if (command == "fp") {
      print_fp("fp", parse_uint64(tokens[1]), read_emoji_fingerprint(parse_uint64(tokens[1])));
    } else if (command == "fps") {
      unsigned char buffer[32];
      parse_hex32(tokens[1], buffer);
      unsigned char copy[32];  // the oracle takes a mutable buffer by contract; feed a plain copy
      std::memcpy(copy, buffer, sizeof(copy));
      auto result = td::get_emoji_fingerprints(copy);
      if (result.size() != 4) {
        std::fprintf(stderr, "get_emoji_fingerprints returned %zu values\n", result.size());
        return 2;
      }
      for (int i = 0; i < 4; i++) {
        uint64 num = 0;
        for (int j = 0; j < 8; j++) {
          num = (num << 8) | static_cast<uint64>(copy[8 * i + j]);
        }
        char prefix[16];
        std::snprintf(prefix, sizeof(prefix), "fps i=%d", i);
        print_fp(prefix, num, result[static_cast<size_t>(i)]);
      }
    } else {
      std::fprintf(stderr, "unknown command %s\n", command.str().c_str());
      return 2;
    }
  }
  return 0;
}