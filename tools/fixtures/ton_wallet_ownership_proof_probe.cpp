// Oracle for `td/telegram/TonWalletOwnershipProof.{h,cpp}`, driven by a script.
// No Td, no actor, no clock, no network: the face is one pure function returning
// `Result<TonWalletOwnershipProof>`, and the branch order is the whole subject:
//
//   1. `proof == nullptr` -> 400 "Proof must be non-empty";
//   2. `proof->public_key_.size() != Ed25519::PrivateKey::LENGTH` (32) ->
//      400 "Invalid public key specified". This test runs BEFORE the signature
//      one, so a wrong public key hides a wrong signature;
//   3. `proof->signature_.size() != 64` -> 400 "Invalid signature specified";
//   4. otherwise `public_key_` is COPIED into a `BufferSlice` and
//      `telegram_api::walletOwnershipProof(timestamp_, BufferSlice(signature_))`
//      is built. Both are read back through the public members: the copied
//      key is `result.public_key_`, the timestamp is `result.proof_->timestamp_`
//      and the copied signature is `result.proof_->signature_`.
//
// There is no CHECK/UNREACHABLE on any path (the function only returns a
// Status), so `--check` has no abort pair to compare and the channel is
// deliberately empty in the instrument.
//
// Commands (stdin via a script file, one command per line; `#` and blank lines
// are skipped):
//   twp <hex public key> <timestamp i32> <hex signature>
//       build td_api::tonWalletOwnershipProof with exactly those bytes and that
//       timestamp, then call get_ton_wallet_ownership_proof(object)
//   twpnull
//       call get_ton_wallet_ownership_proof(nullptr)
//
// `<hex ...>` is even-length lowercase hex, one byte per two digits; `-` is
// empty. Every byte field is printed back as hex, so NUL and non-ASCII bytes
// are exact.
//
// Output (one line per command, stdout only):
//   twp ok ts=<v> pub=<hex> sig=<hex>
//   twp err code=<c> msg=<text>
//
// Build from the repo root against a configured C:/projects/td/.td-build:
//   g++ -std=c++17 -O2 -fno-exceptions -fno-rtti -I . -I td/generate/auto -I tdutils
//   -I tdactor -I tdnet -I C:/projects/td/.td-build/tdutils
//   tools/fixtures/ton_wallet_ownership_proof_probe.cpp
//   -Wl,--start-group C:/projects/td/.td-build/libtdcore.a C:/projects/td/.td-build/libtdapi.a
//   C:/projects/td/.td-build/libtdmtproto.a C:/projects/td/.td-build/tdnet/libtdnet.a
//   C:/projects/td/.td-build/tdtl/libtdtl.a C:/projects/td/.td-build/tde2e/libtde2e.a
//   C:/projects/td/.td-build/tdutils/libtdutils.a C:/projects/td/.td-build/tdactor/libtdactor.a
//   -Wl,--end-group -lssl -lcrypto -lz -lws2_32 -lpsapi -lcrypt32 -lsecur32
//   -lmswsock -liphlpapi -ldnsapi -o C:/projects/td/.td-probe/ton_wallet_ownership_proof_probe.exe

#include "td/telegram/TonWalletOwnershipProof.h"

#include "td/telegram/td_api.h"
#include "td/telegram/telegram_api.h"

#include "td/utils/Slice.h"
#include "td/utils/misc.h"

#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <string>
#include <utility>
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

// strtoll, not to_integer: the corpus contains INT32_MIN/MAX, whose magnitude
// does not fit in a positive 32-bit accumulator.
long long parse_i64(Slice token) {
  std::string text = token.str();
  errno = 0;
  char *end = nullptr;
  long long value = std::strtoll(text.c_str(), &end, 10);
  if (end == text.c_str() || *end != '\0') {
    std::fprintf(stderr, "bad integer token\n");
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

void print_hex(Slice bytes) {
  for (auto c : bytes) {
    std::printf("%02x", static_cast<unsigned>(static_cast<unsigned char>(c)));
  }
}

void print_result(const td::Result<td::TonWalletOwnershipProof> &result) {
  if (result.is_error()) {
    const auto &status = result.error();
    std::printf("twp err code=%d msg=%s\n", static_cast<int>(status.code()),
                status.message().str().c_str());
    return;
  }
  const auto &proof = result.ok_ref();
  if (proof.proof_ == nullptr) {
    std::fprintf(stderr, "successful result has a null proof_\n");
    std::exit(2);
  }
  std::printf("twp ok ts=%d pub=", static_cast<int>(proof.proof_->timestamp_));
  print_hex(proof.public_key_.as_slice());
  std::printf(" sig=");
  print_hex(proof.proof_->signature_.as_slice());
  std::printf("\n");
}

}  // namespace

int main(int argc, char **argv) {
  std::setvbuf(stdout, nullptr, _IONBF, 0);
  if (argc != 2) {
    std::fprintf(stderr, "usage: ton_wallet_ownership_proof_probe <script.txt>\n");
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
    if (command == "twp") {
      if (tokens.size() != 4) {
        std::fprintf(stderr, "bad twp command\n");
        return 2;
      }
      auto public_key = decode_hex(tokens[1]);
      auto timestamp = parse_i32(tokens[2]);
      auto signature = decode_hex(tokens[3]);

      auto proof = td::make_tl_object<td::td_api::tonWalletOwnershipProof>();
      proof->public_key_ = std::move(public_key);
      proof->timestamp_ = timestamp;
      proof->signature_ = std::move(signature);

      print_result(td::TonWalletOwnershipProof::get_ton_wallet_ownership_proof(std::move(proof)));
    } else if (command == "twpnull") {
      if (tokens.size() != 1) {
        std::fprintf(stderr, "bad twpnull command\n");
        return 2;
      }
      print_result(td::TonWalletOwnershipProof::get_ton_wallet_ownership_proof(nullptr));
    } else {
      std::fprintf(stderr, "bad command\n");
      return 2;
    }
  }
  std::fflush(stdout);
  return 0;
}