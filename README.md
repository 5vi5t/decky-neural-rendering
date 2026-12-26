# Decky Neural Rendering

Install and tune [DLSSNR-AMD](https://gitlab.com/mochizuki0323/DLSSNR-AMD) per game from the Decky quick-access menu. Independent project based on [bit-bot-bit's MIT manager](https://github.com/bit-bot-bit/decky-dlssnr-manager), **not** an update ZIP for that manager. [Credits and download sources](THIRD_PARTY.md).

**Experimental · Linux / Proton · Radeon RX 9000 (RDNA 4).** The Steam Deck's built-in RDNA 2 GPU is not supported. These upstream Linux packages are not the older RDNA 3 port. Use recent RADV/Mesa and Proton per upstream, Python 3, bash and coreutils. Allow at least 4 GB of free working space plus backups. Never use online or with anti-cheat. Back up saves first.

## Start here

1. Close the game. Remove other NR integrations with their original tools first. Use Decky Settings → Developer → Install from URL (or file) with **decky-neural-rendering-v…zip** from [Releases](https://github.com/5vi5t/decky-neural-rendering/releases/latest), not the source code ZIP.
2. In Gaming Mode open Decky → Decky Neural Rendering. Pick the Steam game and actual Windows EXE, not its launcher (often `Binaries/Win64/…-Shipping.exe`). Use D-pad and A to select, left/right for sliders.
3. Choose an engine, confirm offline use, then **Download and install** only if entitled to the model. This uses the RankFTW mirror of 310.9.16, as in PengVIn. Or choose your own matching DLL/ZIP; the engine itself still downloads. The plugin checks sizes and SHA-256, extracts data without loading the NVIDIA DLL and builds all four networks locally. Keep Steam and Decky running; extraction can take minutes.
4. The plugin configures empty Steam launch options and updates only its own unchanged line. Existing custom options are left alone: merge the displayed environment variables before `%command%` yourself. **Configure Steam launch** retries. Restart the game after installation, engine changes or removal.

### Which route?

- **OptiScaler**: x64, game with a working DLSS/FSR/XeSS input. Enable it **in the game**. This route can use game motion vectors. Insert opens OptiScaler, End opens NR Control. Auto prefers it on x64 when it finds a known upscaler DLL in the game tree. Detection is a hint, not proof; override Auto if needed.
- **ReShade**: DXGI (DirectX 10–12), x86 or x64. VORT estimates motion from frames. Home → Add-ons. Auto falls back here including for 32-bit games. This plugin does not set up ReShade's D3D9/native Vulkan layer.

Both hosts run the same neural engine with one RenoDX-style layer. To change route remove and reinstall; the saved game profile survives.

### Profiles

**Save & apply** writes the profile for this AppID and atomically updates the game's `dlssnr-amd.ini`. **Discard edits** abandons unsaved changes; **Reset profile** applies defaults to just this game. The engine polls the INI during play (~1 second). Network and quality changes can take longer. Changing history precision restarts history. Decky displays its saved profile, not GPU readback. Avoid concurrent edits in NR Control. Custom `[LayerN]` layouts are not managed.

| Control | Engine binding |
| --- | --- |
| Small FP8 / Silver Aardwold, original or Optimized | `[Network] Model` |
| Model Quality | `[CC_…_OPTIMIZED] Layers` on 0.1.1 |
| Neural rendering and resolution | `[RenoDX] NeuralUplift`, `NRResolutionScale` |
| Standard / Natural / Cinematic, grading and acceleration | `NRStyle`, `[Network] Style Grade`, `Style Grade Acceleration` |
| Intensity, Local Tone, Local Detail | `NRIntensity`, `NRLocalTone`, `NRLocalStructure` |
| Detect Skin, Match Local Detail, Skin Detail | `NRAutoMask`, linked `NRSkinStructure=-1` & `NRSkinIndependent=0`, or independent strength 0–1 |
| Fixed Noise Pattern, Input History, Frame Blending | inverse `NRNoiseEveryFrame`, `NRPreHistory`, `NRPostHistory` (history needs motion vectors) |
| 16-bit History | `[Network] History Precision` 16 instead of 32 |

**0.1.1-alpha-hotfix** defaults to adjustable quality, matching PengVIn. Select Optimized to see Quality / Performance / Ultra Performance; Silver also offers Balanced. For ReShade this installs the INT4 Vulkan layer and configures its path in Steam launch options. Without it INT4 levels fall back. **0.1.2-alpha-hotfix** is newer: [upstream replaced both RDNA 4 Optimized models with fixed networks](https://gitlab.com/mochizuki0323/DLSSNR-AMD/-/releases/v0.1.2-alpha-hotfix). It ignores Layers. Keep 0.1.1 if you want that control.

### Updates and recovery

- **Check engine update** reads this project's `main/engines.json`, independently of the plugin release. Only packages added to the catalog are offered. Close the game and confirm the upgrade. This downloads the GitLab package for this executable, verifies its digest, reuses both checked base models and rebuilds optimized weights. The profile and initial backups survive. Changes to managed binaries or the NR INI outside Decky can block upgrades to prevent data loss. Modified host INIs are kept. To go back remove and reinstall the earlier bundled version.
- **Check GitHub for updates** reads this project's stable Releases. The plugin validates the version, SHA-256 and ZIP layout, then requests Decky's normal update confirmation. No background self-replacement. Uses the same internal `utilities/install_plugin` route as Decky Loader 4; if unavailable use Install from URL. This never updates game files.
- **Remove from this game** restores backed-up originals and leaves externally changed files alone. Logs, empty directories, profiles and backups may remain. Keep `~/homebrew/data/decky-neural-rendering/` (or your Decky data directory) until all games have been restored. Do not move a managed game. Uninstall game integrations before uninstalling Decky or this plugin.

## Build and verification

Node 22.18+, pnpm 9, Python 3.11+. Run `pnpm install --frozen-lockfile && pnpm typecheck && pnpm build && pnpm package && pnpm test`. Installable ZIP: `release/`.

Optional large integration test: `TEST_UPDATE=1 python3 tests/live.py /absolute/path/to/any-x64-PE.exe OptiScaler` (also `ReShade`). It copies but never launches the supplied PE. Downloads real packages and model; use only if entitled. Set `PLUGIN_ZIP` to test an installed artifact. This tests the initial 0.1.1 → 0.1.2 catalog transition.

To additionally check both engine readers, build `tests/reader.cpp` for each corresponding GitLab tag. Set `src` to its `linux/src` directory and `headers` to Vulkan-Headers/include, then:

```sh
x86_64-w64-mingw32-g++-posix -std=c++17 -static -O1 -I"$headers" -I"$src/core" -I"$src/pe" -I"$src/ui" tests/reader.cpp "$src/pe/nr_pe_config.cpp" -o reader.exe
```

Set `READER_1` and `READER_2` to the two absolute paths with `wine64` available. The probe stubs logging only and compares `Config::reload` and `ChainFile::poll` before and after a Decky write. It tests the real configuration parser, **not** GPU output, game compatibility or physical controller navigation. Those need an RDNA 4 gaming system.
