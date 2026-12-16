// Focused offline AU checks for stock and expanded mGB cartridges.
#include "AuTestHost.h"

namespace {
constexpr unsigned rate = 44100;
constexpr unsigned frames = 512;
constexpr unsigned key = 57; // A3; the channel 3 register target is about 220 Hz.

void midi(Unit& au, unsigned status, unsigned channel, unsigned data1, unsigned data2,
          unsigned offset = 0) {
    check(MusicDeviceMIDIEvent(au.unit, status | (channel - 1), data1, data2, offset), "send MIDI");
}

double rms(const std::vector<float>& values, size_t begin, size_t end) {
    if (begin >= end || end > values.size()) throw std::runtime_error("invalid RMS range");
    long double sum = 0;
    for (size_t i = begin; i < end; ++i) sum += (long double)values[i] * values[i];
    return std::sqrt(double(sum / (end - begin)));
}

double peak(const std::vector<float>& values) {
    double result = 0;
    for (float value : values) result = std::max(result, std::abs(double(value)));
    return result;
}

struct Features {
    double rms = 0, crest = 0, zcr = 0, ac1 = 0, ac2 = 0, ac4 = 0, ac8 = 0, ac16 = 0, ac32 = 0;
    double hz = 0, h2 = 0, h3 = 0, h4 = 0;
};

double dftPower(const std::vector<float>& data, size_t start, size_t count, double hz) {
    double real = 0, imag = 0;
    for (size_t i = 0; i < count; ++i) {
        const double angle = 2.0 * M_PI * hz * i / rate;
        const double value = data[start + i];
        real += value * std::cos(angle);
        imag -= value * std::sin(angle);
    }
    return real * real + imag * imag;
}

Features features(const std::vector<float>& data, unsigned channel) {
    constexpr size_t start = rate / 20;
    constexpr size_t count = rate / 5;
    if (data.size() < start + count) throw std::runtime_error("short channel feature capture");
    Features f;
    double mean = 0, squared = 0, maximum = 0;
    for (size_t i = start; i < start + count; ++i) mean += data[i];
    mean /= count;
    for (size_t i = start; i < start + count; ++i) {
        const double v = double(data[i]) - mean;
        squared += v * v;
        maximum = std::max(maximum, std::abs(v));
    }
    f.rms = std::sqrt(squared / count);
    f.crest = maximum / std::max(f.rms, 1.0e-12);
    for (size_t i = start + 1; i < start + count; ++i)
        f.zcr += ((data[i - 1] - mean) < 0) != ((data[i] - mean) < 0);
    f.zcr /= count - 1;
    auto correlation = [&](size_t lag) {
        double cross = 0, aa = 0, bb = 0;
        for (size_t i = start + lag; i < start + count; ++i) {
            const double a = double(data[i - lag]) - mean, b = double(data[i]) - mean;
            cross += a * b; aa += a * a; bb += b * b;
        }
        return cross / std::sqrt(std::max(aa * bb, 1.0e-24));
    };
    f.ac1=correlation(1);f.ac2=correlation(2);f.ac4=correlation(4);
    f.ac8=correlation(8);f.ac16=correlation(16);f.ac32=correlation(32);
    if (channel <= 2) {
        double best = 0;
        for (double hz = 205; hz <= 235; hz += 0.1) {
            const double p = dftPower(data, start, count, hz);
            if (p > best) { best = p; f.hz = hz; }
        }
        if (f.hz > 0) {
            f.h2=dftPower(data,start,count,f.hz*2)/best;
            f.h3=dftPower(data,start,count,f.hz*3)/best;
            f.h4=dftPower(data,start,count,f.hz*4)/best;
        }
    }
    return f;
}

void printFeatures(unsigned channel, const Features& f) {
    std::cout << "channel_metric channel=" << channel << " rms=" << f.rms << " crest=" << f.crest
              << " zcr=" << f.zcr << " ac1=" << f.ac1 << " ac2=" << f.ac2
              << " ac4=" << f.ac4 << " ac8=" << f.ac8 << " ac16=" << f.ac16
              << " ac32=" << f.ac32 << " pitch_hz=" << f.hz << " h2=" << f.h2
              << " h3=" << f.h3 << " h4=" << f.h4 << '\n';
}

struct Stereo {
    std::vector<float> left, right;
    void render(Unit& au, unsigned count) {
        for (unsigned n = 0; n < count; n += frames)
            au.render(1, &left, std::min(frames, count - n), &right);
    }
    void requireAudible(const char* label, size_t from = 0) const {
        const double l = rms(left, from, left.size()), r = rms(right, from, right.size());
        const double peak = std::max({std::abs(double(*std::max_element(left.begin(), left.end()))),
                                      std::abs(double(*std::min_element(left.begin(), left.end()))),
                                      std::abs(double(*std::max_element(right.begin(), right.end()))),
                                      std::abs(double(*std::min_element(right.begin(), right.end())))});
        std::cout << label << " left_rms=" << l << " right_rms=" << r << " peak=" << peak << '\n';
        if (peak < 0.001 || l < 0.0001 || r < 0.0001)
            throw std::runtime_error(std::string(label) + " was silent or missing one stereo side");
    }
};

void note(Unit& au, unsigned channel, bool on) {
    midi(au, on ? 0x90 : 0x80, channel, key, on ? 110 : 0);
}

void settle(Unit& au, const char* project) {
    loadProject(au, project);
    au.render(530); // Covers the longer installed DMG-B intro before fresh MIDI.
    note(au, 3, false); // Clear any note serialized in the project state.
    au.render(8);
}

void checkChannelNotes(Unit& au) {
    for (unsigned channel : {1u, 2u, 4u}) {
        Stereo take;
        note(au, channel, true);
        take.render(au, rate / 4);
        note(au, channel, false);
        au.render(4);
        take.requireAudible(("channel_" + std::to_string(channel)).c_str());
        printFeatures(channel, features(take.left, channel));
    }
}

double estimateSineHz(const std::vector<float>& audio) {
    // The selected slot 0 is the triangle reference. Scan the sustained segment
    // with a direct DFT around A3 so harmonics do not become subharmonic errors.
    constexpr size_t start = rate / 8;
    constexpr size_t count = rate / 2;
    if (audio.size() < start + count) throw std::runtime_error("short pitch capture");
    double bestHz = 0, bestPower = 0;
    for (double hz = 210; hz <= 230; hz += 0.1) {
        double real = 0, imag = 0;
        for (size_t i = 0; i < count; ++i) {
            const double angle = 2.0 * M_PI * hz * i / rate;
            const double value = audio[start + i];
            real += value * std::cos(angle);
            imag -= value * std::sin(angle);
        }
        const double power = real * real + imag * imag;
        if (power > bestPower) { bestPower = power; bestHz = hz; }
    }
    return bestHz;
}

void checkWaveAndCC1(Unit& au) {
    for (unsigned slot : {0u, 16u, 32u, 63u}) {
        midi(au, 0xb0, 3, 1, slot * 2);
        au.render(8); // Let the cartridge consume the serial CC before key-on.
        Stereo take;
        note(au, 3, true);
        take.render(au, rate * 3 / 4);
        note(au, 3, false);
        au.render(4);
        take.requireAudible(("channel_3_cc1_slot_" + std::to_string(slot)).c_str());
        if (slot == 0) {
            const double hz = estimateSineHz(take.left);
            std::cout << "channel_3_key57_cc1_slot0_hz=" << hz << '\n';
            if (std::abs(hz - 219.9) > 2.0)
                throw std::runtime_error("channel 3 MIDI key 57 is outside 219.9 Hz tolerance");
        }
    }
}

void checkCc2Ramp(Unit& au, unsigned seconds) {
    const unsigned target = seconds * rate;
    const unsigned lead = rate / 10;
    midi(au, 0xb0, 3, 2, 0);
    au.render(8);
    note(au, 3, true);
    Stereo take;
    take.render(au, lead);
    unsigned next = 1;
    for (unsigned block = 0; block < target; block += frames) {
        const unsigned count = std::min(frames, target - block);
        const unsigned end = block + count;
        while (next <= 127 && (uint64_t(next) * target / 127) < end) {
            const unsigned at = uint64_t(next) * target / 127 - block;
            midi(au, 0xb0, 3, 2, next, at);
            ++next;
        }
        take.render(au, count);
    }
    // The final endpoint is scheduled exactly at elapsed duration, after the
    // last sample of the ramp window. Deliver it before key-off and capture a
    // small tail so that the endpoint event is consumed by the AU.
    midi(au, 0xb0, 3, 2, 127);
    ++next;
    take.render(au, frames);
    note(au, 3, false);
    au.render(4);
    std::cout << "cc2_ramp_seconds=" << seconds << " delivered_values=" << (next - 1) << '\n';
    if (next != 128) throw std::runtime_error("CC2 ramp did not deliver all 127 steps");
    take.requireAudible(("cc2_" + std::to_string(seconds) + "s").c_str(), rate / 20);
}

void checkStereoPan(Unit& au) {
    midi(au, 0xb0, 1, 10, 0);   // pulse 1 hard left
    midi(au, 0xb0, 2, 10, 127); // pulse 2 hard right
    au.render(8);
    Stereo left, right;
    note(au, 1, true); left.render(au, rate / 4); note(au, 1, false); au.render(4);
    note(au, 2, true); right.render(au, rate / 4); note(au, 2, false); au.render(4);
    const double leftOnLeft = peak(left.left), leftOnRight = peak(left.right);
    const double rightOnLeft = peak(right.left), rightOnRight = peak(right.right);
    std::cout << "stereo_pan ch1_L/R=" << leftOnLeft << '/' << leftOnRight
              << " ch2_L/R=" << rightOnLeft << '/' << rightOnRight << '\n';
    if (leftOnLeft < 0.01 || leftOnRight > 0.001 ||
        rightOnRight < 0.01 || rightOnLeft > 0.001)
        throw std::runtime_error("panned pulse channels were not separated across stereo outputs");
}
} // namespace

int main(int argc, char** argv) try {
    if (argc != 4) throw std::runtime_error("usage: AuStereoVerify bundle project.json mode");
    const std::string mode = argv[3];
    Unit au(retroPlugComponent(argv[1]), rate);
    settle(au, argv[2]);
    checkChannelNotes(au);
    checkWaveAndCC1(au);
    if (mode == "wave64") {
        checkCc2Ramp(au, 1);
        checkCc2Ramp(au, 4);
    }
    checkStereoPan(au);
    std::cout << "PASS: offline stereo AU checks " << mode << '\n';
    return 0;
} catch (const std::exception& e) {
    std::cerr << "FAIL: " << e.what() << '\n';
    return 1;
}
