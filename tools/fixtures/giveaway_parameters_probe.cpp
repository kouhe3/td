// Oracle for `td::GiveawayParameters` (`td/telegram/GiveawayParameters.h:23-92`)
// and its `store`/`parse` templates (`td/telegram/GiveawayParameters.hpp:14-63`).
//
// Wire: a `uint32` flag word with five bits, in this order —
//   bit0 `only_new_subscribers_` (real member, no payload),
//   bit1 `!additional_channel_ids_.empty()` (derived),
//   bit2 `!country_codes_.empty()` (derived),
//   bit3 `winners_are_visible_` (real member, no payload),
//   bit4 `!prize_description_.empty()` (derived),
// then the unconditional `boosted_channel_id_` (`ChannelId::store` writes an
// int64), the optional `additional_channel_ids_` (`vector<ChannelId>`: int32
// count then an int64 each), **`date_` (int32, between the two optional
// list segments)**, the optional `country_codes_` (`vector<string>`: int32
// count then a TL string each) and the optional `prize_description_` (TL
// string).
//
// `ChannelId::parse` (`ChannelId.h:57-65`) is versioned: an int64 from
// `Version::Support64BitIds` (measured as 33) on, an int32 sign-extended below
// it. `is_valid()` (boosted channel, date > 0, each additional channel) does not
// gate the store; there is no `CHECK` and no parse-time validation.
//
// Commands (blank lines and '#' comments skipped):
//   st <boosted int64> <only-new 0|1> <winners-visible 0|1> <additional csv|->
//      <date int32> <countries csv|-> <prize|-|"">
//   p <wire-hex>                  parse at version Next - 1 (64-bit channel ids)
//   pv <version> <wire-hex>       parse at an explicit version
//
// Output (one line per command):
//   st len=<n> bytes=<hex>
//   p ok=<0|1> errpos=<n> left=<n> boosted=<int64> additional=<csv|-> only=<0|1>
//     visible=<0|1> date=<int32> countries=<csv|-> prize=<text|-> restore=<hex>
//   pv version=<n> ok=... (same tail)
//
// Build from the repo root against a configured C:/projects/td/.td-build:
//   g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -fno-access-control -I . -I td/generate/auto
//   -I tdutils -I tdactor -I tdnet -I C:/projects/td/.td-build/tdutils tools/fixtures/giveaway_parameters_probe.cpp
//   -Wl,--start-group C:/projects/td/.td-build/libtdcore.a C:/projects/td/.td-build/libtdapi.a
//   C:/projects/td/.td-build/libtdmtproto.a C:/projects/td/.td-build/tdnet/libtdnet.a
//   C:/projects/td/.td-build/tdtl/libtdtl.a C:/projects/td/.td-build/tde2e/libtde2e.a
//   C:/projects/td/.td-build/tddb/libtddb.a C:/projects/td/.td-build/sqlite/libtdsqlite.a
//   C:/projects/td/.td-build/tdutils/libtdutils.a C:/projects/td/.td-build/tdactor/libtdactor.a
//   -Wl,--end-group -lssl -lcrypto -lz -lws2_32 -lpsapi -lcrypt32 -lsecur32
//   -lmswsock -liphlpapi -ldnsapi -o C:/projects/td/.td-probe/giveaway_parameters_probe.exe

#include "td/telegram/GiveawayParameters.h"
#include "td/telegram/GiveawayParameters.hpp"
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
#include <utility>
#include <vector>

namespace {

using td::Slice;
using td::string;
using td::vector;

// `TlParser` without the `Global` context: `ChannelId::parse` needs `version()`
// to pick the 4- or 8-byte branch.
struct VersionedParser : td::TlParser {
  VersionedParser(Slice slice, td::int32 version) : td::TlParser(slice), version_(version) {
  }

  td::int32 version() const {
    return version_;
  }

 private:
  td::int32 version_;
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

vector<Slice> split_csv(Slice text) {
  vector<Slice> parts;
  if (text == "-") {
    return parts;
  }
  while (!text.empty()) {
    size_t i = 0;
    while (i < text.size() && text[i] != ',') {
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

bool is_empty_token(Slice token) {
  return token.size() == 2 && token[0] == '"' && token[1] == '"';
}

string token_string(Slice token) {
  return is_empty_token(token) ? string() : token.str();
}

string render_str(const string &value) {
  if (value.empty()) {
    return "\"\"";
  }
  string out;
  for (auto c : value) {
    auto v = static_cast<unsigned char>(c);
    if (v >= 32 && v < 127 && c != ',' && c != '"' && c != '\\') {
      out.push_back(c);
    } else {
      char buffer[8];
      std::snprintf(buffer, sizeof(buffer), "\\x%02x", v);
      out += buffer;
    }
  }
  return out;
}

string render_str_list(const vector<string> &values) {
  if (values.empty()) {
    return string("-");
  }
  string result;
  for (size_t i = 0; i < values.size(); i++) {
    if (i != 0) {
      result.push_back(',');
    }
    result += render_str(values[i]);
  }
  return result;
}

string render_channel_ids(const vector<td::ChannelId> &ids) {
  if (ids.empty()) {
    return string("-");
  }
  string result;
  for (size_t i = 0; i < ids.size(); i++) {
    if (i != 0) {
      result.push_back(',');
    }
    result += std::to_string(static_cast<long long>(ids[i].get()));
  }
  return result;
}

td::GiveawayParameters build_parameters(const vector<Slice> &tokens) {
  if (tokens.size() != 8) {
    std::fprintf(stderr, "st wants 7 arguments\n");
    std::exit(2);
  }
  vector<td::ChannelId> additional;
  for (auto part : split_csv(tokens[4])) {
    additional.push_back(td::ChannelId(parse_i64(part)));
  }
  vector<string> countries;
  for (auto part : split_csv(tokens[6])) {
    countries.push_back(token_string(part));
  }
  string prize = tokens[7] == "-" ? string() : token_string(tokens[7]);
  return td::GiveawayParameters(td::ChannelId(parse_i64(tokens[1])), std::move(additional), tokens[2] == "1",
                                tokens[3] == "1", parse_i32(tokens[5]), std::move(countries), std::move(prize));
}

void print_parsed(Slice prefix, const td::GiveawayParameters &parameters, VersionedParser &parser) {
  parser.fetch_end();
  long long error_pos = parser.get_error() == nullptr ? -1 : static_cast<long long>(parser.get_error_pos());
  auto restore = td::serialize(parameters);
  std::printf(
      "%.*s ok=%d errpos=%lld left=%zu boosted=%lld additional=%s only=%d visible=%d date=%d countries=%s "
      "prize=%s restore=%s\n",
      static_cast<int>(prefix.size()), prefix.data(), static_cast<int>(parser.get_error() == nullptr), error_pos,
      parser.get_left_len(), static_cast<long long>(parameters.boosted_channel_id_.get()),
      render_channel_ids(parameters.additional_channel_ids_).c_str(),
      static_cast<int>(parameters.only_new_subscribers_), static_cast<int>(parameters.winners_are_visible_),
      parameters.date_, render_str_list(parameters.country_codes_).c_str(), render_str(parameters.prize_description_).c_str(),
      hex_bytes(restore).c_str());
}

}  // namespace

int main(int argc, char **argv) {
  std::setvbuf(stdout, nullptr, _IONBF, 0);
  if (argc != 2) {
    std::fprintf(stderr, "usage: giveaway_parameters_probe <script.txt>\n");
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
      auto bytes = td::serialize(build_parameters(tokens));
      std::printf("st len=%zu bytes=%s\n", bytes.size(), hex_bytes(bytes).c_str());
    } else if (command == "p" || command == "pv") {
      bool explicit_version = command == "pv";
      if (tokens.size() != (explicit_version ? 3u : 2u)) {
        std::fprintf(stderr, "p wants a wire; pv wants a version and a wire\n");
        return 2;
      }
      auto version = explicit_version ? parse_i32(tokens[1]) : static_cast<td::int32>(td::Version::Next) - 1;
      auto raw = decode_hex(tokens[explicit_version ? 2 : 1]);
      VersionedParser parser{Slice(raw), version};
      td::GiveawayParameters parameters;
      td::parse(parameters, parser);
      string prefix =
          explicit_version ? "pv version=" + std::to_string(static_cast<long long>(version)) : string("p");
      print_parsed(Slice(prefix), parameters, parser);
    } else {
      std::fprintf(stderr, "bad command\n");
      return 2;
    }
  }
  return 0;
}