// Oracle for `td/telegram/EmojiGroup.{h,cpp}` driven by a script.
// Two drivable halves:
//   * `EmojiGroup`'s three-branch constructor (`emojiGroup`,
//     `emojiGroupGreeting`, `emojiGroupPremium`);
//   * `EmojiGroupList`'s constructor, `is_expired`, `update_next_reload_time`
//     and `get_icon_custom_emoji_ids`.
// Both `get_*_object(StickersManager *)` call
// `get_custom_emoji_sticker_object`, and `StickersManager` is a `final : Actor`,
// so they stay blocked.
//
// What the .cpp does:
//   * all three branches copy `title_` and `icon_custom_emoji_id_`;
//     `group`/`greeting` also move `emoticons_` into `emojis_`, `premium`
//     leaves `emojis_` empty, and only `greeting`/`premium` set their flags;
//   * the list constructor keeps the language codes and hash, transforms the
//     groups in order, and sets `next_reload_time_ = Time::now() + 3600`;
//   * `is_expired()` is `next_reload_time_ < Time::now()`, so a default list
//     (0.0) is expired and a fresh one is not;
//   * `update_next_reload_time()` resets the same +3600 window;
//   * `get_icon_custom_emoji_ids()` walks the groups in order.
//
// The three wire classes only have a `TlBufferParser` constructor, so the probe
// hand-builds the TL skeleton (string = 1-byte length + payload + padding,
// vector = constructor id 481674261 + count). The class fields sit in the
// implicit private section, hence `-fno-access-control`.
//
// Commands (blank lines and '#' comments skipped):
//   eg <kind> <title-hex> <icon> <emoji-hex,...|->
//   egl <lang-hex> <hash> <spec>,<spec>,...   spec = <kind>;<title>;<icon>;<emojis>
//   eglupd <lang-hex> <hash> <spec>,...
//   eglnull
//
// Output (one line per command):
//   eg kind=<g|gr|pr> title=<hex> icon=<d> emojis=<hex,hex|-> greeting=<0|1> premium=<0|1>
//   egl lang=<hex> hash=<d> ids=<d,d|-> expired=<0|1> delta_ok=<0|1>
//   eglupd ...same fields...
//   eglnull lang=- hash=0 ids=- expired=<0|1>
//
// `delta_ok` is `|next_reload_time_ - Time::now() - 3600| < 0.5` -- the absolute
// wall-clock value is not reproducible, only the +3600 window is.
//
// Build from the repo root against a configured C:/projects/td/.td-build:
//   g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -fno-access-control -I . -I td/generate/auto
//   -I tdutils -I tdactor -I tdnet -I C:/projects/td/.td-build/tdutils tools/fixtures/emoji_group_probe.cpp
//   -Wl,--start-group C:/projects/td/.td-build/libtdcore.a C:/projects/td/.td-build/libtdapi.a
//   C:/projects/td/.td-build/libtdmtproto.a C:/projects/td/.td-build/tdnet/libtdnet.a
//   C:/projects/td/.td-build/tdtl/libtdtl.a C:/projects/td/.td-build/tde2e/libtde2e.a
//   C:/projects/td/.td-build/tddb/libtddb.a C:/projects/td/.td-build/sqlite/libtdsqlite.a
//   C:/projects/td/.td-build/tdutils/libtdutils.a C:/projects/td/.td-build/tdactor/libtdactor.a
//   -Wl,--end-group -lssl -lcrypto -lz -lws2_32 -lpsapi -lcrypt32 -lsecur32
//   -lmswsock -liphlpapi -ldnsapi -o C:/projects/td/.td-probe/emoji_group_probe.exe

#include "td/telegram/EmojiGroup.h"
#include "td/telegram/td_api.h"
#include "td/telegram/telegram_api.h"

#include "td/tl/tl_object_parse.h"
#include "td/utils/Slice.h"
#include "td/utils/Time.h"
#include "td/utils/common.h"
#include "td/utils/misc.h"
#include "td/utils/buffer.h"
#include "td/utils/tl_parsers.h"

#include <cmath>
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

td::int64 parse_i64(Slice token) {
  std::string text = token.str();
  char *end = nullptr;
  long long value = std::strtoll(text.c_str(), &end, 10);
  if (end == text.c_str() || *end != '\0') {
    std::fprintf(stderr, "bad integer\n");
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
    std::fprintf(stderr, "odd-length hex token\n");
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

std::string render_hex(Slice data) {
  if (data.empty()) {
    return "-";
  }
  static const char *digits = "0123456789abcdef";
  std::string out;
  for (auto c : data) {
    auto byte = static_cast<unsigned char>(c);
    out.push_back(digits[byte >> 4]);
    out.push_back(digits[byte & 15]);
  }
  return out;
}

void put_i32(std::string &out, td::int32 value) {
  out.append(reinterpret_cast<const char *>(&value), 4);
}

void put_i64(std::string &out, td::int64 value) {
  out.append(reinterpret_cast<const char *>(&value), 8);
}

void put_string(std::string &out, Slice value) {
  auto size = static_cast<td::int32>(value.size());
  if (size < 254) {
    out.push_back(static_cast<char>(size));
    out.append(value.data(), value.size());
    size_t total = 1 + value.size();
    out.append((4 - total % 4) % 4, '\0');
  } else {
    out.push_back(static_cast<char>(254));
    out.push_back(static_cast<char>(size & 0xff));
    out.push_back(static_cast<char>((size >> 8) & 0xff));
    out.push_back(static_cast<char>((size >> 16) & 0xff));
    out.append(value.data(), value.size());
    out.append((4 - value.size() % 4) % 4, '\0');
  }
}

void put_string_vector(std::string &out, const vector<std::string> &values) {
  put_i32(out, 481674261);  // vector constructor
  put_i32(out, static_cast<td::int32>(values.size()));
  for (const auto &value : values) {
    put_string(out, value);
  }
}

vector<std::string> parse_emojis(Slice token) {
  vector<std::string> emojis;
  if (token == "-") {
    return emojis;
  }
  for (auto part : td::full_split(token, ',')) {
    emojis.push_back(decode_hex(part));
  }
  return emojis;
}

/// One `<kind>;<title>;<icon>;<emojis>` spec.
struct GroupSpec {
  Slice kind;
  std::string title;
  td::int64 icon = 0;
  vector<std::string> emojis;
};

GroupSpec parse_group_spec(Slice token) {
  auto parts = td::full_split(token, ';');
  if (parts.size() != 4) {
    std::fprintf(stderr, "group spec needs 4 semicolon parts\n");
    std::exit(2);
  }
  GroupSpec spec;
  spec.kind = parts[0];
  spec.title = decode_hex(parts[1]);
  spec.icon = parse_i64(parts[2]);
  spec.emojis = parse_emojis(parts[3]);
  return spec;
}

td::telegram_api::object_ptr<td::telegram_api::EmojiGroup> make_wire_group(const GroupSpec &spec) {
  std::string raw;
  put_string(raw, spec.title);
  put_i64(raw, spec.icon);
  if (spec.kind != "premium") {
    put_string_vector(raw, spec.emojis);
  }
  td::BufferSlice buffer(raw);
  td::TlBufferParser parser(&buffer);
  td::telegram_api::object_ptr<td::telegram_api::EmojiGroup> object;
  if (spec.kind == "group") {
    object = td::telegram_api::emojiGroup::fetch(parser);
  } else if (spec.kind == "greeting") {
    object = td::telegram_api::emojiGroupGreeting::fetch(parser);
  } else if (spec.kind == "premium") {
    object = td::telegram_api::emojiGroupPremium::fetch(parser);
  } else {
    std::fprintf(stderr, "bad group kind\n");
    std::exit(2);
  }
  if (parser.get_error() != nullptr || object == nullptr) {
    std::fprintf(stderr, "cannot build EmojiGroup\n");
    std::exit(2);
  }
  object->get_id();  // force the vtable read before moving
  return object;
}

std::string render_emojis(const vector<std::string> &emojis) {
  if (emojis.empty()) {
    return "-";
  }
  std::string out;
  for (const auto &emoji : emojis) {
    if (!out.empty()) {
      out.push_back(',');
    }
    out += render_hex(emoji);
  }
  return out;
}

const char *kind_name(Slice kind) {
  if (kind == "group") {
    return "g";
  }
  if (kind == "greeting") {
    return "gr";
  }
  return "pr";
}

void print_group(const GroupSpec &spec) {
  auto wire = make_wire_group(spec);
  td::EmojiGroup group(std::move(wire));
  std::printf("eg kind=%s title=%s icon=%lld emojis=%s greeting=%d premium=%d\n", kind_name(spec.kind),
              render_hex(group.title_).c_str(), static_cast<long long>(group.icon_custom_emoji_id_.get()),
              render_emojis(group.emojis_).c_str(), static_cast<int>(group.is_greeting_),
              static_cast<int>(group.is_premium_));
}

void print_list(const char *prefix, const td::EmojiGroupList &list) {
  auto ids = list.get_icon_custom_emoji_ids();
  std::string rendered_ids;
  for (auto id : ids) {
    if (!rendered_ids.empty()) {
      rendered_ids.push_back(',');
    }
    rendered_ids += std::to_string(static_cast<long long>(id.get()));
  }
  auto delta_ok = std::abs(list.next_reload_time_ - td::Time::now() - 3600.0) < 0.5;
  std::printf("%s lang=%s hash=%d ids=%s expired=%d delta_ok=%d\n", prefix,
              render_hex(list.used_language_codes_).c_str(), static_cast<int>(list.hash_),
              rendered_ids.empty() ? "-" : rendered_ids.c_str(), static_cast<int>(list.is_expired()),
              static_cast<int>(delta_ok));
}

}  // namespace

int main(int argc, char **argv) {
  std::setvbuf(stdout, nullptr, _IONBF, 0);
  if (argc != 2) {
    std::fprintf(stderr, "usage: emoji_group_probe <script.txt>\n");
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
    if (command == "eg") {
      GroupSpec spec;
      spec.kind = tokens[1];
      spec.title = decode_hex(tokens[2]);
      spec.icon = parse_i64(tokens[3]);
      spec.emojis = parse_emojis(tokens[4]);
      print_group(spec);
    } else if (command == "egl" || command == "eglupd") {
      vector<td::telegram_api::object_ptr<td::telegram_api::EmojiGroup>> groups;
      for (auto part : td::full_split(tokens[3], ',')) {
        groups.push_back(make_wire_group(parse_group_spec(part)));
      }
      td::EmojiGroupList list(decode_hex(tokens[1]), parse_i32(tokens[2]), std::move(groups));
      if (command == "eglupd") {
        list.update_next_reload_time();
      }
      print_list(command.str().c_str(), list);
    } else if (command == "eglnull") {
      td::EmojiGroupList list;
      print_list("eglnull", list);
    } else {
      std::fprintf(stderr, "bad command\n");
      return 2;
    }
  }
  std::fflush(stdout);
  return 0;
}