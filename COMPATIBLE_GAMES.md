# Community Game Compatibility & Presets

> [!NOTE]
> This tracker documents **offline single-player Proton games** verified with **Decky Neural Rendering** on **AMD RDNA 4 (Radeon RX 9000 series)** under Linux / Bazzite / SteamOS.
> **Never use DLSSNR-AMD, OptiScaler, or ReShade in online games or with anti-cheat.**

## How to contribute a tested game

Tested a game on your RX 9000 setup? Help build this list:
- Open a [Game Compatibility Report](https://github.com/5vi5t/decky-neural-rendering/issues/new?template=game_compatibility.yml), **or**
- Post your screenshots, A/B preset values, and notes in [GitHub Discussions](https://github.com/5vi5t/decky-neural-rendering/discussions).

---

## Route Selection Cheat Sheet

| Game type | Recommended route | Why |
| :--- | :--- | :--- |
| Modern **x64 DX12 / DX11** with built-in DLSS, FSR, or XeSS | **OptiScaler** *(Auto picks this automatically)* | Uses native game motion vectors for better temporal stability and cleaner detail. |
| **DX10–DX12** games without an upscaler, or **32-bit (x86)** titles | **ReShade** | Uses frame-estimated motion vectors (VORT) via ReShade add-on. |
| **Unreal Engine** games (`Binaries/Win64/*-Win64-Shipping.exe`) | **Auto** *(plugin detects Shipping EXE automatically)* | Ensures proxy DLLs sit next to the actual game binary instead of the root launcher stub. |

---

## Community Tested Games

| Game | AppID | Route | Engine | GPU / Stack | Status | Notes & Suggested Starting Profile |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| *Be the first to submit a verified report!* | — | OptiScaler / ReShade | `0.1.2-alpha-hotfix` | RX 9000 · Mesa 26.2+ | — | Submit via [Game Compatibility Report](https://github.com/5vi5t/decky-neural-rendering/issues/new?template=game_compatibility.yml) |

---

## Starter Preset Ideas (for A/B Snapshots)

You can save these directly under **Profile & comparison → A/B presets** in the Decky Quick Access Menu and switch live in-game:

| Preset name | Model | Scale | Style | Intensity | Local Tone / Detail | Best for |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Subtle Clarity** | `CC_SMALL_FP8_OPTIMIZED` | `1.00` | Natural | `0.60` | `0.80` / `0.90` | Clean lighting & micro-detail lift with minimal look change |
| **Cinematic Boost** | `CC_SILVER_AARDWOLD_OPTIMIZED` | `0.75` | Cinematic | `1.00` | `1.00` / `1.00` | Stronger neural relighting at 1440p / 4K with lower GPU cost |
| **Fast 4K Performance** | `CC_SMALL_FP8_OPTIMIZED` | `0.67` | Standard | `0.85` | `1.00` / `1.00` | Higher FPS target on 4K displays paired with in-game upscaler |
