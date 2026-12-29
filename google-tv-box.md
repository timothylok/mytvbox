# Google TV box (`Google_TV`) - hardware spec

Queried over adb on 2026-11-20 (`getprop`, `/proc/cpuinfo`, `/proc/meminfo`, `df`, `dumpsys SurfaceFlinger`).
Address: `GOOGLE_BOX_ADDR` in `.env` (adb, `ip:port`; DHCP since the network change of 2026-12-29), serial `1e5517831b69e12c`, MAC on the current network `88:00:33:77:df:66`. Find it with `adb mdns services` (name `adb-1e5517831b69e12c`) or `tools/scripts/boxscan.py`, then put it in `.env`; reserve it in the router to keep it.

Old network (2026-12-26 to 2026-12-29), kept for how a static address is set: the box had a static IP. Wi-Fi MAC `88:00:33:77:ff:2a`, serial `1e5517831b69e12c`. Static settings on the box: gateway 192.168.3.1, prefix 24, DNS 8.8.8.8 / 8.8.4.4 (Settings > Network > the Wi-Fi > IP settings > Static). `adb` cannot set a static IP; it was done through the box UI with `input` keys. Trap: the IP/gateway fields are PREFILLED with the examples (192.168.1.128, 192.168.1.1), so typed text lands in front of them - select all (`input keycombination KEYCODE_CTRL_LEFT KEYCODE_A`), delete, then type; the soft keyboard's next key is at (1775,1027), Enter types a letter. If the router's DHCP pool covers .185, also reserve it by MAC. `tools/scripts/boxscan.py` finds the box if it ever moves (wireless debugging; IP and port change, find them with `adb mdns services`, name `adb-1e5517831b69e12c`).

| Item | Value |
|---|---|
| Model | Google_TV (manufacturer Google) |
| Android | **Settings shows "Android TV OS 16", but the framework is Android 14 (API 34).** A Rockchip RK3518 `userdebug` dev build (2026-09-19) whose vendor set `ro.build.version.release`=16 and a `…Google_TV:16/…` fingerprint; `ro.build.version.sdk`=34, `ro.board.first_api_level`=34, `release_or_preview_display`=14, every partition says release 14 / sdk 34 with Pixel-5 (redfin) fingerprints, `ro.build.description` "rk3518_box_32-userdebug 14 UTT2.241219.001". Apps see `Build.VERSION.SDK_INT` = 34, so Android 15/16 behaviour changes are NOT exercised on this box (checked 2026-12-26) |
| SoC | Rockchip **RK3528** (`ro.board.platform=rk3528`) |
| CPU | 4x ARM **Cortex-A53** (CPU part 0xd03, ARMv7 rev 4), max 1.416 GHz, NEON/VFPv4, AES/SHA/CRC32 |
| Userland | **32-bit only**: ABIs `armeabi-v7a`, `armeabi` (no arm64) |
| GPU | Mali-450 MP, **OpenGL ES 2.0 only**, no Vulkan |
| NPU | none exposed |
| RAM | reports 8 GB (`MemTotal` 8,190,816 kB) but this looks too high for the RK3528 (believed max 4 GB DDR). Treat as unverified. Only about 1.1 GB was available with the app running |
| Internal storage | eMMC `mmcblk0p14`, **3.7 GB** (1.0 GB used, 2.6 GB free). Songs live on the SD card `85F8-1509` |

## Local LLM suitability

CPU-only inference on slow 32-bit A53 cores, so it is a toy for LLMs.

- Most Android LLM apps (MLC, MediaPipe, Ollama-style) need arm64 and will not install.
- llama.cpp can be built for 32-bit ARM but is slow there.
- Realistic models: 0.5B to 1.5B parameters at Q4 (Qwen2.5-0.5B/1.5B, Gemma-3 1B, SmolLM2 360M/1.7B), 0.4 to 1 GB of weights. Expect roughly 1 to 4 tokens/s at best for 0.5B, under 1 token/s for larger.
- Keep model files on the SD card, not the 3.7 GB internal storage.
- For real use, run the model on the PC and call it over the LAN. Inference speed was **not measured** on the box.

See also: `HANDOFF.md`, and CLAUDE.md rule 5 (API 29 to 36 supported; tested on API 29 and API 34).
