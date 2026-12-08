// Oracle for the media-geometry face: `td/telegram/Dimensions.cpp` and
// `td/telegram/MediaAreaCoordinates.cpp` (both constructors, `init`'s clamps,
// `operator==`, `operator<<` and the two object getters) plus the
// `MediaArea`/`Venue`/`Location` wire templates, driven by a script:
//
//   media_geometry_probe <script.txt>
//   media_geometry_probe --check obj_invalid     get_area_position_object() on an
//                                                invalid object (CHECK)
//   media_geometry_probe --check input_invalid   get_input_media_area_coordinates()
//                                                likewise
//   media_geometry_probe --check ma_none         MediaArea::store(UNREACHABLE) on
//                                                Type::None
//   media_geometry_probe --check loc_access      Location::parse reaches
//                                                `G()->add_location_access_hash`
//
// Commands:
//   dim <w> <h>                        get_dimensions + pixel count
//   dimcmp <w1> <h1> <w2> <h2>         operator== / !=
//   area <x> <y> <w> <h> <rot> <r>     MediaAreaCoordinates(td_api::areaPosition)
//   bits <x> <y> <w> <h> <rot> <r>     get_input_media_area_coordinates() bit patterns
//   eq <x> <y> <w> <h> <rot> <r> <x2> ...   epsilon comparison
//   tarea <flags> <x> <y> <w> <h> <rot> <r>  MediaAreaCoordinates(telegram_api)
//   areanull / tareanull               the two null-pointer branches of
//                                      td/telegram/MediaAreaCoordinates.cpp:
//                                      the constructors return before `init`,
//                                      leaving six zeros and is_valid() false
//   st <x> <y> <w> <h> <rot> <r>       MediaAreaCoordinates::store of the
//                                      td_api-built object, hex-encoded
//   p <wire-hex>                       MediaAreaCoordinates::parse, then
//                                      `fetch_end`; prints the error offset,
//                                      `is_valid()`, the print text as hex and
//                                      the bytes a re-store would emit
//   mas <type> <dark> <flip> <old> <hasaddr> <x> <y> <w> <h> <rot> <r>
//       <payload...>                   MediaArea::store, built field by field
//                                      (`-fno-access-control`); payload by
//                                      type, strings as hex:
//                                        1 Location `lat lon acc`
//                                        2 Venue `lat lon acc title address
//                                          provider id vtype qid qresult`
//                                        3 Reaction `reaction`
//                                        4 Message `dialog message`
//                                        5 Url `url`
//                                        6 Weather `temperature url color`
//                                        7 StarGift `url`
//                                      an address appends `country state city
//                                      street`
//   map <wire-hex>                     MediaArea::parse at the newest version
//   mapold <wire-hex>                  the same at `AddVenueType - 1`, where
//                                      `Venue::parse` does not read `type_`
//
// The wire face shows what the object face cannot: `store` writes the six
// fields raw (no clamping, so a hand-written wire can carry `nan`, `1e300` or
// `-0.0`), the flags are one `uint32` with bit 0 = `radius > 0.0`, and `parse`
// hands the six doubles to `init`, so wire -> object -> wire is **not** the
// identity. `END_PARSE_FLAGS` also rejects any bit above bit 0.
//
// `MediaArea` adds two more traps: `store` is `UNREACHABLE()` outside
// `[Location, StarGift]` (so `map`'s `restore` column is `-` for a bad type
// instead of aborting the run), and `GeoPointAddress::is_empty()` looks at the
// country code **only**, so a wire address with state/city but no country is
// dropped by the next `store`.
//
// Doubles come in as decimal text or `nan` / `inf` / `-inf`. Every double that
// reaches the object is echoed as its 64-bit pattern first, so the narration
// stays exact even where `operator<<` rounds to six decimals.
//
// Build (both units live in libtdcore.a; the areaPosition JSON printer only
// exists in the `tdjson_private` object library):
//
//   g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -fno-access-control -I . -I td/generate/auto
//   -I tdutils -I tdactor -I tdnet -I tddb -I C:/projects/td/.td-build/tdutils
//   tools/fixtures/media_geometry_probe.cpp
//   C:/projects/td/.td-build/CMakeFiles/tdjson_private.dir/td/generate/auto/td/telegram/td_api_json_*.cpp.obj
//   -Wl,--start-group C:/projects/td/.td-build/libtdcore.a C:/projects/td/.td-build/libtdapi.a
//   C:/projects/td/.td-build/libtdmtproto.a C:/projects/td/.td-build/tdnet/libtdnet.a
//   C:/projects/td/.td-build/tdtl/libtdtl.a C:/projects/td/.td-build/tde2e/libtde2e.a
//   C:/projects/td/.td-build/tddb/libtddb.a C:/projects/td/.td-build/tdutils/libtdutils.a
//   C:/projects/td/.td-build/tdactor/libtdactor.a C:/projects/td/.td-build/sqlite/libtdsqlite.a
//   -Wl,--end-group -lssl -lcrypto -lz -lws2_32 -lpsapi -lcrypt32 -lsecur32
//   -lmswsock -liphlpapi -ldnsapi -o C:/projects/td/.td-probe/media_geometry_probe.exe
//
// Measured behaviour this probe encodes (docs/facts.md F239): a single bad
// dimension zeroes the pair, non-finite doubles become 0, rotation is clamped to
// [-360, 360] and then made non-negative, the TL constructor ignores the
// incoming flags, `get_input_media_area_coordinates()` recomputes them from
// `radius > 0`, and `operator==` is a per-field `|delta| < 1e-6`.

#include "td/telegram/Dimensions.h"
#include "td/telegram/MediaArea.h"
#include "td/telegram/MediaArea.hpp"
#include "td/telegram/MediaAreaCoordinates.h"
#include "td/telegram/MediaAreaCoordinates.hpp"
#include "td/telegram/ReactionType.hpp"
#include "td/telegram/td_api.h"
#include "td/telegram/td_api_json.h"
#include "td/telegram/telegram_api.h"
#include "td/telegram/Version.h"

#include "td/utils/JsonBuilder.h"
#include "td/utils/Slice.h"
#include "td/utils/StringBuilder.h"
#include "td/utils/misc.h"
#include "td/utils/tl_helpers.h"
#include "td/utils/tl_parsers.h"

#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <limits>
#include <string>
#include <vector>

namespace {

using td::Slice;
using td::string;

string read_all(const char *path) {
  std::ifstream in(path, std::ios::binary);
  if (!in) {
    std::fprintf(stderr, "cannot open %s\n", path);
    std::exit(2);
  }
  return string(std::string((std::istreambuf_iterator<char>(in)), std::istreambuf_iterator<char>()));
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

double parse_double(Slice token) {
  if (token == "nan") {
    return std::numeric_limits<double>::quiet_NaN();
  }
  if (token == "inf") {
    return std::numeric_limits<double>::infinity();
  }
  if (token == "-inf") {
    return -std::numeric_limits<double>::infinity();
  }
  return td::to_double(token);
}

td::int32 parse_int(Slice token) {
  return td::to_integer<td::int32>(token);
}

bool parse_flag(Slice token) {
  return token == "1";
}

unsigned long long bits(double value) {
  unsigned long long raw = 0;
  std::memcpy(&raw, &value, sizeof(raw));
  return raw;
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

// `TlParser` with the version `Venue::parse` branches on (`AddVenueType`, 14);
// `OldParser` sits one below it, so the `type_` string is not read.
struct VersionedParser : td::TlParser {
  using td::TlParser::TlParser;
  td::int32 version() const {
    return static_cast<td::int32>(td::Version::Next) - 1;
  }
};

struct OldParser : td::TlParser {
  using td::TlParser::TlParser;
  td::int32 version() const {
    return static_cast<td::int32>(td::Version::AddVenueType) - 1;
  }
};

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

td::Location make_location(double latitude, double longitude, double accuracy) {
  td::Location location;
  location.is_empty_ = false;
  location.latitude_ = latitude;
  location.longitude_ = longitude;
  location.access_hash_ = 0;
  location.horizontal_accuracy_ = accuracy;
  return location;
}

td::MediaAreaCoordinates make_coordinates(double x, double y, double w, double h, double rot, double radius);

// `mas <type> <dark> <flip> <old> <hasaddr> <x> <y> <w> <h> <rot> <r> <payload...>`
// Payload by type: 1 Location `lat lon acc`; 2 Venue `lat lon acc title address
// provider id vtype qid qresult`; 3 Reaction `reaction`; 4 Message `dialog
// message`; 5 Url `url`; 6 Weather `temperature url color`; 7 StarGift `url`;
// 0 none. Strings are hex (`-` empty). An address adds `country state city
// street`.
td::MediaArea build_media_area(const std::vector<Slice> &tokens, size_t base) {
  auto type = static_cast<int>(parse_int(tokens[base]));
  td::MediaArea area;
  area.type_ = static_cast<td::MediaArea::Type>(type);
  area.is_dark_ = parse_flag(tokens[base + 1]);
  area.is_flipped_ = parse_flag(tokens[base + 2]);
  area.is_old_message_ = parse_flag(tokens[base + 3]);
  bool has_address = parse_flag(tokens[base + 4]);
  size_t i = base + 5;
  area.coordinates_ = make_coordinates(parse_double(tokens[i]), parse_double(tokens[i + 1]),
                                       parse_double(tokens[i + 2]), parse_double(tokens[i + 3]),
                                       parse_double(tokens[i + 4]), parse_double(tokens[i + 5]));
  i += 6;
  switch (type) {
    case 1:
      area.location_ = make_location(parse_double(tokens[i]), parse_double(tokens[i + 1]), parse_double(tokens[i + 2]));
      i += 3;
      break;
    case 2:
      area.venue_.location_ =
          make_location(parse_double(tokens[i]), parse_double(tokens[i + 1]), parse_double(tokens[i + 2]));
      area.venue_.title_ = decode_hex(tokens[i + 3]);
      area.venue_.address_ = decode_hex(tokens[i + 4]);
      area.venue_.provider_ = decode_hex(tokens[i + 5]);
      area.venue_.id_ = decode_hex(tokens[i + 6]);
      area.venue_.type_ = decode_hex(tokens[i + 7]);
      area.input_query_id_ = parse_i64(tokens[i + 8]);
      area.input_result_id_ = decode_hex(tokens[i + 9]);
      i += 10;
      break;
    case 3:
      area.reaction_type_.reaction_ = decode_hex(tokens[i]);
      i += 1;
      break;
    case 4:
      area.message_full_id_ = td::MessageFullId(td::DialogId(parse_i64(tokens[i])), td::MessageId(parse_i64(tokens[i + 1])));
      i += 2;
      break;
    case 5:
      area.url_ = decode_hex(tokens[i]);
      i += 1;
      break;
    case 6:
      area.temperature_ = parse_double(tokens[i]);
      area.url_ = decode_hex(tokens[i + 1]);
      area.color_ = parse_int(tokens[i + 2]);
      i += 3;
      break;
    case 7:
      area.url_ = decode_hex(tokens[i]);
      i += 1;
      break;
    default:
      break;
  }
  if (has_address) {
    area.address_.country_iso2_ = decode_hex(tokens[i]);
    area.address_.state_ = decode_hex(tokens[i + 1]);
    area.address_.city_ = decode_hex(tokens[i + 2]);
    area.address_.street_ = decode_hex(tokens[i + 3]);
  }
  return area;
}

void print_media_area_store(const td::MediaArea &area) {
  auto bytes = td::serialize(area);
  std::printf("mas type=%d valid=%d len=%zu bytes=%s\n", static_cast<int>(area.type_),
              static_cast<int>(area.type_ != td::MediaArea::Type::None), bytes.size(), hex_bytes(bytes).c_str());
}

template <class ParserT>
void print_media_area_parse(const char *tag, const td::string &raw) {
  ParserT parser{Slice(raw)};
  td::MediaArea area;
  td::parse(area, parser);
  parser.fetch_end();
  long long error_pos = parser.get_error() == nullptr ? -1 : static_cast<long long>(parser.get_error_pos());
  std::printf("%s ok=%d errpos=%lld left=%zu valid=%d type=%d restore=", tag,
              static_cast<int>(parser.get_error() == nullptr), error_pos, parser.get_left_len(),
              static_cast<int>(area.type_ != td::MediaArea::Type::None), static_cast<int>(area.type_));
  // `store` ends in `UNREACHABLE()` outside [Location, StarGift], so a bad type
  // cannot be re-stored; the column stays `-` instead of aborting the run.
  auto type = static_cast<int>(area.type_);
  if (type >= static_cast<int>(td::MediaArea::Type::Location) &&
      type <= static_cast<int>(td::MediaArea::Type::StarGift)) {
    std::printf("%s\n", hex_bytes(td::serialize(area)).c_str());
  } else {
    std::printf("-\n");
  }
}

td::MediaAreaCoordinates make_coordinates(double x, double y, double w, double h, double rot, double radius) {
  return td::MediaAreaCoordinates(td::td_api::make_object<td::td_api::areaPosition>(x, y, w, h, rot, radius));
}

string json(const td::td_api::object_ptr<td::td_api::areaPosition> &object) {
  if (object == nullptr) {
    return "null";
  }
  return td::json_encode<string>(td::ToJson(*object));
}

void print_coordinates(const td::MediaAreaCoordinates &coordinates, double x, double y, double w, double h, double rot,
                       double radius, const char *prefix = "area") {
  td::StringBuilder sb;
  sb << coordinates;
  std::printf("%s in=[%016llx %016llx %016llx %016llx %016llx %016llx] valid=%d print=%s\n", prefix, bits(x),
              bits(y), bits(w), bits(h), bits(rot), bits(radius), static_cast<int>(coordinates.is_valid()),
              sb.as_cslice().str().c_str());
  if (coordinates.is_valid()) {
    std::printf("  json=%s\n", json(coordinates.get_area_position_object()).c_str());
    auto input = coordinates.get_input_media_area_coordinates();
    std::printf("  input flags=%d bits=[%016llx %016llx %016llx %016llx %016llx %016llx]\n", input->flags_,
                bits(input->x_), bits(input->y_), bits(input->w_), bits(input->h_), bits(input->rotation_),
                bits(input->radius_));
  }
}

}  // namespace

int main(int argc, char **argv) {
  std::setvbuf(stdout, nullptr, _IONBF, 0);
  if (argc == 3 && std::strcmp(argv[1], "--check") == 0) {
    Slice check_case(argv[2]);
    auto coordinates = make_coordinates(10.0, 20.0, 0.0, 40.0, 0.0, 0.0);
    if (check_case == "obj_invalid") {
      std::printf("before valid=%d\n", static_cast<int>(coordinates.is_valid()));
      std::fflush(stdout);
      auto object = coordinates.get_area_position_object();
      std::printf("after=%s\n", json(object).c_str());
      std::fflush(stdout);
      return 0;
    }
    if (check_case == "input_invalid") {
      std::printf("before valid=%d\n", static_cast<int>(coordinates.is_valid()));
      std::fflush(stdout);
      auto input = coordinates.get_input_media_area_coordinates();
      std::printf("after flags=%d\n", input->flags_);
      std::fflush(stdout);
      return 0;
    }
    if (check_case == "ma_none") {
      // `MediaArea::store` ends in `UNREACHABLE()` for `Type::None`.
      std::printf("before type=0\n");
      std::fflush(stdout);
      td::MediaArea area;
      auto bytes = td::serialize(area);
      std::printf("after len=%zu\n", bytes.size());
      return 0;
    }
    if (check_case == "loc_access") {
      // `Location::parse` calls `G()->add_location_access_hash` when the
      // has_access_hash flag is set; no `Global` exists in the probe.
      std::printf("before\n");
      std::fflush(stdout);
      std::string raw(4, '\0');                    // MediaArea flags
      raw += std::string("\x01\0\0\0", 4);         // type = Location
      raw += std::string(44, '\0');                // coordinates
      raw += std::string("\x02\0\0\0", 4);         // Location flags: has_access_hash
      raw += std::string(24, '\0');                // latitude, longitude, access_hash
      VersionedParser parser{Slice(raw)};
      td::MediaArea area;
      td::parse(area, parser);
      std::printf("after\n");
      return 0;
    }
    std::fprintf(stderr, "unknown check case\n");
    return 2;
  }

  if (argc != 2) {
    std::fprintf(stderr, "usage: probe <script.txt>\n");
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
    if (command == "dim") {
      auto dimensions = td::get_dimensions(parse_int(tokens[1]), parse_int(tokens[2]), "probe");
      td::StringBuilder sb;
      sb << dimensions;
      std::printf("dim w=%d h=%d px=%u print=%s\n", static_cast<int>(dimensions.width),
                  static_cast<int>(dimensions.height), td::get_dimensions_pixel_count(dimensions),
                  sb.as_cslice().str().c_str());
    } else if (command == "dimcmp") {
      auto lhs = td::get_dimensions(parse_int(tokens[1]), parse_int(tokens[2]), "probe");
      auto rhs = td::get_dimensions(parse_int(tokens[3]), parse_int(tokens[4]), "probe");
      std::printf("dimcmp eq=%d ne=%d\n", static_cast<int>(lhs == rhs), static_cast<int>(lhs != rhs));
    } else if (command == "area") {
      auto x = parse_double(tokens[1]);
      auto y = parse_double(tokens[2]);
      auto w = parse_double(tokens[3]);
      auto h = parse_double(tokens[4]);
      auto rot = parse_double(tokens[5]);
      auto radius = parse_double(tokens[6]);
      print_coordinates(make_coordinates(x, y, w, h, rot, radius), x, y, w, h, rot, radius);
    } else if (command == "tarea") {
      auto flags = parse_int(tokens[1]);
      auto x = parse_double(tokens[2]);
      auto y = parse_double(tokens[3]);
      auto w = parse_double(tokens[4]);
      auto h = parse_double(tokens[5]);
      auto rot = parse_double(tokens[6]);
      auto radius = parse_double(tokens[7]);
      auto tl = td::telegram_api::make_object<td::telegram_api::mediaAreaCoordinates>(flags, x, y, w, h, rot, radius);
      td::MediaAreaCoordinates coordinates(tl);
      print_coordinates(coordinates, x, y, w, h, rot, radius, "tarea");
    } else if (command == "areanull") {
      td::td_api::object_ptr<td::td_api::areaPosition> position;
      td::MediaAreaCoordinates coordinates(position);
      print_coordinates(coordinates, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, "areanull");
    } else if (command == "tareanull") {
      td::telegram_api::object_ptr<td::telegram_api::mediaAreaCoordinates> tl;
      td::MediaAreaCoordinates coordinates(tl);
      print_coordinates(coordinates, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, "tareanull");
    } else if (command == "st") {
      auto coordinates = make_coordinates(parse_double(tokens[1]), parse_double(tokens[2]),
                                          parse_double(tokens[3]), parse_double(tokens[4]),
                                          parse_double(tokens[5]), parse_double(tokens[6]));
      auto bytes = td::serialize(coordinates);
      std::printf("st len=%zu bytes=%s\n", bytes.size(), hex_bytes(bytes).c_str());
    } else if (command == "p") {
      auto raw = decode_hex(tokens[1]);
      td::TlParser parser{Slice(raw)};
      td::MediaAreaCoordinates coordinates;
      td::parse(coordinates, parser);
      parser.fetch_end();
      td::StringBuilder sb;
      sb << coordinates;
      auto restore = td::serialize(coordinates);
      long long error_pos = parser.get_error() == nullptr ? -1 : static_cast<long long>(parser.get_error_pos());
      std::printf("p ok=%d errpos=%lld left=%zu valid=%d print=%s restore=%s\n",
                  static_cast<int>(parser.get_error() == nullptr), error_pos, parser.get_left_len(),
                  static_cast<int>(coordinates.is_valid()), hex_bytes(sb.as_cslice().str()).c_str(),
                  hex_bytes(restore).c_str());
    } else if (command == "mas") {
      print_media_area_store(build_media_area(tokens, 1));
    } else if (command == "map") {
      print_media_area_parse<VersionedParser>("map", decode_hex(tokens[1]));
    } else if (command == "mapold") {
      print_media_area_parse<OldParser>("mapold", decode_hex(tokens[1]));
    } else if (command == "eq") {
      auto lhs = make_coordinates(parse_double(tokens[1]), parse_double(tokens[2]), parse_double(tokens[3]),
                                 parse_double(tokens[4]), parse_double(tokens[5]), parse_double(tokens[6]));
      auto rhs = make_coordinates(parse_double(tokens[7]), parse_double(tokens[8]), parse_double(tokens[9]),
                                 parse_double(tokens[10]), parse_double(tokens[11]), parse_double(tokens[12]));
      std::printf("eq eq=%d ne=%d\n", static_cast<int>(lhs == rhs), static_cast<int>(lhs != rhs));
    } else {
      std::fprintf(stderr, "unknown command %s\n", command.str().c_str());
      return 2;
    }
  }
  return 0;
}