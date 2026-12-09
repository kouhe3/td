// Oracle for `td::PhotoSizeSource` (`td/telegram/PhotoSizeSource.h:21-259`) and
// its `store`/`parse` templates (`td/telegram/PhotoSizeSource.hpp:19-201`).
// No `Td`, no actor.
//
// Wire: an int32 variant offset (0..9, anything else is "Invalid type") and the
// member payload:
//   0 Legacy                     int64 secret (store is UNREACHABLE)
//   1 Thumbnail                  int32 file_type, int32 thumbnail_type
//   2 DialogPhotoSmall           int64 dialog_id, int64 dialog_access_hash
//   3 DialogPhotoBig             int64 dialog_id, int64 dialog_access_hash
//   4 StickerSetThumbnail        int64 sticker_set_id, int64 access_hash
//   5 FullLegacy                 int64 volume_id, int64 secret, int32 local_id
//   6 DialogPhotoSmallLegacy     dialog photo + int64 volume_id + int32 local_id
//   7 DialogPhotoBigLegacy       the same
//   8 StickerSetThumbnailLegacy  int64 id, int64 access_hash, int64 volume_id, int32 local_id
//   9 StickerSetThumbnailVersion int64 id, int64 access_hash, int32 version
//
// Validations, all `set_error` after the field was read:
//   * Thumbnail: a file_type outside [0, FileType::Size = 29) is rejected
//     **before** assigning it (the member keeps its FileType::None default,
//     value 30) and before reading thumbnail_type; a thumbnail_type outside
//     [0, 128) is rejected after being kept;
//   * DialogPhoto: a dialog id of type None or SecretChat is rejected after
//     both fields;
//   * DialogPhotoLegacy / StickerSetThumbnailLegacy: a negative local_id is
//     rejected after it was read;
//   * the outer parse rejects offsets 0 and 4 when
//     `parser.version() >= Version::RemovePhotoVolumeAndLocalId` (32), after
//     the payload;
//   * an invalid offset is rejected right after the four bytes and the object
//     stays default (-1), whose store writes `ffffffff`.
//
// `Legacy::store` calls `UNREACHABLE()`, so a parsed legacy can't be written
// back: the probe prints `restore=-` and `--check store_legacy` proves the
// abort. Fields are private: `-fno-access-control` required.
//
// Commands (blank lines and '#' comments skipped):
//   st -                                the default source (-1)
//   st <type> <args...>                 the per-type payload above
//   p <wire-hex>                        parse at version Next - 1 (61)
//   pv <version> <wire-hex>             parse at an explicit version
//
// The `<args>` are the payload fields in wire order.
//
// Output (one line per command):
//   st len=<n> bytes=<hex>
//   p version=<v> ok=<0|1> errpos=<n> left=<n> type=<offset> [fields] restore=<hex|->
//
// where the optional fields are `secret=`, `file_type= thumbnail_type=`,
// `dialog= access=`, `id= access=`, `volume= secret= local=`,
// `dialog= access= volume= local=`, `id= access= volume= local=` or
// `id= access= version=` for the matching offset, and `restore=-` exactly for
// offset 0.
//
// Build from the repo root against a configured C:/projects/td/.td-build:
//   g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -fno-access-control -I . -I td/generate/auto
//   -I tdutils -I tdactor -I tdnet -I C:/projects/td/.td-build/tdutils tools/fixtures/photo_size_source_wires_probe.cpp
//   -Wl,--start-group C:/projects/td/.td-build/libtdcore.a C:/projects/td/.td-build/libtdapi.a
//   C:/projects/td/.td-build/libtdmtproto.a C:/projects/td/.td-build/tdnet/libtdnet.a
//   C:/projects/td/.td-build/tdtl/libtdtl.a C:/projects/td/.td-build/tde2e/libtde2e.a
//   C:/projects/td/.td-build/tddb/libtddb.a C:/projects/td/.td-build/sqlite/libtdsqlite.a
//   C:/projects/td/.td-build/tdutils/libtdutils.a C:/projects/td/.td-build/tdactor/libtdactor.a
//   -Wl,--end-group -lssl -lcrypto -lz -lws2_32 -lpsapi -lcrypt32 -lsecur32
//   -lmswsock -liphlpapi -ldnsapi -o C:/projects/td/.td-probe/photo_size_source_wires_probe.exe

#include "td/telegram/PhotoSizeSource.hpp"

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

struct VersionedParser : td::TlParser {
  td::int32 version_;
  VersionedParser(Slice data, td::int32 version) : td::TlParser(data), version_(version) {
  }
  td::int32 version() const {
    return version_;
  }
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

int hex_digit(char c) {
  if (c >= '0' && c <= '9') {
    return c - '0';
  }
  if (c >= 'a' && c <= 'f') {
    return c - 'a' + 10;
  }
  std::fprintf(stderr, "bad hex digit\n");
  std::exit(2);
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
    result.push_back(static_cast<char>((hex_digit(token[i]) << 4) | hex_digit(token[i + 1])));
  }
  return result;
}

void want(size_t count, const vector<Slice> &args, const char *shape) {
  if (args.size() != count) {
    std::fprintf(stderr, "st %s wants %zu arguments, got %zu\n", shape, count, args.size());
    std::exit(2);
  }
}

td::PhotoSizeSource build_source(Slice type_token, const vector<Slice> &args) {
  td::PhotoSizeSource source;
  if (type_token == "-") {
    want(0, args, "-");
    return source;
  }
  auto type = parse_i32(type_token);
  switch (type) {
    case 0:
      want(1, args, "0");
      source.variant_ = td::PhotoSizeSource::Legacy(parse_i64(args[0]));
      break;
    case 1:
      want(2, args, "1");
      source.variant_ = td::PhotoSizeSource::Thumbnail(static_cast<td::FileType>(parse_i32(args[0])),
                                                       parse_i32(args[1]));
      break;
    case 2:
      want(2, args, "2");
      source.variant_ =
          td::PhotoSizeSource::DialogPhotoSmall(td::DialogId(parse_i64(args[0])), parse_i64(args[1]));
      break;
    case 3:
      want(2, args, "3");
      source.variant_ = td::PhotoSizeSource::DialogPhotoBig(td::DialogId(parse_i64(args[0])), parse_i64(args[1]));
      break;
    case 4:
      want(2, args, "4");
      source.variant_ = td::PhotoSizeSource::StickerSetThumbnail(parse_i64(args[0]), parse_i64(args[1]));
      break;
    case 5:
      want(3, args, "5");
      // The constructor takes (volume_id, local_id, secret); the wire order is
      // volume_id, secret, local_id.
      source.variant_ =
          td::PhotoSizeSource::FullLegacy(parse_i64(args[0]), parse_i32(args[2]), parse_i64(args[1]));
      break;
    case 6:
      want(4, args, "6");
      source.variant_ = td::PhotoSizeSource::DialogPhotoSmallLegacy(td::DialogId(parse_i64(args[0])),
                                                                    parse_i64(args[1]), parse_i64(args[2]),
                                                                    parse_i32(args[3]));
      break;
    case 7:
      want(4, args, "7");
      source.variant_ = td::PhotoSizeSource::DialogPhotoBigLegacy(td::DialogId(parse_i64(args[0])),
                                                                  parse_i64(args[1]), parse_i64(args[2]),
                                                                  parse_i32(args[3]));
      break;
    case 8:
      want(4, args, "8");
      source.variant_ = td::PhotoSizeSource::StickerSetThumbnailLegacy(parse_i64(args[0]), parse_i64(args[1]),
                                                                       parse_i64(args[2]), parse_i32(args[3]));
      break;
    case 9:
      want(3, args, "9");
      source.variant_ =
          td::PhotoSizeSource::StickerSetThumbnailVersion(parse_i64(args[0]), parse_i64(args[1]), parse_i32(args[2]));
      break;
    default:
      std::fprintf(stderr, "bad source type\n");
      std::exit(2);
  }
  return source;
}

void parse_and_print(Slice raw, td::int32 version) {
  VersionedParser parser{raw, version};
  td::PhotoSizeSource source;
  td::parse(source, parser);
  parser.fetch_end();
  long long error_pos = parser.get_error() == nullptr ? -1 : static_cast<long long>(parser.get_error_pos());
  auto offset = source.variant_.get_offset();
  std::printf("p version=%d ok=%d errpos=%lld left=%zu type=%d", version,
              static_cast<int>(parser.get_error() == nullptr), error_pos, parser.get_left_len(), offset);
  switch (offset) {
    case 0: {
      auto &value = source.variant_.get<td::PhotoSizeSource::Legacy>();
      std::printf(" secret=%lld", static_cast<long long>(value.secret));
      break;
    }
    case 1: {
      auto &value = source.variant_.get<td::PhotoSizeSource::Thumbnail>();
      std::printf(" file_type=%d thumbnail_type=%d", static_cast<int>(value.file_type), value.thumbnail_type.type);
      break;
    }
    case 2: {
      auto &value = source.variant_.get<td::PhotoSizeSource::DialogPhotoSmall>();
      std::printf(" dialog=%lld access=%lld", static_cast<long long>(value.dialog_id.get()),
                  static_cast<long long>(value.dialog_access_hash));
      break;
    }
    case 3: {
      auto &value = source.variant_.get<td::PhotoSizeSource::DialogPhotoBig>();
      std::printf(" dialog=%lld access=%lld", static_cast<long long>(value.dialog_id.get()),
                  static_cast<long long>(value.dialog_access_hash));
      break;
    }
    case 4: {
      auto &value = source.variant_.get<td::PhotoSizeSource::StickerSetThumbnail>();
      std::printf(" id=%lld access=%lld", static_cast<long long>(value.sticker_set_id),
                  static_cast<long long>(value.sticker_set_access_hash));
      break;
    }
    case 5: {
      auto &value = source.variant_.get<td::PhotoSizeSource::FullLegacy>();
      std::printf(" volume=%lld secret=%lld local=%d", static_cast<long long>(value.volume_id),
                  static_cast<long long>(value.secret), value.local_id);
      break;
    }
    case 6: {
      auto &value = source.variant_.get<td::PhotoSizeSource::DialogPhotoSmallLegacy>();
      std::printf(" dialog=%lld access=%lld volume=%lld local=%d", static_cast<long long>(value.dialog_id.get()),
                  static_cast<long long>(value.dialog_access_hash), static_cast<long long>(value.volume_id),
                  value.local_id);
      break;
    }
    case 7: {
      auto &value = source.variant_.get<td::PhotoSizeSource::DialogPhotoBigLegacy>();
      std::printf(" dialog=%lld access=%lld volume=%lld local=%d", static_cast<long long>(value.dialog_id.get()),
                  static_cast<long long>(value.dialog_access_hash), static_cast<long long>(value.volume_id),
                  value.local_id);
      break;
    }
    case 8: {
      auto &value = source.variant_.get<td::PhotoSizeSource::StickerSetThumbnailLegacy>();
      std::printf(" id=%lld access=%lld volume=%lld local=%d", static_cast<long long>(value.sticker_set_id),
                  static_cast<long long>(value.sticker_set_access_hash), static_cast<long long>(value.volume_id),
                  value.local_id);
      break;
    }
    case 9: {
      auto &value = source.variant_.get<td::PhotoSizeSource::StickerSetThumbnailVersion>();
      std::printf(" id=%lld access=%lld version=%d", static_cast<long long>(value.sticker_set_id),
                  static_cast<long long>(value.sticker_set_access_hash), value.version);
      break;
    }
    default:
      break;
  }
  std::printf(" restore=");
  if (offset == 0) {
    std::printf("-\n");
  } else {
    auto restore = td::serialize(source);
    std::printf("%s\n", hex_bytes(restore).c_str());
  }
}

int check_case(Slice name) {
  if (name == "store_legacy") {
    td::PhotoSizeSource source;
    source.variant_ = td::PhotoSizeSource::Legacy(7);
    std::printf("before\n");
    auto bytes = td::serialize(source);
    // Surviving the store means the UNREACHABLE did not fire.
    std::printf("after len=%zu\n", bytes.size());
    return 0;
  }
  std::fprintf(stderr, "unknown check case\n");
  return 2;
}

}  // namespace

int main(int argc, char **argv) {
  std::setvbuf(stdout, nullptr, _IONBF, 0);
  // The `--check` case aborts on purpose; a Windows error dialog would stall.
  SetErrorMode(SEM_FAILCRITICALERRORS | SEM_NOGPFAULTERRORBOX | SEM_NOALIGNMENTFAULTEXCEPT |
               SEM_NOOPENFILEERRORBOX);
  if (argc == 3 && std::strcmp(argv[1], "--check") == 0) {
    return check_case(Slice(argv[2]));
  }
  if (argc != 2) {
    std::fprintf(stderr, "usage: photo_size_source_wires_probe <script.txt> | --check <case>\n");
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
      if (tokens.size() < 2) {
        std::fprintf(stderr, "st wants a type\n");
        return 2;
      }
      auto bytes = td::serialize(build_source(tokens[1], vector<Slice>(tokens.begin() + 2, tokens.end())));
      std::printf("st len=%zu bytes=%s\n", bytes.size(), hex_bytes(bytes).c_str());
    } else if (command == "p") {
      if (tokens.size() != 2) {
        std::fprintf(stderr, "p wants a wire\n");
        return 2;
      }
      parse_and_print(decode_hex(tokens[1]), 61);
    } else if (command == "pv") {
      if (tokens.size() != 3) {
        std::fprintf(stderr, "pv wants a version and a wire\n");
        return 2;
      }
      parse_and_print(decode_hex(tokens[2]), parse_i32(tokens[1]));
    } else {
      std::fprintf(stderr, "bad command\n");
      return 2;
    }
  }
  return 0;
}
