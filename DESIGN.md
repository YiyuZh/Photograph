---
name: 智摄 (Zhishe)
description: A contact sheet on a lightbox. Frames are the evidence; a red grease pencil marks what matters now.
colors:
  ground: "#fbfcfe"
  paper: "#ffffff"
  ink: "#111316"
  ink-2: "#3a4048"
  ink-3: "#5b626b"
  line: "#dde2e8"
  line-strong: "#c3cad3"
  hover-wash: "#f0f3f7"
  chip-fill: "#e8ebef"
  film: "#121314"
  film-2: "#1d1f23"
  film-text: "#c5c9cf"
  amber: "#e8a33d"
  amber-wash: "#fbf0dc"
  red: "#d7261e"
  red-ink: "#b51f18"
  red-wash: "#fcebea"
  ok: "#26734a"
  ok-wash: "#e6f3eb"
  warn: "#8a5300"
  warn-wash: "#fbf1df"
  cool: "#3a6ea5"
  tint-g: "#3d8a5a"
  tint-m: "#a8477f"
typography:
  headline:
    fontFamily: "PingFang SC, Microsoft YaHei UI, Microsoft YaHei, Noto Sans SC, Source Han Sans SC, system-ui, sans-serif"
    fontSize: "24px"
    fontWeight: 650
    lineHeight: 1.3
    letterSpacing: "-0.01em"
  title:
    fontFamily: "PingFang SC, Microsoft YaHei UI, Microsoft YaHei, Noto Sans SC, Source Han Sans SC, system-ui, sans-serif"
    fontSize: "18px"
    fontWeight: 650
    lineHeight: 1.3
  body:
    fontFamily: "PingFang SC, Microsoft YaHei UI, Microsoft YaHei, Noto Sans SC, Source Han Sans SC, system-ui, sans-serif"
    fontSize: "15px"
    fontWeight: 400
    lineHeight: 1.65
  label:
    fontFamily: "PingFang SC, Microsoft YaHei UI, Microsoft YaHei, Noto Sans SC, Source Han Sans SC, system-ui, sans-serif"
    fontSize: "13.5px"
    fontWeight: 600
    lineHeight: 1.5
  meta:
    fontFamily: "PingFang SC, Microsoft YaHei UI, Microsoft YaHei, Noto Sans SC, Source Han Sans SC, system-ui, sans-serif"
    fontSize: "13px"
    fontWeight: 400
    lineHeight: 1.5
  edge-code:
    fontFamily: "ui-monospace, Cascadia Mono, SF Mono, JetBrains Mono, Consolas, Microsoft YaHei UI, monospace"
    fontSize: "10.5px"
    fontWeight: 600
    lineHeight: "14px"
    letterSpacing: "0.06em"
    fontFeature: "tnum"
  mono:
    fontFamily: "ui-monospace, Cascadia Mono, SF Mono, JetBrains Mono, Consolas, Microsoft YaHei UI, monospace"
    fontSize: "13px"
    fontWeight: 400
    lineHeight: 1.6
    fontFeature: "tnum"
rounded:
  hairline: "2px"
  sm: "3px"
  md: "6px"
  lg: "8px"
  pill: "12px"
spacing:
  xs: "6px"
  sm: "10px"
  md: "14px"
  lg: "18px"
  xl: "24px"
  section: "34px"
components:
  button-primary:
    backgroundColor: "{colors.ink}"
    textColor: "{colors.paper}"
    rounded: "{rounded.md}"
    padding: "0 14px"
    height: "36px"
  button-primary-hover:
    backgroundColor: "#000000"
  button-default:
    backgroundColor: "{colors.paper}"
    textColor: "{colors.ink}"
    rounded: "{rounded.md}"
    padding: "0 14px"
    height: "36px"
  button-quiet:
    backgroundColor: "transparent"
    textColor: "{colors.ink-2}"
    rounded: "{rounded.md}"
    padding: "0 14px"
    height: "36px"
  button-danger:
    backgroundColor: "{colors.paper}"
    textColor: "{colors.red-ink}"
    rounded: "{rounded.md}"
    padding: "0 14px"
    height: "36px"
  button-danger-hover:
    backgroundColor: "{colors.red-wash}"
  button-film:
    backgroundColor: "{colors.paper}"
    textColor: "{colors.ink}"
    rounded: "{rounded.md}"
    padding: "0 10px"
    height: "30px"
  chip:
    backgroundColor: "{colors.chip-fill}"
    textColor: "{colors.ink-2}"
    rounded: "{rounded.pill}"
    padding: "0 9px"
    height: "24px"
  chip-active:
    backgroundColor: "{colors.ink}"
    textColor: "{colors.paper}"
  input:
    backgroundColor: "{colors.paper}"
    textColor: "{colors.ink}"
    rounded: "{rounded.md}"
    padding: "8px 11px"
    height: "38px"
  topbar:
    backgroundColor: "{colors.film}"
    textColor: "{colors.film-text}"
    height: "54px"
  frame:
    backgroundColor: "{colors.film}"
    textColor: "{colors.amber}"
    typography: "{typography.edge-code}"
    rounded: "{rounded.hairline}"
    padding: "5px 5px 20px"
  notice:
    backgroundColor: "{colors.ok-wash}"
    textColor: "#1b4d33"
    rounded: "{rounded.md}"
    padding: "10px 14px"
  notice-error:
    backgroundColor: "{colors.red-wash}"
    textColor: "#7d1712"
---

# Design System: 智摄 (Zhishe)

## Overview

**Creative North Star: "The Lightbox Contact Sheet"**

The app is a photographer's lightbox. The page is the lit glass: a cool, near-white ground that is the brightest surface on screen. On it sit film-black things: the top bar and the rebate around each frame, where shot numbers and timecodes print in edge-code amber. Above everything, a red grease pencil marks what matters now. It circles the current step and the frames being sent, crosses out must-fix items, underlines the active nav item, and ticks the version in use. Everything else is plain system sans in ink black, organised by hairlines rather than boxes.

Density is that of a working tool used half-screen beside a chat window: 15px body, 36px controls, hairline-separated sections, and a contact grid that reflows from five frames a row to two. Pictures lead and numbers support. The stepper and the primary action always sit above the grid.

The system rejects two things outright: the dark pro-video-tool dashboard, and grey-card SaaS where every section floats on a shadowed white tile.

**Key Characteristics:**
- Lightbox ground (#fbfcfe) is the brightest surface; sections are unboxed and separated by 1px hairlines.
- Film black is the material for chrome (top bar) and frames (rebates, thumbnails), not for page backgrounds.
- Amber is the colour of printed edge codes on film.
- Red appears as hand-drawn SVG strokes, never as a fill, badge or text colour for emphasis.
- Solid ink-black buttons and system sans, with mono for codes and numbers.
- Every mark and icon is authored SVG; no rasters ship.

## Colors

A cool-neutral lightbox palette with two film materials (black, amber) and one pencil (red), plus quiet functional tints.

### Primary
- **Ink Black** (ink): primary buttons, active chips, headings, focus outline, meter fills and checkbox accent. It is the colour for things the user acts on.
- **Film Black** (film): the top bar, frame rebates, list thumbnails and the brand mark. **Film Shadow** (film-2) is the quiet hover fill inside the top bar. **Film Text** (film-text) is the resting nav text on film.

### Secondary
- **Edge-Code Amber** (amber): monospace shot numbers and timecodes printed on frame rebates, and the sprocket holes in the brand mark. Off film it appears only as the focus halo (amber at 30-35% alpha), the dot for in-progress task states (package and prompt), the warm-balance meter fill, and the **Amber Wash** (amber-wash) behind the one-time API token reveal.

### Tertiary
- **Grease-Pencil Red** (red): the stroke colour of the four hand-drawn marks (circle, cross, underline, tick), the text caret, and the underline colour of a hovered link. **Red Ink** (red-ink) and **Red Wash** (red-wash) are the functional pair for destructive buttons and error notices.

### Neutral
- **Lightbox** (ground): page background, the brightest surface.
- **Paper** (paper): button, input, prompt-body and code-block fill; it sits on the lightbox as a sheet, not a card.
- **Ink 2 / Ink 3** (ink-2, ink-3): secondary text and meta text. Ink 3 is the lightest text tone; nothing readable goes lighter.
- **Hairline / Strong Hairline** (line, line-strong): row dividers and section tops. Strong opens a section; regular separates items inside it.
- **Hover Wash** (hover-wash): row and stepper hover. **Chip Fill** (chip-fill): tag chips.
- **Functional tints:** ok and ok-wash for success notices, the done state of the copy button and the result status dot; warn and warn-wash for warning notices; cool, tint-g and tint-m are measurement encodings for the white-balance and tint meters only.

### Named Rules
**The Grease Pencil Rule.** Red is a stroke drawn by hand, from the four mark SVGs. Each mark has one job: circle the current step or the chosen frames, cross a must-fix item, underline the active nav item, tick the current version. Red never fills a badge, a heading or a button background.

**The Edge Code Rule.** Amber text exists only as mono edge codes on film black. Any other amber is a non-text signal (focus halo, in-progress dot, warm meter, token wash) and never carries copy.

**The Brightest Surface Rule.** Nothing on the page is lighter than the lightbox except paper-white controls and reading blocks. No grey page behind white cards.

## Typography

**Display Font:** none (system sans throughout)
**Body Font:** PingFang SC / Microsoft YaHei UI (with Noto Sans SC, Source Han Sans SC, system-ui)
**Label/Mono Font:** ui-monospace / Cascadia Mono / SF Mono / Consolas

**Character:** Plain system CJK sans at working weights, the voice of a lab notebook rather than a brand. Mono belongs to the film: edge codes, versions, step numbers, file names, tokens.

### Hierarchy
- **Headline** (650, 24px, 1.3, -0.01em): page and task titles (task header runs at 25px). Balanced wrapping.
- **Title** (650, 18px, 1.3): section heads (镜头, 进行中, report sections). h3 drops to 15px at the same weight.
- **Body** (400, 15px, 1.65): all running text; reading blocks (report prose, task description) cap at 75ch.
- **Label** (600, 13.5px): form labels and step meta. Buttons use 550 weight at 14px (13px small, 15px large).
- **Meta** (400, 12.5-13px): timestamps, captions under frames, table headers, row meta, in ink-3.
- **Edge code** (mono 600, 10.5px/14px, 0.06em, tabular): shot number and timecode on the frame rebate, amber.

### Named Rules
**The Tabular Numbers Rule.** Every number a user compares (counts, timecodes, meter values, versions, tables) uses tabular figures; codes and versions also go mono.

**The Plain Voice Rule.** UI copy is Chinese, short, and states only what the user needs to act. No defensive warnings, no small-print hints under fields or beside headings, no explanations of what the system will do on its own.

## Layout

A single centred column, max 1180px, with 24px gutters (16px under 720px); forms and reading pages narrow to 760px. The page pads 28px top and 72px bottom. Sections stack 24px apart. A section title sits 34px above its content (6px when first) with a 14px gap below. A section that needs a boundary opens with a 1px strong hairline and 18px of padding; there is no enclosing box.

Task pages always run in the same order: task header (title, type chip, tags, updated time), the four-step stepper as a single hairline-ruled row of four, the step's primary action row, then the content (contact grid, prompt body, report).

The contact grid is `auto-fill, minmax(176px, 1fr)` (128px for portrait footage), with 22px row and 18px column gaps. At 480px and below it becomes two columns (three for portrait) with tighter 18px by 14px gaps, preserving three-plus columns at half-screen desktop widths. Lists are hairline rows: a 74px film thumbnail, a main column and a right-aligned side action. Under 720px the thumbnail shrinks to 58px and the side action wraps below.

Breakpoints: at 860px the two-column splits (prompt plus sidebar, measurement grid) collapse to one column. At 720px the top bar goes static and wraps its nav into a scrollable second row. The stepper stays one row of four but drops its step numbers and sub-lines. The how-to strip, the two-up form grids and the fix definition lists all stack. At 480px the contact grid switches to two columns (three for portrait) with 18px by 14px gaps.

## Elevation & Depth

The system is flat. Sections, rows, notices and empty states carry no shadow; depth comes from material (film black against the lit ground) and from hairlines. The one physical object is the film frame. It sits on the lightbox with a contact shadow and lifts 2px when it is a link and is hovered.

### Shadow Vocabulary
- **Frame contact** (`box-shadow: 0 1px 2px rgb(0 0 0 / 0.2)`): resting frame on the lightbox.
- **Frame lift** (`box-shadow: 0 8px 18px -10px rgb(0 0 0 / 0.45)` with `translateY(-2px)`): hovered, linked frame.
- **Amber focus halo** (`box-shadow: 0 0 0 5px rgb(232 163 61 / 0.35)` outside a 2px ink outline; inputs use `0 0 0 4px` at 0.3): keyboard focus. It is a focus ring, not elevation.

### Named Rules
**The Only Object Rule.** Only film frames cast shadows. Any other element that looks like it needs one gets a hairline instead.

## Shapes

Corners are small and practical. Controls, notices, inputs and reading blocks are rounded at 6px. Film frames and thumbnails are near-square (2px outer, 1px on the image), like cut negatives. Chips are full pills (12px on 24px height). The dropzone and the empty state use dashed hairlines (1.5px and 1px), the one place a dashed line means "put something here". Meter tracks are 8px capsules. Hand-drawn marks are the only irregular geometry. They are SVGs stretched to their host with `non-scaling-stroke`, so the pencil weight stays constant at any size.

## Components

### Buttons
Solid and quiet, one strong colour.
- **Shape:** gently rounded (6px), 36px tall (30px small, 42px large), 14px type at weight 550, icon plus label with a 7px gap.
- **Primary:** ink-black fill with white text; hover deepens to pure black. Use one per action row for the step's main action (查看 Prompt, 复制正文, 回填).
- **Default:** paper fill, strong-hairline border, ink text; hover turns the border ink.
- **Quiet:** transparent; hover fills with a light grey wash. Use for cancel, clear and edit.
- **Danger:** red-ink text on a pale red border; hover adds the red wash.
- **Film (top bar):** 新建任务 is white on film black; hover goes to light grey. The logout button is quiet on film and fills with film-2 on hover.
- **States:** press nudges down 1px; disabled drops to 45% opacity; busy drops to 70% with a progress cursor. After a copy, the button turns ok-green and reads 已复制 for 1.6s.

### Chips
- **Style:** 24px pills, 12.5px text, chip-fill background, ink-2 text. A type chip (task type) is outlined with a strong hairline on a transparent fill. A source chip is bare text.
- **State:** the active filter chip inverts to an ink fill with white text. Linked chips darken slightly on hover.

### Inputs / Fields
- **Style:** paper fill, strong-hairline border, 6px radius, 38px minimum height, 8px by 11px padding. Labels sit above at 13.5px/600 in ink-2, with a 6px gap. Selects carry an inline SVG chevron.
- **Focus:** the border turns ink and a 4px amber halo appears; hover darkens the border slightly.
- **Code fields:** textareas for templates and pasted answers switch to mono at 13.5px.

### Navigation
- **Top bar:** a film-black bar 54px tall, with the brand mark and 智摄 at 17px/650. Nav links are 14.5px in film-text and turn white on hover. The current page is white with a hand-drawn red underline. Actions sit right-aligned. The bar is sticky on desktop and static under 720px, where the nav becomes a horizontally scrollable second row.
- **Stepper:** four equal cells between strong hairlines, each holding a mono step number, a label and a meta line. Completed steps carry an ink check icon, and the current step's label is circled in red.

### Film Frame (signature)
A keyframe on a film-black rebate: 5px padding with a 20px bottom band. The band carries the amber edge code: two-digit shot number on the left (with `-1` / `-2` suffix for multi-keyframe long shots), timecode on the right. Below the frame sit a caption (time range in bold, duration, tone words and motion label in meta, plus a quiet full-image link) and a 5px strip of mini colour swatches. On the latest package, clicking any frame toggles its red grease-pencil circle to choose the exact subset sent with the Prompt; a legend with a small circle and count explains the selection. In attachment lists the frame shrinks to 112px with a 15px band and a quiet `复制图` clipboard button underneath. On report pages, cited frames mount beside must-fix rows (110px, circled in red) and inside segment breakdown table rows (92px) so frames stay the primary evidence.

### Hairline Rows
List rows, follow-ups, versions and report fixes are all items between 1px hairlines inside a strong-hairline top. Rows wash to hover-wash on hover. A must-fix item leads with the red cross; other items lead with a mono index in meta.

### Notices
Flat bars on a 6px radius with a 1px tinted border, an SVG icon and 14px text: green for done, red wash for errors, warn wash for warnings. They sit at the top of the page content, never as floating toasts.

### Meters
Labelled 8px capsule tracks with ink fills and tabular values on the right. Diverging meters (white balance, tint) draw a centre tick and fill with the measurement tints (amber warm, cool blue, green, magenta). Below the meters sits an 8px three-zone exposure bar (shadows in ink, midtones in ink-3, highlights in line-strong).

## Do's and Don'ts

### Do:
- **Do** keep the lightbox (#fbfcfe) as the brightest surface and separate sections with 1px hairlines (line-strong to open a section, line between items).
- **Do** put shot numbers and timecodes on film black in mono amber edge code (10.5px, 600, 0.06em).
- **Do** use the four red mark SVGs for their single jobs: circle the current step or chosen frames, cross must-fix items, underline the active nav, tick the current version.
- **Do** keep one ink-black primary button per action row, placed above the content it acts on.
- **Do** use tabular figures for every comparable number, and mono for codes, versions and file names.
- **Do** author every icon and mark as inline SVG (the sprite plus /static/marks), stroked at 1.8 with round caps.
- **Do** write UI copy in short Chinese that states only what the user needs to act.

### Don't:
- **Don't** put sections on white or grey cards, or give anything other than a film frame a shadow.
- **Don't** use red as a fill, badge, heading colour or emphasis text; the pencil only draws.
- **Don't** set copy in amber, or use amber anywhere as a decorative accent.
- **Don't** turn the page dark like a pro video tool; film black is reserved for chrome and frames.
- **Don't** add defensive warnings or small-print hints under fields, beside headings or under actions.
- **Don't** ship raster icons or marks, or use icon fonts or text glyphs as icons.
