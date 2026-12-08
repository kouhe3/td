// Oracle for `td::PremiumGiftOption` (`td/telegram/PremiumGiftOption.h:18-58`)
// and its `store`/`parse` templates (`td/telegram/PremiumGiftOption.hpp:14-70`).
//
// Wire: a `uint32` flag word with eight bits, in this order —
//   bit0 `has_months = months_ != 0`,
//   bit1 `has_currency = !currency_.empty()`,
//   bit2 `has_amount = amount_ != 0`,
//   bit3 `has_bot_url = !bot_url_.empty()`,
//   bit4 `has_store_product = !store_product_.empty()`,
//   bit5 `is_current_` (a real stored flag),
//   bit6 `is_upgrade_` (a real stored flag),
//   bit7 `has_transaction = !transaction_.empty()`;
// then the payload in that same field order, each only when its bit is set:
// `months_` (int32), `currency_` (TL string), `amount_` (int64), `bot_url_`,
// `store_product_` and `transaction_` (TL strings). The two real flags have no
// payload of their own and sit between the string bits.
//
// No validation on the wire (the `is_valid()` method is a runtime predicate),
// no version branch, no CHECK. Fields are private: `-fno-access-control`
// required. No `Td`, no actor.
//
// Commands (blank lines and '#' comments skipped):
//   st <months> <is_current 0|1> <is_upgrade 0|1> <currency-hex|-> <amount> <bot-url-hex|-> <store-product-hex|-> <transaction-hex|->
//   p <wire-hex>
//
// Output (one line per command):
//   st len=<n> bytes=<hex>
//   p ok=<0|1> errpos=<n> left=<n> months=<n> current=<0|1> upgrade=<0|1> currency=<hex|-> amount=<int64> bot=<hex|-> store=<hex|-> tx=<hex|-> restore=<hex>
//
// Build from the repo root against a configured C:/projects/td/.td-build:
//   g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -fno-access-control -I . -I td/generate/auto
//   -I tdutils -I tdactor -I tdnet -I C:/projects/td/.td-build/tdutils tools/fixtures/premium_gift_option_probe.cpp
//   -Wl,--start-group C:/projects/td/.td-build/libtdcore.a C:/projects/td/.td-build/libtdapi.a
//   C:/projects/td/.td-build/libtdmtproto.a C:/projects/td/.td-build/tdnet/libtdnet.a
//   C:/projects/td/.td-build/tdtl/libtdtl.a C:/projects/td/.td-build/tde2e/libtde2e.a
//   C:/projects/td/.td-build/tddb/libtddb.a C:/projects/td/.td-build/sqlite/libtdsqlite.a
//   C:/projects/td/.td-build/tdutils/libtdutils.a C:/projects/td/.td-build/tdactor/libtdactor.a
//   -Wl,--end-group -lssl -lcrypto -lz -lws2_32 -lpsapi -lcrypt32 -lsecur32
//   -lmswsock -liphlpapi -ldnsapi -o C:/projects/td/.td-probe/premium_gift_option_probe.exe

#include "td/telegram/PremiumGiftOption.h"
#include "td/telegram/PremiumGiftOption.hpp"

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

string hex_or_dash(const string &bytes) {
  return bytes.empty() ? string("-") : hex_bytes(bytes);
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
    auto digit = [](char c) -> int {
      if (c >= '0' && c <= '9') {
        return c - '0';
      }
      if (c >= 'a' && c <= 'f') {
        return c - 'a' + 10;
      }
      std::fprintf(stderr, "bad hex digit\n");
      std::exit(2);
    };
    result.push_back(static_cast<char>((digit(token[i]) << 4) | digit(token[i + 1])));
  }
  return result;
}

td::PremiumGiftOption build_option(const vector<Slice> &tokens) {
  if (tokens.size() != 9) {
    std::fprintf(stderr, "st wants 8 arguments\n");
    std::exit(2);
  }
  td::PremiumGiftOption option;
  option.months_ = parse_i32(tokens[1]);
  option.is_current_ = tokens[2] == "1";
  option.is_upgrade_ = tokens[3] == "1";
  option.currency_ = decode_hex(tokens[4]);
  option.amount_ = parse_i64(tokens[5]);
  option.bot_url_ = decode_hex(tokens[6]);
  option.store_product_ = decode_hex(tokens[7]);
  option.transaction_ = decode_hex(tokens[8]);
  return option;
}

}  // namespace

int main(int argc, char **argv) {
  std::setvbuf(stdout, nullptr, _IONBF, 0);
  if (argc != 2) {
    std::fprintf(stderr, "usage: premium_gift_option_probe <script.txt>\n");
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
    if (command == "st") {
      auto bytes = td::serialize(build_option(tokens));
      std::printf("st len=%zu bytes=%s\n", bytes.size(), hex_bytes(bytes).c_str());
    } else if (command == "p") {
      if (tokens.size() != 2) {
        std::fprintf(stderr, "p wants a wire\n");
        return 2;
      }
      auto raw = decode_hex(tokens[1]);
      td::TlParser parser{Slice(raw)};
      td::PremiumGiftOption option;
      td::parse(option, parser);
      parser.fetch_end();
      long long error_pos = parser.get_error() == nullptr ? -1 : static_cast<long long>(parser.get_error_pos());
      auto restore = td::serialize(option);
      std::printf(
          "p ok=%d errpos=%lld left=%zu months=%d current=%d upgrade=%d currency=%s amount=%lld bot=%s store=%s "
          "tx=%s restore=%s\n",
          static_cast<int>(parser.get_error() == nullptr), error_pos, parser.get_left_len(), option.months_,
          static_cast<int>(option.is_current_), static_cast<int>(option.is_upgrade_),
          hex_or_dash(option.currency_).c_str(), static_cast<long long>(option.amount_),
          hex_or_dash(option.bot_url_).c_str(), hex_or_dash(option.store_product_).c_str(),
          hex_or_dash(option.transaction_).c_str(), hex_bytes(restore).c_str());
    } else {
      std::fprintf(stderr, "bad command\n");
      return 2;
    }
  }
  return 0;
}