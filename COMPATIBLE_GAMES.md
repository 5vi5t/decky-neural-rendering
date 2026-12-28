# Community Game Compatibility & Photorealism Presets

> [!NOTE]
> This tracker documents **offline single-player Proton games** verified with **Decky Neural Rendering** on **AMD RDNA 4 (Radeon RX 9000 series)** under Linux / SteamOS / Bazzite.
> **Never use DLSSNR-AMD, OptiScaler, or ReShade in online games or with anti-cheat.**

## How to contribute a tested game

Tested a game on your RX 9000 setup? Help grow this list:
- Open a [Game Compatibility Report](https://github.com/5vi5t/decky-neural-rendering/issues/new?template=game_compatibility.yml), **or**
- Post your screenshots, A/B preset values, and notes in [GitHub Discussions](https://github.com/5vi5t/decky-neural-rendering/discussions).

---

## Verified Games (Tested on AMD Radeon RX 9070 XT)

All entries below were live-tested on **AMD Radeon RX 9070 XT (RADV GFX1201)**, **SteamOS 3.9.10**, **Mesa 26.2.0-devel**, **Proton-CachyOS Latest**, **DLSSNR-AMD `0.1.2-alpha-hotfix`**, at native **1920×1080** with live Diagnostics confirmed active.

| Game | AppID | Route & EXE | GPU Cost (1080p) | Status | Verified Notes & Recommended Profile |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **The Witcher 3: Wild Hunt — Remastered** | `292030` | **OptiScaler** (`bin/x64_dx12/witcher3.exe`) | `3.4 ms` Small · `6.8 ms` Silver Interleaved 3× | ✅ **Works great** (locked 60 FPS) | Enable **FSR 2 / DLSS** in DX12 settings for full-res motion vectors. Set **`NRHookPoint = 0`** in `dlssnr-amd.ini` so the minimap & HUD stay 100% untouched. Use `WINEDLLOVERRIDES="dxgi=n,b" %command% --launcher-skip` (remove `PROTON_USE_OPTISCALER=1` or external OptiScaler symlinks first). |
| **Marvel's Spider-Man Remastered** | `1817070` | **OptiScaler** (`Spider-Man.exe`) | `5.0 ms` Small · `7.0 ms` Silver Interleaved 3× | ✅ **Works great** (locked 60 FPS) | Full-resolution motion vectors (`VkFormat 83`), clean untouched HUD, works in HDR10. Requires v0.10.1+ for live Diagnostics disambiguation alongside PlayStation's `crs-handler.exe`. |
| **Red Dead Redemption 2** | `1174180` | **OptiScaler** (`RDR2.exe`) | `4.95 ms` Small · `6.34 ms` Silver Interleaved 3× | ✅ **Works great** (locked 60 FPS) | Set **DX12 + FSR 2 / DLSS** in `system.xml` / graphics settings, and keep **`NRHookPoint = 2`** (Present — `NRHookPoint = 0` skips evaluation in RDR2). Full-res motion vectors (`VkFormat 83`), rock-solid 60 FPS at Ultra 1080p. |
| **Mafia: Definitive Edition** | `1030840` | **ReShade** (`mafiadefinitiveedition.exe`, Auto) | `4.87 ms` Small · `6.17 ms` Silver 1-pass · `6.46 ms` Silver Clean Extrap 1.85 (`11.96 ms` 2-pass) | ✅ **Works great** (locked 60 FPS, ~70% GPU vs 44% native) | Older **DX11** game with no DLSS/FSR/XeSS — **Auto** skips `launcher.exe` and installs **ReShade + VORT** motion vectors (`VkFormat 83`) + game depth (`VkFormat 100`). For **zero ghosting & zero oversharpening** in motion, avoid `Interleaved` on VORT and use the **ReShade / VORT Clean Extrapolation** profile below (`NRFastMethod = 1`, `Fine = 0`, `NRPreHistory = 0`, `NRPostHistory = 0.25`, `NRLookDetail = 0.50`). Keep **`[HudFix] Mode = off`** (`captured` can hang DXVK on HUD transitions in DX11). |

### Verified Visual Captures (RX 9070 XT · Pure SDR)

| Mafia: Definitive Edition — Cutscene (`ReShade + VORT`, `6.46 ms`) | Mafia: Definitive Edition — Daytime Street (`NR off \| NR on`) | Mafia: Definitive Edition — Night Neon (`NR off \| NR on`) |
| :---: | :---: | :---: |
| ![Mafia Definitive Edition cutscene face split](assets/mafia-cutscene-split.jpg) | ![Mafia Definitive Edition daytime street split](assets/mafia-street-split.jpg) | ![Mafia Definitive Edition night neon split](assets/mafia-night-split.jpg) |

| Red Dead Redemption 2 (`NR off \| NR on`, `6.34 ms`) | Marvel's Spider-Man Remastered (`NR off \| NR on`, `7.0 ms`) | The Witcher 3 DX12 (`Photoreal Natural`, `NRHookPoint = 0`) |
| :---: | :---: | :---: |
| ![Red Dead Redemption 2 split](assets/rdr2-split.jpg) | ![Spider-Man Remastered split](assets/spiderman-split.jpg) | ![The Witcher 3 DX12 daytime](assets/witcher3-split.jpg) |

---

## Route Selection Cheat Sheet

| Game type | Recommended route | Why |
| :--- | :--- | :--- |
| Modern **x64 DX12 / DX11** with built-in DLSS, FSR, or XeSS | **OptiScaler** *(Auto picks this automatically)* | Uses native game motion vectors for better temporal stability, pre-HUD hooking (`NRHookPoint = 0`), and fast multi-pass (`Interleaved`). |
| **DX10–DX12** games without an upscaler, or **32-bit (x86)** titles | **ReShade** | Uses frame-estimated motion vectors (VORT) via ReShade add-on. |
| **Unreal Engine** games (`Binaries/Win64/*-Win64-Shipping.exe`) | **Auto** *(plugin detects Shipping EXE automatically)* | Ensures proxy DLLs sit next to the actual game binary instead of the root launcher stub. |

---

## Recommended Presets (for A/B Snapshots)

Save these directly under **Profile & comparison → A/B presets** in the Decky Quick Access Menu and flip live in-game:

| Preset name | Model | Scale | Style | Intensity | Local Tone / Detail | Skin Detail | 16-bit History | Best for |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Photoreal Natural (OptiScaler)** *(verified)* | `CC_SILVER_AARDWOLD` | `1.00` | Natural (`1`) | `1.25` | `1.15` / `1.00` | `0.80` *(Detect Skin ON)* | OFF (`32-bit`) | Modern DX12 games with native game motion vectors: rich GI bounce & material depth without plastic skin |
| **Photoreal Clean (ReShade / VORT)** *(verified)* | `CC_SILVER_AARDWOLD` | `1.00` | Cinematic (`2`) | `1.10` | `1.10` / `0.70` | `0.65` *(Detect Skin ON)* | OFF (`32-bit`) | Older DX11 games on ReShade + VORT (e.g. Mafia DE): clean cinema lighting & skin with zero VORT ghosting and zero oversharpening |
| **Fast 60fps Small** *(verified)* | `CC_SMALL_FP8_OPTIMIZED` | `1.00` | Natural (`1`) | `1.10` | `1.05` / `0.95` | Match Local | ON (`16-bit`) | Lowest GPU cost (`3.4–5.0 ms` at 1080p) with crisp subtle lighting & detail uplift |
| **Fast 4K Performance** | `CC_SMALL_FP8_OPTIMIZED` | `0.67` | Standard (`0`) | `0.85` | `1.00` / `1.00` | Match Local | ON (`16-bit`) | Higher FPS headroom on 4K displays paired with in-game upscaler |

> [!TIP]
> **Pro photorealism tuning — OptiScaler route (`0.1.2-alpha-hotfix`):** when the game provides native motion vectors, enable **Interleaved 3-pass** + halo suppression in `dlssnr-amd.ini` under `[RenoDX]` (`~6.3–7.0 ms` on RX 9070 XT at 1080p):
> ```ini
> NRHookPoint = 0
> NRPassesMode = fast
> NRFastMethod = 0
> NRFastInterleavedPasses = 3
> NRLookMode = 1
> NRLookStrength = 1.10
> NRLookHalo = 0.45
> ```
>
> **Pro photorealism tuning — ReShade + VORT route (zero ghosting & zero oversharpening, verified in Mafia: Definitive Edition, `~6.4 ms` at 1080p):** because VORT estimates optical flow from frames rather than reading engine motion vectors, `Interleaved` multi-pass and strong temporal history can cause trails behind moving cars/wires. Switch to motion-vector-independent **Extrapolation** with fine-detail suppression and low history in `dlssnr-amd.ini`:
> ```ini
> [Network]
> Model = CC_SILVER_AARDWOLD
> Style Grade = 1
> History Precision = 32
>
> [RenoDX]
> NRStyle = 2
> NRIntensity = 1.10
> NRLocalTone = 1.10
> NRLocalStructure = 0.70
> NRAutoMask = 1
> NRSkinIndependent = 1
> NRSkinStructure = 0.65
> NRPassesMode = fast
> NRFastMethod = 1
> NRFastExtrapolationPasses = 1.85
> NRFastExtrapolationHaloLimit = 1
> NRFastExtrapolationFine = 0.00
> NRPreHistory = 0
> NRPostHistory = 0.25
> NRDetailStability = 1
> NRLookMode = 1
> NRLookStrength = 1.00
> NRLookTone = 1.15
> NRLookDetail = 0.50
> NRLookHalo = 0.70
>
> [HudFix]
> Mode = off
> ```
