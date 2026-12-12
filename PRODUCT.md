# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

Delivered as a native Windows desktop app (one EXE, desktop shortcut), not a website. "web" is the closest schema value; Windows desktop conventions (title bar, DPI scaling, keyboard shortcuts, Segoe/Malgun Gothic rendering) apply.

## Stack

PySide6 (Qt) for the interface, replacing Tkinter (decided by the owner for this redesign). The Python audio core stays: `speaking_recorder/core`, `tune` (ta_tune.dll from vocal-tune-engine), `endpoints.py` (Core Audio via ctypes), `booster.py` (VolumeBooster.ConsoleHost), `chrome.py`, `windows.py`. Built with PyInstaller through `build.bat`, which runs the test suite, installs to `%LOCALAPPDATA%\Programs\AudioTower` and refreshes the desktop shortcut.

## Users

One person: the owner, on their own Windows PC. They sing and game, and use the app daily to:
- put their autotuned voice into voice chat (Discord, League of Legends) through VB-CABLE,
- hear their own tuned voice in earphones on an audio interface (MiniFuse 1) or Bluetooth earphones (JBL Tour Pro 3),
- see and fix where every sound on the PC is going,
- record song covers over an MR playing in the browser, then mix and export them.

They are not selling it. "Commercial grade" means the finish and reliability of a paid product, for their own use.

## Product Purpose

A control tower for the PC's sound: one screen that shows, truthfully and live, every path a sound takes (mic → tuner → my earphones / virtual mic → the app that receives it; Chrome and other apps → Windows → devices) and lets each path be switched on or off where it is drawn. Around it: a per-app mixer with boost, a Game Bar recording helper, and a recording studio with real-time autotune.

Success: the owner never has to open Windows sound settings to understand or fix routing, and their voice reaches the other side at a clean level.

## Positioning

Not a mixer full of faders, and not a generic routing matrix: a live signal map built from what Windows itself reports (endpoint form factor, container, meters, sessions), with a native low-latency autotune engine on the voice path. It shows only what is true and says plainly what Windows cannot do.

## Operating Context

- Used beside a full-screen game or a browser playing an MR; glanced at, clicked briefly, then left running.
- Screens: 1920×1080 primary, 1600×900 secondary, 96 DPI.
- Dark rooms, late hours; often wearing headphones while singing.
- Real devices on hand: MiniFuse 1 Start (mic input and line out), JBL Tour Pro 3, Realtek speakers/SPDIF, LG ULTRAGEAR (HDMI), VB-CABLE.

## Capabilities and Constraints

- Views: 소리 지도 (home), 앱별 믹서, 녹화 소리 (Xbox Game Bar helper: which sounds a recording carries), 녹음실 (studio: tune versions VER1/VER2/VER3/SELF with ON → MAX → OFF, mix, beat key, takes, MR mix window with sync and export).
- Map rules (docs/architecture.md "소리 지도 규칙"): draw real paths only; every sounding output is an active node; edges switch their own connection; Windows always sends to exactly one default output and the app says so instead of pretending otherwise.
- Levels: dBFS readouts (3 s RMS), final input target about -20 dBFS.
- The app starts with every output off; nothing sends on its own.
- Windows only; VB-CABLE required for the virtual mic; Chrome sharing via process loopback (DLL v12+).
- Keyboard shortcuts already exist (Ctrl+R/S/P/O, Ctrl+T/Y/U/I, Ctrl+Shift+X) and must keep working.
- UI language: Korean only.

## Brand Commitments

- Name: **Audio Tower**. Icon: `assets/audio-tower.ico`.
- Voice: short, factual Korean; states what Windows can and cannot know; no hype.

## Evidence on Hand

Real device data from the owner's PC (endpoint properties, levels). No users, testimonials, pricing or press exist; none may be invented.

## Product Principles

1. Truth over reassurance: never draw a path, level or state the system did not report.
2. Switch it where you see it: every visible connection is directly controllable.
3. Quiet by default: nothing sends, records or changes Windows settings unless the owner asks.
4. Glanceable mid-game: state readable in one look, from across the desk.
5. The voice comes first: tuning and levels for the voice path get the clearest treatment.

## Accessibility & Inclusion

Colour must never be the only signal for on/off or warnings (pair with line style, labels or marks); text stays legible at 96 DPI on a 1600×900 screen.
