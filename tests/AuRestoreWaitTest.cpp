// Extended offline restore check using the RetroPlugMac test host.
#include "AuTestHost.h"
int main(int argc, char** argv) try {
    if (argc != 3) throw std::runtime_error("usage: AuRestoreWaitTest project.json component.bundle");
    auto component = retroPlugComponent(argv[2]);
    Unit first(component);
    loadProject(first, argv[1]);
    first.render(350);
    check(MusicDeviceMIDIEvent(first.unit, 0x90, 60, 100, 0), "initial note on");
    double initial = first.render(5);
    auto state = first.save();
    Unit restored(component);
    restored.restore(state);
    CFRelease(state);
    double startup = restored.render(400); // allow longer than the 0.5 s silence gate
    check(MusicDeviceMIDIEvent(restored.unit, 0x90, 67, 110, 0), "fresh note after restore");
    double freshNote = restored.render(20);
    std::cout << "initial_peak=" << initial << " restored_startup_peak=" << startup
              << " restored_fresh_note_peak=" << freshNote << std::endl;
    if (initial < 0.0001 || freshNote < 0.0001)
        throw std::runtime_error("restored instance did not render a fresh note");
    std::cout << "PASS: fresh note rendered after delayed restored startup" << std::endl;
    return 0;
} catch (const std::exception& e) { std::cerr << "FAIL: " << e.what() << std::endl; return 1; }
