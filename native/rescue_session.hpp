#ifndef ASH_RESCUE_SESSION_HPP
#define ASH_RESCUE_SESSION_HPP

#include "rescue.h"
#include <array>
#include <cerrno>
#include <cstdint>
#include <cstdlib>
#include <fcntl.h>
#include <map>
#include <sys/file.h>
#include <string>
#include <unistd.h>

namespace ash {
constexpr uint32_t no_branch = 4, rejected = UINT32_MAX;

struct Event {
    uint64_t frame;
    uint64_t clock;
    uint32_t op, device, branch, score, model, depth;
};

using FrameKey = std::pair<uint32_t, uint64_t>;

struct Record {
    Event event;
    uint64_t integrity;
};

inline uint64_t integrity(const Event &event) {
    uint64_t sum = 14695981039346656037ull;
    const auto *bytes = reinterpret_cast<const unsigned char *>(&event);
    for (size_t i = 0; i < sizeof(event); ++i) sum = (sum ^ bytes[i])*1099511628211ull;
    return sum;
}

struct Bank {
    int32_t cash = 0;
    uint32_t alpha = 0, pending = 0;
};

struct Candidate {
    uint32_t score = 0, model = 0, depth = 0;
    int32_t reserve_receipt = 0;
    bool present = false;
};

struct Frame {
    std::array<Candidate, 4> candidates{};
    uint64_t clock = 0;
    uint32_t elected = no_branch, action = 0;
    int32_t receipt = 0;
    std::array<int32_t, 4> terminal_cash{};
    bool terminal = false;
};

class Session {
    int fd;
    std::map<FrameKey, Frame> frames;
    std::map<uint32_t, std::array<Bank, 4>> banks;

    void store(const Event &event) {
        const Record record{event, integrity(event)};
        const auto *data = reinterpret_cast<const char *>(&record);
        size_t left = sizeof(record);
        while (left) {
            const auto n = write(fd, data, left);
            if (n < 0 && errno == EINTR) continue;
            if (n <= 0) std::abort();
            data += n;
            left -= static_cast<size_t>(n);
        }
        if (fsync(fd)) std::abort();
    }

public:
    enum { start = 1, reserve, terminal, resolve, epoch };
    bool has_epoch = false;
    uint32_t last_epoch = 0;

    Session(const char *path, uint64_t identity, uint32_t device, bool gateway)
        : fd(open(path, O_CREAT | O_RDWR, 0600)) {
        if (fd < 0 || flock(fd, LOCK_EX | LOCK_NB)) std::abort();
        const Event header{identity, 0, 0x41534833, device, uint32_t(gateway), 0, 0, 0};
        off_t offset = 0;
        Record record{};
        while (true) {
            const auto n = pread(fd, &record, sizeof(record), offset);
            if (n < 0 && errno == EINTR) continue;
            if (n < 0) std::abort();
            if (n != sizeof(record)) break;
            const auto &event = record.event;
            if (record.integrity != integrity(event)) std::abort();
            if (!offset) {
                if (event.frame != identity || event.op != header.op ||
                    event.device != device || event.branch != uint32_t(gateway)) std::abort();
            } else if (apply(event, false) == rejected) {
                std::abort();
            }
            offset += sizeof(record);
        }
        if (ftruncate(fd, offset) || lseek(fd, offset, SEEK_SET) != offset) std::abort();
        if (!offset) {
            store(header);
            const std::string log_path(path);
            const auto slash = log_path.find_last_of('/');
            const auto parent = slash == std::string::npos ? "." : log_path.substr(0, slash);
            const int directory = open(parent.c_str(), O_RDONLY | O_DIRECTORY);
            if (directory < 0 || fsync(directory) || close(directory)) std::abort();
        }
    }

    ~Session() { close(fd); }
    const Frame &record(FrameKey key) const { return frames.at(key); }

    uint32_t apply(const Event &e, bool persist = true) {
        if (e.op == epoch) {
            const uint32_t distance = e.device - last_epoch;
            if (has_epoch && (!distance || distance >= 0x80000000u)) return rejected;
            if (persist) store(e);
            has_epoch = true;
            last_epoch = e.device;
            return 0;
        }
        const FrameKey key{e.device, e.frame};
        auto found = frames.find(key);
        if (e.op == start) {
            if (found != frames.end()) return rejected;
            if (e.device >= 512) return rejected;
            if (persist) store(e);
            auto [account, fresh] = banks.try_emplace(e.device);
            if (fresh) {
                account->second = {{{6400, 355, 0}, {6400, 355, 0}, {6400, 240, 0}, {6400, 100, 0}}};
            }
            frames.emplace(key, Frame{});
            return 0;
        }
        if (found == frames.end()) return rejected;
        auto &f = found->second;
        auto &accounts = banks.at(e.device);
        if (e.op == reserve) {
            if (f.terminal || e.branch >= no_branch || e.score > 1000 ||
                e.model != (e.branch < 2 ? 0u : e.branch-1u) ||
                (e.model == 0 ? e.depth != 0 : e.depth < 1 || e.depth > 3)) return rejected;
            auto &candidate = f.candidates[e.branch];
            auto &bank = accounts[e.branch];
            if (candidate.present && e.score <= candidate.score) {
                return e.score == candidate.score && e.model == candidate.model && e.depth == candidate.depth
                    ? uint32_t(candidate.reserve_receipt) : rejected;
            }
            const auto after = candidate.present ? bank.cash : ash_escrow(bank.cash, bank.alpha, 0);
            if (after < 0 || (!candidate.present && bank.pending >= 8)) return rejected;
            if (persist) store(e);
            bank.cash = after;
            bank.pending += !candidate.present;
            candidate = {e.score, e.model, e.depth, after, true};
            return uint32_t(after);
        }
        if (e.op == terminal) {
            if (f.terminal) return e.clock == f.clock ? 0 : rejected;
            uint32_t branch = no_branch;
            for (uint32_t b = 0; b < no_branch; ++b) {
                if (f.candidates[b].present &&
                    (branch == no_branch || f.candidates[b].score > f.candidates[branch].score)) branch = b;
            }
            if (persist) store(e);
            f.clock = e.clock;
            f.elected = branch;
            f.terminal = true;
            for (uint32_t b = 0; b < no_branch; ++b) {
                auto &bank = accounts[b];
                if (f.candidates[b].present && b != branch) {
                    --bank.pending;
                    bank.cash = ash_escrow(bank.cash, bank.alpha, 1);
                }
                f.terminal_cash[b] = bank.cash;
            }
            return 0;
        }
        if (e.op != resolve || !f.terminal || e.branch >= no_branch || e.branch != f.elected ||
            (e.score != 2 && e.score != 3)) return rejected;
        if (f.action) return e.score == f.action ? uint32_t(f.receipt) : rejected;
        auto &bank = accounts[e.branch];
        const auto after = ash_escrow(bank.cash, bank.alpha, e.score);
        if (!bank.pending || after < 0) return rejected;
        if (persist) store(e);
        --bank.pending;
        bank.cash = f.receipt = after;
        f.action = e.score;
        return uint32_t(after);
    }
};
}
#endif
