---
name: Audio Tower
description: The PC's sound drawn as a night metro map; every path visible and switchable where it is drawn.
colors:
  night-ground: "#16181c"
  night-panel: "#1e2126"
  raised: "#262a30"
  hover: "#30353c"
  hairline: "#2a2d33"
  suspended-track: "#3a3f47"
  idle-ring: "#5b616b"
  paper: "#f4f4f0"
  quiet: "#9aa0a8"
  faint: "#6b7079"
  ink: "#101214"
  voice-green: "#3cb44a"
  chrome-blue: "#2f7de1"
  virtual-orange: "#ef7c1c"
  listen-violet: "#a27bd8"
  tune-max-magenta: "#e6186c"
  signal-red: "#e5484d"
  attention-amber: "#f2b33d"
typography:
  heading:
    fontFamily: "Pretendard, Malgun Gothic, sans-serif"
    fontSize: "20px"
    fontWeight: 700
  number:
    fontFamily: "Pretendard, Malgun Gothic, sans-serif"
    fontSize: "22px"
    fontWeight: 700
    fontFeature: "tnum"
  title:
    fontFamily: "Pretendard, Malgun Gothic, sans-serif"
    fontSize: "15px"
    fontWeight: 600
  map-station:
    fontFamily: "Pretendard, Malgun Gothic, sans-serif"
    fontSize: "14px"
    fontWeight: 600
  body:
    fontFamily: "Pretendard, Malgun Gothic, sans-serif"
    fontSize: "13px"
    fontWeight: 400
  label:
    fontFamily: "Pretendard, Malgun Gothic, sans-serif"
    fontSize: "13px"
    fontWeight: 600
  small:
    fontFamily: "Pretendard, Malgun Gothic, sans-serif"
    fontSize: "12px"
    fontWeight: 400
rounded:
  key: "6px"
  field: "8px"
  row: "10px"
  board: "14px"
  pill: "17px"
spacing:
  xs: "6px"
  sm: "8px"
  md: "16px"
  lg: "20px"
  xl: "24px"
  page: "28px"
components:
  pill:
    backgroundColor: "{colors.raised}"
    textColor: "{colors.paper}"
    rounded: "{rounded.pill}"
    padding: "0 16px"
    height: "34px"
  pill-hover:
    backgroundColor: "{colors.hover}"
  pill-on-voice:
    backgroundColor: "{colors.voice-green}"
    textColor: "{colors.ink}"
    rounded: "{rounded.pill}"
  pill-on-max:
    backgroundColor: "{colors.tune-max-magenta}"
    textColor: "{colors.ink}"
    rounded: "{rounded.pill}"
  pill-on-paper:
    backgroundColor: "{colors.paper}"
    textColor: "{colors.ink}"
    rounded: "{rounded.pill}"
  pill-picked-voice:
    backgroundColor: "{colors.raised}"
    textColor: "{colors.voice-green}"
    rounded: "{rounded.pill}"
  pill-danger:
    backgroundColor: "{colors.raised}"
    textColor: "{colors.signal-red}"
    rounded: "{rounded.pill}"
  pill-disabled:
    textColor: "{colors.faint}"
    rounded: "{rounded.pill}"
  tab:
    textColor: "{colors.quiet}"
    rounded: "{rounded.pill}"
    padding: "0 18px"
    height: "34px"
  tab-on:
    backgroundColor: "{colors.paper}"
    textColor: "{colors.ink}"
  combo:
    backgroundColor: "{colors.raised}"
    textColor: "{colors.paper}"
    rounded: "{rounded.pill}"
    padding: "0 36px 0 16px"
    height: "34px"
  line-badge:
    textColor: "{colors.ink}"
    typography: "{typography.label}"
    size: "22px"
  tune-line-pill:
    backgroundColor: "{colors.raised}"
    textColor: "{colors.paper}"
    height: "46px"
  board:
    backgroundColor: "{colors.night-panel}"
    rounded: "{rounded.board}"
  take-row:
    rounded: "{rounded.row}"
    height: "46px"
  top-bar:
    backgroundColor: "{colors.night-ground}"
    height: "60px"
    padding: "0 20px 0 24px"
  tooltip:
    backgroundColor: "{colors.paper}"
    textColor: "{colors.ink}"
    rounded: "{rounded.key}"
    padding: "5px 8px"
---

# Design System: Audio Tower

## Overview

**Creative North Star: "The Night Metro Map"**

Audio Tower draws the PC's sound as a metro map at night. Every source runs its own line in a fixed Seoul-line colour, devices are stations, the Windows default output is a transfer hub, and every segment can be put in or out of service by clicking it where it is drawn. The map is the primary control surface; the rest of the shell (pill tabs, the station column, the two-row dock, the studio) speaks the same vocabulary of lines, rings, badges and pills, so a colour means the same service on every screen.

The ground is a near-black night map (not pure black), panels lift one tonal step, and text is warm paper. Colour is spent only on running service: a running line is solid in its colour, a stopped one is greyed with a dashed centre and the words "운행 중지". Shape and words always travel with colour, because the owner glances at this beside a full-screen game in a dark room. The system refuses the category default of channel cards with vertical faders and one neon accent; levels are thin meters under station names and horizontal sliders tinted by line.

The source of truth is `speaking_recorder/qtui/theme.py` (palette, fonts, one app-wide Qt stylesheet); the map grammar lives in `metro.py` and is bound by `docs/architecture.md` "소리 지도 규칙".

**Key Characteristics:**
- Fixed line roles: voice green, Chrome and other apps blue, virtual mic orange, final listen violet.
- Running = solid colour with a direction chevron; suspended = grey track with dashed centre and "운행 중지"; detached = grey ring with a slash.
- One button shape: the pill (radius = half height), lit in its line colour with dark ink.
- Pretendard 400/500/600/700, tabular figures for every changing number.
- Flat: tonal layering only, no shadows.
- Korean UI strings, short and factual.

## Colors

A night ground with four fixed line colours plus a tune-MAX magenta, a red for recording and clipping, and an amber for "check this"; everything else is greys.

### Primary (the lines)
- **Voice Green** (#3cb44a): the voice line (Seoul line 2): mic to tuner to my device and to the virtual mic; tune ON; checked switches; slider focus ring; text selection; in-tune pitch.
- **Chrome Blue** (#2f7de1): Chrome and other apps, the Windows hub and its branches to devices; app-mixer sliders; the MR badge and MR track in the mix window.
- **Virtual Orange** (#ef7c1c): the virtual mic (VB-CABLE) line and the apps that opened it.
- **Listen Violet** (#a27bd8): final listen (CABLE Output back to my device) only; drawn only while it runs.
- **Tune-MAX Magenta** (#e6186c): the tune at MAX: the lit tune-line pill, the tune badge on the record ring, the pitch target and the pitch lane highlight.

### Secondary (signals)
- **Signal Red** (#e5484d): recording (the record ring), clipping meters above 0.9, errors, a muted virtual mic, the 녹음 중지 label, danger pills.
- **Attention Amber** (#f2b33d): needs attention but not an error: level-target guidance, off-key pitch, Game Bar "check" tags, boost warnings.

### Neutral
- **Night Ground** (#16181c): window, top bar, map canvas, Windows title bar (painted via DWM).
- **Night Panel** (#1e2126): station column, dock, boards, dialogs, menus, combo popups.
- **Raised** (#262a30) and **Hover** (#30353c): controls at rest and under the pointer.
- **Hairline** (#2a2d33): 1px dividers and board borders.
- **Suspended Track** (#3a3f47): stopped lines, slider grooves, meter tracks, switch-off knob track.
- **Idle Ring** (#5b616b): station rings with no service and the detached slash (3:1 on the ground).
- **Paper** (#f4f4f0): primary text, station rings in service, the selected tab, tooltips, primary dialog buttons.
- **Quiet** (#9aa0a8): secondary text and idle detail lines (7:1 on the ground).
- **Faint** (#6b7079): disabled text only (3.6:1).
- **Ink** (#101214): text and marks on every coloured fill, including direction chevrons inside lines.

### Named Rules
**The Fixed Line Rule.** A line colour names one service everywhere: map, badges, sliders, pills, meters, legend. Violet is final listen and nothing else; tune ON is voice green, tune MAX is magenta, never violet.

**The Ink On Colour Rule.** Every coloured fill carries dark ink (#101214), never white; white on these hues falls under 4.5:1.

**The Arriving Line Rule.** A device station in service is filled with the colour of the line that arrives at it: green for my voice, blue for other apps through Windows, paper when only the device meter shows sound the map does not trace.

## Typography

**Body Font:** Pretendard (bundled Regular, Medium, SemiBold, Bold OTF, OFL), falling back to Malgun Gothic. One family for everything; hinting off, pixel sizes, and the `tnum` feature on every number that changes (dBFS, percentages, clocks, take times).

### Hierarchy
- **Heading** (700, 20px): page titles on the 앱별 믹서 and 녹화 소리 views.
- **Number** (700, 22px, tabular): large readings.
- **Title** (600, 15px): the wordmark, panel titles (노선, Windows 장치, 음정, 테이크, 믹스), dialog titles, dock row names.
- **Map Station** (600, 14px; tabular for readings): station names and dBFS values on the map, scaled with the map zoom (0.85 to 1.45).
- **Body** (400, 13px): app base font.
- **Label** (600, 13px): pills, tabs, tune-line names, readouts beside sliders (tabular).
- **Small** (400, 12px): station details, segment words ("운행 중지", "공유 중"), hints, legend states.
- **Studio clock** (600, tabular, up to 64px scaled to the ring) and **pitch note** (700, 24px) are the two studio display sizes.

**The Two Sizes On The Map Rule.** The map uses exactly two sizes: 14px semibold for names and readings, 12px regular for everything else.

## Layout

Fixed desktop shell sized for 1920×1080 and 1600×900 at 96 DPI; studio and mix window scale with a factor.

- **Top bar:** 60px, ground colour, 1px hairline below; margins 24px left, 20px right, 6px between items. Wordmark "Audio Tower", pill tabs 소리 지도 / 앱별 믹서 / 녹화 소리 / 녹음실, then status text, 최종 입력 듣기 and 송출·듣기 중지 at the right.
- **Map page:** the map canvas fills the left (minimum 640×380; margins 28px left, 18px top); a 340px station column on the panel colour (padding 22/20/18/18) holds the 노선 legend derived from the map, then Windows 장치; a two-row dock (padding 28/14/20/14, hairline above) holds the 마이크 row (V badge, device combo, gain slider, destination pills) and the Chrome row (C badge, share state, slider, 공유 켜기).
- **Map geometry:** voice corridor on top, Windows hub row at 36%, Chrome at 62%, virtual mic at 90% of the map height; parallel tracks in one corridor sit 11px apart; lines bend only at 45° and 90° with 16 to 18px rounded bends.
- **Studio (녹음실):** three boards with 24px page margins and 16px gaps: routing and record ring with tune lines on the left, pitch tracks in the middle, takes timetable on the right.
- **Rhythm:** 6, 8, 16, 20, 24, 28px; boards pad 18 to 24px.

## Elevation & Depth

Flat. Depth comes from three tonal steps (ground #16181c, panel #1e2126, raised #262a30) and 1px hairlines; there are no shadows anywhere. On the map, each line is laid on a 14px casing in the ground colour so a later line cuts a visible gap where it crosses an earlier one; running service is painted over suspended service.

**The No Shadow Rule.** Nothing casts a shadow; separation is tone, hairline, or a casing gap.

## Shapes

- **Pills** (radius = half height): every button, tab, combo, tune line, status tag and small M/S toggle.
- **Boards** (14px radius, 1px hairline border) group content on the 앱별 믹서, 녹화 소리 and studio views; take rows 10px; keycaps and tooltips 6px; text fields 8px.
- **Rings:** stations are 7px rings with a 3px stroke; transfer stations are 10px double rings; multi-track stations are capsules spanning their tracks; line badges are filled circles with a letter (V, C, M, L; 1, 2, 3, S in the studio).
- **Lines:** 6px, flat caps, round joins.
- Icons are authored in-repo as SVG (`assets/icons/chevron.svg`, `knob-on.svg`, `knob-off.svg`, one 1.6px stroke weight) or painted in code (listener pictograms: speaker and headphones). The app icon is `assets/audio-tower.ico`, pre-existing.

## Components

### Pills
The one button shape. 34px high, 17px radius, 0 16px padding, 600 weight, raised fill, paper text.
- **Hover:** hover fill. **Pressed:** hover mixed 12% toward paper. **Focus (keyboard only):** 1px paper border; mouse clicks leave no ring.
- **On:** filled in its role colour (voice, chrome, virtual, listen, max, record, paper) with ink text; hovering an on pill adds a 1px paper border.
- **Picked:** a chosen but idle destination: 1px border and text in its line colour, raised fill (e.g. 내 출력 장치 when not sending).
- **Danger:** red text; on, red fill with ink.
- **Disabled:** transparent with a 1px hairline outline and faint text, so it still reads as a pill.
- **Flat:** transparent, quiet text, 10px padding; raised on hover.

### Navigation (tabs)
Pill tabs in the top bar: transparent with quiet text, raised on hover; the current tab is paper with ink.

### Combo (device select)
Pill shape (34px, 17px radius, right padding 36px for the authored chevron SVG). Long device names lose their middle, not their end ("Main Left/Right(2-…tart)"). Popup on the panel colour with 6px-radius rows.

### Sliders and switches
6px groove on suspended track, 18px paper handle; the filled part takes the line colour of its role (voice green gain, chrome blue app volume). Switches are 34×20 tracks, voice green when checked, with authored knob SVGs.

### Signature: the metro map
Stations and segments as described in the map rules below. Running segments show an ink chevron in the line pointing the way sound travels; suspended segments are grey with a dashed ground-coloured centre and "운행 중지" only where a running service breaks. A resumed segment draws itself in along its path in 200 ms with a cubic ease-out. Each station shows its name, a tabular reading, a detail line and a thin 3px meter (red above 0.9); output devices show a listener pictogram past the end of the line. Hover lightens a line and shows a tooltip naming the segment and what a click does.

### Line badges and legend
Filled circles in the line colour with an ink letter (22px in the legend and dock, 24 to 32px elsewhere). A suspended badge is a grey dashed ring with quiet text. The 노선 legend lists the lines the map draws with their running state.

### Studio: record ring and tune lines
The record station is a large double ring on the voice line: paper when ready, red while recording, with the tabular clock inside and "탭해서 녹음 / 탭해서 멈추기" below. The tune that feeds it rides on the voice line as a round badge at the ring's edge (green ON, magenta MAX). Tune lines (VER1, VER2, VER3, SELF) are 46px pills with a ring badge and an OFF / ON / MAX state; lit, they fill voice green (ON) or magenta (MAX) with ink.

### Takes timetable and mix window
Takes are grouped by date as 46px rows with tabular number, time and duration, MR and tune badges, and quiet pill actions (재생, 믹스) plus a remove mark. The mix window (믹스) shows voice and MR waveforms in their line colours on panel wells, round 30px M/S toggles, line-tinted volume sliders and a sync slider.

### Dialogs
Sheets on the panel colour (padding 28/24/28/22): a 36×4px rule in the tone's colour, a title, quiet body text, and right-aligned pills (primary = paper on).

### Status tags
12px semibold pill tags with three states that differ in shape as well as colour: in (paper fill, ink), out (quiet text, track outline), check (amber outline and text).

## Do's and Don'ts

### Do:
- **Do** keep line roles fixed: voice #3cb44a, Chrome and apps #2f7de1, virtual mic #ef7c1c, final listen #a27bd8, tune MAX #e6186c.
- **Do** fill an active station with the arriving line's colour; draw a waiting station hollow on a grey dashed "운행 중지" line; draw a detached station grey with a slash.
- **Do** put an ink direction chevron on running lines and cut a casing gap where lines cross.
- **Do** draw the final listen line only while it runs.
- **Do** use dark ink (#101214) on every coloured fill.
- **Do** use the pill (radius = half height) for every button, tab and select; outline idle destinations in their line colour.
- **Do** set every changing number in Pretendard with tabular figures.
- **Do** pair colour with line style, a word or a mark for every on/off or warning state.
- **Do** elide long device names in the middle.

### Don't:
- **Don't** use violet for anything but final listen; tune ON is green and tune MAX is magenta.
- **Don't** add shadows; separate with tone, hairlines and casing gaps.
- **Don't** draw a path, level or state the system did not report.
- **Don't** use channel cards with vertical faders or a single neon accent.
- **Don't** put white text on a line colour.
- **Don't** add small uppercase labels above titles; the studio identifies its tune with a badge on the voice line instead.
- **Don't** use Faint (#6b7079) for anything but disabled text.
- **Don't** bend lines at angles other than 45° and 90°.
