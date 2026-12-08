// Oracle for seven pure helpers of `td/telegram/misc.cpp`, driven by a script:
//
//   misc_remainder_probe <script.txt>
//
// Commands (one per line, `<name>` is plain text, `hex-<bytes>` or `-` = empty):
//   cur <int64>     check_currency_amount
//   lang <name>     validate_bot_language_code (Status code + message verbatim)
//   color <int32>   is_valid_color
//   prem <months>   get_premium_duration_day_count
//   premd <days>    get_premium_duration_month_count
//   code <name>     find_authentication_codes (insertion order)
//   empty <name>    is_empty_string
//
// There is no `--check` case: none of the seven functions has a CHECK/assert
// reachable from its own inputs.
//
// Build:
//
//   g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -I . -I td/generate/auto -I tdutils
//   -I tdactor -I tdnet -I C:/projects/td/.td-build/tdutils tools/fixtures/misc_remainder_probe.cpp
//   -Wl,--start-group C:/projects/td/.td-build/libtdcore.a C:/projects/td/.td-build/libtdapi.a
//   C:/projects/td/.td-build/libtdmtproto.a C:/projects/td/.td-build/tdnet/libtdnet.a
//   C:/projects/td/.td-build/tdtl/libtdtl.a C:/projects/td/.td-build/tde2e/libtde2e.a
//   C:/projects/td/.td-build/tdutils/libtdutils.a C:/projects/td/.td-build/tdactor/libtdactor.a
//   -Wl,--end-group -lssl -lcrypto -lz -lws2_32 -lpsapi -lcrypt32 -lsecur32
//   -lmswsock -liphlpapi -ldnsapi -o C:/projects/td/.td-probe/misc_remainder_probe.exe
//
// Quirks this probe reproduces verbatim (docs/facts.md F312):
//   * `get_premium_duration_month_count` clamps to 1 with C++ truncating
//     division, so `-1` and `1` days both give 1 month;
//   * `get_premium_duration_day_count` maps every negative, zero and
//     out-of-range (> 10000000) month count to 7 days;
//   * `find_authentication_codes` concatenates digits across `-` inside one
//     run and then keeps the run only if the *digit* count is 5..7, so
//     "12345-67890" yields nothing;
//   * `is_empty_string` delegates to `strip_empty_characters`.

#include "td/telegram/misc.h"

#include "td/utils/Slice.h"
#include "td/utils/Status.h"
#include "td/utils/misc.h"

#include <cstdio>
#include <cstring>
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

int hex_digit_value(unsigned char c) {
  if ('0' <= c && c <= '9') {
    return c - '0';
  }
  if ('a' <= c && c <= 'f') {
    return c - 'a' + 10;
  }
  std::fprintf(stderr, "bad hex digit\n");
  std::exit(2);
}

std::string parse_text(Slice token) {
  if (token == "-") {
    return std::string();
  }
  if (token.size() > 4 && token.substr(0, 4) == "hex-") {
    Slice hex = token.substr(4);
    if (hex.size() % 2 != 0) {
      std::fprintf(stderr, "bad hex length\n");
      std::exit(2);
    }
    std::string out;
    out.reserve(hex.size() / 2);
    for (size_t i = 0; i < hex.size(); i += 2) {
      out.push_back(static_cast<char>((hex_digit_value(static_cast<unsigned char>(hex[i])) << 4) |
                                      hex_digit_value(static_cast<unsigned char>(hex[i + 1]))));
    }
    return out;
  }
  return token.str();
}

}  // namespace

int main(int argc, char **argv) {
  std::setvbuf(stdout, nullptr, _IONBF, 0);
  if (argc != 2) {
    std::fprintf(stderr, "usage: misc_remainder_probe <script.txt>\n");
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
    if (command == "cur") {
      auto amount = td::to_integer<td::int64>(tokens[1]);
      std::printf("cur a=%lld valid=%d\n", static_cast<long long>(amount),
                  static_cast<int>(td::check_currency_amount(amount)));
    } else if (command == "lang") {
      auto status = td::validate_bot_language_code(parse_text(tokens[1]));
      const auto &message = status.message();
      std::printf("lang ok=%d code=%d msg=%s\n", static_cast<int>(status.is_ok()), status.code(),
                  message.empty() ? "-" : message.c_str());
    } else if (command == "color") {
      auto color = td::to_integer<td::int32>(tokens[1]);
      std::printf("color c=%d valid=%d\n", static_cast<int>(color), static_cast<int>(td::is_valid_color(color)));
    } else if (command == "prem") {
      auto months = td::to_integer<td::int32>(tokens[1]);
      std::printf("prem m=%d days=%d\n", static_cast<int>(months),
                  static_cast<int>(td::get_premium_duration_day_count(months)));
    } else if (command == "premd") {
      auto days = td::to_integer<td::int32>(tokens[1]);
      std::printf("premd d=%d months=%d\n", static_cast<int>(days),
                  static_cast<int>(td::get_premium_duration_month_count(days)));
    } else if (command == "code") {
      auto text = parse_text(tokens[1]);
      std::vector<td::string> codes;
      td::find_authentication_codes(Slice(text), codes);
      std::printf("code n=%d", static_cast<int>(codes.size()));
      for (const auto &code : codes) {
        std::printf(" %s", code.c_str());
      }
      std::printf("\n");
    } else if (command == "empty") {
      auto text = parse_text(tokens[1]);
      std::printf("empty v=%d\n", static_cast<int>(td::is_empty_string(text)));
    } else {
      std::fprintf(stderr, "unknown command %s\n", command.str().c_str());
      return 2;
    }
  }
  return 0;
}