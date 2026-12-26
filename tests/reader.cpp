// Link with the actual DLSSNR-AMD Linux PE configuration parser (see README).
#include "nr_pe_config.hpp"
#include <cstdio>
#include <windows.h>
namespace nr::pe { void log(const char*, ...) {} const char* module_folder() { return "."; } }
int main(int argc, char **argv) {
    if (argc != 2) return 1;
    nr::pe::Config cfg;
    nr::pe::ChainFile asi;
    nr::pe::ChainConfig chain;
    cfg.load(argv[1]);
    for (int i = 0; i < 2; i++) {
        if (i && !cfg.reload(argv[1])) return 2;
        if (!asi.poll(argv[1], chain) || chain.layered || chain.layers.size()!=1) return 3;
        if (chain.layers[0].processing != nr::pe::Processing::kRenoDX || !cfg.renodx.enabled) return 4;
        for (auto v: {cfg.renodx.values, chain.layers[0].renodx.values})
            printf("%d %d %d %d %u %.2f %.2f %.2f %d %d %.2f %d %d %.2f\n", cfg.network.model,
                cfg.network.small_fp8_layers, cfg.network.silver_aardwold_layers, cfg.network.history_f16,
                v.style, v.intensity, v.local_tone, v.local_structure, v.auto_mask, v.skin_independent,
                v.skin_structure, v.noise_every_frame, v.pre_history, v.post_history);
        fflush(stdout);
        if (!i && getchar() == EOF) return 5;
        Sleep(1100);
    }
}
