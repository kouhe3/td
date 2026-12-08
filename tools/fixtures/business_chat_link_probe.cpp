// Oracle for `td/telegram/BusinessChatLink.{h,cpp}` driven by a script.
// No `Td`, no actor, no clock: the whole file is judged -- the `BusinessChatLink`
// constructor, `is_valid`, `get_business_chat_link_object`, `operator<<`, and
// the `BusinessChatLinks` constructor (which drops invalid links), its object
// getter and `operator<<`.
//
// What the .cpp does:
//   * the constructor copies `link_` verbatim, builds `text_` through
//     `get_message_text(user_manager, message, entities, skip_new_entities =
//     true, skip_media_timestamps = true, send_date = 0, from_album = false,
//     "BusinessChatLink")` -- whose `fix_formatted_text` arguments equal
//     `get_formatted_text`'s -- then copies `title_` and `view_count_`;
//   * `is_valid()` is `!link_.empty()` and nothing else;
//   * the object getter always returns an object (no filtering), with the text
//     through `get_formatted_text_object(user_manager, text_, true, -1)`;
//   * `operator<<` is `[<link> <title> <view_count>]` -- the text is NOT
//     printed;
//   * the list constructor logs and drops every invalid link, keeping order;
//     the list printer is the generic vector printer.
//
// Commands (blank lines and '#' comments skipped):
//   link <link-hex> <text-hex> <entity-spec> <title-hex> <views>
//   links <l>;<t>;<e>;<ti>;<v>,<l>;<t>;<e>;<ti>;<v>,...   (`;` parts, `,` entries)
//   linksnull
//
// Payloads are `-` (empty) or a bare even-length hex string; entity lists are
// `-` or `<kind>:<offset>:<length>` comma lists with the six shared kinds.
//
// Output (one line per command):
//   link valid=<0|1> print=<hex> obj=<int32 id> olink=<hex> otext=<hex>
//        oent=<n> otypes=<id:off:len,...|-> otitle=<hex> oviews=<d>
//   links print=<hex> objn=<j> olinks=<hex>,<hex>
//
// Build from the repo root against a configured C:/projects/td/.td-build:
//   g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -I . -I td/generate/auto -I tdutils
//   -I tdactor -I tdnet -I C:/projects/td/.td-build/tdutils tools/fixtures/business_chat_link_probe.cpp
//   -Wl,--start-group C:/projects/td/.td-build/libtdcore.a C:/projects/td/.td-build/libtdapi.a
//   C:/projects/td/.td-build/libtdmtproto.a C:/projects/td/.td-build/tdnet/libtdnet.a
//   C:/projects/td/.td-build/tdtl/libtdtl.a C:/projects/td/.td-build/tde2e/libtde2e.a
//   C:/projects/td/.td-build/tddb/libtddb.a C:/projects/td/.td-build/sqlite/libtdsqlite.a
//   C:/projects/td/.td-build/tdutils/libtdutils.a C:/projects/td/.td-build/tdactor/libtdactor.a
//   -Wl,--end-group -lssl -lcrypto -lz -lws2_32 -lpsapi -lcrypt32 -lsecur32
//   -lmswsock -liphlpapi -ldnsapi -o C:/projects/td/.td-probe/business_chat_link_probe.exe

#include "td/telegram/MessageEntity.h"
#include "td/telegram/td_api.h"
#include "td/telegram/telegram_api.h"

#include "td/utils/Slice.h"
#include "td/utils/StringBuilder.h"
#include "td/utils/common.h"
#include "td/utils/misc.h"

#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <string>
#include <vector>

#include "td/telegram/BusinessChatLink.h"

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

td::telegram_api::object_ptr<td::telegram_api::MessageEntity> make_entity(Slice spec) {
  auto parts = td::full_split(spec, ':');
  if (parts.size() != 3) {
    std::fprintf(stderr, "bad entity spec\n");
    std::exit(2);
  }
  auto kind = parts[0];
  auto offset = parse_i32(parts[1]);
  auto length = parse_i32(parts[2]);
  if (kind == "bold") {
    return td::make_tl_object<td::telegram_api::messageEntityBold>(offset, length);
  }
  if (kind == "italic") {
    return td::make_tl_object<td::telegram_api::messageEntityItalic>(offset, length);
  }
  if (kind == "underline") {
    return td::make_tl_object<td::telegram_api::messageEntityUnderline>(offset, length);
  }
  if (kind == "strikethrough") {
    return td::make_tl_object<td::telegram_api::messageEntityStrike>(offset, length);
  }
  if (kind == "spoiler") {
    return td::make_tl_object<td::telegram_api::messageEntitySpoiler>(offset, length);
  }
  if (kind == "code") {
    return td::make_tl_object<td::telegram_api::messageEntityCode>(offset, length);
  }
  std::fprintf(stderr, "bad entity kind\n");
  std::exit(2);
}

td::vector<td::telegram_api::object_ptr<td::telegram_api::MessageEntity>> parse_entities(Slice token) {
  td::vector<td::telegram_api::object_ptr<td::telegram_api::MessageEntity>> entities;
  if (token == "-") {
    return entities;
  }
  for (auto spec : td::full_split(token, ',')) {
    entities.push_back(make_entity(spec));
  }
  return entities;
}

td::telegram_api::object_ptr<td::telegram_api::businessChatLink> make_wire_link(Slice link, Slice text,
                                                                                Slice entity_spec, Slice title,
                                                                                td::int32 views) {
  auto object = td::make_tl_object<td::telegram_api::businessChatLink>();
  object->flags_ = 0;
  object->link_ = decode_hex(link);
  object->message_ = decode_hex(text);
  object->entities_ = parse_entities(entity_spec);
  object->title_ = decode_hex(title);
  object->views_ = views;
  return object;
}

std::string render_entity_types(const td::td_api::object_ptr<td::td_api::formattedText> &text) {
  if (text == nullptr || text->entities_.empty()) {
    return "-";
  }
  std::string out;
  for (const auto &entity : text->entities_) {
    if (!out.empty()) {
      out.push_back(',');
    }
    out += std::to_string(static_cast<int>(static_cast<const td::TlObject &>(*entity->type_).get_id()));
    out.push_back(':');
    out += std::to_string(entity->offset_);
    out.push_back(':');
    out += std::to_string(entity->length_);
  }
  return out;
}

std::string render_print(const td::BusinessChatLink &link) {
  td::StringBuilder sb;
  sb << link;
  return sb.as_cslice().str();
}

std::string render_links_print(const td::BusinessChatLinks &links) {
  td::StringBuilder sb;
  sb << links;
  return sb.as_cslice().str();
}

void print_link(const td::BusinessChatLink &link) {
  auto object = link.get_business_chat_link_object(nullptr);
  std::printf("link valid=%d print=%s obj=%d olink=%s otext=%s oent=%zu otypes=%s otitle=%s oviews=%d\n",
              static_cast<int>(link.is_valid()), render_hex(render_print(link)).c_str(),
              static_cast<int>(static_cast<const td::TlObject &>(*object).get_id()),
              render_hex(object->link_).c_str(), render_hex(object->text_->text_).c_str(),
              object->text_->entities_.size(), render_entity_types(object->text_).c_str(),
              render_hex(object->title_).c_str(), static_cast<int>(object->view_count_));
}

td::vector<td::telegram_api::object_ptr<td::telegram_api::businessChatLink>> parse_link_specs(Slice token) {
  td::vector<td::telegram_api::object_ptr<td::telegram_api::businessChatLink>> links;
  for (auto spec : td::full_split(token, ',')) {
    auto parts = td::full_split(spec, ';');
    if (parts.size() != 5) {
      std::fprintf(stderr, "link spec needs 5 semicolon parts\n");
      std::exit(2);
    }
    links.push_back(make_wire_link(parts[0], parts[1], parts[2], parts[3], parse_i32(parts[4])));
  }
  return links;
}

}  // namespace

int main(int argc, char **argv) {
  std::setvbuf(stdout, nullptr, _IONBF, 0);
  if (argc != 2) {
    std::fprintf(stderr, "usage: business_chat_link_probe <script.txt>\n");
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
    if (command == "link") {
      auto wire = make_wire_link(tokens[1], tokens[2], tokens[3], tokens[4], parse_i32(tokens[5]));
      td::BusinessChatLink link(nullptr, std::move(wire));
      print_link(link);
    } else if (command == "links") {
      td::BusinessChatLinks links(nullptr, parse_link_specs(tokens[1]));
      auto object = links.get_business_chat_links_object(nullptr);
      std::string olinks;
      for (const auto &item : object->links_) {
        if (!olinks.empty()) {
          olinks.push_back(',');
        }
        olinks += render_hex(item->link_);
      }
      std::printf("links print=%s objn=%zu olinks=%s\n", render_hex(render_links_print(links)).c_str(),
                  object->links_.size(), olinks.empty() ? "-" : olinks.c_str());
    } else if (command == "linksnull") {
      td::BusinessChatLinks links(nullptr, td::vector<td::telegram_api::object_ptr<td::telegram_api::businessChatLink>>());
      auto object = links.get_business_chat_links_object(nullptr);
      std::printf("linksnull print=%s objn=%zu\n", render_hex(render_links_print(links)).c_str(),
                  object->links_.size());
    } else {
      std::fprintf(stderr, "bad command\n");
      return 2;
    }
  }
  std::fflush(stdout);
  return 0;
}