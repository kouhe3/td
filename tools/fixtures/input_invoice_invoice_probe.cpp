// Oracle for `td::InputInvoice::Invoice` (`td/telegram/InputInvoice.h:34-58`)
// and its `store`/`parse` templates (`td/telegram/InputInvoice.hpp:20-94`),
// including the nested `td::LabeledPricePart` (`LabeledPricePart.h:40-49`).
//
// The wire is a twelve-bit `uint32` flag word —
//   bits 0..7 the real booleans `is_test`, `need_name`, `need_phone_number`,
//     `need_email_address`, `need_shipping_address`, `is_flexible`,
//     `send_phone_number_to_provider`, `send_email_address_to_provider`;
//   bit8 `max_tip_amount != 0`, bit9 a non-empty recurring URL,
//   bit10 a non-empty terms URL, bit11 `subscription_period != 0` —
// then the always-written currency (TL string), the price parts (an int32 count
// then, per element, a label TL string and an int64 amount), the optional tip
// (int64 plus a `vector<int64>`), the two optional URLs and the optional int32
// period.
//
// No version branch, no CHECK, no validation. Unknown flag bits above bit11
// record an error at offset 4 and parsing continues. `Invoice` is a private
// nested struct, so the probe needs `-fno-access-control`.
//
// Commands (blank lines and '#' comments skipped):
//   st <is_test> <need_name> <need_phone> <need_email> <need_ship> <flexible>
//      <send_phone> <send_email> <currency-hex|-> <label-hex:amount csv|->
//      <max_tip int64> <suggested int64 csv|-> <recurring-hex|-> <terms-hex|->
//      <subscription_period int32>
//   p <wire-hex>                  parse
//
// Output (one line per command):
//   st len=<n> bytes=<hex>
//   p ok=<0|1> errpos=<n> left=<n> test=<0|1> need_name=<0|1> need_phone=<0|1>
//     need_email=<0|1> need_ship=<0|1> flexible=<0|1> send_phone=<0|1>
//     send_email=<0|1> currency=<hex|-> parts=<label-hex:amount csv|->
//     tip=<int64> suggested=<csv|-> recurring=<hex|-> terms=<hex|->
//     period=<int32> restore=<hex>
//
// Build from the repo root against a configured C:/projects/td/.td-build:
//   g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -fno-access-control -I . -I td/generate/auto
//   -I tdutils -I tdactor -I tdnet -I C:/projects/td/.td-build/tdutils tools/fixtures/input_invoice_invoice_probe.cpp
//   -Wl,--start-group C:/projects/td/.td-build/libtdcore.a C:/projects/td/.td-build/libtdapi.a
//   C:/projects/td/.td-build/libtdmtproto.a C:/projects/td/.td-build/tdnet/libtdnet.a
//   C:/projects/td/.td-build/tdtl/libtdtl.a C:/projects/td/.td-build/tde2e/libtde2e.a
//   C:/projects/td/.td-build/tddb/libtddb.a C:/projects/td/.td-build/sqlite/libtdsqlite.a
//   C:/projects/td/.td-build/tdutils/libtdutils.a C:/projects/td/.td-build/tdactor/libtdactor.a
//   -Wl,--end-group -lssl -lcrypto -lz -lws2_32 -lpsapi -lcrypt32 -lsecur32
//   -lmswsock -liphlpapi -ldnsapi -o C:/projects/td/.td-probe/input_invoice_invoice_probe.exe

#include "td/telegram/InputInvoice.h"
#include "td/telegram/InputInvoice.hpp"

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

vector<Slice> split_char(Slice text, char separator) {
  vector<Slice> parts;
  while (!text.empty()) {
    size_t i = 0;
    while (i < text.size() && text[i] != separator) {
      i++;
    }
    parts.push_back(text.substr(0, i));
    text.remove_prefix(i);
    if (!text.empty()) {
      text.remove_prefix(1);
    }
  }
  return parts;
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

bool parse_bool(Slice token) {
  return parse_i64(token) != 0;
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

string hex_or_dash(const string &bytes) {
  return bytes.empty() ? string("-") : hex_bytes(bytes);
}

// args: eight booleans, currency-hex, parts-csv, max-tip, suggested-csv,
//       recurring-hex, terms-hex, period
td::InputInvoice::Invoice build_invoice(const vector<Slice> &args) {
  if (args.size() != 15) {
    std::fprintf(stderr, "st wants 15 arguments\n");
    std::exit(2);
  }
  td::InputInvoice::Invoice value;
  value.is_test_ = parse_bool(args[0]);
  value.need_name_ = parse_bool(args[1]);
  value.need_phone_number_ = parse_bool(args[2]);
  value.need_email_address_ = parse_bool(args[3]);
  value.need_shipping_address_ = parse_bool(args[4]);
  value.is_flexible_ = parse_bool(args[5]);
  value.send_phone_number_to_provider_ = parse_bool(args[6]);
  value.send_email_address_to_provider_ = parse_bool(args[7]);
  value.currency_ = decode_hex(args[8]);
  for (auto item : split_char(args[9], ',')) {
    if (item == "-") {
      continue;
    }
    auto parts = split_char(item, ':');
    if (parts.size() != 2) {
      std::fprintf(stderr, "price part wants label-hex:amount\n");
      std::exit(2);
    }
    td::LabeledPricePart part;
    part.label_ = decode_hex(parts[0]);
    part.amount_ = parse_i64(parts[1]);
    value.price_parts_.push_back(std::move(part));
  }
  value.max_tip_amount_ = parse_i64(args[10]);
  for (auto item : split_char(args[11], ',')) {
    if (item == "-") {
      continue;
    }
    value.suggested_tip_amounts_.push_back(parse_i64(item));
  }
  value.recurring_payment_terms_of_service_url_ = decode_hex(args[12]);
  value.terms_of_service_url_ = decode_hex(args[13]);
  value.subscription_period_ = parse_i32(args[14]);
  return value;
}

string parts_text(const vector<td::LabeledPricePart> &parts) {
  if (parts.empty()) {
    return string("-");
  }
  string result;
  for (size_t i = 0; i < parts.size(); i++) {
    if (i != 0) {
      result.push_back(',');
    }
    result += hex_or_dash(parts[i].label_);
    result.push_back(':');
    result += std::to_string(static_cast<long long>(parts[i].amount_));
  }
  return result;
}

string amounts_text(const vector<td::int64> &amounts) {
  if (amounts.empty()) {
    return string("-");
  }
  string result;
  for (size_t i = 0; i < amounts.size(); i++) {
    if (i != 0) {
      result.push_back(',');
    }
    result += std::to_string(static_cast<long long>(amounts[i]));
  }
  return result;
}

void print_invoice(const td::InputInvoice::Invoice &value, td::TlParser &parser) {
  parser.fetch_end();
  long long error_pos = parser.get_error() == nullptr ? -1 : static_cast<long long>(parser.get_error_pos());
  string restore = hex_bytes(td::serialize(value));
  std::printf(
      "p ok=%d errpos=%lld left=%zu test=%d need_name=%d need_phone=%d need_email=%d need_ship=%d flexible=%d "
      "send_phone=%d send_email=%d currency=%s parts=%s tip=%lld suggested=%s recurring=%s terms=%s period=%d "
      "restore=%s\n",
      static_cast<int>(parser.get_error() == nullptr), error_pos, parser.get_left_len(),
      static_cast<int>(value.is_test_), static_cast<int>(value.need_name_),
      static_cast<int>(value.need_phone_number_), static_cast<int>(value.need_email_address_),
      static_cast<int>(value.need_shipping_address_), static_cast<int>(value.is_flexible_),
      static_cast<int>(value.send_phone_number_to_provider_),
      static_cast<int>(value.send_email_address_to_provider_), hex_or_dash(value.currency_).c_str(),
      parts_text(value.price_parts_).c_str(), static_cast<long long>(value.max_tip_amount_),
      amounts_text(value.suggested_tip_amounts_).c_str(),
      hex_or_dash(value.recurring_payment_terms_of_service_url_).c_str(),
      hex_or_dash(value.terms_of_service_url_).c_str(), value.subscription_period_, restore.c_str());
}

}  // namespace

int main(int argc, char **argv) {
  std::setvbuf(stdout, nullptr, _IONBF, 0);
  if (argc != 2) {
    std::fprintf(stderr, "usage: input_invoice_invoice_probe <script.txt>\n");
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
      vector<Slice> args(tokens.begin() + 1, tokens.end());
      auto bytes = td::serialize(build_invoice(args));
      std::printf("st len=%zu bytes=%s\n", bytes.size(), hex_bytes(bytes).c_str());
    } else if (command == "p") {
      if (tokens.size() != 2) {
        std::fprintf(stderr, "p wants a wire\n");
        return 2;
      }
      auto raw = decode_hex(tokens[1]);
      td::TlParser parser{Slice(raw)};
      td::InputInvoice::Invoice value;
      td::parse(value, parser);
      print_invoice(value, parser);
    } else {
      std::fprintf(stderr, "bad command\n");
      return 2;
    }
  }
  return 0;
}