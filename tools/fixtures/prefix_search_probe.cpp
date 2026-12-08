// Oracle for `td/telegram/misc.cpp::search_strings_by_prefix` — the thin
// wrapper over `tdutils/td/utils/Hints.cpp`.
//
//   prefix_search_probe <script.txt>
//
// Commands (payloads are `hex-<bytes>`; `-` is the empty string):
//   str <name>                    append one string to the vector
//                                 -> `str i=<index> n=<vector size>`
//   clear                         drop every string
//                                 -> `clear n=0`
//   search <query> <limit> <all>  one wrapper call, `all` is 0/1
//                                 -> `search q=<hex|-> limit=<n> all=<d>
//                                    total=<n> n=<n> keys=<k0,k1,…|->`
//
// What the wrapper exposes (docs/facts.md F316):
//   * entry `i` is registered as `str.empty() ? Slice(" ") : Slice(str)` with
//     rating `i`, so every rating equals its key and the results come out in
//     ascending index order;
//   * `total` is `int32(result.first)` — the match count *before* the limit,
//     so it can exceed `n`;
//   * `limit < 0` returns no keys but `total` is the number of registered
//     entries (every entry is in `key_to_name_`, an empty string included);
//   * an empty query with `all=1` returns every entry, with `all=0` nothing;
//   * an empty string becomes the name `" "`, which has no search word, so it
//     never matches a non-empty query.
//
// `narrow_cast<int32>` is a `static_cast`, so the printed values are
// truncations and no CHECK is reachable from the wrapper: this lane has no
// `--check` case.
//
// Build from the repo root against a configured C:/projects/td/.td-build:
//   g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -I . -I td/generate/auto
//   -I tdutils -I tdactor -I tdnet -I C:/projects/td/.td-build/tdutils
//   tools/fixtures/prefix_search_probe.cpp -Wl,--start-group
//   C:/projects/td/.td-build/libtdcore.a C:/projects/td/.td-build/libtdapi.a
//   C:/projects/td/.td-build/libtdmtproto.a C:/projects/td/.td-build/tdnet/libtdnet.a
//   C:/projects/td/.td-build/tdtl/libtdtl.a C:/projects/td/.td-build/tde2e/libtde2e.a
//   C:/projects/td/.td-build/tdutils/libtdutils.a C:/projects/td/.td-build/tdactor/libtdactor.a
//   -Wl,--end-group -lssl -lcrypto -lz -lws2_32 -lpsapi -lcrypt32 -lsecur32
//   -lmswsock -liphlpapi -ldnsapi -o C:/projects/td/.td-probe/prefix_search_probe.exe

#include "td/telegram/misc.h"

#include "td/utils/Slice.h"
#include "td/utils/misc.h"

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

// `-` is the empty string; otherwise the payload is `hex-<bytes>`.
bool parse_name(Slice token, std::string &out) {
  out.clear();
  if (token == "-") {
    return true;
  }
  if (token.size() < 4 || token.substr(0, 4) != "hex-") {
    return false;
  }
  Slice hex = token.substr(4);
  if (hex.size() % 2 != 0) {
    return false;
  }
  auto nibble = [](char c) -> int {
    if (c >= '0' && c <= '9') {
      return c - '0';
    }
    if (c >= 'a' && c <= 'f') {
      return c - 'a' + 10;
    }
    return -1;
  };
  for (size_t i = 0; i < hex.size(); i += 2) {
    int hi = nibble(hex[i]);
    int lo = nibble(hex[i + 1]);
    if (hi < 0 || lo < 0) {
      return false;
    }
    out.push_back(static_cast<char>((hi << 4) | lo));
  }
  return true;
}

std::string hex_or_dash(Slice data) {
  if (data.empty()) {
    return "-";
  }
  std::string out;
  out.reserve(data.size() * 2);
  for (auto c : data) {
    char buffer[3];
    std::snprintf(buffer, sizeof(buffer), "%02x", static_cast<unsigned char>(c));
    out += buffer;
  }
  return out;
}

std::string keys_to_string(const std::vector<td::int32> &keys) {
  if (keys.empty()) {
    return "-";
  }
  std::string out;
  for (size_t i = 0; i < keys.size(); i++) {
    if (i != 0) {
      out += ',';
    }
    out += std::to_string(keys[i]);
  }
  return out;
}

}  // namespace

int main(int argc, char **argv) {
  std::setvbuf(stdout, nullptr, _IONBF, 0);
  if (argc != 2) {
    std::fprintf(stderr, "usage: prefix_search_probe <script.txt>\n");
    return 2;
  }

  auto script = read_all(argv[1]);
  std::vector<std::string> strings;
  for (auto raw_line : td::full_split(Slice(script), '\n')) {
    auto line = trim_line(raw_line);
    if (line.empty() || line[0] == '#') {
      continue;
    }
    auto tokens = split_tokens(line);
    auto command = tokens[0];
    if (command == "str") {
      std::string name;
      if (tokens.size() != 2 || !parse_name(tokens[1], name)) {
        std::fprintf(stderr, "bad str payload\n");
        return 2;
      }
      strings.push_back(name);
      std::printf("str i=%llu n=%llu\n", static_cast<unsigned long long>(strings.size() - 1),
                  static_cast<unsigned long long>(strings.size()));
    } else if (command == "clear") {
      strings.clear();
      std::printf("clear n=0\n");
    } else if (command == "search") {
      std::string query;
      if (tokens.size() != 4 || !parse_name(tokens[1], query)) {
        std::fprintf(stderr, "bad search arguments\n");
        return 2;
      }
      auto limit = td::to_integer<td::int32>(tokens[2]);
      bool all = tokens[3] == "1";
      td::int32 total_count = 0;
      auto keys = td::search_strings_by_prefix(strings, query, limit, all, total_count);
      std::printf("search q=%s limit=%d all=%d total=%d n=%llu keys=%s\n", hex_or_dash(Slice(query)).c_str(),
                  static_cast<int>(limit), static_cast<int>(all), static_cast<int>(total_count),
                  static_cast<unsigned long long>(keys.size()), keys_to_string(keys).c_str());
    } else {
      std::fprintf(stderr, "unknown command %s\n", command.str().c_str());
      return 2;
    }
  }
  return 0;
}