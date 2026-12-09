// Compiled scalar host baseline for the sampled I2C receiver-family model.
// Build: clang++ -std=c++17 -O3 -DNDEBUG experiments/i2c_bank.cpp -o /tmp/i2c_bank
// Run: /tmp/i2c_bank capture.bin maximum [repeats=3] [minimum_seconds=0.05]
// File loading and JSON formatting are excluded; every timed execution parses,
// validates, classifies dwell, decodes all thresholds, and retains all outputs.

#include <algorithm>
#include <array>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <iterator>
#include <limits>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

using Tick = std::uint64_t;
using Clock = std::chrono::steady_clock;

struct State {
    int scl = 1, sda = 1;
    bool active = false;
    int bits = 0, value = 0;
};

bool operator==(const State& a, const State& b) {
    return a.scl == b.scl && a.sda == b.sda && a.active == b.active &&
           a.bits == b.bits && a.value == b.value;
}

// Kind ordering matches the Python receipt order (lexicographic kind/value).
enum Kind { None = -1, Ack, Byte, Restart, Start, Stop };
struct Output {
    Kind kind = None;
    int value = -1;  // -1 serializes as null.
};

bool operator==(const Output& a, const Output& b) {
    return a.kind == b.kind && a.value == b.value;
}

Output advance(State& state, int scl, int sda) {
    Output output;
    if (state.scl && scl && state.sda != sda) {
        if (!sda) {
            output.kind = state.active ? Restart : Start;
            state.active = true;
        } else {
            output.kind = Stop;
            state.active = false;
        }
        state.bits = 0;
        state.value = 0;
    } else if (state.active && !state.scl && scl) {
        if (state.bits == 8) {
            output = {Ack, sda};
            state.bits = 0;
            state.value = 0;
        } else {
            const int value = state.value * 2 + sda;
            if (state.bits == 7) {
                output = {Byte, value};
                state.bits = 8;
                state.value = 0;
            } else {
                ++state.bits;
                state.value = value;
            }
        }
    }
    state.scl = scl;
    state.sda = sda;
    return output;
}

struct Change { Tick tick; unsigned pins; };
struct Edge { int wire, level; unsigned dwell; };
struct Batch {
    Tick tick;
    std::array<Edge, 2> edges{};
    unsigned size = 0;
};
struct Group { unsigned low, high; State state; };
struct Region { unsigned low, high; State state; Output output; };
struct Receipt { Tick tick, mask; Output output; };
struct Result {
    std::vector<Group> groups;
    std::vector<Receipt> events;
    std::vector<Region> first_split_regions;
    bool split = false;
    Tick first_split_tick = 0;
    std::size_t raw_batches = 0, peak_groups = 1;
    std::uint64_t state_visits = 0;
};

std::uint64_t little_endian(const std::vector<unsigned char>& bytes,
                            std::size_t offset, unsigned width) {
    std::uint64_t value = 0;
    for (unsigned i = 0; i < width; ++i)
        value |= std::uint64_t(bytes[offset + i]) << (8 * i);
    return value;
}

std::vector<Change> deserialize(const std::vector<unsigned char>& bytes, unsigned maximum) {
    constexpr unsigned char magic[8] = {'I', '2', 'C', 'T', 'R', '0', '1', 0};
    if (bytes.size() < 24 || !std::equal(std::begin(magic), std::end(magic), bytes.begin()))
        throw std::runtime_error("invalid capture header");
    const auto tick_ns = little_endian(bytes, 8, 4);
    const auto count = little_endian(bytes, 12, 4);
    const auto end = little_endian(bytes, 16, 8);
    if (!tick_ns || count != (bytes.size() - 24) / 9 || (bytes.size() - 24) % 9)
        throw std::runtime_error("invalid capture header or length");
    std::vector<Change> changes;
    changes.reserve(static_cast<std::size_t>(count));
    for (std::size_t i = 0; i < count; ++i) {
        const auto offset = 24 + 9 * i;
        const auto tick = little_endian(bytes, offset, 8);
        const auto pins = bytes[offset + 8];
        if (pins > 3 || (i && tick <= changes.back().tick))
            throw std::runtime_error("invalid pin levels or nonincreasing ticks");
        changes.push_back({tick, pins});
    }
    if (!changes.empty() && (end < changes.back().tick || end - changes.back().tick < maximum))
        throw std::runtime_error("capture lacks an observed stable tail");
    return changes;
}

std::vector<Batch> classify(const std::vector<Change>& changes, unsigned maximum) {
    std::vector<Batch> batches;
    batches.reserve(changes.size());
    constexpr auto absent = std::numeric_limits<std::size_t>::max();
    std::array<std::size_t, 2> last_batch{absent, absent};
    std::array<unsigned, 2> last_edge{};
    unsigned previous = 3;
    for (const auto& change : changes) {
        if (change.pins == previous) continue;
        Batch batch;
        batch.tick = change.tick;
        for (int wire = 0; wire != 2; ++wire) {
            const unsigned bit = 1U << (1 - wire);
            if (!((change.pins ^ previous) & bit)) continue;
            if (last_batch[wire] != absent) {
                auto& prior = batches[last_batch[wire]];
                prior.edges[last_edge[wire]].dwell = static_cast<unsigned>(
                    std::min<Tick>(maximum, change.tick - prior.tick));
            }
            last_batch[wire] = batches.size();
            last_edge[wire] = batch.size;
            batch.edges[batch.size++] = {wire, bool(change.pins & bit), maximum};
        }
        batches.push_back(batch);
        previous = change.pins;
    }
    return batches;
}

bool same_semantics(const State& a, const Output& ao, const State& b, const Output& bo) {
    return a.active == b.active && a.bits == b.bits && a.value == b.value && ao == bo;
}

Result execute(const std::vector<unsigned char>& bytes, unsigned maximum) {
    const auto changes = deserialize(bytes, maximum);
    const auto batches = classify(changes, maximum);
    std::array<State, 64> states{};
    std::array<Output, 64> outputs{};
    Result result;
    result.raw_batches = batches.size();
    result.groups.reserve(maximum);
    result.events.reserve(batches.size());
    struct Emitted { Output output; Tick members; };
    std::vector<Emitted> emitted;
    emitted.reserve(maximum);
    // Preserve one group for an empty or constant-idle capture.
    result.groups.push_back({1, maximum, State{}});
    for (const auto& batch : batches) {
        emitted.clear();
        result.groups.clear();
        bool disagrees = false;
        for (unsigned index = 0; index < maximum; ++index) {
            const unsigned theta = index + 1;
            auto& state = states[index];
            int scl = state.scl, sda = state.sda;
            for (unsigned e = 0; e < batch.size; ++e) {
                const auto& edge = batch.edges[e];
                if (theta <= edge.dwell) {
                    if (edge.wire == 0) scl = edge.level;
                    else sda = edge.level;
                }
            }
            outputs[index] = advance(state, scl, sda);
            const auto& output = outputs[index];
            ++result.state_visits;
            if (output.kind != None) {
                auto found = std::find_if(emitted.begin(), emitted.end(), [&](const Emitted& e) {
                    return e.output == output;
                });
                const Tick member = Tick{1} << index;
                if (found == emitted.end()) emitted.push_back({output, member});
                else found->members |= member;
            }
            if (!result.groups.empty() && result.groups.back().state == state)
                result.groups.back().high = theta;
            else result.groups.push_back({theta, theta, state});
            if (!result.split && index &&
                !same_semantics(states[0], outputs[0], state, output)) disagrees = true;
        }
        result.peak_groups = std::max(result.peak_groups, result.groups.size());
        std::sort(emitted.begin(), emitted.end(), [](const Emitted& a, const Emitted& b) {
            return std::make_pair(a.output.kind, a.output.value) <
                   std::make_pair(b.output.kind, b.output.value);
        });
        for (const auto& observation : emitted)
            result.events.push_back({batch.tick, observation.members, observation.output});
        if (!result.split && disagrees) {
            result.split = true;
            result.first_split_tick = batch.tick;
            for (unsigned index = 0; index < maximum; ++index) {
                auto& regions = result.first_split_regions;
                if (!regions.empty() && same_semantics(regions.back().state, regions.back().output,
                                                       states[index], outputs[index]))
                    regions.back().high = index + 1;
                else regions.push_back({index + 1, index + 1, states[index], outputs[index]});
            }
        }
    }
    return result;
}

const char* kind_name(Kind kind) {
    switch (kind) {
        case Ack: return "ack";
        case Byte: return "byte";
        case Restart: return "restart";
        case Start: return "start";
        case Stop: return "stop";
        default: throw std::runtime_error("invalid output kind");
    }
}

void value_json(int value) {
    if (value < 0) std::cout << "null";
    else std::cout << value;
}

void output_json(const Output& output) {
    if (output.kind == None) std::cout << "null";
    else {
        std::cout << "[\"" << kind_name(output.kind) << "\",";
        value_json(output.value);
        std::cout << ']';
    }
}

void state_json(const State& state) {
    std::cout << "[[" << state.scl << ',' << state.sda << "],"
              << (state.active ? "true" : "false") << ',' << state.bits << ',' << state.value << ']';
}

void result_json(const Result& result, const std::vector<double>& samples, std::size_t iterations) {
    auto sorted = samples;
    std::sort(sorted.begin(), sorted.end());
    const double median = sorted.size() % 2 ? sorted[sorted.size() / 2] :
        (sorted[sorted.size() / 2 - 1] + sorted[sorted.size() / 2]) / 2;
    std::cout << std::setprecision(17) << "{\"status\":\"complete\",\"events\":[";
    bool comma = false;
    for (const auto& event : result.events) {
        if (comma) std::cout << ',';
        comma = true;
        std::cout << '[' << event.tick << ',' << event.mask << ",\"" << kind_name(event.output.kind) << "\",";
        value_json(event.output.value);
        std::cout << ']';
    }
    std::cout << "],\"groups\":[";
    comma = false;
    for (const auto& group : result.groups) {
        if (comma) std::cout << ',';
        comma = true;
        std::cout << '[' << group.low << ',' << group.high << ',';
        state_json(group.state);
        std::cout << ']';
    }
    std::cout << "],\"first_split_tick\":";
    if (result.split) std::cout << result.first_split_tick;
    else std::cout << "null";
    std::cout << ",\"first_split_regions\":[";
    comma = false;
    for (const auto& region : result.first_split_regions) {
        if (comma) std::cout << ',';
        comma = true;
        std::cout << "{\"thresholds\":[" << region.low << ',' << region.high << "],\"active\":"
                  << (region.state.active ? "true" : "false") << ",\"bits\":" << region.state.bits
                  << ",\"value\":" << region.state.value << ",\"output\":";
        output_json(region.output);
        std::cout << '}';
    }
    std::cout << "],\"raw_batches\":" << result.raw_batches << ",\"state_visits\":" << result.state_visits
              << ",\"peak_groups\":" << result.peak_groups << ",\"timing\":{\"median_seconds\":" << median
              << ",\"min_seconds\":" << sorted.front() << ",\"max_seconds\":" << sorted.back()
              << ",\"samples_seconds\":[";
    for (std::size_t i = 0; i < samples.size(); ++i) {
        if (i) std::cout << ',';
        std::cout << samples[i];
    }
    std::cout << "],\"batch_repetitions\":" << iterations << "}}\n";
}

unsigned positive_integer(const char* input, const char* name) {
    const std::string text(input);
    if (text.empty() || text.find_first_not_of("0123456789") != std::string::npos)
        throw std::runtime_error(std::string("invalid ") + name);
    std::size_t end;
    const auto value = std::stoull(text, &end);
    if (!value || value > std::numeric_limits<unsigned>::max())
        throw std::runtime_error(std::string("invalid ") + name);
    return static_cast<unsigned>(value);
}

int main(int argc, char** argv) {
    try {
        if (argc < 3 || argc > 5)
            throw std::runtime_error("usage: i2c_bank capture maximum [repeats=3] [minimum_seconds=0.05]");
        const unsigned maximum = positive_integer(argv[2], "maximum");
        if (maximum > 64) throw std::runtime_error("maximum must be at most 64");
        const unsigned repeats = argc >= 4 ? positive_integer(argv[3], "repeats") : 3;
        std::size_t end = 0;
        const std::string seconds_text = argc >= 5 ? argv[4] : "0.05";
        const double minimum_seconds = std::stod(seconds_text, &end);
        if (end != seconds_text.size() || !std::isfinite(minimum_seconds) || minimum_seconds <= 0)
            throw std::runtime_error("invalid minimum_seconds");
        std::ifstream file(argv[1], std::ios::binary);
        if (!file) throw std::runtime_error("cannot open capture");
        const std::vector<unsigned char> bytes{std::istreambuf_iterator<char>(file),
                                               std::istreambuf_iterator<char>()};
        if (file.bad()) throw std::runtime_error("cannot read capture");
        Result result = execute(bytes, maximum);  // Warm-up also validates before calibration.
        std::size_t iterations = 1;
        // Calibrate by elapsed batch duration, not a potentially noisy single call.
        for (;;) {
            const auto start = Clock::now();
            for (std::size_t i = 0; i < iterations; ++i) result = execute(bytes, maximum);
            const double elapsed = std::chrono::duration<double>(Clock::now() - start).count();
            if (elapsed >= minimum_seconds) break;
            if (iterations > std::numeric_limits<std::size_t>::max() / 2)
                throw std::runtime_error("benchmark batch overflow");
            iterations *= 2;
        }
        std::vector<double> samples;
        for (unsigned repeat = 0; repeat < repeats; ++repeat) {
            const auto start = Clock::now();
            for (std::size_t i = 0; i < iterations; ++i) result = execute(bytes, maximum);
            samples.push_back(std::chrono::duration<double>(Clock::now() - start).count() / iterations);
        }
        result_json(result, samples, iterations);
    } catch (const std::exception& error) {
        std::cerr << error.what() << '\n';
        return 1;
    }
}
