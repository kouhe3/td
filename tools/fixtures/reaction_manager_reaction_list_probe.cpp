// Oracle for `td::ReactionManager::ReactionList`
// (`td/telegram/ReactionManager.h:134-140`) and its `store`/`parse` templates
// (`td/telegram/ReactionManager.hpp:98-120`), with `ReactionType` as the nested
// string wire (`ReactionType.hpp:16-25`).
//
// Wire: a `uint32` flag word with one **derived** bit
// (`has_reaction_types = !reaction_types_.empty()`); when it is set, the
// `vector<ReactionType>` follows (an int32 count and one TL string per
// element), then the int64 `hash_` **inside the same branch**. The struct's
// other two members -- `is_loaded_from_database_` and `is_being_reloaded_` --
// never enter the wire. The default object is 4 bytes.
//
// Nothing validates on parse: an empty reaction string parses fine, but
// `ReactionType::store` is `CHECK(!is_empty())` (`ReactionType.hpp:18`), so
// such an object cannot be written back (the probe prints `restore=-`) and
// serializing it aborts -- that is the single abort pair, driven by
// `--check store <spec>`. The vector count guard is `left_len() < size` in
// bytes (`tl_helpers.h:164-176`). No version branch. The nested struct is
// private: `-fno-access-control` required. No `Td`, no actor.
//
// Commands (blank lines and '#' comments skipped):
//   st <reaction-types> <hash int64>
//   p <wire-hex>
//
// `<reaction-types>` is `-` (empty vector) or comma-separated parts, each
// plain text; a part equal to `-` is the empty string.
//
// Output (one line per command):
//   st len=<n> bytes=<hex>
//   p ok=<0|1> errpos=<n> left=<n> n=<count> types=<hex,hex|-> hash=<n> restore=<hex|->
//
// `types` prints each reaction string as hex, `-` for an empty element; an
// empty vector prints `-` with `n=0`.
//
// Build from the repo root against a configured C:/projects/td/.td-build:
//   g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -fno-access-control -I . -I td/generate/auto
//   -I tdutils -I tdactor -I tdnet -I C:/projects/td/.td-build/tdutils tools/fixtures/reaction_manager_reaction_list_probe.cpp
//   -Wl,--start-group C:/projects/td/.td-build/libtdcore.a C:/projects/td/.td-build/libtdapi.a
//   C:/projects/td/.td-build/libtdmtproto.a C:/projects/td/.td-build/tdnet/libtdnet.a
//   C:/projects/td/.td-build/tdtl/libtdtl.a C:/projects/td/.td-build/tde2e/libtde2e.a
//   C:/projects/td/.td-build/tddb/libtddb.a C:/projects/td/.td-build/sqlite/libtdsqlite.a
//   C:/projects/td/.td-build/tdutils/libtdutils.a C:/projects/td/.td-build/tdactor/libtdactor.a
//   -Wl,--end-group -lssl -lcrypto -lz -lws2_32 -lpsapi -lcrypt32 -lsecur32
//   -lmswsock -liphlpapi -ldnsapi -o C:/projects/td/.td-probe/reaction_manager_reaction_list_probe.exe

#include "td/telegram/ReactionManager.h"
#include "td/telegram/ReactionManager.hpp"
#include "td/telegram/ReactionType.h"
#include "td/telegram/ReactionType.hpp"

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

using ReactionList = td::ReactionManager::ReactionList;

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

vector<td::ReactionType> parse_types(Slice token) {
  vector<td::ReactionType> types;
  if (token == "-") {
    return types;
  }
  while (true) {
    size_t comma = 0;
    while (comma < token.size() && token[comma] != ',') {
      comma++;
    }
    auto part = token.substr(0, comma);
    td::ReactionType type;
    if (part != "-") {
      type.reaction_ = part.str();
    }
    types.push_back(std::move(type));
    if (comma == token.size()) {
      break;
    }
    token.remove_prefix(comma + 1);
  }
  return types;
}

string types_text(const vector<td::ReactionType> &types) {
  if (types.empty()) {
    return "-";
  }
  string result;
  for (size_t i = 0; i < types.size(); i++) {
    if (i != 0) {
      result.push_back(',');
    }
    if (types[i].is_empty()) {
      result.push_back('-');
    } else {
      result += hex_bytes(types[i].get_string());
    }
  }
  return result;
}

ReactionList build_list(const vector<Slice> &tokens) {
  if (tokens.size() != 3) {
    std::fprintf(stderr, "st wants 2 arguments, got %zu\n", tokens.size() - 1);
    std::exit(2);
  }
  ReactionList list;
  list.reaction_types_ = parse_types(tokens[1]);
  list.hash_ = parse_i64(tokens[2]);
  return list;
}

bool has_empty_type(const ReactionList &list) {
  for (auto &type : list.reaction_types_) {
    if (type.is_empty()) {
      return true;
    }
  }
  return false;
}

void parse_and_print(Slice raw) {
  td::TlParser parser{raw};
  ReactionList list;
  td::parse(list, parser);
  parser.fetch_end();
  long long error_pos = parser.get_error() == nullptr ? -1 : static_cast<long long>(parser.get_error_pos());
  string restore = "-";
  if (!has_empty_type(list)) {
    restore = hex_bytes(td::serialize(list));
  }
  std::printf("p ok=%d errpos=%lld left=%zu n=%zu types=%s hash=%lld restore=%s\n",
              static_cast<int>(parser.get_error() == nullptr), error_pos, parser.get_left_len(),
              list.reaction_types_.size(), types_text(list.reaction_types_).c_str(),
              static_cast<long long>(list.hash_), restore.c_str());
}

}  // namespace

int main(int argc, char **argv) {
  std::setvbuf(stdout, nullptr, _IONBF, 0);
#ifdef _WIN32
  // The `--check` case aborts on purpose; a Windows error dialog would stall
  // the harness until its timeout.
  SetErrorMode(SEM_FAILCRITICALERRORS | SEM_NOGPFAULTERRORBOX | SEM_NOALIGNMENTFAULTEXCEPT | SEM_NOOPENFILEERRORBOX);
#endif
  if (argc == 4 && std::strcmp(argv[1], "--check") == 0) {
    if (std::strcmp(argv[2], "store") != 0) {
      std::fprintf(stderr, "unknown check\n");
      return 2;
    }
    std::string line = std::string("st ") + argv[3];
    auto bytes = td::serialize(build_list(split_tokens(Slice(line))));
    std::printf("st len=%zu bytes=%s\n", bytes.size(), hex_bytes(bytes).c_str());
    return 0;
  }
  if (argc != 2) {
    std::fprintf(stderr, "usage: reaction_manager_reaction_list_probe <script.txt> | --check store <spec>\n");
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
      auto bytes = td::serialize(build_list(tokens));
      std::printf("st len=%zu bytes=%s\n", bytes.size(), hex_bytes(bytes).c_str());
    } else if (command == "p") {
      if (tokens.size() != 2) {
        std::fprintf(stderr, "p wants a wire\n");
        return 2;
      }
      parse_and_print(decode_hex(tokens[1]));
    } else {
      std::fprintf(stderr, "bad command\n");
      return 2;
    }
  }
  return 0;
}