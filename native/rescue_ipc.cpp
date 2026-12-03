// Fixed-buffer Unix-stream fixture for the compiled MCU and GPU kernels.
#include "rescue_session.hpp"
#include "progressive.h"
#include <array>
#include <cerrno>
#include <cstdint>
#include <cstdlib>
#include <unistd.h>

namespace {
constexpr size_t pixels = 64, prototypes = 40;
enum { epoch = 1, slice, prefix, schedule, terminal, audit, configure, stop, local, reserve };
struct Channel {
    int fd;
    bool read_all(uint8_t *p, size_t n) const {
        while (n) {
            const auto count = ::read(fd, p, n > 17u ? 17u : n);
            if (count < 0 && errno == EINTR) continue;
            if (count <= 0) return false;
            p += count;
            n -= static_cast<size_t>(count);
        }
        return true;
    }
    bool write_all(const uint8_t *p, size_t n) const {
        while (n) {
            // Force application messages to tolerate fragmented reads.
            const auto count = ::write(fd, p, n > 11u ? 11u : n);
            if (count < 0 && errno == EINTR) continue;
            if (count <= 0) return false;
            p += count;
            n -= static_cast<size_t>(count);
        }
        return true;
    }
};

uint32_t get(const uint8_t *p) {
    return (uint32_t(p[0]) << 24) | (uint32_t(p[1]) << 16) | (uint32_t(p[2]) << 8) | p[3];
}
uint64_t get64(const uint8_t *p) { return (uint64_t(get(p)) << 32) | get(p+4); }
void put(uint8_t *p, uint32_t value) {
    for (unsigned i = 0; i < 4; ++i) p[i] = uint8_t(value >> (24u-8u*i));
}
bool reply(Channel link, const uint8_t *p, uint32_t n) {
    uint8_t size[4];
    put(size, n);
    return link.write_all(size, 4) && link.write_all(p, n);
}

struct Activation {
    uint8_t depth = 0;
    std::array<uint8_t, pixels> plane{};
    std::array<int, prototypes> distances{};
};

int worker(Channel link, bool gateway, uint32_t node, uint32_t nodes, ash::Session &session) {
    ash_rescue_state price{};
    std::array<uint8_t, 9000> msg{}, out{};
    std::map<ash::FrameKey, Activation> frames;
    std::array<uint8_t, prototypes*pixels> bank{};
    uint32_t advertised_capacity = 0;
    bool used = false;
    uint32_t scale = 1;
    while (link.read_all(msg.data(), 4)) {
        const auto n = get(msg.data());
        if (!n || n > msg.size() || !link.read_all(msg.data(), n)) return 2;
        const uint8_t op = msg[0];
        const auto *p = msg.data()+1;
        uint32_t len = 4;
        int result = 0;
        if (op == stop && n == 1) {
            return reply(link, out.data(), 0) ? 0 : 4;
        } else if (op == epoch && !gateway && n == 29) {
            const auto serial = get(p), capacity = get(p+4), live = get(p+8);
            const auto credit = ash_ticket(node, nodes, serial, capacity, live)
                ? (capacity-ASH_BEACON_WIRE < 12288u ? capacity-ASH_BEACON_WIRE : 12288u) : 0u;
            auto next = price;
            if (capacity == live && ash_epoch_apply(&next, p+12, serial, credit) &&
                session.apply({0, 0, ash::Session::epoch, serial, 0, 0, 0, 0}) != ash::rejected) {
                price = next;
                advertised_capacity = capacity;
                used = false;
                result = 1;
            }
        } else if (op == slice && !gateway && n == 95) {
            const auto id = get64(p);
            const uint32_t e = get(p+8), charge = get(p+12), live = get(p+16), elements = get(p+20);
            const auto current = get(p+24);
            const uint8_t before = p[28], after = p[29];
            const auto found = frames.find({node, id});
            if (found == frames.end() || found->second.depth != before || !price.active ||
                used || e != current || e != price.epoch[3] || !ash_ticket(node, nodes, e, advertised_capacity, live) ||
                before >= after || (before != 0 && before != 2 && before != 4) ||
                (after != 2 && after != 4 && after != 8) ||
                !elements || elements > 8192 || elements % pixels ||
                charge != 56u + elements*(after-before)/8u ||
                ash_spend(price.credit, charge) < 0) {
                put(out.data(), ash::rejected);
                if (!reply(link, out.data(), 4)) return 4;
                continue;
            }
            auto &record = found->second;
            const int32_t left = ash_spend(price.credit, charge);
            used = true;
            price.credit = static_cast<uint32_t>(left);
            std::array<int8_t, pixels> samples{};
            for (size_t j = 0; j < pixels; ++j) samples[j] = static_cast<int8_t>(int(p[30+j])-128);
            size_t packed = 0;
            // A one-shot bypass is the concatenation of per-symbol bit groups,
            // using the same signed-bit convention as the progressive codec.
            if (after == before*2u || (!before && after == 2u)) {
                if (pw_pack_slice(samples.data(), pixels, before, after, out.data()+4,
                                  out.size()-4, &packed)) return 7;
            } else {
                const auto width = static_cast<unsigned>(after-before);
                const auto mask = (1u << width)-1u;
                packed = pixels*width/8u;
                for (size_t j = 0; j < packed; ++j) out[4+j] = 0;
                for (size_t j = 0; j < pixels; ++j) {
                    const auto bits = (static_cast<uint8_t>(samples[j]) >> (8u-after)) & mask;
                    for (unsigned k = 0; k < width; ++k) {
                        const auto bit = j*width+k;
                        out[4+bit/8] |= uint8_t(((bits >> (width-1u-k)) & 1u) << (7u-bit%8u));
                    }
                }
            }
            const uint32_t payload = charge-56u;
            if (charge < 56u || payload % packed || payload+4u > out.size()) return 7;
            for (size_t j = packed; j < payload; ++j) out[4+j] = out[4+j%packed];
            record.depth = after;
            result = left;
            len += payload;
        } else if (op == configure && gateway && n == 5+bank.size()) {
            scale = get(p);
            if (!scale) return 8;
            for (size_t i = 0; i < bank.size(); ++i) bank[i] = p[4+i];
        } else if (op == prefix && gateway && n >= 15) {
            const auto id = get64(p);
            const uint8_t before = p[12], after = p[13];
            auto found = frames.find({get(p+8), id});
            if (found == frames.end() || found->second.depth != before || before >= after || after > 8 ||
                n < 15u+pixels*(after-before)/8u) return 9;
            auto &record = found->second;
            const auto tile = pixels*(after-before)/8u;
            if ((n-15u)%tile) return 9;
            for (size_t j = tile; j < n-15u; ++j) if (p[14+j] != p[14+j%tile]) return 9;
            const unsigned width = after-before;
            for (size_t j = 0; j < pixels; ++j) {
                unsigned bits = 0;
                for (unsigned k = 0; k < width; ++k) {
                    const auto bit = j*width+k;
                    bits = (bits << 1u) | ((p[14+bit/8] >> (7u-bit%8u)) & 1u);
                }
                const unsigned old = record.plane[j];
                record.plane[j] |= static_cast<uint8_t>(bits << (8u-after));
                const int previous = before ? int(((old^128u)+(128u >> before))*16u+127u)/255 : 0;
                const int current = int(((record.plane[j]^128u)+(128u >> after))*16u+127u)/255;
                for (size_t k = 0; k < prototypes; ++k) {
                    const int weight = bank[k*pixels+j];
                    record.distances[k] += (current-previous)*(current+previous-2*weight);
                    if (!before) record.distances[k] += weight*weight;
                }
            }
            record.depth = after;
            int best = INT32_MAX, label = 0;
            for (size_t k = 0; k < 10; ++k) {
                int score = INT32_MAX;
                for (size_t j = 0; j < 4; ++j)
                    if (record.distances[4*k+j] < score) score = record.distances[4*k+j];
                if (score < best) { best = score; label = static_cast<int>(k); }
            }
            result = label;
            for (size_t k = 0; k < 10; ++k) {
                int score = INT32_MAX;
                for (size_t j = 0; j < 4; ++j)
                    if (record.distances[4*k+j] < score) score = record.distances[4*k+j];
                const int delta = (score-best)*128/static_cast<int>(scale);
                put(out.data()+4+4*k, uint32_t(127-(delta > 255 ? 255 : delta)));
            }
            len += 40;
        } else if (op == schedule && gateway && n >= 33) {
            const auto count = get(p+12);
            if (count > ASH_READY_MAX || n != 37+count*16) return 10;
            std::array<ash_ready, ASH_READY_MAX> jobs{};
            for (size_t i = 0; i < count; ++i) {
                const auto *j = p+36+i*16;
                jobs[i] = {get64(j), get(j+8), get(j+12)};
            }
            const ash_incoming incoming{get64(p+16), get64(p+24), get(p+32)};
            result = ash_dispatch(get64(p), jobs.data(), count, incoming.arrival ? &incoming : nullptr,
                                  get(p+8) != 0);
        } else if (op == local && n == 13) {
            const uint64_t id = get64(p);
            const uint32_t device = get(p+8);
            result = !gateway && device != node ? -1 :
                static_cast<int32_t>(session.apply({id, 0, ash::Session::start, device, 0, 0, 0, 0}));
            if (!result) frames.emplace(ash::FrameKey{device, id}, Activation{});
        } else if (op == reserve && n == 29) {
            const uint64_t id = get64(p);
            const auto device = get(p+8);
            result = !gateway && device != node ? -1 :
                static_cast<int32_t>(session.apply({id, 0, ash::Session::reserve, device, get(p+12),
                                                   get(p+16), get(p+20), get(p+24)}));
        } else if (op == terminal && n == 21) {
            const uint64_t id = get64(p), clock = get64(p+12);
            const auto device = get(p+8);
            const ash::FrameKey key{device, id};
            result = !gateway && device != node ? -1 :
                static_cast<int32_t>(session.apply({id, clock, ash::Session::terminal, device, 0, 0, 0, 0}));
            if (!result) {
                frames.erase(key);
                const auto &f = session.record(key);
                const auto choice = f.elected == ash::no_branch ? ash::Candidate{} : f.candidates[f.elected];
                put(out.data()+4, f.elected);
                put(out.data()+8, f.elected == ash::no_branch ? UINT32_MAX : choice.model);
                put(out.data()+12, choice.depth);
                put(out.data()+16, static_cast<uint32_t>(id >> 32));
                put(out.data()+20, static_cast<uint32_t>(id));
                put(out.data()+24, static_cast<uint32_t>(f.clock >> 32));
                put(out.data()+28, static_cast<uint32_t>(f.clock));
                for (size_t b = 0; b < 4; ++b) put(out.data()+32+4*b, uint32_t(f.terminal_cash[b]));
                put(out.data()+48, device);
                len = 52;
            }
        } else if (op == audit && n == 21) {
            const auto device = get(p+8);
            result = !gateway && device != node ? -1 :
                static_cast<int32_t>(session.apply({get64(p), 0, ash::Session::resolve, device,
                                                   get(p+12), get(p+16), 0, 0}));
        } else return 14;
        put(out.data(), static_cast<uint32_t>(result));
        if (!reply(link, out.data(), len)) return 4;
    }
    return 15;
}
} // namespace

int main(int argc, char **argv) {
    if (argc != 7) return 1;
    const bool gateway = argv[2][0] == 'g';
    const auto node = static_cast<uint32_t>(std::strtoul(argv[3], nullptr, 10));
    const auto nodes = static_cast<uint32_t>(std::strtoul(argv[4], nullptr, 10));
    ash::Session session(argv[5], std::strtoull(argv[6], nullptr, 10), node, gateway);
    return worker(Channel{std::atoi(argv[1])}, gateway, node, nodes, session);
}
