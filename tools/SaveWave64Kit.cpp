// Save a portable mGB AU state and preset through the same ClassInfo API used
// by Logic. The test host loads only the explicit uninstalled component path.
#include "AuTestHost.h"

static void writeBytes(const char* path, const UInt8* bytes, size_t size) {
    std::ofstream output(path, std::ios::binary);
    output.write(reinterpret_cast<const char*>(bytes), static_cast<std::streamsize>(size));
    if (!output) throw std::runtime_error(std::string("cannot write ") + path);
}

int main(int argc, char** argv) {
    try {
        if (argc != 5)
            throw std::runtime_error("usage: SaveWave64Kit project.json output.aupreset output.rplg component.bundle");

        auto component = retroPlugComponent(argv[4]);
        Unit unit(component);
        loadProject(unit, argv[1]);
        unit.render(350); // Boot the CGB-C ROM into an idle state.

        CFPropertyListRef saved = unit.save();
        auto dictionary = CFDictionaryCreateMutableCopy(nullptr, 0, (CFDictionaryRef)saved);
        CFRelease(saved);
        CFDictionarySetValue(dictionary, CFSTR("name"), CFSTR("mGB Wave64"));
        // Confirm the generated AU preset state can restore into a fresh unit.
        Unit restored(component);
        restored.restore(dictionary);
        restored.render(4);
        auto state = (CFDataRef)CFDictionaryGetValue(dictionary, CFSTR("data"));
        if (!state || CFDataGetLength(state) <= 4)
            throw std::runtime_error("AU state contains no serialized project");

        const UInt8* framed = CFDataGetBytePtr(state);
        const uint32_t size = uint32_t(framed[0]) | (uint32_t(framed[1]) << 8) |
            (uint32_t(framed[2]) << 16) | (uint32_t(framed[3]) << 24);
        if (size == 0 || size != uint32_t(CFDataGetLength(state) - 4))
            throw std::runtime_error("AU project length prefix is not a valid little-endian size");
        const auto framedSize = CFDataGetLength(state);

        // The complete ClassInfo payload is the portable .rplg ZIP project.
        writeBytes(argv[3], framed + 4, size);

        CFErrorRef error = nullptr;
        CFDataRef preset = CFPropertyListCreateData(nullptr, dictionary,
            kCFPropertyListXMLFormat_v1_0, 0, &error);
        CFRelease(dictionary);
        if (!preset) {
            std::string message = "cannot serialize AU preset property list";
            if (error) {
                CFStringRef reason = CFErrorCopyDescription(error);
                if (reason) {
                    char buffer[512];
                    if (CFStringGetCString(reason, buffer, sizeof(buffer), kCFStringEncodingUTF8))
                        message += std::string(": ") + buffer;
                    CFRelease(reason);
                }
                CFRelease(error);
            }
            throw std::runtime_error(message);
        }
        writeBytes(argv[2], CFDataGetBytePtr(preset), CFDataGetLength(preset));
        CFRelease(preset);

        std::cout << "saved idle CGB-C project bytes=" << size << " preset_bytes="
                  << framedSize << "\n";
    } catch (const std::exception& error) {
        std::cerr << "FAIL: " << error.what() << "\n";
        return 1;
    }
    return 0;
}
