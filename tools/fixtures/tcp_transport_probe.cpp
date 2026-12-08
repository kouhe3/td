// Oracle for `td/mtproto/TcpTransport.cpp` (the `ObfuscatedTransport` half),
// driven by a script.
//
// Randomness is the only non-determinism in this file: the 64-byte header, the
// header-rejection loop and the padding length all come from `td::Random`.
// The probe **replaces** `td::Random::secure_bytes`/`secure_*` with a seeded
// xorshift64 stream (linked with `-Wl,--allow-multiple-definition`, the probe's
// definitions come first), so every emitted byte is deterministic and can be
// compared with the Rust side. `#define private public` around the header is
// used only to read the plaintext header after `init` and to build the incoming
// (server -> client) stream with the same key derivation as the reader.
//
// Script commands (blank lines and '#' comments skipped):
//   init <seed> <dc_id> <secret-hex|->  new transport + empty input/output,
//                                      print the plaintext header, the padding
//                                      and TLS flags and `max_prepend_size`
//   write <hex> <quick>                one message; prints the newly emitted
//                                      bytes (the 64-byte header rides on the
//                                      first one) and `n`
//   in <hex> <quick> <pad>             append one *incoming* packet: the probe
//                                      encrypts `[len|quick][payload][pad 0xAB
//                                      bytes]` with the reader key derived from
//                                      the plaintext header, wraps it in a TLS
//                                      record when the secret emulates TLS, and
//                                      feeds it to the transport
//   rawin <hex>                        append raw bytes to the input stream
//   read                               one `read_next`, printed as
//                                      `read rc=<ok|err> size=<d> msg=<hex> qa=<d> err=<d>`
//   max                                `max pre=<d> app=<d>`
//
// `--check write3` calls `write` with a 3-byte message: both sides die at
// `CHECK(size % 4 == 0)`; compared by exit status and pre-abort stdout.
//
// Facts this probe measures: the header-rejection list and the `try_cnt < 10`
// CHECK; magic `dddddddd`/`eeeeeeee` at bytes 56..60 and `dc_id` as a LE int16
// at 60..62; the first 56 wire bytes are AES-CTR over the plaintext header, the
// last 8 are plaintext; the payload's 4-byte length includes the random padding;
// the TLS first packet gets `14 03 03 00 01 01` and every record `17 03 03` +
// a 16-bit length); TLS splitting at `MAX_TLS_PACKET_LENGTH = 2878` minus the
// pending header; `max_prepend_size` is the header + 4 (+5, +6 first TLS) rounded
// up to a multiple of 4.
//
// Build from the repo root against a configured C:/projects/td/.td-build:
//   g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -I . -I td/generate/auto -I tdutils
//   -I tdactor -I tdnet -I C:/projects/td/.td-build/tdutils tools/fixtures/tcp_transport_probe.cpp
//   -Wl,--allow-multiple-definition
//   -Wl,--start-group C:/projects/td/.td-build/libtdcore.a C:/projects/td/.td-build/libtdapi.a
//   C:/projects/td/.td-build/libtdmtproto.a C:/projects/td/.td-build/tdnet/libtdnet.a
//   C:/projects/td/.td-build/tdtl/libtdtl.a C:/projects/td/.td-build/tde2e/libtde2e.a
//   C:/projects/td/.td-build/tddb/libtddb.a C:/projects/td/.td-build/sqlite/libtdsqlite.a
//   C:/projects/td/.td-build/tdutils/libtdutils.a C:/projects/td/.td-build/tdactor/libtdactor.a
//   -Wl,--end-group -lssl -lcrypto -lz -lws2_32 -lpsapi -lcrypt32 -lsecur32
//   -lmswsock -liphlpapi -ldnsapi -o C:/projects/td/.td-probe/tcp_transport_probe.exe

#include "td/mtproto/IStreamTransport.h"
#include "td/mtproto/ProxySecret.h"
#include "td/mtproto/TlsReaderByteFlow.h"
#include "td/mtproto/TransportType.h"
#include "td/utils/AesCtrByteFlow.h"
#include "td/utils/ByteFlow.h"
#include "td/utils/Random.h"
#include "td/utils/UInt.h"
#include "td/utils/as.h"
#include "td/utils/buffer.h"
#include "td/utils/common.h"
#include "td/utils/crypto.h"
#include "td/utils/misc.h"
#include "td/utils/port/detail/PollableFd.h"
#include "td/utils/Slice.h"
#include "td/utils/Status.h"

#include <algorithm>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <memory>
#include <string>
#include <vector>

#define private public
#include "td/mtproto/TcpTransport.h"
#undef private

namespace {

using td::Slice;
using td::string;
using td::vector;

unsigned long long g_state = 1;
bool g_rand_fixed = false;
std::string g_rand_stream;
size_t g_rand_pos = 0;

unsigned long long next_u64() {
  unsigned long long x = g_state;
  x ^= x << 13;
  x ^= x >> 7;
  x ^= x << 17;
  g_state = x;
  return x;
}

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
    std::fprintf(stderr, "bad integer token\n");
    std::exit(2);
  }
  return value;
}

int hex_digit(char c) {
  if (c >= '0' && c <= '9') {
    return c - '0';
  }
  if (c >= 'a' && c <= 'f') {
    return c - 'a' + 10;
  }
  if (c >= 'A' && c <= 'F') {
    return c - 'A' + 10;
  }
  std::fprintf(stderr, "bad hex digit\n");
  std::exit(2);
  return 0;
}

std::string parse_hex(Slice token) {
  if (token == "-" || token == "") {
    return std::string();
  }
  if (token.size() % 2 != 0) {
    std::fprintf(stderr, "odd hex length\n");
    std::exit(2);
  }
  std::string out;
  out.reserve(token.size() / 2);
  for (size_t i = 0; i < token.size(); i += 2) {
    out.push_back(static_cast<char>((hex_digit(token[i]) << 4) | hex_digit(token[i + 1])));
  }
  return out;
}

std::string render_hex(Slice data) {
  static const char *digits = "0123456789abcdef";
  std::string out;
  out.reserve(data.size() * 2);
  for (auto c : data) {
    auto byte = static_cast<unsigned char>(c);
    out.push_back(digits[byte >> 4]);
    out.push_back(digits[byte & 15]);
  }
  return out;
}

std::unique_ptr<td::mtproto::tcp::ObfuscatedTransport> g_transport;
td::ChainBufferWriter g_output;
std::unique_ptr<td::ChainBufferReader> g_output_reader;
td::ChainBufferWriter g_input_writer;
std::unique_ptr<td::ChainBufferReader> g_input_reader;
std::unique_ptr<td::AesCtrState> g_in_state;
std::unique_ptr<td::AesCtrState> g_in_encrypt;
std::string g_plain_header;
std::string g_pending_in;
std::string g_secret;
td::mtproto::ProxySecret g_proxy_secret;

void fix_key(td::UInt256 &key) {
  auto proxy_secret = g_proxy_secret.get_proxy_secret();
  if (!proxy_secret.empty()) {
    td::Sha256State state;
    state.init();
    state.feed(td::as_slice(key));
    state.feed(proxy_secret);
    state.extract(td::as_mutable_slice(key));
  }
}

void init_in_state() {
  std::string rheader = g_plain_header;
  std::reverse(rheader.begin(), rheader.end());
  td::UInt256 key = td::as<td::UInt256>(rheader.data() + 8);
  fix_key(key);
  g_in_state = std::make_unique<td::AesCtrState>();
  g_in_state->init(td::as_slice(key), td::Slice(rheader.data() + 8 + 32, 16));
  g_in_encrypt = std::make_unique<td::AesCtrState>();
  g_in_encrypt->init(td::as_slice(key), td::Slice(rheader.data() + 8 + 32, 16));
}

void drain_output(std::string &out) {
  g_output_reader->sync_with_writer();
  while (!g_output_reader->empty()) {
    auto slice = g_output_reader->prepare_read();
    out.append(slice.data(), slice.size());
    g_output_reader->confirm_read(slice.size());
  }
}

void print_max() {
  std::printf("max pre=%d app=%d\n", static_cast<int>(g_transport->max_prepend_size()),
              static_cast<int>(g_transport->max_append_size()));
}

void print_read() {
  td::BufferSlice message;
  uint32_t quick_ack = 0;
  int32_t error_code = 0;
  auto result = g_transport->read_next(&message, &quick_ack, &error_code);
  if (result.is_error()) {
    std::printf("read rc=err code=%d msg=%s qa=%u err=%d\n", static_cast<int>(result.error().code()),
                render_hex(result.error().message()).c_str(), static_cast<unsigned>(quick_ack),
                static_cast<int>(error_code));
    return;
  }
  auto message_slice = message.as_slice();
  std::printf("read rc=ok size=%d msg=%s qa=%u err=%d\n", static_cast<int>(result.ok()),
              render_hex(message_slice).c_str(), static_cast<unsigned>(quick_ack),
              static_cast<int>(error_code));
}

}  // namespace

namespace td {
void Random::secure_bytes(unsigned char *ptr, size_t size) {
  if (g_rand_fixed) {
    CHECK(g_rand_pos + size <= g_rand_stream.size());
    std::memcpy(ptr, g_rand_stream.data() + g_rand_pos, size);
    g_rand_pos += size;
    return;
  }
  for (size_t i = 0; i < size; i++) {
    ptr[i] = static_cast<unsigned char>(next_u64() & 0xff);
  }
}
void Random::secure_bytes(MutableSlice dest) {
  secure_bytes(dest.ubegin(), dest.size());
}
uint32 Random::secure_uint32() {
  uint32 value = 0;
  secure_bytes(reinterpret_cast<unsigned char *>(&value), sizeof(value));
  return value;
}
int32 Random::secure_int32() {
  int32 value = 0;
  secure_bytes(reinterpret_cast<unsigned char *>(&value), sizeof(value));
  return value;
}
int64 Random::secure_int64() {
  int64 value = 0;
  secure_bytes(reinterpret_cast<unsigned char *>(&value), sizeof(value));
  return value;
}
uint64 Random::secure_uint64() {
  uint64 value = 0;
  secure_bytes(reinterpret_cast<unsigned char *>(&value), sizeof(value));
  return value;
}
}  // namespace td

int main(int argc, char **argv) {
  std::setvbuf(stdout, nullptr, _IONBF, 0);
  if (argc == 3 && std::strcmp(argv[1], "--check") == 0) {
    Slice check_case(argv[2]);
    if (check_case == "header10") {
      g_rand_fixed = true;
      g_rand_stream.clear();
      for (int i = 0; i < 9; i++) {
        g_rand_stream.append(64, static_cast<char>(0xef));
      }
      g_rand_pos = 0;
      g_output = td::ChainBufferWriter();
      g_output_reader = std::make_unique<td::ChainBufferReader>(g_output.extract_reader());
      g_input_writer = td::ChainBufferWriter();
      g_input_reader = std::make_unique<td::ChainBufferReader>(g_input_writer.extract_reader());
      g_proxy_secret = td::mtproto::ProxySecret();
      std::printf("before=header10\n");
      std::fflush(stdout);
      g_transport = std::make_unique<td::mtproto::tcp::ObfuscatedTransport>(static_cast<int16_t>(0),
                                                                           g_proxy_secret);
      g_transport->init(g_input_reader.get(), &g_output);
      std::printf("after=1\n");
      return 0;
    }
    if (check_case == "write3") {
      g_state = 99;
      g_output = td::ChainBufferWriter();
      g_output_reader = std::make_unique<td::ChainBufferReader>(g_output.extract_reader());
      g_input_writer = td::ChainBufferWriter();
      g_input_reader = std::make_unique<td::ChainBufferReader>(g_input_writer.extract_reader());
      g_proxy_secret = td::mtproto::ProxySecret();
      g_transport = std::make_unique<td::mtproto::tcp::ObfuscatedTransport>(
          static_cast<int16_t>(0), g_proxy_secret);
      g_transport->init(g_input_reader.get(), &g_output);
      std::printf("before=write3\n");
      std::fflush(stdout);
      td::BufferWriter message(3, 4, 15);
      message.as_mutable_slice().copy_from(td::Slice("abc", 3));
      g_transport->write(std::move(message), false);
      std::printf("after=1\n");
      return 0;
    }
    std::fprintf(stderr, "unknown check case\n");
    return 2;
  }

  if (argc != 2) {
    std::fprintf(stderr, "usage: tcp_transport_probe <script.txt>\n");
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
    if (command == "init") {
      g_state = static_cast<unsigned long long>(parse_i64(tokens[1]));
      if (g_state == 0) {
        g_state = 1;
      }
      g_rand_fixed = false;
      g_rand_stream.clear();
      g_rand_pos = 0;
      if (tokens.size() > 4 && tokens[4] != "-") {
        g_rand_fixed = true;
        g_rand_stream = parse_hex(tokens[4]);
      }
      auto dc_id = static_cast<td::int16>(parse_i64(tokens[2]));
      g_secret = parse_hex(tokens[3]);
      g_proxy_secret = td::mtproto::ProxySecret::from_raw(g_secret);

      g_output = td::ChainBufferWriter();
      g_output_reader = std::make_unique<td::ChainBufferReader>(g_output.extract_reader());
      g_input_writer = td::ChainBufferWriter();
      g_input_reader = std::make_unique<td::ChainBufferReader>(g_input_writer.extract_reader());
      g_transport = std::make_unique<td::mtproto::tcp::ObfuscatedTransport>(dc_id, g_proxy_secret);
      g_transport->init(g_input_reader.get(), &g_output);
      g_plain_header = g_transport->header_;
      init_in_state();
      std::string out;
      drain_output(out);
      {
        std::string rheader = g_plain_header;
        std::reverse(rheader.begin(), rheader.end());
        td::UInt256 in_key = td::as<td::UInt256>(rheader.data() + 8);
        fix_key(in_key);
        td::UInt256 out_key = td::as<td::UInt256>(g_plain_header.data() + 8);
        fix_key(out_key);
        std::printf("init pad=%d tls=%d dc=%d plain=%s out=%s pre=%d app=%d ik=%s iv=%s ok=%s ov=%s\n",
                    static_cast<int>(g_transport->impl_.with_padding()),
                    static_cast<int>(g_secret.size() >= 17 && static_cast<unsigned char>(g_secret[0]) == 0xee),
                    static_cast<int>(dc_id), render_hex(g_plain_header).c_str(), render_hex(out).c_str(),
                    static_cast<int>(g_transport->max_prepend_size()),
                    static_cast<int>(g_transport->max_append_size()),
                    render_hex(td::as_slice(in_key)).c_str(),
                    render_hex(td::Slice(rheader.data() + 40, 16)).c_str(),
                    render_hex(td::as_slice(out_key)).c_str(),
                    render_hex(td::Slice(g_plain_header.data() + 40, 16)).c_str());
      }
    } else if (command == "write") {
      auto payload = parse_hex(tokens[1]);
      bool quick = tokens[2] == "1";
      td::BufferWriter message(payload.size(), 4, 15);
      if (!payload.empty()) {
        message.as_mutable_slice().copy_from(td::Slice(payload));
      }
      g_transport->write(std::move(message), quick);
      std::string out;
      drain_output(out);
      std::printf("write out=%s n=%d\n", render_hex(out).c_str(), static_cast<int>(out.size()));
    } else if (command == "in") {
      auto payload = parse_hex(tokens[1]);
      bool quick = tokens[2] == "1";
      auto pad = static_cast<size_t>(parse_i64(tokens[3]));
      std::string packet;
      uint32_t size = static_cast<uint32_t>(payload.size() + pad);
      if (quick) {
        size |= 1u << 31;
      }
      packet.append(reinterpret_cast<const char *>(&size), 4);
      packet.append(payload);
      for (size_t i = 0; i < pad; i++) {
        packet.push_back(static_cast<char>(0xAB + i));
      }
      g_in_encrypt->encrypt(td::Slice(packet), td::MutableSlice(packet));
      std::string wire;
      if (g_transport->secret_.emulate_tls()) {
        wire.push_back(0x17);
        wire.push_back(0x03);
        wire.push_back(0x03);
        wire.push_back(static_cast<char>((packet.size() >> 8) & 0xff));
        wire.push_back(static_cast<char>(packet.size() & 0xff));
      }
      wire.append(packet);
      g_pending_in = wire;
      std::printf("in n=%d bytes=%s\n", static_cast<int>(wire.size()), render_hex(wire).c_str());
    } else if (command == "send") {
      auto count = parse_i64(tokens[1]);
      size_t take = count < 0 ? g_pending_in.size() : std::min(g_pending_in.size(), static_cast<size_t>(count));
      g_input_writer.append(td::Slice(g_pending_in.data(), take));
      g_pending_in.erase(0, take);
      g_input_reader->sync_with_writer();
      std::printf("send n=%d left=%d\n", static_cast<int>(take), static_cast<int>(g_pending_in.size()));
    } else if (command == "rawin") {
      auto bytes = parse_hex(tokens[1]);
      g_input_writer.append(td::Slice(bytes));
      g_input_reader->sync_with_writer();
      std::printf("rawin n=%d\n", static_cast<int>(bytes.size()));
    } else if (command == "read") {
      print_read();
    } else if (command == "max") {
      print_max();
    } else {
      std::fprintf(stderr, "bad command\n");
      return 2;
    }
  }
  std::fflush(stdout);
  return 0;
}