# Decky Neural Rendering

Install and tune [DLSSNR-AMD](https://gitlab.com/mochizuki0323/DLSSNR-AMD) once, then connect individual games from the Decky quick-access menu. Independent project based on [bit-bot-bit's MIT manager](https://github.com/bit-bot-bit/decky-dlssnr-manager), **not** an update ZIP for that manager. [Credits and download sources](THIRD_PARTY.md).

**AMD RDNA 4 only (Radeon RX 9000). Steam Machine (RDNA 3) and Steam Deck (RDNA 2) are not supported.**

Experimental · Linux / Proton. Use recent RADV/Mesa and Proton per upstream, Python 3, bash and coreutils. Allow 6 GB of free working space plus game copies and backups. Never use online or with anti-cheat. Back up saves first.

## 0.10.0 · what's new

- **Reliability & data safety:** fixed `dlssnr-amd.ini` line corruption on empty key values, UTF-8 BOM handling and `-0.0` normalization; added fallback for filesystems without hard links (exFAT/FAT32/FUSE) plus `fsync` on atomic writes; isolated corrupt JSON records so one broken file cannot block startup or the library; preserved edited host INI originals across mode switches; fixed `Retry Steam only` for removed outside non-Steam shortcuts; bounded UI operation reconciliation and `Game running: No` status.
- **Performance & storage hygiene:** single-pass verified streaming copies on game attachment, single `os.walk` target scan, persistent verified base models cache, thread-safe per-game runtime monitor with > 1 MiB log support and PID/log caching, receipt rotation, automatic cleanup of orphaned temp directories and obsolete backups, and structured logging via `decky.logger`.
- **Gaming Mode UX:** cancellable engine installs, one-click A/B presets (with server-side storage, delete and Undo), safe custom Steam launch merge preview, collapsible full SHA-256 hashes, compact control descriptions, expandable section indicators, disk-space and RDNA 4 GPU checks, and fuller Russian/English localization. See [docs/AUDIT.md](docs/AUDIT.md) for the full technical summary.

## 0.9.2 · before upgrading

- Already confirmed your backups in 0.9.0? No need to reconnect. At startup, or when you open the game after remounting its drive, the plugin fills in missing comparison values only if the INI still matches its recorded SHA-256. It updates the plugin’s record, not your game files. Later changes to Local Tone in the game won’t block an Intensity adjustment in Decky.
- The same checksum rule applies when confirming a 0.8.x connection. If the INI already differs and there’s no comparison record, review the differences and choose which settings to keep. Confirming backups does not approve external edits.
- If the first **Install latest** request times out, leave the panel open or reopen it. The panel resumes tracking an accepted job. If the backend confirms no job was found, you can retry manually. There is no automatic second install.

- **Keep your Decky data and backups.** A 0.8.x connection has no authenticated inventory of originals. Before changing files or disconnecting, open **Connection & files**, check every listed backup and every missing original yourself. Only confirm if the list is correct. If in doubt leave it pending. Replace a missing or damaged backup at its exact path from a trusted source, not a random DLL. New records verify size and SHA-256 before restoring. Older plugins cannot manage v2 records.
- If Steam loses an entry, look for **Outside library**. Remount the original drive before continuing. Never recreate the old folder to make the check pass. A missing EXE, missing managed files and an unavailable folder are different conditions. Use **Refresh library** after changes.
- In **Game**, check the connected EXE, requested and runtime model, processing evidence and switch independently. Use **Diagnostics** for process/host details, **Profile & comparison** for advanced controls and named A/B snapshots on this device. **Connection & files** is for moving, repairing or disconnecting. **Maintenance** holds engine and plugin updates. Core controls follow the client's Russian/English locale. Raw diagnostics may be in English.
- **Result unknown** means Decky lost an acknowledgement. Do not retry blindly. The panel checks the operation ID and profile revision. On plugin restart the journal rolls back uncommitted replacements or finishes cleanup of committed files. If recovery is blocked, close the game, restore access to the original drive and retry recovery. Never delete the journal or `.dnr-*` files by hand. This is process-interruption recovery, not a guarantee against storage failure or concurrent edits.
- Steam is a separate step. **Retry Steam only** uses a local receipt for the active account and does not reinstall files. Without ownership information or readback, verify Properties manually. Keep custom game arguments. Keep the existing separate game profile and backups even after disconnecting.

## Start here

1. Use Decky Settings → Developer → Install from URL (or file) with **decky-neural-rendering-v…zip** from [Releases](https://github.com/5vi5t/decky-neural-rendering/releases/latest), not the source code ZIP. If already on 0.4.1 or later, use **Check GitHub for updates** instead.
2. Open Decky → Decky Neural Rendering → **Install latest**. No Steam library, game, EXE or confirmation switch is needed. This checks the tested engine catalog on GitHub (bundled fallback), downloads both Linux packages from GitLab and gets model 310.9.16 from the RankFTW mirror. Only install if entitled. Keep Decky running: verifying SHA-256, extracting both base models and preparing optimized networks for all supported hosts can take minutes.
3. To enable it in a game, close the game and remove other NR integrations first. Select **Steam & non-Steam games**, check the recommended Windows EXE, choose **Review files** and confirm **Connect to game**. Leave **Integration** on Auto unless you know which host you need. If the game is running, close it and retry; the plugin never forces it to quit.
4. Check the launch message, then start the game. The plugin configures empty Steam launch options and updates only its own unchanged line. Custom options are left alone: merge the displayed environment variables before `%command%` yourself. **Configure Steam launch** retries.

The global installation lives in Decky's persistent plugin data directory, **not** in a system-wide DLL search path. It holds ready-to-copy x86 and x64 ReShade and x64 OptiScaler templates sharing identical weights. Connecting a game uses only local files: no network or upstream installer. Each game gets independent copies beside the EXE, a profile and backups. Existing 0.4.1 game integrations keep working; use **Install latest** once to create the new shared installation.

**Advanced · choose version** → **DLSSNR-AMD version** → **Install 0.1.2-alpha-hotfix** (or your selected version). Choosing a version does not start a download. The install button is directly below the selector; **Use local DLL or ZIP** is optional. Reopening the quick-access panel keeps the selection until successful installation. Review conflict names and hashes before confirming a replacement.

You can close the panel while installing. Reopen it to see progress or the last result, including the failed step and reason. Keep Decky running: a restart interrupts the download and preserves an interruption notice. A failed install does not switch the active engine. If the online check cannot reach GitHub via either the raw file or the contents API, the message includes the cause and identifies the bundled catalog. GitLab is still needed for the engine packages.

### Non-Steam games

Add the game as a non-Steam shortcut in Steam. **Refresh library** reads saved `userdata/<account>/config/shortcuts.vdf` entries. If a new shortcut is missing, exit Steam normally to flush changes, reopen it and refresh. Look for **Non-Steam · game name**. Settings are separate by account and shortcut ID. If Steam does not expose the active account, saved shortcuts from multiple accounts may appear and launch options must be set manually.

Direct Windows shortcuts offer their EXE and conventional Unreal shipping targets. For a launcher, script or a different game binary, use **Choose game EXE**. Select a real x86/x64 Windows game in a writable folder owned by your user. The plugin never runs the shortcut or scans its entire parent tree. Auto checks for upscalers next to the selected file. For wrappers such as Heroic or Lutris, set the shown environment variables in the launcher (without `%command%`); the plugin does not change wrapper arguments. Native Linux games are not supported. Disconnect before physically moving a game directory or deleting a shortcut. Selecting a different EXE inside the plugin does not require removal.

### Which route?

- **OptiScaler**: x64, game with a working DLSS/FSR/XeSS input. Enable it **in the game**. This route can use game motion vectors. Insert opens OptiScaler, End opens NR Control. Auto prefers it on x64 when it finds a known upscaler DLL in the game tree. Detection is a hint, not proof; override Auto if needed.
- **ReShade**: DXGI (DirectX 10–12), x86 or x64. VORT estimates motion from frames. Home → Add-ons. Auto falls back here including for 32-bit games. This plugin does not set up ReShade's D3D9/native Vulkan layer.

Both hosts run the same neural engine with one RenoDX-style layer.

### Change a connection

- **Game executable** defaults to **Recommended** on first connection. For Unreal games `[project/]Binaries/Win64/*-Win64-Shipping.exe` ranks ahead of the root **Launcher**. CrashReportClient is hidden. This is a suggestion, not proof: you can override it, and an existing connection always opens on its recorded EXE. The plugin never changes the executable Steam launches.
- Close the game, select a new EXE or **Integration** (Auto, OptiScaler, ReShade), then **Review files** → **Apply changes**. This uses the currently installed local engine and models, carries over the game profile, restores originals at the old location and checks Steam launch options. While choosing, the live status and profile still refer to the current connection. **Remove from this game** is only for disconnecting.
- A failed file copy or manifest commit rolls back both directories and the plugin's Steam change. Steam must allow launch option readback. If you added game arguments like `-windowed` after the plugin's unchanged `%command%`, **Apply changes** updates just the plugin prefix and keeps those arguments. For other custom commands, replace the old DNR prefix with the displayed one in Steam Properties, keep your game arguments and retry. When switching away from ReShade INT4, remove its `VK_ADD_LAYER_PATH` and `VK_INSTANCE_LAYERS=VK_LAYER_DLSSNR_int4`. Wrapper arguments are never edited. A Steam rollback warning means you should check the game's Properties. Do not exit Steam or interrupt Decky during a move.

### Runtime status and Proton

In **Game**, select a connected title. The panel checks locally every three seconds while visible. Play for 15 seconds, then reopen it. The game can stop presenting while the menu is open.

- **Game running** distinguishes Steam's app ID (which can include a launcher) from a mapped game EXE. For Steam games attached at the root, a second EXE in `[project/]Binaries/Win64` is labeled separately as **on disk** or **running**. Only if the latter is the game, exit it, select that EXE and press **Apply changes**. Do not change Steam's own executable. No files are moved automatically.
- **OptiScaler / ReShade loaded** checks the connected `dxgi.dll` in that process against the install record. A different proxy, or a DLL sitting on disk, cannot confirm it. The NR plug-in (`.asi` or `.addon32/64`) is checked separately.
- **DLSSNR-AMD initialized** needs runtime evidence such as a built network, not just plug-in startup. **Runtime model** shows the network reported as serving. When switching back to a model that served earlier in this session, the panel also recognizes a runtime cache hit after the switch. A profile, a switch request alone or an unnamed cache hit without that history cannot identify a new model.
- **Neural Rendering active** needs a recent positive evaluation window with `running now` or increasing ReShade enhanced-frame counts. A toggle alone cannot confirm activity. The panel does not measure final pixels or intensity. After 25 seconds without fresh evidence, a positive or temporary negative becomes **Unknown** (an explicit OFF remains distinct). Missing process access, disabled logging, a session header outside the last MiB of `dlssnr-amd.log`, or a build without these messages can also leave fields unknown.

For **0.1.2-alpha-hotfix**, `WINEDLLOVERRIDES="dxgi=n,b" %command%` is the [upstream launch line](https://gitlab.com/mochizuki0323/DLSSNR-AMD/-/blob/v0.1.2-alpha-hotfix/linux/package/install.sh#L568) for **both** routes installed here. `n,b` prefers the native proxy, then falls back to Wine's built-in DLL. It does not force a game to import DXGI or activate NR. Put the files next to the rendering EXE. Check for conflicting overrides and restart after changing options. No extra INT4 layer is required on this version. Games that never load DXGI need a different route, not more overrides for files this plugin didn't install. Upstream specifies RADV/Mesa 26.2+ and tested GE-Proton 11-11.

### Playing and checking the switch

**Game → Auto-select running game** is on by default and remembered on this device. Opening the panel selects the main Steam app, or the only matching running game (including saved non-Steam shortcuts). If the match is ambiguous, select manually. A manual selection lasts for this opening; a pending profile write blocks switching. Auto-selection never connects or changes a game by itself.

1. Check the game name and EXE. For OptiScaler, enable a supported upscaler in the game. For ReShade, verify the add-on and feed are active. Use an offline gameplay scene, not a launcher or pause screen.
2. With Intensity above zero, turn **Neural rendering** OFF, close the menu and let the game render for a few seconds. Reopen, check the switch feedback in **Game**, then repeat with ON. Saving ON also restores the model output if Compare → Apply NR had disabled it. For a visual A/B test use the engine's Compare → split view (End for NR Control, Home for ReShade Add-ons).
3. **Engine confirmed** means a new matching switch event from the INI appeared in `dlssnr-amd.log`, not that GPU output was verified. The plugin checks only the last switch for up to two minutes, locally. If there is no confirmation, resume gameplay and reopen. An unchanged value produces no transition; F6 or the in-game switch can override the file until its value changes. If logging is disabled, feedback is unavailable. If the engine menu or log is missing, verify the EXE, Steam launch options and host, then restart the game.

### Profiles

Image settings, sliders and switches save immediately to this AppID and atomically update the game's `dlssnr-amd.ini`. Rapid changes are grouped while a write is in flight. Ordinary changes only rewrite the selected fields and their dependencies. Compare external INI changes with the last agreed snapshot. **Use game INI** imports supported values; **Apply saved profile** writes all profile fields. Both approve the current file for future replacement, including unmanaged lines. Back up your custom configuration first. **Reset profile** requires confirmation, enables NR and applies defaults to just this game. Undo or recall a snapshot before trying a new scene. Resolution scale is 0.35–1.00; quality is remembered separately per optimized model. The engine polls the INI during play (~1 second). Network and quality changes can take longer. Changing history precision restarts history. Decky reads the Neural rendering switch from the game INI and the other controls from its saved profile. Avoid concurrent edits in NR Control. Custom `[LayerN]` layouts are not managed.

| Control | Engine binding |
| --- | --- |
| Small FP8 / Silver Aardwold, original or Optimized | `[Network] Model` |
| Model Quality | `[CC_…_OPTIMIZED] Layers` on 0.1.1 |
| Neural rendering and resolution | `[RenoDX] NeuralUplift`, `NRResolutionScale`; ON restores `[Inspect] ApplyModel` when present |
| Standard / Natural / Cinematic, grading and acceleration | `NRStyle`, `[Network] Style Grade`, `Style Grade Acceleration` |
| Intensity, Local Tone, Local Detail | `NRIntensity`, `NRLocalTone`, `NRLocalStructure` |
| Detect Skin, Match Local Detail, Skin Detail | `NRAutoMask`, linked `NRSkinStructure=-1` & `NRSkinIndependent=0`, or independent strength 0–1 |
| Fixed Noise Pattern, Input History, Frame Blending | inverse `NRNoiseEveryFrame`, `NRPreHistory`, `NRPostHistory` (history needs motion vectors) |
| 16-bit History | `[Network] History Precision` 16 instead of 32 |

**0.1.1-alpha-hotfix** offers adjustable quality, matching PengVIn. Select Optimized to see Quality / Performance / Ultra Performance; Silver also offers Balanced. For ReShade this installs the INT4 Vulkan layer and configures its path in Steam launch options. Without it INT4 levels fall back. **0.1.2-alpha-hotfix** is newer: [upstream replaced both RDNA 4 Optimized models with fixed networks](https://gitlab.com/mochizuki0323/DLSSNR-AMD/-/releases/v0.1.2-alpha-hotfix). It ignores Layers. Use Advanced to pick 0.1.1 if you want that control.

### Updates and recovery

- **Check for engine updates** reads this project's `main/engines.json`, independently of the plugin release or any game. Checking alone changes nothing. **Update engine · version** prepares the new tested version using the verified base models. The previous installation remains active until the new templates are ready. **Advanced · choose version** can also switch to a bundled version.
- Existing games stay on their connected version until you choose **Apply … to game**. This works offline and preserves profiles and original backups. Changes to managed binaries or the NR INI outside Decky can block upgrades to prevent data loss. Modified host INIs are kept. If a conflicting original has been restored, review it first; **Confirm backup and replace** is bound to the reviewed plan.
- Under **Plugin updates**, press **Check GitHub for updates**. Progress, the current result or an error appears right above the button. If a newer stable release exists, choose **Update plugin · version**, then confirm in Decky. Cancelling leaves the installed version alone. This updates only the plugin, not game files.
- If the **old menu (0.3.0/0.4.0)** gives no feedback or your Loader lacks the confirmation route, use Decky Settings → Developer → Install from URL once with the versioned plugin ZIP link from [Releases](https://github.com/5vi5t/decky-neural-rendering/releases/latest). Do not use the source archive or `update.json` as the installer.
- Checks use the GitHub Releases API, falling back to the latest stable release's `update.json` if the API is unavailable or rate-limited. The plugin checks version, size, SHA-256 and ZIP layout before asking Decky Loader 4 for confirmation via `utilities/install_plugin`. No background self-replacement.
- **Remove from this game** restores backed-up originals and leaves externally changed files alone. It removes the Steam launch prefix the plugin wrote, keeping ordinary game arguments (for example, `%command% -windowed`). If Steam options are left unchanged, check Properties → Launch Options and remove any DNR entries manually. The plugin does not rewrite wrappers or commands it cannot identify as its own.
- Logs, empty directories, profiles and backups may remain. Keep `~/homebrew/data/decky-neural-rendering/` (or your Decky data directory) until all games have been restored. Do not move a managed game. Uninstall game integrations before uninstalling Decky or this plugin.

## Catalog integrity

`engines.json` remains a version map. Entries declare `schema: 1` and `min_plugin`. The bundled file is trusted as part of the verified plugin. For changed catalog bytes the plugin requires GitHub's verified signature on the repository owner's latest catalog commit, with a separate `DNR-Catalog-SHA256: <lowercase sha256 of engines.json>` line in the signed payload. Publish via a signed commit (e.g. GitHub createCommitOnBranch); check the attestation via the commits API. This trusts GitHub for signature verification, not a separate offline key. Invalid metadata, signature or digest, or an unreachable API, cannot activate untrusted packages. Both package hashes and model checks still apply. Staging upstream scripts is not sandboxing.

## Build and verification

Node 22.18+, pnpm 9, Python 3.11+. Run `pnpm install --frozen-lockfile && pnpm typecheck && pnpm build && pnpm package && pnpm test`. For each stable `vX.Y.Z` release upload **both** `release/decky-neural-rendering-vX.Y.Z.zip` and `release/update.json` from the same package run before publishing.

Optional large integration test: `TEST_UPDATE=1 python3 tests/live.py /absolute/path/to/any-x64-PE.exe OptiScaler` (also `ReShade`). It copies but never launches the supplied PE. Downloads real packages and model; use only if entitled. Set `PLUGIN_ZIP` to test an installed artifact. This tests the initial 0.1.1 → 0.1.2 catalog transition.

To additionally check both engine readers, build `tests/reader.cpp` for each corresponding GitLab tag. Set `src` to its `linux/src` directory and `headers` to Vulkan-Headers/include, then:

```sh
x86_64-w64-mingw32-g++-posix -std=c++17 -static -O1 -I"$headers" -I"$src/core" -I"$src/pe" -I"$src/ui" tests/reader.cpp "$src/pe/nr_pe_config.cpp" -o reader.exe
```

Set `READER_1` and `READER_2` to the two absolute paths with `wine64` available. The probe stubs logging only and compares `Config::reload` and `ChainFile::poll` before and after a Decky write. It tests the real configuration parser, **not** GPU output, game compatibility or physical controller navigation. Those need an RDNA 4 gaming system.

For the live ON → OFF → ON regression on the Linux `v0.1.2-alpha-hotfix` tag, use the same `src` and `headers`, MinGW and Wine. No model or game is needed. This exercises the real ReShade and OptiScaler configuration readers, `ChainFile`, `NrToggle::frame` and upstream logger in a running Wine process, including recovery from disabled model output, not graphics rendering:

```sh
work=$(mktemp -d)
python3 "$src/../package/make_ini.py" "$src/pe/nr_pe_config.cpp" "$work/templates"
x86_64-w64-mingw32-g++-posix -std=c++17 -static -O1 -I"$headers" -I"$src/core" -I"$src/pe" -I"$src/ui" tests/toggle.cpp "$src/pe/nr_pe_config.cpp" "$src/pe/nr_pe_log.cpp" -o "$work/toggle.exe"
NR_TOGGLE_EXE="$work/toggle.exe" NR_TEMPLATES="$work/templates" pnpm test
```
