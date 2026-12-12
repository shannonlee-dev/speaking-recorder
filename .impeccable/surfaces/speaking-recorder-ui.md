---
version: 1
slug: "speaking-recorder-ui"
primary_target: "speaking_recorder/ui"
related_targets: []
---

# Audio Tower app shell (all four views)

Mode: operate. Audience: the owner alone (see PRODUCT.md). Job: see and switch where every sound goes, tune and send the voice, record and mix covers. Must keep: the map's topology rules (real paths only, every sounding output lit, every edge switches its own connection) and all keyboard shortcuts.

## Direction contract

THESIS: The PC's sound drawn as a night metro map. Every source runs its own line (voice, Chrome and other apps, virtual mic, final listen), devices are stations, the Windows default output is the transfer hub, and every segment can be put in or out of service where it is drawn. It refuses the category default: channel cards with vertical faders on near-black with one neon accent.

OWN-WORLD: Night map ground #16181c, raised panels #1e2126, hairlines #2a2d33, paper text #f4f4f0, quiet text #9aa0a8. Line colours as Seoul lines with fixed roles: voice green #3cb44a, Chrome/other apps blue #2f7de1, virtual mic orange #ef7c1c, final listen violet #a27bd8; clip/error red #e5484d. Tune is a station on the voice line: ON is voice green, MAX is its own tune-MAX magenta #e6186c (never violet). Stations are paper rings on the ground, transfer hubs double rings; a suspended segment is the line greyed with a dashed centre and the words "운행 중지". Pill controls (radius = half height), round line badges with a letter (V, C, M, L), Pretendard with tabular figures, two type sizes on the map.

STORY: The owner glances mid-game and reads which lines run and at what level, clicks a segment to suspend or resume that service, clicks a hub branch to move Windows' default, and goes back to the game; in the studio they pick a tune line, record, and mix takes.

FIRST VIEWPORT: 60px top bar: wordmark left, pill tabs 소리 지도 / 앱별 믹서 / 녹화 소리 / 녹음실, then 최종 입력 듣기 and 송출·듣기 중지 at the right. The map fills the left (about 1120×720 at 1440×900): voice line from 마이크 through 오토튠 (transfer) to the voice's device; Chrome line from Chrome through the Windows hub to devices; virtual mic line to 가상 마이크 and 입력을 연 앱. Right 320px: line legend, then stations (Windows devices) with level and volume. Bottom 120px dock: mic select, gain, and destination pills. Primary action: the destination pills and the map segments themselves.

FORM: Seoul metro line map (my top-ranked grounded candidate, kicker IMPECCABLE’S PICK), seed:39211d50262c6336. Signature move: service health drawn as metro lines with 45° bends; resuming a segment draws the line in along its path (200 ms), suspending greys it to a dashed centre.

FINISH: unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, DESIGN.md, and every shipping raster carrying its provenance

## Unresolved
- Studio (녹음실) composition beyond the shell: tune lines as metro line badges; the record ring stays.
