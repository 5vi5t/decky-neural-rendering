# Decky Neural Rendering

Install and tune [DLSSNR-AMD](https://gitlab.com/mochizuki0323/DLSSNR-AMD) per game from the Decky quick-access menu. Independent project based on [bit-bot-bit's MIT manager](https://github.com/bit-bot-bit/decky-dlssnr-manager), **not** an update ZIP for that manager. [Credits and download sources](THIRD_PARTY.md).

**Experimental · Linux / Proton · Radeon RX 9000 (RDNA 4).** The Steam Deck's built-in RDNA 2 GPU is not supported. These upstream Linux packages are not the older RDNA 3 port. Use recent RADV/Mesa and Proton per upstream, Python 3, bash and coreutils. Allow at least 4 GB of free working space plus backups. Never use online or with anti-cheat. Back up saves first.

## Start here

1. Close the game. Remove other NR integrations with their original tools first. Use Decky Settings → Developer → Install from URL (or file) with **decky-neural-rendering-v…zip** from [Releases](https://github.com/5vi5t/decky-neural-rendering/releases/latest), not the source code ZIP.
2. In Gaming Mode open Decky → Decky Neural Rendering → **Steam & non-Steam games**. Use D-pad and A to select, left/right for sliders. Steam tools and runtimes are filtered using the client app type and known runtime names/IDs.
3. Choose the actual Windows EXE, not its launcher (often `Binaries/Win64/…-Shipping.exe`). Leave **Mode** on Auto unless you know which host you need.
4. Turn on **Game closed, offline, no anti-cheat** and press **Install latest**. No version selection required. The plugin checks this project's tested catalog, not arbitrary upstream releases. If GitHub is unreachable, it uses the newest bundled entry and reports the fallback. Only install if entitled to the model (310.9.16, RankFTW mirror). Keep Steam and Decky running: checking sizes and SHA-256, extracting data without loading the NVIDIA DLL and building all four networks can take minutes.
5. Check the installed version and launch message, then restart the game. The plugin configures empty Steam launch options and updates only its own unchanged line. Custom options are left alone: merge the displayed environment variables before `%command%` yourself. **Configure Steam launch** retries.

**Once or per game?** Install this Decky plugin once. Install DLSSNR-AMD once **per game** you want to use: the host DLL (`dxgi.dll`) must sit beside that game's EXE, and each game has its own Steam launch options, INI and backup. A global install would also risk affecting games that should never load these files. You do not need to reinstall before each launch.

**Optional:** **Advanced · choose version** exposes the exact **DLSSNR-AMD version** and, before installation, **Use local DLL or ZIP** for your own matching model file. Leave **Back up & replace conflicts** off unless prepared to replace existing files. Changing game, EXE, mode, source or version resets the safety switch. Press **Install** followed by the version number for a pinned install. **Use automatic version** resets advanced overrides, including the model source.

### Non-Steam games

Add the game as a non-Steam shortcut in Steam. **Refresh library** reads saved `userdata/<account>/config/shortcuts.vdf` entries. If a new shortcut is missing, exit Steam normally to flush changes, reopen it and refresh. Look for **Non-Steam · game name**. Settings are separate by account and shortcut ID. If Steam does not expose the active account, saved shortcuts from multiple accounts may appear and launch options must be set manually.

Direct Windows shortcuts use their EXE. For a launcher, script or a different game binary, use **Choose game EXE**. Select a real x86/x64 Windows game in a writable folder owned by your user. The plugin never runs the shortcut or scans its entire parent tree. Auto checks for upscalers next to the selected file. For wrappers such as Heroic or Lutris, set the shown environment variables in the launcher (without `%command%`); the plugin does not change wrapper arguments. Native Linux games are not supported. Remove an installation before moving the game, deleting the shortcut or changing its target.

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

**0.1.1-alpha-hotfix** offers adjustable quality, matching PengVIn. Select Optimized to see Quality / Performance / Ultra Performance; Silver also offers Balanced. For ReShade this installs the INT4 Vulkan layer and configures its path in Steam launch options. Without it INT4 levels fall back. **0.1.2-alpha-hotfix** is newer: [upstream replaced both RDNA 4 Optimized models with fixed networks](https://gitlab.com/mochizuki0323/DLSSNR-AMD/-/releases/v0.1.2-alpha-hotfix). It ignores Layers. Use Advanced to pick 0.1.1 if you want that control.

### Updates and recovery

- **Check for engine updates** reads this project's `main/engines.json`, independently of the plugin release. Only packages added to the catalog are offered. If a newer one is available, close the game, confirm offline use and press **Update to** followed by the version. Checking alone changes nothing. To switch to a different bundled version, use **Advanced · choose version**, select it, confirm and press **Switch to**. This downloads the GitLab package for this executable, verifies its digest, reuses both checked base models and rebuilds optimized weights. The profile and initial backups survive. Changes to managed binaries or the NR INI outside Decky can block upgrades to prevent data loss. Modified host INIs are kept. If a conflicting original file has been restored by an earlier switch, remove and reinstall to handle it explicitly.
- Under **Plugin updates**, press **Check GitHub for updates**. Progress, the current result or an error appears right above the button. If a newer stable release exists, save or discard any profile edits, choose **Update plugin · version**, then confirm in Decky. Cancelling leaves the installed version alone. This updates only the plugin, not game files.
- If the **old menu (0.3.0/0.4.0)** gives no feedback or your Loader lacks the confirmation route, use Decky Settings → Developer → Install from URL once with the versioned plugin ZIP link from [Releases](https://github.com/5vi5t/decky-neural-rendering/releases/latest). Do not use the source archive or `update.json` as the installer.
- Checks use the GitHub Releases API, falling back to the latest stable release's `update.json` if the API is unavailable or rate-limited. The plugin checks version, size, SHA-256 and ZIP layout before asking Decky Loader 4 for confirmation via `utilities/install_plugin`. No background self-replacement.
- **Remove from this game** restores backed-up originals and leaves externally changed files alone. Logs, empty directories, profiles and backups may remain. Keep `~/homebrew/data/decky-neural-rendering/` (or your Decky data directory) until all games have been restored. Do not move a managed game. Uninstall game integrations before uninstalling Decky or this plugin.

## Build and verification

Node 22.18+, pnpm 9, Python 3.11+. Run `pnpm install --frozen-lockfile && pnpm typecheck && pnpm build && pnpm package && pnpm test`. For each stable `vX.Y.Z` release upload **both** `release/decky-neural-rendering-vX.Y.Z.zip` and `release/update.json` from the same package run before publishing.

Optional large integration test: `TEST_UPDATE=1 python3 tests/live.py /absolute/path/to/any-x64-PE.exe OptiScaler` (also `ReShade`). It copies but never launches the supplied PE. Downloads real packages and model; use only if entitled. Set `PLUGIN_ZIP` to test an installed artifact. This tests the initial 0.1.1 → 0.1.2 catalog transition.

To additionally check both engine readers, build `tests/reader.cpp` for each corresponding GitLab tag. Set `src` to its `linux/src` directory and `headers` to Vulkan-Headers/include, then:

```sh
x86_64-w64-mingw32-g++-posix -std=c++17 -static -O1 -I"$headers" -I"$src/core" -I"$src/pe" -I"$src/ui" tests/reader.cpp "$src/pe/nr_pe_config.cpp" -o reader.exe
```

Set `READER_1` and `READER_2` to the two absolute paths with `wine64` available. The probe stubs logging only and compares `Config::reload` and `ChainFile::poll` before and after a Decky write. It tests the real configuration parser, **not** GPU output, game compatibility or physical controller navigation. Those need an RDNA 4 gaming system.
