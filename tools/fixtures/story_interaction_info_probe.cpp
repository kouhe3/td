// Oracle for `td::StoryInteractionInfo` (`td/telegram/StoryInteractionInfo.h:26-55`)
// and its `store`/`parse` templates (`td/telegram/StoryInteractionInfo.hpp:17-80`).
//
// Wire: a `uint32` flag word with six bits, in this order —
//   bit0 `has_recent_viewer_user_ids = !recent_viewer_user_ids_.empty()`,
//   bit1 `has_reaction_count = reaction_count_ > 0`,
//   bit2 `know_has_viewers = true` (a **constant**: store never clears it),
//   bit3 `has_viewers_` (a real stored flag),
//   bit4 `has_forward_count = forward_count_ > 0`,
//   bit5 `has_reaction_counts = !reaction_counts_.empty()`;
// then `view_count_` (int32) **always**, then the conditional payload in that
// same field order: `vector<UserId>` (int32 count, then 8 bytes each),
// `reaction_count_` (int32), `forward_count_` (int32) and
// `vector<pair<ReactionType, int32>>` (int32 count, then a TL string plus an
// int32 count per pair). The default object is `04 00 00 00 ff ff ff ff`.
//
// `parse` ends with
//   if (!know_has_viewers) has_viewers_ = (view_count_ > 0 && !has_recent_viewer_user_ids) || reaction_count_ > 0;
// so only a crafted wire with bit2 clear ever reaches the recompute -- `store`
// always writes the bit.
//
// `UserId::parse` is versioned (`UserId.h:57-63`): 8 bytes from `Support64BitIds`
// (32) on, 4 bytes below it, so the probe needs a parser with `version()`.
// `ReactionType::store` starts with `CHECK(!is_empty())` (`ReactionType.hpp:17-21`),
// the only abort path; `--check` covers both sides of it.
//
// Fields are private: `-fno-access-control` required. No `Td`, no actor.
//
// Commands (blank lines and '#' comments skipped):
//   st <view_count> <recent-ids csv|-> <reaction_count> <has_viewers 0|1> <forward_count> <pairs csv|emojihex:count|-> 
//   p <wire-hex>                  parse at version Next - 1 (64-bit user ids)
//   pv <version> <wire-hex>       parse at an explicit version
//   --check store_empty_reaction   store a pair with an empty ReactionType (aborts)
//   --check parse_empty_reaction   parse a pair with an empty string, then store (aborts)
//
// Output (one line per command):
//   st len=<n> bytes=<hex>
//   p ok=<0|1> errpos=<n> left=<n> view=<int32> ids=<csv|-> reaction=<int32> viewers=<0|1> forward=<int32> pairs=<emojihex:count,...|-> restore=<hex>
//
// Build from the repo root against a configured C:/projects/td/.td-build:
//   g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -fno-access-control -I . -I td/generate/auto
//   -I tdutils -I tdactor -I tdnet -I C:/projects/td/.td-build/tdutils tools/fixtures/story_interaction_info_probe.cpp
//   -Wl,--start-group C:/projects/td/.td-build/libtdcore.a C:/projects/td/.td-build/libtdapi.a
//   C:/projects/td/.td-build/libtdmtproto.a C:/projects/td/.td-build/tdnet/libtdnet.a
//   C:/projects/td/.td-build/tdtl/libtdtl.a C:/projects/td/.td-build/tde2e/libtde2e.a
//   C:/projects/td/.td-build/tddb/libtddb.a C:/projects/td/.td-build/sqlite/libtdsqlite.a
//   C:/projects/td/.td-build/tdutils/libtdutils.a C:/projects/td/.td-build/tdactor/libtdactor.a
//   -Wl,--end-group -lssl -lcrypto -lz -lws2_32 -lpsapi -lcrypt32 -lsecur32
//   -lmswsock -liphlpapi -ldnsapi -o C:/projects/td/.td-probe/story_interaction_info_probe.exe

#include "td/telegram/StoryInteractionInfo.h"
#include "td/telegram/StoryInteractionInfo.hpp"

#include "td/telegram/ReactionType.hpp"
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

#ifdef _WIN32
#include <windows.h>
#endif

namespace {

using td::Slice;
using td::string;
using td::vector;

// `LogEventParser` without the `Global` context: `UserId::parse` needs
// `version()` to pick the 4- or 8-byte branch.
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

string render_ids(const vector<td::UserId> &ids) {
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

string render_pairs(const vector<std::pair<td::ReactionType, td::int32>> &pairs) {
  if (pairs.empty()) {
    return string("-");
  }
  string result;
  for (size_t i = 0; i < pairs.size(); i++) {
    if (i != 0) {
      result.push_back(',');
    }
    result += hex_or_dash(pairs[i].first.reaction_);
    result.push_back(':');
    result += std::to_string(static_cast<long long>(pairs[i].second));
  }
  return result;
}

td::StoryInteractionInfo build_info(const vector<Slice> &tokens) {
  if (tokens.size() != 7) {
    std::fprintf(stderr, "st wants 6 arguments\n");
    std::exit(2);
  }
  td::StoryInteractionInfo info;
  info.view_count_ = parse_i32(tokens[1]);
  for (auto id : split_csv(tokens[2])) {
    info.recent_viewer_user_ids_.push_back(td::UserId(parse_i64(id)));
  }
  info.reaction_count_ = parse_i32(tokens[3]);
  info.has_viewers_ = tokens[4] == "1";
  info.forward_count_ = parse_i32(tokens[5]);
  for (auto pair : split_csv(tokens[6])) {
    size_t colon = 0;
    while (colon < pair.size() && pair[colon] != ':') {
      colon++;
    }
    if (colon == pair.size()) {
      std::fprintf(stderr, "reaction pair wants emoji:count\n");
      std::exit(2);
    }
    auto emoji = decode_hex(pair.substr(0, colon));
    auto count = parse_i32(pair.substr(colon + 1));
    info.reaction_counts_.push_back({td::ReactionType(std::move(emoji)), count});
  }
  return info;
}

void print_info(const td::StoryInteractionInfo &info, const string &restore, int ok, long long error_pos,
                size_t left) {
  std::printf("p ok=%d errpos=%lld left=%zu view=%d ids=%s reaction=%d viewers=%d forward=%d pairs=%s restore=%s\n", ok,
              error_pos, left, info.view_count_, render_ids(info.recent_viewer_user_ids_).c_str(), info.reaction_count_,
              static_cast<int>(info.has_viewers_), info.forward_count_, render_pairs(info.reaction_counts_).c_str(),
              hex_bytes(restore).c_str());
}

int check_case(Slice name) {
  if (name == "store_empty_reaction") {
    std::printf("before\n");
    td::StoryInteractionInfo info;
    info.reaction_counts_.push_back({td::ReactionType(string()), 1});
    auto bytes = td::serialize(info);
    std::printf("check store_empty_reaction survived, len=%zu\n", bytes.size());
    return 0;
  }
  if (name == "parse_empty_reaction") {
    // flags bit5 + view 0 + one pair whose emoji string is empty
    auto le32 = [](td::int32 value) {
      string out;
      for (int i = 0; i < 4; i++) {
        out.push_back(static_cast<char>((value >> (8 * i)) & 255));
      }
      return out;
    };
    // flags 0x20, view 0, one pair, the empty TL string (four zero bytes), count 5
    auto raw = le32(32) + le32(0) + le32(1) + le32(0) + le32(5);
    VersionedParser parser{Slice(raw), static_cast<td::int32>(td::Version::Next) - 1};
    td::StoryInteractionInfo info;
    td::parse(info, parser);
    std::printf("parsed ok=%d\n", static_cast<int>(parser.get_error() == nullptr));
    auto bytes = td::serialize(info);
    std::printf("check parse_empty_reaction survived, len=%zu\n", bytes.size());
    return 0;
  }
  std::fprintf(stderr, "unknown check case\n");
  return 2;
}

}  // namespace

int main(int argc, char **argv) {
  std::setvbuf(stdout, nullptr, _IONBF, 0);
#ifdef _WIN32
  SetErrorMode(SEM_FAILCRITICALERRORS | SEM_NOGPFAULTERRORBOX | SEM_NOALIGNMENTFAULTEXCEPT | SEM_NOOPENFILEERRORBOX);
#endif
  if (argc == 3 && std::strcmp(argv[1], "--check") == 0) {
    return check_case(Slice(argv[2]));
  }
  if (argc != 2) {
    std::fprintf(stderr, "usage: story_interaction_info_probe <script.txt> | --check <case>\n");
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
      auto bytes = td::serialize(build_info(tokens));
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
      td::StoryInteractionInfo info;
      td::parse(info, parser);
      parser.fetch_end();
      long long error_pos = parser.get_error() == nullptr ? -1 : static_cast<long long>(parser.get_error_pos());
      auto restore = td::serialize(info);
      print_info(info, restore, static_cast<int>(parser.get_error() == nullptr), error_pos, parser.get_left_len());
    } else {
      std::fprintf(stderr, "bad command\n");
      return 2;
    }
  }
  return 0;
}