<div align="center">

![Decky Neural Rendering — DLSS 5 Neural Rendering on AMD RDNA 4](assets/social-preview.png)

# Decky Neural Rendering

Run, manage, and live-tune **DLSS 5 Neural Rendering** ([DLSSNR-AMD](https://gitlab.com/mochizuki0323/DLSSNR-AMD)) on **AMD Radeon RX 9000 (RX 9070 / RX 9070 XT)** directly from Steam Gaming Mode on **Bazzite, SteamOS, CachyOS, and ChimeraOS**.

[![Latest Release](https://img.shields.io/github/v/release/5vi5t/decky-neural-rendering?style=flat-square)](https://github.com/5vi5t/decky-neural-rendering/releases/latest)
[![Downloads](https://img.shields.io/github/downloads/5vi5t/decky-neural-rendering/total?style=flat-square)](https://github.com/5vi5t/decky-neural-rendering/releases)
[![Build](https://img.shields.io/github/actions/workflow/status/5vi5t/decky-neural-rendering/build.yml?branch=main&style=flat-square)](https://github.com/5vi5t/decky-neural-rendering/actions)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue?style=flat-square)](LICENSE)
![GPU: AMD RDNA 4](https://img.shields.io/badge/GPU-AMD%20RDNA%204%20only-red?style=flat-square)

[**Install URL**](#-installation--quick-start) · [**Live Showcase**](#-showcase-amd-radeon-rx-9070-xt) · [**Tested Games & Presets**](COMPATIBLE_GAMES.md) · [**Discussions**](https://github.com/5vi5t/decky-neural-rendering/discussions)

</div>

> [!CAUTION]
> **AMD RDNA 4 only (Radeon RX 9000).**
> **Steam Machine (RDNA 3) and Steam Deck (RDNA 2) are not supported.**
> Experimental · Linux / Proton only. **Never use in online games or with anti-cheat.** Back up your saves first.

---

## Showcase (AMD Radeon RX 9070 XT)

Captured directly in SteamOS Gaming Mode on **AMD Radeon RX 9070 XT (Mesa 26.2, DLSSNR-AMD `0.1.2-alpha-hotfix`, `CC_SILVER_AARDWOLD` Photoreal Natural)** at locked **60 FPS** (`~6.8–7.0 ms` neural pass at 1080p):

<div align="center">

![Live NR off vs NR on split sweep in Red Dead Redemption 2 on RX 9070 XT](assets/rdr2-demo.gif)

*Real-time `NR off | NR on` split-line sweep in **Red Dead Redemption 2** (`OptiScaler` DX12, `CC_SILVER_AARDWOLD` Photoreal Natural, ~6.3 ms on RX 9070 XT).*

</div>

| Live Decky QAM over Spider-Man Remastered | Red Dead Redemption 2 (`NR off \| NR on`) |
| :---: | :---: |
| ![Decky Neural Rendering QAM live diagnostics](assets/qam-live.jpg) | ![Red Dead Redemption 2 photorealism split](assets/rdr2-split.jpg) |
| **Mafia: Definitive Edition — Cutscene (`ReShade + VORT · DX11`)** | **Mafia: Definitive Edition — Street (`ReShade + VORT · 6.46 ms`)** |
| ![Mafia Definitive Edition cutscene face split](assets/mafia-cutscene-split.jpg) | ![Mafia Definitive Edition street split](assets/mafia-street-split.jpg) |
| **Spider-Man Remastered (`NR off \| NR on`)** | **The Witcher 3 DX12 (`Photoreal Natural · NRHookPoint = 0`)** |
| ![Spider-Man Remastered photorealism split](assets/spiderman-split.jpg) | ![The Witcher 3 DX12 daytime photorealism](assets/witcher3-split.jpg) |

See [COMPATIBLE_GAMES.md](COMPATIBLE_GAMES.md) for the exact photorealism profiles and measured frame times.

---

## Why Use This Plugin?

- **Install once, connect games offline:** prepares verified `x86`/`x64` ReShade and `x64` OptiScaler templates globally; connecting individual games uses local files only.
- **Crash-safe & reversible per game:** journaled file transactions with `fsync`, SHA-256 checks, and automatic backup/restore of original game files (supports exFAT/FAT32 and external drives).
- **Live profile tuning & A/B presets:** adjust model, resolution scale, intensity, local tone/detail, and skin detection directly from the Quick Access Menu with instant INI hot-reload, named A/B snapshots, and Undo.
- **Steam & Non-Steam games:** auto-detects Unreal Engine `*-Win64-Shipping.exe` and main AAA binaries (filtering crash reporters and launcher stubs), supports non-Steam shortcuts, and safely merges with your existing Steam launch options.
- **Live runtime diagnostics:** monitors the running Proton process, loaded proxy/add-on, active model, and switch confirmations from `dlssnr-amd.log`.
- **Zero root required & independent updates:** runs without elevated privileges (`flags: []`), checks signed catalog metadata, and updates engines/plugin releases directly in the menu.
- **Bilingual UI:** English and Russian (`EN` / `RU`) following the Steam client locale.

---

## Requirements

| Requirement | Details |
| :--- | :--- |
| **GPU** | AMD RDNA 4 (Radeon RX 9000 series, e.g. RX 9070 / RX 9070 XT) |
| **OS & Stack** | Linux Gaming Mode (Bazzite, SteamOS, CachyOS, ChimeraOS) with Mesa 26.2+ and Proton (e.g. GE-Proton 11-11 / Proton-CachyOS) |
| **Loader** | [Decky Loader](https://decky.xyz/) (Python 3.11+, `bash`, `coreutils`) |
| **Free Space** | At least **6 GiB** in Decky data dir + per-game copies & backups |

---

## Installation & Quick Start

### 1. Install the plugin

**Option A — 1-step URL install (recommended):**
1. In Gaming Mode, open **Decky Settings → Developer → Install Plugin from URL**.
2. Paste the permanent latest-release URL:
   ```text
   https://github.com/5vi5t/decky-neural-rendering/releases/latest/download/decky-neural-rendering.zip
   ```

**Option B — Manual ZIP:**
1. Download **`decky-neural-rendering-vX.Y.Z.zip`** from [GitHub Releases](https://github.com/5vi5t/decky-neural-rendering/releases/latest) *(do **not** use GitHub's "Source code" archive)*.
2. Install via **Decky Settings → Developer → Install Plugin from ZIP**.

> To update later, open the plugin → **Maintenance → Check GitHub for updates → Update plugin**.

### 2. Install the engine (one-time)
1. Open **Decky → Decky Neural Rendering → Install latest** *(or pick a version / local 310.9.16 DLL/ZIP under **Advanced · choose version**)*.
2. Wait for the verified GitLab packages and model `310.9.16` to finish preparing *(you can close the panel while it runs or press **Cancel installation**)*.

### 3. Connect a game
1. Close the game and remove any previous NR mods.
2. Select the title under **Steam & non-Steam games**, verify the recommended Windows EXE, and leave **Integration** on **Auto** *(recommended)*.
3. Press **Review files → Connect to game**.
4. Check the Steam launch options notice *(custom launch options are preserved; use **Preview custom Steam merge** to merge safely before `%command%`)*, then launch the game.

---

## OptiScaler vs ReShade

| Route | Best for | Motion vectors | In-game menu keys |
| :--- | :--- | :--- | :--- |
| **OptiScaler** *(x64)* | Games with built-in DLSS / FSR / XeSS *(enable in game settings)* | Game motion vectors | `Insert` (OptiScaler) · `End` (NR Control) |
| **ReShade** *(x86 / x64)* | DirectX 10–12 games without upscaler support | Estimated from frames (VORT) | `Home` → Add-ons |

> [!TIP]
> Map `End`, `Home`, or `F6` (in-game toggle) via **Steam Input** to open overlays or test A/B split view during gameplay.
> Standard launch line for `0.1.2-alpha-hotfix`: `WINEDLLOVERRIDES="dxgi=n,b" %command%`.
> See [COMPATIBLE_GAMES.md](COMPATIBLE_GAMES.md) for verified photorealism presets and tested games — or share your results in [Discussions](https://github.com/5vi5t/decky-neural-rendering/discussions).

---

## Non-Steam Games & Removing

- **Non-Steam shortcuts:** add the game to Steam, restart Steam once so `shortcuts.vdf` is flushed, then press **Refresh library**. For launchers/wrappers (Heroic, Lutris), use **Choose game EXE** and set the shown environment variables in the wrapper.
- **Changing EXE or host:** close the game, pick the new EXE or **Integration** under **Connection & files**, then press **Review files → Apply changes**. Your profile and original backups move automatically.
- **Disconnecting a game:** open **Connection & files → Remove from this game**. Backed-up originals and plugin-managed Steam launch options are restored; externally edited files and your saved profile are kept.
- **Before uninstalling the plugin:** disconnect all managed games first and keep `~/homebrew/data/decky-neural-rendering/` until originals are restored.

---

## Reference & Developer Info

<details>
<summary><strong>Profile controls & engine INI bindings</strong></summary>

Settings save automatically to the game's `dlssnr-amd.ini` (polled ~every second while playing). Use **Profile & comparison** for advanced sliders and named **A/B snapshots**.

| Control | INI binding | Notes |
| :--- | :--- | :--- |
| Neural rendering / Resolution | `[RenoDX] NeuralUplift`, `NRResolutionScale` | `0.35–1.00`; turning ON restores `[Inspect] ApplyModel` |
| Model / Model Quality | `[Network] Model`, `[CC_…_OPTIMIZED] Layers` | Adjustable quality on `0.1.1-alpha-hotfix`; fixed networks on `0.1.2+` |
| Style & Grading | `NRStyle`, `[Network] Style Grade`, `Style Grade Acceleration` | Standard / Natural / Cinematic |
| Intensity / Local Tone / Local Detail | `NRIntensity`, `NRLocalTone`, `NRLocalStructure` | Range `0–2` |
| Detect Skin / Match Local Detail / Skin Detail | `NRAutoMask`, `NRSkinIndependent`, `NRSkinStructure` | Linked mode uses `NRSkinStructure=-1` |
| Fixed Noise / Input History / Frame Blending | inverse `NRNoiseEveryFrame`, `NRPreHistory`, `NRPostHistory` | History requires motion vectors |
| 16-bit History | `[Network] History Precision` | `16` (ON) vs `32` (OFF) |

</details>

<details>
<summary><strong>Recovery, upgrades from 0.8.x / 0.9.x & catalog integrity</strong></summary>

- **Interrupted operations:** on restart, the transaction journal (`transaction.json`) rolls back uncommitted file changes or finishes cleanup. Never delete `.dnr-*` or `transaction.json` manually; use **Retry interrupted file recovery** in the panel.
- **Upgrading from 0.8.x / 0.9.x:** legacy `0.8.x` connections require reviewing listed originals in **Connection & files** before mutating files. `0.9.0` confirmed records automatically backfill INI baselines when the checksum matches.
- **External INI edits:** if the game or user modifies `dlssnr-amd.ini`, the plugin shows a field-by-field diff with **Use game INI** or **Apply saved profile**.
- **Catalog integrity:** remote updates to `engines.json` require a GitHub-verified signed commit by `5vi5t` with a matching `DNR-Catalog-SHA256: <sha256>` trailer; invalid or unreachable checks fall back to the bundled catalog.
- **Technical audit & architecture:** see [docs/AUDIT.md](docs/AUDIT.md).

</details>

<details>
<summary><strong>Build from source & verification tests</strong></summary>

Requires **Node 22.18+**, **pnpm 9**, and **Python 3.11+**:

```sh
pnpm install --frozen-lockfile
pnpm typecheck
pnpm build
pnpm package
pnpm test
```

For each stable `vX.Y.Z` release, publish `release/decky-neural-rendering-vX.Y.Z.zip`, `release/decky-neural-rendering.zip` (stable latest URL alias), and `release/update.json` from the same build run.

**Optional integration & Wine probes:**

- Real archive smoke test *(downloads upstream packages and model; never launches the supplied PE)*:
  ```sh
  TEST_UPDATE=1 python3 tests/live.py /absolute/path/to/any-x64-PE.exe OptiScaler
  ```
- Upstream C++ INI parser & live ON → OFF → ON Wine regression *(build against Linux `DLSSNR-AMD/linux/src` + Vulkan-Headers with `x86_64-w64-mingw32-g++-posix`)*:
  ```sh
  # INI parser probe (set READER_1 / READER_2 for tests/live.py)
  x86_64-w64-mingw32-g++-posix -std=c++17 -static -O1 -I"$headers" -I"$src/core" -I"$src/pe" -I"$src/ui" \
    tests/reader.cpp "$src/pe/nr_pe_config.cpp" -o reader.exe

  # Live frame toggle probe
  work=$(mktemp -d)
  python3 "$src/../package/make_ini.py" "$src/pe/nr_pe_config.cpp" "$work/templates"
  x86_64-w64-mingw32-g++-posix -std=c++17 -static -O1 -I"$headers" -I"$src/core" -I"$src/pe" -I"$src/ui" \
    tests/toggle.cpp "$src/pe/nr_pe_config.cpp" "$src/pe/nr_pe_log.cpp" -o "$work/toggle.exe"
  NR_TOGGLE_EXE="$work/toggle.exe" NR_TEMPLATES="$work/templates" pnpm test
  ```

</details>

---

## Credits & License

Independent project based on [bit-bot-bit's MIT Decky DLSSNR Manager](https://github.com/bit-bot-bit/decky-dlssnr-manager) *(not an update ZIP for that plugin)*. Powered by [DLSSNR-AMD](https://gitlab.com/mochizuki0323/DLSSNR-AMD), [OptiScaler](https://github.com/optiscaler/OptiScaler), and [ReShade](https://reshade.me/).

See [THIRD_PARTY.md](THIRD_PARTY.md) for full attribution and download sources. Licensed under the [MIT License](LICENSE).
