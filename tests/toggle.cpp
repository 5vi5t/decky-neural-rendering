// Build against Linux DLSSNR-AMD's actual frame switch and logger. No GPU or game required.
#include "nr_pe_config.hpp"
#include <cstdio>
#include <cstring>
#include <windows.h>

int main(int argc, char **argv) {
    if (argc != 2) return 1;
    const bool asi = !std::strcmp(argv[1], "OptiScaler");
    const char *path = "dlssnr-amd.ini";
    nr::pe::Config addon;
    nr::pe::RenoDXFile file;
    nr::pe::RenoDXConfig opti;
    nr::pe::NrToggle toggle;
    nr::pe::ChainFile chain_file;
    nr::pe::ChainConfig chain;
    if (!asi) addon.load(path);
    for (int step = 0; step < 3; ++step) {
        if (step) {
            if (getchar() == EOF) return 2;
            Sleep(1100); // NR's normal polling interval
        }
        if (asi && !file.poll(path, opti)) return 3;
        if (!asi && step && !addon.reload(path)) return 4;
        const auto &cfg = asi ? opti : addon.renodx;
        if (!cfg.enabled || !chain_file.poll(path, chain)) return 5;
        if (chain.inspect.apply_model != (step != 1)) return 7;
        const bool on = toggle.frame(cfg);
        printf("%s\n", on ? "ON" : "OFF");
        fflush(stdout);
        if (on != (step != 1)) return 6;
    }
}
