# javv Design System — agent contract

Read this before writing or modifying any frontend code. It condenses the binding sources —
`src/styles/tokens.css` (values) · `development/standards/ui-foundations.md` (rules) ·
`handoff/docs/SCREENS.md` (screens) — into the one file a session needs. On any
disagreement, tokens.css + ui-foundations win.

Enforced, not advisory: **stylelint** fails raw hex/`rgb()`/non-token fonts/ad-hoc font-sizes in
components; the **style rules test** (`src/__tests__/style-rules.spec.ts`) fails a color literal
anywhere else (inline styles, script, chart options) outside `styles/tokens.*` + `theme/preset.ts`,
and fails any rule pairing `--X-fg` text with its own `--X-bg` tint (the "green on green" ruling —
chips are the listed exception).

## 1. Visual theme

Warm, editorial, data-dense. Warm-paper background (`--bg`) with white cards, **dark-slate
chrome** (sidebar/brand marks on `#16232F`), coral as the single brand accent. Single light theme
by contract — no dark mode, no `prefers-color-scheme` styling (the slate sidebar is chrome, not a
theme). The density of information is high. Subtle borders, panel tints and quiet layered
shadows in the slate hue (§4, §12 tip 7) set the parts apart. The app has no decorative glow.

## 2. Color — pick from the right bucket (wrong bucket = bug)

| Bucket | Tokens | Rule |
|---|---|---|
| **Brand** | `--coral` `--coral-d` `--amber` `--teal` `--slate*` | Chrome, active nav, focus, links. **The primary button is slate (`--slate2`, hover `--slate`), not coral** (operator ruling 2026-10-29 on built specimens, issue 1004). Coral shares the red-orange of critical, KEV and "down". **The slate accent (`--slate2`) also marks a lead that is not an alarm** (operator ruling 2026-11-08 on built pictures, issue 1140, R8): first place on the Contributors podium (line and badge), the "SLA met" dot, and the one-series activity charts (`CHART_ACCENT`: Contributors, Audit log, Approval list, the Triage activity panel). The coral hover line of a clickable card stays. The cluster card of All clusters is the one ruled exception: it shows its hover by a gray edge (`--control-hover-line`), with no lift (issue 1347). Coral/amber must **never** encode severity. Teal = info only. |
| **Severity** | `--sev-<severity>-{fg,bg,line,solid}` | **DATA ONLY.** Six D46 canonicals: `critical high medium low negligible unknown`. `negligible` is muted, never red (A-1). From script use `SEV_COLOR` / `CHART_SEV` (`@/styles/tokens`). **Chip language A (operator 2026-07-11):** `-bg`/`-line` are DERIVED from the level's `-solid` (10% / 30% flattened on white — never hand-picked pastels); weight ESCALATES: critical renders solid + inner highlight (`--chip-hi`), high the heavy `--sev-high-ring`, tails near-neutral. State pills = soft 9% tint + `--state-*-solid` dot, no ring (workflow reads quieter than severity). Alarms (KEV `--kev-grad`, SLA overdue) carry the ONE depth treatment: `inset 0 1px 0 var(--chip-hi)` + a soft drop (`--chip-crit-drop`/`--kev-drop`). The primary button has a bevel, `--shadow-primary`: a light line inside its top edge and a close drop. It is the button level of the layered shadows (operator ruling 2026-12-09 on A/B pictures, issue 1347). It replaces the flat fill of 2026-07-17. **Chart ramp (issue 659):** `CHART_SEV` also steps lighter at every level, critical to unknown, so mix bars and charts keep their bands in grayscale; critical and high stay the full solids. |
| **Status** | `--state-<open\|stale\|ack\|resolved>-*` · `--health-{ok,degraded,down}-*` · `--kev-*` · `--scanner-{trivy,grype}-*` · `--scope-{cluster,scanner,org}` | Finding state pills, health ramp (the same ramp as the degraded banner), KEV tag, scanner tags, settings scope dots/badges (M9e — darkened from the prototype so the white badge label computes AA). **Status has its own hues (operator rulings 2026-10-02 on built specimens, issue 659):** open is rose, acknowledged is indigo; a status token is never a copy of a severity token (`tokens.spec.ts` fails one; `--health-down-fg` is the one listed leftover). **One caution amber:** `--hist-*` (viewing history, picker and banner alike), `--health-degraded-fg/-bg` and `--sla-tight-fg` share one set of values. **Overdue** is `--sla-over-bg`, the KEV maroon, not critical's red. **Lightness carries it too:** the triage bar (`--triage-seg-handled`, `--state-open-solid`, `--triage-seg-ack`, `--state-stale-line`) and the health dots (`--health-ok-dot` / `--health-degraded-dot`) are a lightness step apart, so they read in grayscale. |
| **Identity** | `--cluster-1` to `--cluster-8` | **Which cluster it is, never a severity or a state** (operator ruling 2026-12-21 on pictures, issue 1409, option A3). The glyph of a cluster takes its tone, and the head of a cluster card a band of 10% of it. `clusterToneClass()` of `lib/clusterColor.ts` picks the tone from the `cluster_id`, so a cluster has one tone on each screen and after a rename. The 8 deep tones keep away from the severity colors (`cluster-color.spec.ts`). Two clusters can share a tone. |

### Surfaces & text
```
page bg        var(--bg)          cards        var(--card)
inset/panel    var(--panel)       borders      var(--line)   subtle: var(--line2)
primary text   var(--ink)         secondary    var(--soft)
row hover      var(--row-hover)   dark chrome  var(--slate)
meter track    var(--meter-track) — the unfilled part of ANY bar/gauge, never --line2
save-bar dirty var(--save-dirty-bg) + var(--save-dirty-line)  (M9e unsaved-changes surface)
table head     var(--table-head-bg) + var(--table-head-fg) + dividers var(--table-head-line)
section accent var(--sect-monitor|inventory|audit|insights|configure|help)  (decorative only;
               --sect-help aliases --side-label: neutral by ruling 2026-09-29, issue 341)
```
`--soft` is the CONTRAST FLOOR for text — AA (≥4.5:1) on every light surface. It passes on the
press fill `--control-active-bg` too (4.60:1), because the quiet text of a pressed control sits on
that fill. The operator chose this value on A/B pictures (2026-12-11, issue 1353, option C). The
old value `#5d6a74` was 4.39:1 there. `--muted` is
decorative/disabled only (dashes, gauge fills, placeholder glyphs): it fails AA and must never
color words or numbers.

**VISUAL FEEDBACK IS A MUST (operator, 2026-07-10 — non-negotiable on every surface):** every
interactive element answers the pointer — hover wash + border shift (`--control-hover-bg` /
`--control-hover-line`), pressed state, row hover + link-styled target cells, focus ring. If a
user can click it, they must be able to SEE that before they click. No control ships without its
hover/pressed/focus states; reviews reject "border-shift-only" or feedback-less controls.

**Text color rules (operator rulings 2026-07-09 — verify ratios by computation, never by eye):**
- **Never same-hue text on its own tint** ("green on green"): prose/sentences on a tinted panel
  or banner are `--ink`; the hue lives in the icon, border, and background only. Chips/tags
  (short bold data labels) keep their hue pair, but every fg is AA-computed against its bg.
- **Interactive text is `--ink`** (facet rows, menu items, buttons, control labels) — `--soft`
  is for genuinely secondary annotations (counts, pager info, captions).
- **Coral as text = `--coral-text`** (pills, selected states, hover text); `--coral`/`--coral-d`
  are fills only — both fail AA as small text on light surfaces.
- **Times display 24-hour** (`hour12: false` / strict `HH:mm` inputs) — never AM/PM.
- **Solid severity chips are critical-only** (2026-07-09, finding-detail header): white text
  passes AA only on `--sev-critical-solid` (5.9:1) — every other solid fill fails with both
  white and ink. Default to the tinted chip (its pairs are gate-tested); reach for `solid`
  only for critical-grade emphasis. Side-stripe accents (the prototype's 4px `border-left`)
  stay banned — severity on a panel is carried by the chip, not a stripe. The same holds for
  the Settings scope strip: its 3px scope-coloured stripe is gone and the coloured badge carries
  the scope alone (operator ruling on A/B specimens, 2026-10-01, issue 652). The strip itself is a
  white card (`--card`, `--line`, `--shadow`), as the other Settings cards: on `--panel` it read as
  too muted, and a tint of the scope color made the Organization strip beige (operator ruling on
  built pictures, 2026-11-07, issue 1127, D6 option C).

**Interaction & spacing rulings (operator, 2026-07-10 — issue #306):**
- **Arrow cursor everywhere** — never `cursor: pointer` (desktop-app convention: Linear/Notion;
  the hand is a web-document tell). **Sharpened 2026-07-11: no I-beam either** — `base.css`
  rules `* { cursor: default }` app-wide (text and inputs included; text stays selectable),
  ECharts series carry `cursor: 'default'`, and the style rules test fails any `cursor: pointer`
  in src. `not-allowed` on disabled stays (it's feedback — component rules outrank the
  zero-specificity universal).
- **Click affordance = row wash + link-styled TARGET cell**: the row hover wash says "this row
  is interactive"; the identifier cell that navigation anchors on (CVE now; image at M9c) turns
  `--coral-text` + underline on row hover. Transitions ~120ms ease-out with a reduced-motion
  fallback; pressed state = `--line2` wash. **Never dress a cell whose destination doesn't
  exist yet** — a false affordance is worse than a missing one.
  **That identifier is a real link** (`RowLink`, operator ruling on built specimens 2026-10-02,
  issue 674, A of two: A the identifier as a link, B the whole row taking focus): Tab reaches
  it, Enter opens the row, a ctrl or middle click opens a new tab. A row answering the mouse
  only cannot be opened from the keyboard at all; `row-links-guard.spec.ts` fails a clickable
  row with no link.
- **Every interactive control has a VISIBLE hover** (operator, 2026-07-10): the wash
  (`--control-hover-bg`) + border shift together — a border-color shift alone cannot be seen.
  Pressed = `--control-active-bg`. One global rule in `base.css` covers the control classes;
  scoped styles may add but never remove it. Segmented controls carry inner padding + per-option
  radius so selection rings never clip against the container's corners.
- **Every overlay follows one dismiss contract** (audit #311): Escape + outside-click + a
  visible close affordance — all three, on every menu and dialog. Selection state inside any
  overlay = the coral language (`--dd-on-bg` + inset `--coral`), never an ad-hoc scheme.
- **No unbounded panels** (audit #311): any list that can grow with data gets a scroll viewport
  (sticky header) or an explicit cap note naming where the full set lives — the images-affected
  card is the reference; decisions, activity, and the rail's top-32 dims follow it. "Works with
  10 rows" is not shipped until it's been asked "and with 10,000?".
- **1024px design floor** (audit ruling, 2026-07-10): JAVV is a desktop ops dashboard — layouts
  are designed for ≥1024px (clean at 1366+, verified). Below the floor the shell keeps
  `min-width: 1024px` and scrolls as one intact piece; it never crumbles into overlapping
  chrome. A true responsive/mobile pass is an M9f decision, not an accident of flex-wrap.
- **Spacing rhythm on the `--space-*` scale** (8px base, 4px sub-grid): tight WITHIN a
  functional group (`--space-1/2`), generous BETWEEN page bands (`--space-6/8`). Uniform
  spacing everywhere is the "static" feel — page headers breathe, data clusters hold together.

### Sidebar chrome (dark slate — its own text/hover ramp, promoted from the prototype shell)
```
nav text       var(--side-fg)  hover var(--side-fg-hover) on var(--side-on-fg)/(--side-on-bg)
active item    coral bar + coral icon (one accent; ruled 2026-10-02, issue 659)
collapse       var(--side-control-bg) at rest, -hover-bg, -active-bg; icon var(--side-fg)
               (a resting fill so it reads as a button; ruled on specimens 2026-10-02)
group label    var(--side-label)      brand word   var(--side-brand-fg)  credit var(--side-credit)
hover wash     var(--side-hover-bg)   pressed      var(--side-active-bg) + .press (1px) footer var(--side-foot-*)
sweep dot      var(--health-ok-dot) + ring var(--sweep-ok-ring)          version var(--side-version)
```
Icons in chrome: `<AppIcon name="…">` — the javv stroke set ported verbatim from the prototype.
Never an icon font / emoji / other icon library in app chrome.

### Top bar chrome (the slate bar, issue 1347, operator rulings 2026-12-09 and 2026-12-10 on the live page)
```
bar            var(--slate), 57px with its line var(--side-foot-line)
wide control   .bar-control (base.css): fill var(--slate3), rim var(--bar-control-line),
               edge var(--bar-control-edge); hover var(--bar-control-hover-bg) +
               var(--bar-control-hover-line); press .press (1px) + var(--bar-control-press-edge)
control text   var(--side-fg-hover)   cluster name var(--side-brand-fg)
dim text       cluster ID, chevron, key hint: var(--side-fg), hover var(--side-fg-hover) (AA)
past time      rim var(--amber), text var(--hist-bg), icon var(--amber)
bell           no fill at rest; hover var(--side-control-hover-bg) + var(--bar-icon-hover-line);
               press .press (1px) + var(--bar-control-press-edge)
avatar         var(--slate3), press var(--slate2), hover ring var(--slate) + var(--side-label)
cluster glyph  ClusterGlyph: 28px, var(--r-sm), var(--text-glyph) bold, own layer,
               fill the tone of the cluster, rim var(--bar-glyph-rim) on the bar
state dot      6px before the cluster name (system/clusterDot.ts): ok var(--health-ok-dot),
               silent var(--bar-dot-down), retiring var(--bar-dot-degraded), none var(--health-none-dot)
```

### Cluster cards and Needs attention (All clusters, issue 1347, operator rulings 2026-12-10 on the live page)
```
cluster card     .card, edge transparent at rest, var(--control-hover-line) on hover, white fill always,
                 head band var(--cl-band) (10% of the tone), line var(--cl-band-line) (25%) (issue 1409, A3),
                 press .press-card (1px), focus ring on the card only
count link       hover var(--coral-text) + underline, press .press (1px)
scanner box      1px dashed var(--scanner-box-line) (--soft at 45%), hover var(--scanner-<name>-bg) + -line,
                 press var(--scanner-<name>-press) + .press-card (1px, the box only)
large numbers    var(--text-card-kpi) 500, red var(--sev-critical-fg) only for a critical or KEV count above 0
letter tags      SevLetter (components/chips): var(--sev-<level>-fg/-bg/-line), 16px
needs attention  with an item: head var(--health-degraded-bg), line var(--attention-head-line),
                 card edge var(--attention-edge), bell and count var(--health-degraded-dot),
                 icon tiles var(--health-degraded-dot) / var(--kev-bg) / var(--sev-critical-solid),
                 a failed read var(--health-degraded-dot)
```

### Filter chrome (promoted from the prototype's filters CSS)
```
facet checkbox   var(--facet-check-line)      pill border   var(--fpill-line)
pill op hover    var(--fpill-x-hover-bg)      add-filter    var(--add-filter-line) / var(--add-filter-hover-bg)
dropdown         shadow var(--dd-shadow)      active item   var(--dd-on-bg)
value actions    chip var(--slate3), mark var(--table-head-fg), exclude var(--val-act-not-fg)
actionable cell  var(--cell-act-wash) + inset var(--cell-act-line)
```
**The chip is dark slate on BOTH surfaces** (issue 349 §2, operator ruling 2026-07-28): beside a
facet value in the rail the chip is its own surface; in a grid cell it rides a floating bar and
goes transparent so the bar is the surface. An earlier split — light cool-blue chip in the rail,
dark bar in the grid — read as two languages for one action. Coral is not available here: with
`--dd-on-bg` it is the **selected** language, so a resting chip looked switched on; it stays for
the ON state alone, as the coral fill (`--coral-text` is tuned for light washes and vanishes on
the chip). Exclusion keeps the ruled red, but as `--val-act-not-fg` — `--fpill-not-op` is the
same red for LIGHT grounds and computes 1.6:1 on slate. Never reach for a `--sev-*` token to
solve that; severity is data-only (§2). The marks are CSS bars on whole-pixel offsets, never
typed `+`/`−` (glyph metrics differ, so the box centres the line box and not the ink) and never
an `AppIcon` addition (the set is ported verbatim and has no `minus`).

**The grid bar hangs off the cell's top-LEFT corner, always upward** (operator rulings
2026-07-28, on built specimens against the running Kibana Discover). Four things are load-bearing
and none is taste:
- **Flush on the corner** (`left: 0`), never inset — Kibana measures `left: 0`, and any inset
  reads as floating near the edge rather than attached to it.
- **Every row overhangs UP, the first one included.** The first-row flip this replaces was built
  on a false premise (that the card would clip it; the real clipping ancestor starts at the
  header's top, so it does not) and it made row 1 **unusable**: the seam then held two bars, and
  reaching for either moved the pointer into the other row.
- **Row 1 inverts** to a light fill with dark marks, because on the slate head band the normal
  `--slate3` fill computes 1.17:1. `tr:first-child` is a proxy for "lands on the header" and is
  exact only because the head travels with the rows — asserted in `tests/e2e/value-actions.spec.ts`,
  not assumed. Every bar also carries a `--chip-hi` hairline so it separates regardless.
- **Square corners, and a GAP rather than a divider between the marks.** This grid cannot put the
  bar on the pixel grid at DPR 1 — the card starts at x.5, rows are 37.5px (`--text-mono-cell`
  12.5px × 1.5 = 18.75), and column edges are percentages — so a radius stair-steps and a 1px
  rule fringes. Whole-pixel rows would not rescue it; the card's own .5 origin survives.
- The reveal **lifts** (the ruled `t-pop` vocabulary, mirrored: it rises out of its cell rather
  than descending from a trigger). It previously had no transition at all.

**The cell hover is a translucent STATE LAYER, not a tint** (operator ruling 2026-07-28, on
built 4/7/11% specimens): a filterable cell washes at `--cell-act-wash` — our own on-surface
slate at low alpha — so the affordance recedes and composites correctly over whatever it lands
on (plain row, hovered row, history tint). This follows what the major systems specify: eBay
adds a semi-transparent state layer at +4% per state and explicitly uses **no complementary
colour** for hover; Material and Spectrum use transparency (Carbon and Primer buy solid shades
with many more variables). A solid cool blue was built first and rejected — an opaque patch on
warm paper is a colour *change*, and it shouted.
The filter module itself (`FacetRail`/`FilterBar` + `filters/fields.config.ts` +
`buildFilterQuery`) is M9a-owned — screens import it and pass their own `fields` config,
never re-implement it.

## 3. Typography — two families, fixed scale

**Hanken Grotesk** (`var(--font-ui)`, operator A/B ruling 2026-07-09) = all UI text.
**Spline Sans Mono** (`var(--font-mono)`, operator ruling 2026-10-12 on a built specimen against
Space Mono, Red Hat Mono, Azeret Mono and JetBrains Mono, issue 818) =
code-like data: CVE IDs, versions, namespaces, image refs, counts, timestamps, table headers,
IDs. No third family, no ad-hoc sizes — the scale tokens:

```
--text-page-title 23px/600   --text-card-title 14px/600   --text-body 13px (base)
--text-kpi 34px/600          --text-detail-mono 26px mono/700
--text-table-header 10.5px mono UPPERCASE   --text-facet-label 10px mono/700 UPPERCASE
--text-sm 11px               --text-mono-cell 12.5px mono
--text-brand-word 21px       --text-nav-item 13.5px       --text-sweep-strong 11.5px
--text-glyph 15px/700 (the letter of the cluster glyph)
--text-card-kpi 30px/500 (the large numbers of a cluster card)
--text-control 12px (facet rows, pills, add-filter)       --text-facet-count 10.5px mono
--text-dd-item 12.5px        --text-dd-head 9.5px mono UPPERCASE
--text-quiet-action 11.5px (clear-all/clear-field text buttons)
```

**A button takes the font family of its parent** (operator ruling 2026-12-10, issue 1347):
`button { font-family: inherit; }` in base.css. A browser gives a button its own default font, so
text in a button with no font of its own showed in Arial. Only the family: each component keeps its
own size and weight. `style-rules.spec.ts` holds the rule.

**A chart takes the UI face too** (issue 1347). A chart draws on a canvas, and a canvas reads no CSS.
So `EChart.vue` gives each chart the family of `--font-ui` (`CHART_UI.font` in `tokens.ts`). A chart
builder can still set its own text style.

**Heading level follows the page's outline, not the look.** A page has one `h1`. A card or strip
title that sits straight under it is an `h2`, styled by its own class (`.card-head h2` sets
`--text-card-title`); a title nested inside such a section is an `h3`. Never pick the tag for
its default size. `tests/e2e/headings.spec.ts` walks every screen and fails on a skipped level
(issue 681).

**The app serves its own fonts** (issue 818). An outside font stylesheet blocks the first paint, and
behind a firewall that drops outside traffic it held the sign-in page blank for 21.8 s. The faces
ship as Fontsource packages, declared in `src/styles/fonts.css`: latin and latin-ext only, each
face with its `unicode-range` (without one, the later subset shadows the earlier), UI 400 to 700,
mono 400 and 700. Spline Sans Mono is close to Space Mono's width (0.600 em digits against
0.612 em, about 2% narrower), so mono cells truncate no sooner than before. `index-html.spec.ts` fails a link to another origin
or a token family without its faces; `tests/e2e/fonts-offline.spec.ts` loads the sign-in page with
every outside host unanswered. Neither face is on the vendored detector's overused-font list, so
§9 carries no font row.

## 4. Layout & density

- Sidebar `var(--sidebar-w)` (226px, slate) collapsible to `var(--sidebar-w-rail)` (64px);
  facet rail `var(--facet-rail-w)` (218px); section menu `var(--section-nav-w)` (198px,
  `SectionNav`: Settings' sub-pages and the Guide's sections).
- **The top bar and the sidebar head** (operator rulings 2026-12-09 and 2026-12-10 on the live
  page, issue 1347). The two are 57px with their 1px line. So the two lines sit on one pixel row,
  and a 40px control of the bar starts on a whole pixel (y = 8). The bar is a grid of three columns:
  - the cluster switcher and the time picker at the left
  - the search in the middle column (320px at most)
  - the bell and the avatar at the right

  The search sits at the center when the side groups leave room. At the 1024 floor, the cluster ID
  and the search hint get shorter first, so the bell and the avatar stay in the bar. The bar does
  not name the page: the title card names it (the ruling of 2026-07-15 stays).
- Motion: `var(--ease-out)` with `var(--dur-quick)` (120ms) / `var(--dur-panel)` (200ms) —
  the only durations/curves (see §5 "Motion"), except `var(--dur-pour)` (380ms), the open of the
  genie motion of the four popovers (§9, issue 1240), and `var(--dur-count)` (700ms), the count of
  a number on a numbers strip (`UiCountTo`, operator ruling 2026-12-10, issue 1347). The count runs
  in script with a soft start, so the detector and the transition rules do not see it. The operator ruled the rules below on
  2026-12-10 (issue 1347):
  - A transition or an animation takes its duration from these tokens, never from a number.
  - A loop (`infinite`) keeps its own time: the loading pulse and the job sweeps.
  - Each transition takes the curve `var(--ease-out)` (ruling Q2 B). A transition with no curve
    fails too, because the browser then uses `ease`.
  - An animation keeps its own curve. The scroll-driven edge of a pinned column is `linear`.
  - `style-rules.spec.ts` fails a number and another curve, also in `transition-timing-function`.
  - The theme of PrimeVue writes 0.2s with no curve on the sort icon of its table. So base.css gives
    that icon the tokens.
  - The animations that ECharts draws on a canvas keep the timing of ECharts.
- Content: max `var(--screen-max-w)` (1380px) centered, padding `var(--content-pad)`; grid gap `var(--grid-gap)`.
  **Data-dense table screens opt out via route `meta: { wide: true }`** (full viewport width —
  operator ruling 2026-07-09: an internal table scrollbar beside dead margin is worse than a
  wide table). Every screen outside settings carries it — Overview included (operator 2026-07-16,
  superseding the earlier "not dashboards" clause). Settings is the narrow exception, and
  `route-width.spec.ts` fails any new screen that forgets the flag.
- Radius: cards `var(--r)` (12px), controls `var(--r-sm)` (8px), chips `var(--r-chip)` (6px), pills/avatars full.
- Shadow: the app uses layered shadows (§12 tip 7, operator ruling 2026-12-09 on A/B pictures,
  issue 1347). Each level has a 1px contact layer. Its other layers double their offset and blur.
  All layers take the slate hue, and the light comes from above. Each level has one token:

  | Level | Token | Surfaces |
  |---|---|---|
  | Resting | `--shadow` | cards, panels, the table card, the filter pills |
  | Floating | `--dd-shadow` | the menus of `UiDropdown`, the cluster menu, the Guide popover, the chart tooltip |
  | Floating with an arrow | `--pop-drop` (a `filter`) | the popovers, the menu with a dark head |
  | Overlay | `--shadow-overlay` | windows (`ModalShell`), the side panel, the toasts, the command palette |
  | Controls | `--control-edge` | the bordered and control buttons, each control of a screen head |
  | Primary button | `--shadow-primary` | the primary button, in a screen head too, and the sign-in button |
  | Scroll areas | `--scroll-edge` | a 10px fade at the edge of a pinned column, once the table scrolls |

  `tokens.spec.ts` holds the values, and `shadow-levels.spec.ts` holds the surfaces. Outside the
  levels, only these ruled marks of depth stay:
  - the chip depth (§2)
  - the halo of a status dot
  - the inset line of a cell or a selected control
  - the accent bar of a head card

  A box that floats over content (`position: absolute` or `fixed`) never rests on `--shadow`.
  `shadow-levels.spec.ts` fails such a box.
- Tables: compact density default (~7px row padding); **one head register everywhere** —
  mono uppercase parchment on the solid slate band (`--table-head-bg`/`--table-head-fg`,
  operator B2 ruling 2026-07-16; supersedes both the `--panel` head and the short-lived
  settings "quiet sans head" — `tbl-quiet` is density only). On-band column dividers use
  `--table-head-line`, never the beige hairlines.
- **A note in a table head is head text** (operator ruling 2026-11-14 on built pictures, issue
  1205, option C): it joins the name after ` · `, on one line, in `--table-head-fg` at the head
  size, for example `Severity mix · Trivy` (9.25:1 on the band). The note of its own, `.th-note`
  in `--soft`, was 2.19:1 on the band and is gone. No chips or buttons in a table head, and no
  second head row. `style-rules.spec.ts` fails a `th-note` in a source file.
- **Window heads take the same band** (operator ruling 2026-10-29 on built pictures, issue 1049):
  `ModalShell` paints its head `--table-head-bg`/`--table-head-fg`, as the side panel head
  (`SlideoverShell`) does. The line under the title is that text at 75% opacity, the register of
  the side panel head. The ✕ is a control on the slate, so it takes the sidebar collapse button's
  ramp (`--side-control-bg` / `-hover-bg` / `-active-bg`, a `--table-head-line` edge that turns
  `--side-label` on hover). No window restyles the head (`window-head.spec.ts`).
- **A window has no border line** (operator ruling 2026-11-07 on built pictures, issue 1127, D3
  option G). Its shadow alone sets it off the backdrop, as Primer does. The shadow is
  `--shadow-overlay`, the overlay level of §4. The head of the window takes the card radius. The `--line` border read as a beige frame on the dark backdrop, and a thin border with a
  wide shadow is a known template tell. The token window puts its primary Copy button next to the
  token (`CopyValue` with `primary`) and keeps only Done in the footer. The beige box of a value to
  copy stays: it says that the value is read-only, and the MCP endpoint address uses it too.
- **A popover has no border line either** (operator ruling 2026-11-17 on built pictures, issue
  1240, E2). A popover has no backdrop and often sits on a white card, and the box shadows give
  almost no edge at its top. So its edge is `--pop-drop`, a `filter` with a soft 1px shadow all
  around and a drop under it, which follows the arrow too. The arrow has no border.
  `placeBeside` puts the card on whole pixels, so the arrow is not soft or stepped. A menu with the
  dark head of a window (the package menu of the finding page) wears `.dd-menu--band` in base.css,
  the same edge. The other menus keep the `.dd-menu` line.
- **A table card never clips its columns** (issue 652). A hand-built `.tbl` card whose
  columns can outgrow it at the 1024 floor opts into `.tbl-scroll-pin` (base.css): the table
  scrolls sideways inside the card and its first, identity column stays pinned (All clusters,
  Approvals). Put it on the card, or on a wrapper around the table alone when the card also
  holds a pager that must stay put (Approvals). `overflow: hidden` clipping the table is the bug
  it replaces. Once the table scrolls, a 10px fade in `--scroll-edge` marks the edge of the
  pinned column, so the columns that slide under it do not read as a part of it. It was a 1px line
  until issue 1347 made it the scroll level of the layered shadows. At rest, or when the table fits,
  there is no fade (operator ruling 2026-10-01: CSS only, so browsers without scroll timelines show
  none).
- Desktop-first. The shared breakpoint is ~1100 to 1120px (KPI strips 2-up, grids stack, facet
  rail stacks above the table).
- **A component may add its own breakpoint** (operator ruling 2026-10-01) when its content stops
  fitting at a width the shared one doesn't cover. It lives in that component's scoped styles, at
  the width measured where the content breaks, with a comment saying what stops fitting. Today:
  1180px (finding detail), 1280px (repair action rows) and 1340px (inspector facts).

## 5. Interaction

Transitions short and functional (`.12–.15s`), no decorative animation. Row hover tints
`var(--row-hover)`; clickable cards lift 1px + coral border. The cluster cards of All clusters do not lift: see below. Focus-visible = `var(--focus-ring)`
(2px coral, 1px offset) on every interactive element. Dropdowns close on outside-click and Esc.
**Clickable cards (issue 1004, operator rulings 2026-10-29):** the card keeps its white fill on
hover, so the hover wash of a button in the card always shows. A beige card hover gave the card
and its button one color. The whole card is the link. Its title is a `RowLink`, and the `::after`
of the link covers the card. The controls in the card sit above that layer (`SavedCard.vue`).
**At-rest clickability (operator ruling 2026-07-10):** a cell/row that NAVIGATES carries a soft
trailing chevron at rest (`--dash-muted` → `--coral-text` with the hover wash) and its
identifier takes the link treatment on hover (coral + underline, the grid's `cve-link`
convention) — hover-only affordance is not discoverable.
**Cursor (operator ruling, re-affirmed 2026-07-11):** the SYSTEM DEFAULT arrow everywhere —
never `pointer`, never the I-beam over clickable text (`cursor: default` on clickable
rows/cells; text stays selectable). Affordance comes from the chevron + wash + link treatment,
never the cursor (Linear-style desktop-app convention). **One ruled exception (operator
2026-07-11, task 92): DRAG surfaces show `grab`/`grabbing`** — reorderable table headers and
menu grip rows. Drag is a different verb than click; the arrow there hid a real affordance.
`pointer` stays banned (enforced by the style rules test).

**Primary button press (operator ruling 2026-10-11, variant E chosen from five built specimens,
issue 817):** on press the primary button sinks 1px and shrinks to 97%. A slate ring
(`--slate-drop`, coral until issue 1004) shows and fades on release, so a click lands with force. The ring is a
pseudo-element whose opacity animates (transform and opacity only). Under reduced motion nothing
moves; the darker fill and the ring still show the press. Owned by `UiButton`.

**One shared press (operator ruling 2026-12-21, issue 1409, on a demo page of the options):** each
button and each surface that a user presses sinks 1px (`--press-shift`). The `.press` skin of
base.css holds the sink, its time `--dur-quick` and the curve `--ease-out`. Under reduced motion
nothing moves. `UiButton` puts `.press` on each button, so each kind sinks: control, mini, quiet,
ghost, head and wide. The primary adds its 97% and its ring (issue 817).

The top bar controls, the bell and the count links of a cluster card take `.press` too. A card
that the `::after` of its link covers takes `.press-card`, and its link takes `.press-card-link`.
The card then sinks when a user presses that link, and not when the user presses a link inside
the card. The skin moves `translate`, so the `transform` of an element stays its own. An element
with a transition list of its own adds `translate` to it.

**A press sinks one surface (operator ruling 2026-12-22, issue 1409).** Each table row that opens
something takes `.press`. A row holds other controls, such as the value buttons and Edit. When a
user presses one of these, the row does not sink. The link of the row (`RowLink`) opens what the
row opens, so it sinks the row. `.press-stop` marks a part of a row where a press does nothing.
A scanner box in a cluster card is a `.press-card` too: a press of the box sinks the box, not the
card. `row-press.spec.ts` holds these rules.

The rows of menus, the bell, the command palette, the filter lists and the other lists take
`.press` too. So do the cells of the numbers strips, the podium, and the items of the sidebar and
of the section list. Each small button that is not a `UiButton` does the same. The filter pill is a
`.press-card`, because its label covers it. `press-surfaces.spec.ts` reads each template and fails
a button or a link with no press. Its list names each button and link that does not sink, with the
reason. These do not sink:
- the options of a switch (`UiSegControl`, `UiToggleGroup`).
- a handle that starts a drag, such as a row of the Columns menu. The column heads are the same,
  but the test does not see them.
- a link inside a sentence.
- the card of a saved view or a dashboard: it lifts on hover, and a press puts it down 1px.

A sink moves the first pixel of a surface away from the pointer, and the browser then sends no
click. A pressed surface thus catches the pointer 1px above itself. The skin does this, and
nothing is drawn. A press never makes a scroll bar appear. The area is no wider than its surface, and
a scroller of a table hides its vertical overflow. `tests/e2e/press-layout.spec.ts` measures this.

The operator kept the scanner switch (`UiSegControl`) as it is.
`style-rules.spec.ts` fails a press that moves an element outside base.css and `UiButton.vue`.

**Screen head controls (operator ruling 2026-10-29 on built specimens, issue 1039, option D):**
every control in a screen head is one height, 30px: the buttons and the scanner switch. A primary
or ghost button in a head takes the padding of the `control` variant. The head sits on the page
paper, so a head button has the darker line (`--control-hover-line`) and the control edge under it
(`--control-edge`). Its contact layer is the 1px edge of the default button of GitHub Primer. One
close layer sits under it. The layered shadows of §12 (tip 7, ruled 2026-12-09, issue 1347) replace
the no-blur clause of issue 1039. The soft blurred shadow of
issue 1004 (`--control-lift`) LOST: a soft shadow under every outline control is the default of
shadcn/ui and Tailwind, and it read as a generic template. The kit owns the rule: `head` on
`UiButton` and `UiSegControl`, off by default. A view does not restyle its head controls with
`:deep`. `screen-head-controls.spec.ts` fails a screen head control without `head`. A card's action
slot (for example the Users card on Users and roles) is not a screen head. Outside a head, the
bordered and control buttons stand on the same edge. The primary button keeps its bevel
(`--shadow-primary`) in a head too.

**The slate top bar (operator rulings 2026-12-09 and 2026-12-10 on the live page, issue 1347).**
The cluster switcher, the time picker and the search wear the `.bar-control` skin of base.css:
"Lighter" controls with the weight "Raised" (§2, top bar chrome). A component adds its layout and
never sets a value of the skin again, also not in a state rule (`top-bar.spec.ts`). A named variant
of another class can set its own rim and text, as `.time-range-hist` does at a past time.
- Hover makes the fill one step lighter and the rim clearly lighter, in `--dur-quick`.
- A press sinks the control 1px and takes its drop away. A bar control does not shrink, because
  97% of the wide search is a jump of 10px.
- Focus is the coral ring of the app. Under reduced motion nothing moves, and a press is the
  darker fill `--slate2`.
- At a past time, the time picker keeps the slate fill and gets an amber rim and light amber text
  ("amber rim"). The hover keeps the rim and the text readable. The history line under the bar stays.
- The bell has no fill at rest. The avatar is `--slate3`.

**The cluster glyph ("Clean 15px", operator ruling 2026-12-10).** One kit piece,
`components/chrome/ClusterGlyph.vue`, for the cluster switcher and the table of All clusters: 28px,
`--r-sm`, a bold letter in `--text-glyph`, on its own layer (`will-change: transform`). The size and
the radius fall on whole screen pixels at 1x to 2x.

With its own layer, the browser smooths the white letter in gray. With subpixel smoothing, the letter showed red and blue edges, and these
looked pixelated at 1x to 1.5x.

**The color of a cluster (operator ruling 2026-12-21 on pictures, issue 1409, option A3).** The glyph
takes the `cluster_id` and fills with the tone of the cluster (the Identity bucket of §2). Without an
ID it stays slate. On the slate bar, a deep tone has a weak edge, so the glyph there gets a light rim
(`--bar-glyph-rim`). The menu of the switcher uses the same glyph in its small size of 24px. The
small glyph keeps its thin letter (600) and its 7px corner, and gets only the color (operator,
2026-12-22).

The head of a cluster card is a band of 10% of the tone, with a line of 25%. Options A1 (the glyph
only) and A2 (the glyph and the name) lost to A3.

**The cluster switch of a dashboard (operator ruling 2026-12-21 on pictures, issue 1409, K2).** A
head `UiButton` (`control`, `head`) with the small glyph, the name and a chevron, next to the scanner
switch. It opens `ClusterMenu`, the one menu of the clusters, which the switcher of the top bar opens
too. K1, a `UiSelect` in the head, lost: the operator wanted the menu of the top bar.

**The state dot of the selected cluster ("Inline", operator ruling 2026-12-10).** A 6px dot stands
before the cluster name in the switcher. It reads the data of the two banners (`system/clusterDot.ts`):
- gray after the retirement
- amber while the cluster retires soon or is past its date
- red when a scanner is silent past the freshness window
- green in the other cases

Amber wins over red: the retirement line under the bar already says that the cluster is silent.
On the bar fill, the status red and amber are under the 3 to 1 floor of a mark. So the dot takes
two light tokens of the bar, `--bar-dot-down` and `--bar-dot-degraded` (review finding 2).

It is gray while the freshness read is not back, and after a failed read. After a failed read, a
silent scanner in the rows of the last good read still turns it red. So it never shows green with
no data. It follows the clock of the retirement line, so it turns amber with that line.

The freshness banner keeps its read and its poll and puts its result in `stores/freshness.ts`, so the dot sends
no second request. The dot is hidden from a screen reader: the banners give the same state in
words.

**The sidebar head, option C (operator ruling 2026-12-10).** The collapse button is the first item
of the head in the two states. It keeps the top-left corner on the axis of the menu icons (center
x = 32) and does not move during the width motion. Open, the logo and the name come after it.
Collapsed, the head holds the button only.

The brand comes and goes with `t-fade`, in step with the width motion. Option A (the button in the
foot) LOST: the operator found the foot hard to reach.

The collapsed sidebar draws no divider under its head, because the line of the head already parts
it from the menu (`side-nav-collapse.spec.ts`). In the open sidebar, the foot sits on the same axis
(Q2 B). The health dot has its center at x = 32, and the version lines start under the health text.

**The cluster cards of All clusters (concept B, operator rulings 2026-12-09 and 2026-12-10 on the
live page, issue 1347).** They replace the table of the prototype (§8.5, SCREENS.md §1). Two cards
sit on a line, and a card under 680px stacks its two boxes. Each scanner has a dashed box with its
own counts, never merged. The box is a group, not a card: no fill and no shadow (law 6).

A card has three link layers. The name is a `RowLink`, and its `::after` covers the card. A scanner
box sits above it, and its total covers the box. The count links sit above the box.

The card keeps its white fill on hover and shows the hover by its edge. It does not lift. A press
sinks the card 1px, and a press on a count link or a foot link sinks that link 1px (operator ruling
2026-12-11). The focus ring goes around the card, not around the name.

A box takes the tint of its scanner. The severity tags under the large numbers are `SevLetter`. A long large number goes to
the next line, so the row of numbers stays in its box. A card whose read failed shows one line in
place of its counts, never zeros.

**Needs attention (operator rulings 2026-12-10, issue 1347).** One card above the strip of All
clusters: the List at level 2, "Edge". All rows show, in the order KEV, critical, stale, then a
failed read (operator ruling 2026-12-11). A cluster whose counts failed still counts as stale when
its scanners are silent. The amber
head and edge show only with an item, because people do not notice a warning that always looks the
same.
The card does not pulse or blink. It reads the rows of the cluster cards, so it is host-fed (§10): its numbers
must agree with the cards to the row.

**A row that comes or goes (operator ruling 2026-12-11 on the picker page, issue 1365).** A change of
the scanner switch can add or remove a row. For example, Trivy can have no KEV finding where Grype has
53. New data can add or remove a row too. Before, the page under the card jumped 49px in one frame.

- The row opens or closes its height (`grid-template-rows` from `0fr` to `1fr`) and its opacity, in
  `--dur-panel` on `--ease-out`. The page under the card moves with it. This is a ruled layout motion
  (§9).
- When the last row goes, the calm text opens as a row in its place, in the same motion. With no
  item, the list holds the calm text only. A screen reader reads it as text, not as a list.
- The words of a row that stays fade through, as the scanner boxes do (`FleetAttentionText.vue`,
  ruling gap 2 A). New data with the same words does not move them.
- Reduced motion shows the change at once.

**The count (operator ruling 2026-12-10, issue 1347).** A number of a numbers strip counts to its new
value in `--dur-count` with a soft start (`UiCountTo`). It does this on All clusters, Overview, the
image page and Contributors. It counts from the value that it shows, and up from zero when it first shows. Reduced
motion shows the value at once. A screen reader reads the final value only. A frame can carry a time
from before the start of the count. The step then stays at 0, so the number does not pass its start
(issue 1365: a count from 0 showed -62 for one frame).

**A change of the scanner switch (operator rulings 2026-12-11 on the picker page, issue 1365).** The
scanner boxes of each card fade through (`composables/useFadeThrough.ts`). Only opacity and transform
move.

1. The boxes fade out in `--dur-quick`.
2. The boxes and the foot of the card take the new choice.
3. The boxes fade in and grow from 96% in `--dur-panel`, on `--ease-out`.

A box that stays is not made again, so it keeps its numbers. A new box counts up from 0, as a count
does when it first shows (ruling Q1 B). Reduced motion shows the new boxes at once. A view transition
of the page was very laggy, so it is out.

The rows of Needs attention and the numbers strip take the new choice at the click. Thus for the 120ms
of the fade out, a row can name another scanner than the fading boxes. The operator accepted this on
2026-12-11 (ruling finding 4 B). The boxes are almost faded then, and a wait starts each row motion
120ms later.

An error of a fade that is not a cancel writes the warning `fade_through_failed` (`@/lib/logger`).
The change then goes on.

### Motion (#319) — the one scale, applied through the kit

Durations/curves come from the motion tokens (`--ease-out`, `--dur-quick` 120ms,
`--dur-panel` 200ms) — never ad-hoc values. Open/close motion is BAKED INTO the kit:
`UiDropdown` animates every menu (`t-pop`: fade + 4px rise, both ways; its `closed` event
fires after the leave for teardown that must not show mid-fade), `ModalShell` animates every
dialog entrance (`t-modal`: backdrop fade + card rise; close is instant — unmount resets consumer
form state). Anything non-kit that appears/disappears in-flow (banners) wraps in
`<Transition name="t-fade">` — crossfade only, NEVER animate height/layout (the three ruled layout
motions of §9 are the only exceptions). All `t-*` classes
live in `base.css` and collapse under `prefers-reduced-motion`. Animate `transform`/`opacity`
only; no bounce/elastic; new appear/disappear surfaces use these classes, not new ones. When a choice
changes, the parts that show it fade through with `useFadeThrough` (the scanner boxes of All
clusters, issue 1365), not with a class of their own.

**The genie motion of the four popovers (operator ruling 2026-11-17 on built videos, issue 1240,
decision 5), a ruled exception to the paragraph above (§9).** `t-pour` in base.css: the card pours
out of the tip of its arrow, its width before its height, with a round `clip-path` reveal from the
tip. It opens in `--dur-pour` (380ms) and closes the same way back in `--dur-panel`, on
`--ease-out`. The tip is `--pour-origin`: `PopoverShell` sets it from its place
(`pourOrigin` in `lib/placeBeside.ts`), and the package menu of the finding page sets it at its
button. `PopoverShell` always opens with it (the Triage panel, Panel filters, Panel settings), and
the package menu asks `UiDropdown` for it with `motion="t-pour"`. Every other menu keeps `t-pop`.
Under reduced motion it does not run. `style-rules.spec.ts` fails a motion of `clip-path`
anywhere else.

**Loading bar (operator decision 2026-10-17 on built prototypes, issue 902, D1 B).** After a
click, the user must see that the app works. `UiLoadingBar` sits on the bottom edge of the top bar.
It shows when a page change or an API request is open for more than 250 ms. A bar that shows for
less time looks like a flash (Kibana waits 250 ms, Nuxt 200 ms, GitHub 500 ms). It grows more
slowly near the end, and when the work ends it fills and fades. The background polls (the
notification bell) do not count. The main area has `aria-busy` while the work is open. The code
of the other pages loads while the browser is idle (`router/preload.ts`), so most clicks show the
new page at once.

**Page entry (operator decision 2026-10-17 on built prototypes, issue 902, D2 B).** A page must
not come in all at once. The app shell puts `.page-motion` on its main area. In `base.css`, each
block of the routed page fades in when the page inserts it (`page-fade`), and the outer blocks also
rise 6px (`page-rise`). Both run for `--dur-panel` on `--ease-out`. This covers a page change and
the data that replaces a placeholder, and a view adds no code for it. The selectors have zero
specificity (`:where()`), so a block with its own animation, such as the skeleton pulse, keeps
it. They skip a popover with the genie motion (`.pop`, `.dd-menu--band`). It is not a block of the
page, and when its `t-pour` class came off, the page motion ran on it from opacity 0, so the card
faded in a second time (issue 1240). Do not add a page-level `<Transition>` on top: two fades on the same blocks gave an empty
area for about 100 ms in the prototype.

**Header card stretch (operator decision 2026-10-17 on built prototypes, issue 902, D3 A).** A
header card that gets wider when its text grows stretches to the right in `--dur-panel`, and its
text shows from left to right. A card that gets narrower changes at once. Use
`composables/useStretchWidth.ts` on the card (All clusters and Overview do). This animates width,
thus it is a ruled exception in §9.

### The UI kit (`components/ui/`) — use it, never re-roll it

These components each own one contract ONCE (feedback states, dismiss behavior, rhythm). Writing
the raw markup/CSS they encapsulate is a review failure — extend the component instead:

| Component | Owns | Use for |
|---|---|---|
| `UiButton` | hover wash + pressed + focus + disabled + arrow cursor; variants `mini` / `control` / `quiet` / `ghost` / `primary` (+`block`) | every **generic action button**. Domain-grammar controls are their own ruled patterns, not re-rolls: `stat-cell` (the stat-band skin), filter `fpill`/`facet-row`, sidebar `side-item`/`side-collapse`, picker `time-range`/`time-preset`, menu rows inside `UiDropdown` (whose table row below says menu markup stays yours), toggle-chips (`ra-chip`), segmented triage states. Each carries the global `:focus-visible` ring (base.css) + its own hover/pressed states — a NEW one-off button with none of these homes is still a review failure |
| `UiSegControl` | padded seg bar, per-option radius (ring never clipped), `aria-pressed`, the coral selection; a required `label` names the group for a screen reader (issue 1011): the text of the field label above it, or a name only the reader hears when nothing on screen names it | any pick-one bar |
| `UiToggleGroup` | a row of buttons that each turn one value on or off, `aria-pressed`, the coral selection of `UiSegControl`, an optional mono `detail` after the label; the parent owns the list | any pick-several row with few options (the scan scope's owner kinds) |
| `UiTextBox` | one `input` on the `.set-input` box: `type` text, password, date or number. `num`, `prose` and `invalid` (which also sets `aria-invalid`). The screen's attributes go to the input | every text, password, date or number box |
| `UiTextArea` | one `textarea` on the same box, with `prose` and `invalid` | every text area |
| `UiSelect` | one `select` on the `.set-select` dropdown, `row` for a table row and `small` for the pager. The options are the screen's, in the slot | every dropdown |
| `UiSearchBox` | the `.search-box` row with the magnifier, `card` for the search card over a filter list (`.facet-search`). The class of the screen goes on the row, the other attributes on the input. `v-model` is optional, so a search that applies on Enter can give the value only | every search box |
| `UiField` | mono uppercase micro-label + parenthesized `hint`, 14px band / 6px label gap (`first` zeroes the top) | any labeled control |
| `UiDropdown` | open state + outside-mousedown + document Escape + relative anchor; `trigger`/default slots (menu markup stays yours); `t-pop` motion, or `t-pour` with `motion="t-pour"` for a menu with the dark head of a window (issue 1240) | any popover menu |
| `UiCloseButton` | the one "✕" (issue 1140, R2, operator ruling on built pictures): at rest no fill and no line; on hover the kit wash and line with coral text; the press fill and the focus ring. A required `label` is the name for a screen reader and the hover text. `dark` is the look on a slate head (the colors of the sidebar collapse button, issue 1049); `small` fits a chip or a filter pill. `close-buttons-guard.spec.ts` fails a "×" in any template and a "✕" outside this piece | every control that closes something (a window, the side panel, a popover, a toast, a banner, a notification) or clears one value (a chip, a filter). A text button that clears takes the `close` icon of `AppIcon` (Clear all in the bell) |
| `UiCopyButton` | a `UiButton` that copies its `text` with `copyText` (`lib/clipboard.ts`) and then says "Copied ✓". A new `text` puts "Copy" back. A browser that blocks the clipboard gets the toast of `copyText`. `variant` goes to the button, and `label` is the name for a screen reader until the copy. After a copy, the name is the text of the button, and a hidden status line (`.sr-only`) says "Copied" (issue 1409) | every button that copies a text. A copy whose text is not on the screen calls `copyText` with its own words for a blocked copy (Copy diagnostics) |
| `ModalShell` | backdrop + card + head/✕/actions, Escape + outside-click dismiss. The head is the slate band of the table heads (issue 1049). The card has no border line, only `--shadow-overlay` (issues 1127 and 1347). | every dialog |
| `PopoverShell` | a card with an arrow next to the element it belongs to (`lib/placeBeside.ts`: right, else left, else over its top edge, else above the trigger), no backdrop, head/✕, Escape + outside-mousedown dismiss (a mousedown on its trigger leaves the decision to the trigger), focus in on open and back to the trigger on close, the genie motion `t-pour` from the tip of its arrow (issue 1240); no border line, the edge is `--pop-drop` and the card sits on whole pixels (issue 1240); `band` gives it the dark head of a window, and the arrow takes the head color when it points from the head (`arrowOnHead`, issue 1205); `under` sends it under the whole element when no side has room, centred on its trigger, else above the element | a few settings for one thing on the page that must stay in view while the user changes it (the panel settings of a dashboard; the Triage form of a finding, with `band`) |
| `UiLoadingBar` | the 2px coral loading bar on the bottom edge of its positioned parent. It shows only after 250 ms of work and grows more slowly near the end. When the work ends, it fills and fades. It has `role="progressbar"`. The parent owns `busy` | the top bar's sign that the app works, fed by `system/pendingWork.ts` (open page changes and API requests). Also a panel that needs its own sign |
| `UiSkeleton` | the one loading pulse (`.skel` + `skel-shimmer` in base.css) and its reduced-motion off-switch; `height` is a prop because a skeleton mirrors the panel it stands in for, `label` only when it is its own loading region | every loading placeholder. The style rules test fails any view that grows its own shimmer |
| `AppIcon` | the stroke icon set | every icon |
| `UiCountTo` | a number that counts to its new value in `--dur-count` with a soft start, from the value that it shows. Reduced motion shows the value at once, and so does a browser that cannot tell the preference. A screen reader reads the final value while the digits move. At rest it is the plain number | each number of a numbers strip (issue 1347). The OpenSearch card of Settings shows text, so it has no count |
| `RowLink` | the identifier of a row that opens something, as a real `<a>`: focusable, the focus ring, Enter and plain click hand off to the row's own open handler, modified clicks left to the browser | the identifier cell of every clickable row (the grids take a `rowTo` prop; hand-built rows wrap the cell) |
| `ToastStack` + `useToastStore` | the confirmation channel: `success/error/info` from ANY component/store, auto-dismiss, capped stack, t-toast motion, ink text + hue on the icon | every action outcome the user would otherwise hunt for; inline contextual errors stay inline |
| `UiRoleNote` | the reason next to a control that the user's role cannot use: a key icon (`--hist-fg`) and one short sentence in `--soft`, with an `id` that the disabled control names in `aria-describedby` (a browser shows no tooltip on a disabled button) | every control that a role cannot use and that stays on the screen; the five export controls (issue 243, option A on built pictures) |
| `SectionNav` | a screen's left section menu: the sticky card, icon + label rows, the kit hover wash + border, the kit press fill, the active row on the press fill with coral text (issue 1127, D4 B), `aria-current`; a `trail` slot for a row's extra mark | Settings' sub-pages and the Guide's in-page sections; any future screen with a section list |

One layout lives outside the kit folder and is owned once the same way:
`components/system/ErrorPage.vue`, the page for anything that cannot be shown (not found, a page
that failed while it was drawn). A new "this could not be shown" page uses it; SCREENS §18.

**One text box and one dropdown** (operator 2026-10-29, issue 1050) are skins in base.css, as the
table skin is. `.set-input` is the box, with every state: the hover wash and line, focus, the
keyboard focus ring, `--invalid` and disabled. `--prose` sets text that people write (a name, a
note) in the UI face, and the default mono face is for code-like data (a username, a date).
`textarea.set-input` changes only its height. `.set-select` is the dropdown, and `--row` is its
size in a table row. `--small` is the size of the pager's rows-per-page list (operator 2026-10-30
on built pictures, issue 1055, B3 option A). The dropdown draws its own arrow, the chevron of
`AppIcon` turned down (`--select-arrow` in tokens.css). The arrow has the inset of the text on the
other side, so the text and the arrow align (issue 1409). A state of the dropdown changes the fill
with `background-color`, and keeps the arrow. `UiTextBox`, `UiTextArea` and `UiSelect` are the kit
pieces that wear them (issue 1055, G1 option B), and `SettingsInput` and `UiDateTime` draw the box
too. The style rules test refuses a copy outside base.css.

**No raw form field outside the kit** (issue 1055): ESLint (`vue/no-restricted-html-elements`)
refuses an `input`, `select` or `textarea` in a `.vue` file outside `components/ui/`, and names the
kit pieces. Four places keep a raw field, each with its reason in the disable comment: the Inspect
request body (a code panel), the command palette (its own row), the hidden file picker of Import
dashboards and the chips input (the chip row is the box). `raw-form-fields.spec.ts` fixes that
list, so a new place is a decision for review.

**One search box** (issue 1053, D1 option A): `.search-box` in base.css is a magnifier and a bare
input in a bordered row, with the hover wash and line and the coral line while it has focus. The
search card over a filter rail (`.facet-search`: Findings, Running images, Approvals) shares its
rules and keeps its card size. `UiSearchBox` draws both (issue 1055), and the searches of Add
filter use it too. The command palette keeps its own row: the cursor is in it when it opens. The
style rules test refuses a copy of either outside base.css.

**One card frame, card heading and menu panel** (issue 1181): base.css holds the values that
were equal in every component copy. `.card` is the frame (background, line, corner, shadow).
`.card-head` is the layout of a card heading, and `.card-head h2` is its title. `.dd-menu` is the
panel of a menu in `UiDropdown`, and `.dd-head` is a small label in it. `.dd-menu--band` is the
panel of a menu with the dark head of a window: no line, the popover edge (issue 1240). `.skel-pad` is the space
around the loading skeleton of a card table, and `.load-error` is the color and size of a failure
line. A component adds its own padding, alignment, margin, side or width. It does not set a
shared property again: the style rules test reads the properties from base.css and fails a copy.

**One data cell, empty row and screen head** (issue 1190): base.css also holds these rules.
`.mono-cell` is the mono family of a data cell. `.empty-row` is the padding, color, size and
alignment of the line in an empty table. `.screen-head` is the row of a screen title, and
`.head-actions` is the row of its controls (flex, centered, 10px apart). The same test fails a
copy of these four rules, with two sizes free (operator, 2026-11-14): an empty row keeps its own
padding, and a screen head its own margin under it. In a table, `.tbl .strong` is the weight of a
strong cell and `.tbl td.strong` its ink color: the color stops at the cell, so a strong link
inside a cell keeps its own color. For these two, the test fails only a `color` in a component
`.strong` rule. The card at the top of the image page is `.image-head`, not a screen head.

**Rules that moved to base.css** (issue 1190): several components had a copy of these rules, and
base.css now holds the one rule. `.stack` is the column of cards of a Settings page, 14px apart.
`.scope-src` is a small note line under the controls of a card, such as where its scope comes from.
`.row-actions` holds the buttons of a table row side by side, 6px apart. The cell of the approval
list holds its buttons in its own rule, `.approval-actions`. `.facet-row` is a filter row: a value
of a filter list or of Add filter, or a column of the Columns menu. `.facet-check` is its check box,
and `.facet-on` its selected state. Its keyboard focus ring is the global `:focus-visible` ring. The
hover of every filter row is `--control-hover-bg`, the Columns menu too (operator, 2026-11-15).
`.panel-band` is the slate band of the table heads as the title of a card with no table head, on the
Data inspector. `.first-run` is the text of a screen that has no data yet, with its `h2`. The same
test fails a copy of these rules, with one ruled exception (operator, 2026-11-15): the first-run
text of the image page sits in a card and keeps 16px from its sides.

**One chart strip** (issue 1197): the five strips above a table (Scan ingest, Failed ingests, New
findings, Audit activity, Handled findings) wear the same rules in base.css:
- `.ingest-lens` is the frame of a strip, and `.il-quiet` its amber state when the range holds nothing.
- `.il-head` is the row of its title, `.il-title` the title, and `.il-sub` the line next to it, with
  `.il-sub b`.
- `.il-empty` is the text of an empty or failed strip, and `.ingest-lens > .skel-gap` the space under
  its loading shimmer.

These rules hold only the values that are equal in all five. A strip adds the rest in its own rule.
That rule sets how the strip fills its row, how its line wraps, and the margin and weight of its
empty text. The same test
fails a copy. A click on a bar of a strip calls `useBucketRewind`: the end of that bucket becomes the
time of the app. `shared-helpers-guard.spec.ts` fails a call of `bucketEndT` outside it.

Two strips can join as one band, Scan ingest above the other (`.lens-stack` in base.css, Scanner
status). The band has one outer frame, and a gutter of the page color between the strips (operator
ruling 2026-09-27). The band does not clip its overflow, because a clip cut off the top line of the
hover box (issue 1292). So the first and the last strip round the outer corners of the band. The same
test fails a copy of the band rules, and a clip on the band.

The strips of a band share one axis (issue 1292, D4 B, operator ruling on built pictures). Each strip
shows each bucket of the range up to now (`stripAxis`), and puts each count at its date (`onAxis`).
Findings, Images and Image detail put New findings under Scan ingest. That strip counts the findings
first seen in each bucket, by severity, under the filters of the screen.

A range of 2 days or less at now is exact (issue 1291). The strips send its length
(`window_seconds`), and the backend counts from now less that length. The axis starts at the hour
of that start. A longer range, or a past end, is in whole UTC days.

"Now" is one clock for all strips (`composables/useStripNow.ts`). It reads the time each minute,
so the axes of a band move together. A strip draws again only when its axis gets or loses a bucket.
The clock is the clock of the backend, from the `Date` header of each API response
(`system/serverClock.ts`). So a wrong browser clock draws the same hours.

**One chart tooltip** (issue 1272): each chart builder takes its tooltip from `chartTooltip` in
`src/charts/chartTooltip.ts`. Its formatter returns DOM nodes, never an HTML string, because the
policy of the frontend server refuses a style attribute in HTML. The text goes in with
`textContent`. The `.chart-tip` rules of base.css give the UI font and the layout: a head with the
axis label, then a row for each series with a dot, the name and the value in bold mono. The value
is a count, so it is in mono as each count of the app (§3, operator D1 on built pictures, issue
1275). A builder can give a unit, which the head shows after the axis label, for example
`14 Nov · images scanned`. Scan ingest says "images scanned" and Failed ingests "refused scans"
(operator ruling on built pictures, issue 1292). The donut row also has the share. ECharts writes its own font on the box, so `.chart-tip` sets `--font-ui` again.
Only the color of a dot comes from script. With no rows, the formatter returns an empty string, and
ECharts shows no box. Do not give `position` a named place, because ECharts then adds its arrow as
HTML. `chart-tooltip.spec.ts` fails each ECharts `tooltip:` in `src/` that is not `chartTooltip`,
and a formatter that writes a style attribute or HTML.

**Two note lines** (issue 1214): `.cap-note` is the small line under a list that stops at a limit,
for example "Showing the 90 newest of 190 tokens". `.empty-note` is the line of a list with no
rows. base.css holds their color and the size of `.cap-note`. Each component adds its own margin,
because the space follows the place of the line: under a Settings table, in a card or under a list.
`style-rules.spec.ts` fails a copy of the color or the size.

**One pair of window buttons** (operator 2026-10-29 on built pictures, issue 1053, D2 option B):
in the footer of a window, Cancel, Close or Done is `ghost`, and the button that does the work is
`primary`. `window-footer-buttons.spec.ts` reads every window footer. That test is the check, and
`ModalShell` keeps its footer slot (issue 1055, G2 option A).

**A walk reads the rendered page** (issue 1055, G3): the checks above read the source.
`tests/e2e/kit-consistency.spec.ts` goes to the sign-in page, each route of `scripts/walk.mjs`,
`/dashboards`, a finding page and an image page. It also opens the time picker, Add filter and 18
windows. It reads each text box, dropdown, search box and window footer button on the screen, and
compares its line, corner, fill and type face with the kit tokens. Then it moves the pointer over
each one, and the fill and the line must both change. It does not read the four raw fields above.
Four windows need data that the CI store does not have, and the spec names them. The spec also
counts the windows in each file, so a new window fails it until the walk opens it or the spec
names it.

## 6. Do / Don't

**Do**
- Reference tokens for every color, font, size, radius, shadow, and layout constant.
- Use `SEV_COLOR` / `CHART_SEV` / `STATE_COLOR` / `SCANNER_COLOR` from `@/styles/tokens` in script.
- Render per-scanner numbers side-by-side — **never summed, merged, or averaged** (per-scanner sacred).
- Use the real brand SVGs from `design/brand/` (dark variants in dark chrome) — never redraw them.
- Timestamps: relative text + absolute in the `title` tooltip; deadlines stay absolute.
- Print a stored value by its display name wherever it has one: a filter field carries
  `valueLabel` (finding states read `findings/stateLabels.ts`, audit actions
  `audit/actionLabels.ts`), and the rail, the pills, the saved-view summary and the chips all
  print through it. An audit row's field reads by `audit/fieldLabels.ts`, and a settings value
  kept as JSON by `audit/jsonChange.ts`, with the name and unit of its settings page. The value in the URL, the API and saved views never changes (operator
  ruling 2026-10-02, issue 674; `value-labels.spec.ts` fails a rail option with an underscore).
- Labels say what the user does or sees, not how it is built: no "lens", "selector", "append
  family" or implementation notes in a label or a hint.

**Don't**
- No raw `#hex` / `rgb()` / `hsl()` anywhere outside `styles/tokens.*` + `theme/preset.ts` (CI-enforced).
- No `font-family`/`font-size` literals — type-scale tokens only (CI-enforced).
- Never encode severity with brand colors, or brand chrome with severity colors.
- No purple/indigo defaults, no gradients, no rounded-everything, no shadow stacking outside the
  levels of §12 (tip 7) — this app has
  a specific look; PrimeVue chrome is themed through `theme/preset.ts`, don't fight it inline.
- Don't hand-roll a severity/state/scanner chip — use (or create in M9b) the shared chip components.
- Don't build the same panel/control twice: **anything that appears on two screens is built ONCE,
  owned by the first change that needs it, and imported everywhere else** — the filter module
  (one `fields` config drives both FacetRail and FilterBar, M9a), the lazy-grid adapter (M9f),
  the chip set (M9b), the banners (M9a). If you're copying a component to a second screen,
  stop and extract it instead.

## 7. Quick reference

```
Page bg:        var(--bg)              Card:          var(--card) + var(--r) + var(--shadow)
Panel/inset:    var(--panel)           Border:        var(--line)  / subtle var(--line2)
Text:           var(--ink) / var(--soft)   (--muted = decorative only, never text)
Primary action: var(--slate2), hover var(--slate)   (issue 1004; coral stays for focus and links)
Head control:   30px, var(--control-hover-line), box-shadow var(--control-edge)   (UiButton/UiSegControl `head`, issue 1039)
Role name:      roleLabel(id) from '@/lib/roleLabel': security_lead shows as "security lead"   (issue 1039)
Severity chip:  color var(--sev-critical-fg); background var(--sev-critical-bg);
                border-color var(--sev-critical-line)   (× six severities)
Chart series:   CHART_SEV.critical … (from '@/styles/tokens' — pinned to tokens.css by test)
State pill:     var(--state-open-*) etc.   Health dot: var(--health-ok-dot)
Table head:     background var(--table-head-bg); color var(--table-head-fg)
                (a note is head text after ` · `, issue 1205)
Window head:    the same band, in ModalShell only. The ✕ is on --side-control-bg   (issue 1049)
Scanner identity: var(--scanner-trivy-*) / var(--scanner-grype-*)  (tags, seg dots, mix labels,
                and on Scanner status each lane's head + table-head band: --table-head-bg takes the
                lane's -fg hue there, the one place the slate band yields — ruling 2026-09-27 on
                built A/B/C specimens; the head text stays --table-head-fg, AA-gated on both hues)
Section accent: var(--sect-*)   (sidebar group dot + head-card top bar — never text)
Mono data:      font-family var(--font-mono); font-size var(--text-mono-cell)
Focus:          outline: var(--focus-ring); outline-offset: 1px
```

### Example component pattern
```vue
<template>
  <section class="card">
    <h2>Findings by severity</h2>
    <span class="chip" :data-sev="sev">{{ sev }}</span>
  </section>
</template>

<style scoped>
/* base.css gives .card its frame. The component adds only its own padding. */
.card {
  padding: 14px 16px;
}
.chip {
  border-radius: var(--r-chip);
  font-family: var(--font-mono);
  font-size: var(--text-sm);
  text-transform: uppercase;
}
.chip[data-sev='critical'] {
  color: var(--sev-critical-fg);
  background: var(--sev-critical-bg);
  border: 1px solid var(--sev-critical-line);
}
</style>
```

## 8. Fidelity protocol — how we stop drifting from the prototype

The gates (stylelint and the style rules test) pin token *values*; they cannot see layout, icons, spacing rhythm, or
copy. Structural fidelity is a process rule:

1. **Build with the prototype open.** The reference is
   `handoff/v4/standalone/JAVV Prototype v4 (standalone).html` (open it in a browser) and its
   readable source `handoff/v4/prototype/app/*.jsx` + the CSS in `JAVV Prototype.html`. When
   building a screen/panel, extract the prototype's exact markup + CSS for that section FIRST
   (grep the class names), then port it onto tokens — don't restyle from memory.
   **Port STRUCTURE, never palette: tokens.css SUPERSEDES the prototype's colors, fonts and
   text sizes** (operator rulings 2026-07-09 — Hanken Grotesk, the AA-computed fg ramp,
   `--coral-text`, the ink-prose rule). The prototype's raw values are the *starting* promotion,
   not the current contract; a "faithful" port of its hexes would reintroduce retired,
   AA-failing colors. The contrast gate (`src/__tests__/contrast-gate.spec.ts`) enforces the
   values; this rule keeps ports from fighting it.
2. **Name the source in the PR.** A screen PR states which prototype component/classes it ports
   (e.g. "Sidebar → main.jsx `Sidebar` + `.side-*` CSS") so review can diff against it.
3. **Screenshots in every screen PR.** `/visual-test` captures the implementation; put them in the
   PR next to the prototype's rendering of the same section. (`/visual-test` captures with the
   committed rig `frontend/scripts/visual-capture.mjs`, which needs no MCP; the Playwright MCP is
   optional, for interactive checks.)
4. **Deviations are rulings, not taste.** Departing from the prototype requires a recorded reason
   (a SCREENS ruling, a shipped-backend constraint) noted in the PR — same discipline as the
   DECIDE register.
5. **Grammar substitutions need a LIVE ruling (operator 2026-07-12, M9d).** Swapping a screen's
   presentation grammar wholesale (the prototype's table → a timeline/cards/feed) is never covered
   by a written note alone — not even a note on the issue or a bolt-README `## Updates` entry: people write notes blind,
   before the thing exists, and the audit screen proved they don't survive contact with the built
   result. A substitution requires the operator ruling **against the built specimen (or an A/B)**
   at build time. When a spec note and the prototype disagree on grammar, the prototype is the
   default and the disagreement is a question for the operator, not a license to pick.

## 9. Anti-pattern detector — ruled exceptions

Run the **vendored** detector — `node .claude/skills/impeccable/scripts/detect.mjs <paths>` — as
part of the authoring loop; it reads source files directly and needs no network. **Never
`npx impeccable detect`** (ruling 2026-07-28, issue 484): npx is unpinned, and it resolved to a
cached 3.4.0 whose since-narrowed `side-tab` rule flagged `.head-card`'s inset box-shadow as an
AI side-stripe. That phantom finding cost an issue and nearly cost §9 a permanent exception row
for a rule that no longer exists. The vendored copy is version-pinned with the repo, so a finding
here means the same thing on every machine and on any future day.

Fix what it finds EXCEPT these ruled exceptions — they are deliberate contract choices, not
reflex defaults (operator ruling 2026-07-09):

| Finding | Ruling |
|---|---|
| `cream-palette` (`--bg` #efeadf / `--panel` #fbfaf6) | The warm-paper identity — deliberate palette, not a default. |
| `tiny-text 10–11.5px` on mono micro-scale | Ops-tool density (table headers, counts, chips) per the v4 scale. Body text stays ≥13px. |
| `low-contrast` white-on-coral (selected chips) | Prototype treatment; 13px/600 label, not body text. The primary and login buttons left it on 2026-10-29: they are slate (issue 1004). |
| `cramped-padding` on `tbl-wrap` | Full-bleed table inside the card is the prototype's design. |
| `layout-transition: width` on `.sidebar` | The collapse rail (226↔64px) — a deliberate layout animation: user-initiated, rare, and the standard sidebar pattern (Nuxt UI reference does the same). Nothing else animates layout except the header card stretch and the row of Needs attention below — the `t-*` classes are transform/opacity only. **Enforced, not just stated:** `style-rules.spec.ts` fails any other width/height/padding/margin or grid track (`grid-template-rows`, `grid-template-columns`) transition in `src/` (issue 484 — the triage meter had been breaking this sentence unnoticed; the grid tracks since issue 1365). |
| width animation in `composables/useStretchWidth.ts` | The header card stretch (operator decision 2026-10-17, issue 902). It runs only when a card gets wider, for `--dur-panel`, and not with reduced motion. It moves one small card, not the page. `style-rules.spec.ts` permits it in this one file, and also fails a layout animation from script (`element.animate()`) anywhere else. |
| `grid-template-rows` transition on a row of Needs attention (`components/dashboards/FleetAttention.vue`) | Ruled 2026-12-11 on the picker page (issue 1365). A change of the scanner switch adds or removes a row, and the page under the card jumped 49px in one frame. The row opens or closes its height in `--dur-panel`, and not with reduced motion. A view transition of the page was very laggy, and a slide of the blocks below with `transform` left the edge of the card to jump. A row is about 48px high, so the cost is small: the frames of the collapse took 16 to 17ms on the dev stack. `style-rules.spec.ts` permits it in this one file. |
| The genie motion `t-pour` (issue 1240, decision 5) | Ruled 2026-11-17 on built videos: the four popovers open in 380ms (`--dur-pour`), a duration outside the two of §4, and animate `clip-path` next to `transform` and `opacity`, in a motion class of their own. It changes no layout. `style-rules.spec.ts` fails a `clip-path` motion outside `@keyframes pour` in base.css, and `page-motion.spec.ts` holds its tokens and its reduced-motion off switch. |
| No keyboard way to move a dashboard panel (issue 440, R11) | Ruled 2026-10-24 with R10 and Q5: in edit mode a user moves a panel with the mouse, on gridstack, and nobody resizes a panel. The Move tab is a button, so it takes focus, but no key moves the panel. The width and the height are in the panel settings, which the keyboard reaches. gridstack runs with `animate: false`, so the other panels jump to their places and no layout animation is added to the ruled ones above. |
| `ai-color-palette` purple/violet | The `--scanner-grype-*` identity tokens (chip language A) — Grype's brand tone, deliberately distinct from Trivy's teal. Fires on every dump because tokens.css ships globally; not an accent choice. |

Everything else it flags (real contrast failures, hierarchy problems) gets fixed or gets its
own row here — never silently ignored.

## 10. Panels are catalog lenses — build the new ones self-contained (#440)

§6 already says a surface used twice is built ONCE. That rule fires on the *second* screen. This one
fires on the *first*, because the dashboards (#440) need panels to be portable, and
a panel is only portable if it can render somewhere its author never saw.

**What counts as a lens.** An agg-backed visual surface that could plausibly sit on a user-composed
dashboard: charts, stat boards, activity histograms, leaderboards, the trend strips
(`IngestLens`, `AuditLens`, `ContributorsLens`, StatBand, the top-components and riskiest-images
boards). **Not** lenses, and out of scope here: kit controls, modals, form rows, table cells, the
filter module — those are §5's territory and stay props-driven.

**The contract for a NEW lens**

- Takes `(cluster_id, T, params)` and **owns its own aggregation fetch**. `params` comes from the
  shared filter vocabulary, never a bespoke per-lens query shape.
- Renders standalone. No reliance on host state, host-fetched data, or the host having already
  resolved a range, a scope, or a scanner set.
- Server-side everything still holds: the lens issues an aggregation, it does not receive rows and
  count them.
- Carries its own loading, empty and error states, because on a composed page nobody else will.

**The real trade-off.** Host-fed panels are not a mistake, and the existing ones are correct as built.
Feeding several panels from one response is why per-scanner numbers on a screen cannot disagree with
each other: one response, no second fetch (`ContributorsLens` says exactly this in its header). A
self-contained lens gives that up — two lenses on one page can be a few hundred milliseconds apart.
That is the price of composability and #440 accepts it deliberately: the guarantee that matters is
per-scanner *never merged*, not per-panel simultaneity. Where a screen genuinely needs two panels to
agree to the row, keep them host-fed and say why in a comment.

**Do not refactor the existing lenses opportunistically.** #440 moved the lenses of that time onto
this contract in its first slice, deliberately and with its own tests. Converting one in passing,
inside an unrelated PR, is a review failure for the same reason any drive-by refactor is. This
section governs what you *add*.

**The catalog is the registry (#440).** `src/dashboards/catalog.ts` lists every panel a user can
put on a dashboard: an id that never changes once shipped (saved dashboards and the backend name
it), a name, a group (Findings, Scanners, People), one line that says what it shows, the
component, a default width (half or all of the two columns), the heights it can take, and if the
dashboard's scanner switch applies. Its `props(ctx)` turns what a dashboard knows (cluster, T,
window, scanner, height) into that component's own props, so a lens keeps the props its screens
already pass. A table panel takes its rows a page from its height (`TABLE_ROWS`, sizes the shared
GridPager offers). A lens that a screen feeds today keeps that feed and gains a second way in: it takes the screen's
data when it is passed, and reads its own when it is not (Overview passes one findings facets
read to the stat bands, Package type and Per namespace; Contributors passes the Handled findings
strip its series). The screen sends the same requests as before and its panels still agree, and
on a dashboard the panel stands alone. `composables/useFindingsFacets.ts` is that second way for
the facets panels: panels that ask for the same cluster and T while a read is open share it.
A lens with no card of its own sets `framed`, and the dashboard puts it in
`components/dashboards/PanelFrame.vue`, which never clips: each card draws its own `--shadow`
outside its box. `panel-catalog.spec.ts` mounts every entry alone, with only a cluster and its
settings, and fails one that does not send its own request or lacks a loading, empty or error state.
A new lens conforms to the contract, lives where it is used, and joins the catalog when a user
should be able to put it on a dashboard.

## 11. Keeping this file accurate

This file mirrors `tokens.css` — when a token is added/renamed, update both in the same PR (the
tokens unit test pins `CHART_SEV` to the CSS; the M9a DoD spot-check is "every token family in the
CSS has a table row here"). Values were promoted once from `handoff/v4/docs/DESIGN_SYSTEM.md`;
don't re-promote — evolve the tokens.

## 12. The design laws and the practical tips (operator ruling 2026-12-09, issue 1347)

The operator gave two lists: 20 design laws and 20 practical design tips. Each UI change follows
them, as it follows the sections above. A review compares a changed screen with the two tables.
A gap on a screen that a change does not touch stays until a change touches that screen. Do not fix
it in passing (§10 has the same rule for lenses).

Where an item and an older ruling disagreed, the operator ruled on 2026-12-09 (issue 1347,
comments 7558351793 and 7559700743). The rulings are in the tables.

### The 20 design laws

| # | Law | What it asks of JAVV |
|---|---|---|
| 1 | Aesthetic-usability effect | A screen that looks finished feels easier to use. Each control has all its states, and each edge sits on whole pixels. |
| 2 | Law of proximity | Items that belong together sit close together. A larger gap separates two groups. A gap can do the work of a border. |
| 3 | Von Restorff effect | The item that differs is the item that people remember. Give a view one accent. Severity colors are for data only (§2). |
| 4 | Zeigarnik effect | People remember work that is not finished. Show open work where the user looks: the findings left to triage, an export that runs. |
| 5 | Tesler's law | Some complexity cannot go away. JAVV carries it, not the user: the server counts, and the defaults choose. |
| 6 | Law of Prägnanz | People see the simplest shape. Use few boxes, borders and lines. |
| 7 | Serial position effect | People remember the first and the last items. Put the item that people use most first. Put the user and the account last. |
| 8 | Progressive disclosure | Show what most users need. Put the rest behind a menu, a "more" control or a detail page. |
| 9 | Law of common region | Items inside one frame read as one group. Give a group one container, not a box for each item. |
| 10 | Goal-gradient effect | People go faster near a goal. Show the progress of long work: an export, a bulk triage, the steps of a setup. |
| 11 | Law of similarity | Items that look alike read as one kind. One kind of control has one look (the kit, §5). Two kinds look different. |
| 12 | Recognition over recall | Show the choices. Do not make people remember them. A menu lists its values with their counts. A filter shows that it is on. |
| 13 | Pareto principle | A few actions get most of the use. Give them the first place and the shortest path. |
| 14 | Occam's razor | Of two designs that do the job, choose the simpler one. Drop each element that adds no meaning. |
| 15 | Parkinson's law | A task takes the time that it gets. Give a task the fewest steps, and fill in what JAVV already knows. |
| 16 | Uniform connectedness | A shared line, fill or frame joins items more strongly than closeness alone. Use it for items that work together. |
| 17 | Paradox of the active user | People start at once and do not read the manual. Each screen works without the Guide. A hint sits next to its control. |
| 18 | Cognitive load | Each extra item costs attention. Keep the choices on one screen few. Group them, and hide the rare ones (law 8). |
| 19 | Default effect | Most people keep the default. Choose safe and useful defaults, for example the Paths column on and the range "Last 30 days". |
| 20 | Peak-end rule | People judge a task by its best moment and its end. A long action ends with a clear result: a toast, a finished state. |

### The 20 practical tips

| # | Tip | What it asks of JAVV |
|---|---|---|
| 1 | Left-align long text | Text of more than two lines aligns left. Only a short title or an empty state can be centered. |
| 2 | Text fills half the button | The text of a button is about half the height of the button. A 30px head button takes 12 to 13px text. |
| 3 | Keep body text regular | Body text is weight 400. Bold is for titles and for one word or number that must stand out. |
| 4 | Tint your grays blue | **Ruled: text and lines only.** Each gray of text, lines and icons tints toward the slate blue. The warm paper surfaces (`--bg`, `--panel`) stay warm (§1, §9). Built 2026-12-10 (issue 1347): the text and icon grays were already at the slate hue. Six lines moved to it at their old lightness: `--line`, `--line2`, `--control-hover-line`, `--facet-check-line`, `--fpill-line` and `--add-filter-line`. The meter track and the status colors stay. The warm text of the slate sidebar (`--side-brand-fg`, `--side-on-fg`) stays, as a part of the chrome (operator, 2026-12-10). |
| 5 | Keep Delete far from Save | A destructive action never sits next to the main action. It asks for a confirmation. |
| 6 | Tight headline line height | A heading takes a line height of 1.1 to 1.25. Body text takes about 1.5. |
| 7 | Layer your shadows | **Ruled: layered shadows at every level.** The levels are cards and lenses, menus and popovers, windows and toasts, buttons, and the edges of scroll areas. Each level has a hairline contact layer. Its other layers double their offset and blur. They take the slate hue, and the light comes from above. This replaces "nothing heavier" (§4) and "no shadow stacking" (§6). For the bordered buttons, it also replaces the no-blur clause of issue 1039 (§5). For the primary button, it replaces the flat fill of 2026-07-17 (§2). Issue 1347 put the values in `tokens.css`, with one token for each level (§4). |
| 8 | Use sentence case | **Ruled: words only.** Titles, buttons, menu items, labels and messages use sentence case. The small uppercase mono labels stay, because they are a type style: table heads (ruling B2), filter labels, sidebar group labels and menu heads (§3). |
| 9 | Tint text on color | Text on a colored fill takes a dark tone of that hue, not a gray (the `-fg` tokens of the chips, §2). |
| 10 | Align on the baseline | Items of different sizes in one row align on the baseline of their text, not on their centers. |
| 11 | Labels, not placeholders | A form field has a visible label (`UiField`). A placeholder only gives an example. A search box with an icon and an `aria-label` is the one exception. |
| 12 | One hue per color | A color family keeps one hue and changes only its lightness, as the severity tokens derive from their `-solid` (§2). |
| 13 | More padding on the sides | A button, a chip or a field has about twice as much padding on the sides as on the top and bottom. |
| 14 | Say what buttons do | A button says what it does, with a verb and its object: "Export CSV", "Save view". Never "OK" or "Submit". |
| 15 | More space above headings | A heading sits closer to its own content than to the section above it. |
| 16 | Mute colors in dark mode | JAVV has one light theme (§1). On the dark slate chrome (the sidebar, the top bar, the table heads), use muted and lighter tones, not the full fills of the paper. |
| 17 | Right-align numbers | A table column of numbers aligns right, in mono with tabular figures, so that the digits line up. |
| 18 | Gap = small text's height | The base gap inside a group is about the height of the small text (`--text-sm`, 11px): 8 to 12px. |
| 19 | Add a CTA to empty states | When the user can act, an empty state (`EmptyState`) gives one button for the next step. |
| 20 | Bigger landing page CTAs | JAVV has no landing page. On the first-run screen and the home page of the docs site, the main action is the largest button. |
