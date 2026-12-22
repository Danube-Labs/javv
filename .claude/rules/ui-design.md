---
paths:
  - "frontend/src/**/*.vue"
  - "frontend/src/**/*.ts"
  - "frontend/src/**/*.css"
  - "frontend/DESIGN.md"
---

# UI: the settled choices (binding — `frontend/DESIGN.md` is the contract)

Loaded only when you touch frontend source. `frontend/DESIGN.md` remains the contract;
this is the always-check-first digest of it.

Every line here was ruled on once and cost a rebuild to learn. Re-deciding any of them needs a live
operator ruling on a **built specimen** (DESIGN.md §8.5), not an argument in a PR.

**The design laws and the practical tips (operator ruling 2026-12-09, issue 1347)**
`frontend/DESIGN.md` §12 holds two lists: 20 design laws and 20 practical tips. Each UI change
follows them, and a review compares a changed screen with them. Fix a gap only on a screen that
the change touches. Three tips have rulings:
- Tip 4, tint your grays blue: text, lines and icons only. The warm paper surfaces stay. Six line
  tokens take the slate hue after issue 1347. The warm text of the slate sidebar stays (chrome).
- Tip 8, use sentence case: words only. The small uppercase mono labels stay.
- Tip 7, layer your shadows: each level gets layered shadows and one token (DESIGN.md §4 table).
  They replace the no-blur clause of issue 1039 for the bordered buttons and the flat
  primary of 2026-07-17. A new surface takes the token of its level, never a shadow of its own.

**Two rules of issue 1347 (operator, 2026-12-10)**
- A button takes the font family of its parent (`button { font-family: inherit; }` in base.css).
  Do not set a font family on a button to get the UI face back.
- A transition or an animation takes its duration from `--dur-*`, never from a number. A loop
  (`infinite`) keeps its own time. Each transition takes the curve `var(--ease-out)` too. A
  transition with no curve fails. `style-rules.spec.ts` fails a number and another curve.

**The shell of issue 1347 (operator rulings 2026-12-09 and 2026-12-10, DESIGN.md §4 and §5)**
- The top bar is the slate, 57px with its line, as the sidebar head. The cluster and the time sit
  at the left, and the search sits in the middle (320px at most). The bell and the avatar sit at the
  right. The bar names no page.
- The cluster switcher, the time picker and the search wear `.bar-control` (base.css). A component
  adds its layout and never sets a value of the skin again, also not in a state rule
  (`top-bar.spec.ts`). A named variant, such as `.time-range-hist`, can set its own rim and text.
- A cluster glyph is `components/chrome/ClusterGlyph.vue`. Never draw a glyph of your own. Give it
  the `cluster_id` (`id`), so it takes the tone of the cluster. `small` gives the 24px glyph of a menu.
- The menu of the clusters is `components/chrome/ClusterMenu.vue`, and the top-bar switcher opens it.
  Never build another list of clusters. A dashboard has no cluster button in its head (2026-12-22).
- The state dot of the cluster reads `stores/freshness.ts`, which the freshness banner fills. Do not
  send a second freshness read for it.
- The collapse button of the sidebar is the first item of its head in the two states (option C).

**All clusters and the count of issue 1347 (operator rulings 2026-12-10, DESIGN.md §4 and §5)**
- All clusters shows one card for each cluster (`FleetCards.vue`), with a dashed box for each
  scanner. Never merge the two scanners in a card. A card has three link layers: the name covers the
  card, a box covers itself, and the count links sit above the box (`fleet-cards.spec.ts`).
- A card does not lift. A press sinks the card 1px, and a count link or a foot link 1px (2026-12-11),
  through the `.press-card` and `.press` skins.
- Needs attention (`FleetAttention.vue`) reads the rows of the cards (host-fed, §10). It is amber
  only with an item. The order is KEV, critical, stale, then a failed read (2026-12-11). A row can
  come or go on a change of the scanner switch, or with new data. It then opens or closes its height
  in `--dur-panel` (issue 1365, a ruled layout motion of §9). The words of a row that stays fade through
  (`FleetAttentionText.vue`). It does not pulse or blink.
- A number of a numbers strip is `UiCountTo`, in `--dur-count`. Do not count in a view of your own.
- On a change of the scanner switch, the boxes of a card fade through (`useFadeThrough`, issue
  1365). A box that stays keeps its numbers, and a new box counts up from 0 (Q1 B).
- A severity as a letter tag is `SevLetter` (components/chips), never a tag of your own.

**Where the grammar comes from — three sources, in this order**
1. **The prototype** (`handoff/v4/` jsx + `handoff/docs/SCREENS.md`) is the reference point for a
   screen's composition. Build with it open; a screen's grammar is the prototype's (§8). It is a
   *reference point, not a 1:1 contract* — deviate deliberately, not by forgetting to look.
2. **[ui.nuxt.com](https://ui.nuxt.com)** and **[framework7.io](https://framework7.io)** — the two
   design references, used the same way: borrow **composition grammar** (how a panel, a form row, a
   command palette is assembled) *and* **transition/animation style**, then re-express both in JAVV
   tokens. **Never the library itself**, never its colors or type. Framework7 is the stronger source
   for motion — press feedback, sheet/slideover entrances, the feel of a transition — which is
   exactly where a screen most often feels unfinished. Land what you borrow on the **existing** motion
   layer rather than a new curve: `t-pop` = floating panels (dropdowns), fade + 4px rise,
   quick both ways; `t-pour` = the genie of the four popovers with an arrow (the Triage panel,
   Panel filters, Panel settings, the package menu), a ruled exception of DESIGN.md §9 (issue
   1240), not a motion for new panels; `t-fade` = banners and in-flow appearances, crossfade only, **never animate
   height**. Page entry is in the shell, not in the views: `.page-motion` on the main area fades
   each new block in and raises the outer ones 6px (issue 902), so a view adds no entry motion
   of its own. DESIGN.md §9 permits three layout animations. They are the sidebar collapse,
   the header card stretch (`composables/useStretchWidth.ts`) and the row of Needs attention that
   opens or closes (issue 1365). A grid track transition counts as layout too. Skeletons are shared: the pulse is `.skel` + `@keyframes skel-shimmer` in base.css,
   composed by `UiSkeleton` — a view that grows its own shimmer fails the style rules test.
   The sign that the app works after a click is the top bar's `UiLoadingBar`, fed by
   `system/pendingWork.ts` (issue 902): an API request or a page change counts by itself, so a
   view adds no loading sign of its own for it.
3. **`node .claude/skills/impeccable/scripts/detect.mjs <changed files>`** — the VENDORED detector,
   pinned with the repo. **Never `npx impeccable detect`**: unpinned, and a stale cached version
   once invented a finding that nearly bought §9 a permanent exception row (issue 484). Plus the
   `.claude/skills/impeccable` skill for critique/typography/layout. §9 of DESIGN.md lists the **ruled
   exceptions** — those are settled; don't relitigate them each pass.

**Color — pick from the right bucket; the wrong bucket is a bug (DESIGN.md §2)**
- **Brand** (`--coral --amber --teal --slate*`) = chrome, active nav, focus, links. The primary
  button is **slate**, not coral (issue 1004, 2026-10-29). Coral and amber must **never** encode
  severity. Teal is info only.
- **Severity** (`--sev-<level>-{fg,bg,line,solid}`) = **data only**, six D46 canonicals
  (`critical high medium low negligible unknown`). `negligible` is muted, **never red**. From script
  use `SEV_COLOR` / `CHART_SEV` from `@/styles/tokens`, never a literal.
  `-bg`/`-line` are **derived** from that level's `-solid` (10%/30% flattened) — never hand-picked pastels.
- **Status** (`--state-* --health-* --kev-* --scanner-{trivy,grype}-* --scope-*`) = workflow state,
  health ramp, KEV, scanner tags. State pills read **quieter** than severity by design.
- **Identity** (`--cluster-1` to `--cluster-8`) = which cluster it is, never a severity or a state
  (issue 1409, A3). Take the tone with `clusterToneClass()` of `lib/clusterColor.ts`, from the
  `cluster_id`, never from the name.
- No raw hex in components. AA contrast is the floor, not a target.

**Type — two families, fixed scale (§3)**
**Hanken Grotesk** (`--font-ui`) for all UI text; **Spline Sans Mono** (`--font-mono`) for code-like data:
CVE ids, versions, namespaces, image refs, counts, timestamps, table headers, ids. No third family,
no ad-hoc sizes — use the scale tokens (`--text-page-title`, `--text-card-title`, `--text-body`, …).
Both are served by the app (`src/styles/fonts.css`, Fontsource); a font host link fails `index-html.spec.ts`.

**Reuse before building — the kit already solves most of it**
`components/ui/` (UiButton · UiField · UiTextBox · UiTextArea · UiSelect · UiSearchBox · UiDropdown · UiSegControl · UiToggleGroup · UiDateTime · UiCopyButton · ModalShell ·
SlideoverShell · PopoverShell · UiCloseButton · ToastStack · EmptyState · UiSkeleton · UiLoadingBar · AppIcon · SectionNav · RowLink · UiCountTo), plus `components/chips/`, the M9a filter module,
the shared table skin + GridPager, and the stat-band skin (`.stat-band`/`.stat-cell` in base.css,
composed by `components/overview/OverviewStatBands.vue` — it is a skin, not a kit component).
A **text box or dropdown** is a kit piece: `UiTextBox`, `UiTextArea`, `UiSelect` (issue 1055),
`SettingsInput` or `UiDateTime`. They wear the base.css skins `.set-input` / `.set-select` (issue
1050). A window never styles a box of its own, and neither do the form fields outside windows
(issue 1053). ESLint refuses a raw `input`, `select` or `textarea` outside `components/ui/`. The
four places that keep one say why in the disable comment (issue 1055). A **search box** is
`UiSearchBox` on the base.css skin `.search-box` (`card` is the `.facet-search` card over a filter list). A **card frame** is `.card`, a **card
heading** is `.card-head` with its `h2`, and a **menu panel** is `.dd-menu` with `.dd-head`: base.css
skins that hold the shared values (issue 1181). So are a **data cell** `.mono-cell`, an **empty
table line** `.empty-row`, a **screen head** `.screen-head` with its `.head-actions`, and a **strong
cell** `.tbl .strong` + `.tbl td.strong` (issue 1190). A component adds its padding, alignment or
side, and never sets a shared property again (the style rules test fails a copy of the exact
property name, not a shorthand; an empty row may keep its padding and a screen head its bottom
margin; for the strong cell it fails only a `color` in a component `.strong` rule). The **Settings
column** `.stack`, its **scope line** `.scope-src`, the **row buttons** `.row-actions` and the
**filter row** `.facet-row` (check box, selected state, hover), the **card title band**
`.panel-band` and the **first-run text** `.first-run` are base.css rules too (issue 1190). So is a
**chart strip** above a table: `.ingest-lens` with `.il-quiet`, `.il-head`, `.il-title`, `.il-sub`
and `.il-empty`. These rules hold only what all five strips share. A click on its bar calls
`useBucketRewind`, never its own `bucketEndT` (issue 1197). The **note lines** `.cap-note` (under
a list cut at a limit) and `.empty-note` (a list with no rows) hold their color, and the size of
`.cap-note`, in base.css. A component adds only its margin (issue 1214). A **window footer** is a `ghost` Cancel,
Close or Done and a `primary` main button (issue 1053, D2 option B).
Paging behind GridPager is two composables, never a hand-written stack: `useCursorPager`
(server `next_cursor` paging — the findings/audit stores, ImageFindingsPanel, IngestFailuresTable)
and `usePagedSlice` (a bounded row set the client already holds — saved views, a finding's
Activity/Affected cards, DecisionsCard, the ranked cards, the leaderboard, the scan runs and the
Settings lists; `keepPage` keeps the page when an action reads the list again, issue 1190).
A number format function is `fmt` and a day label is `dayLabel`, both in `lib/format.ts`;
`shared-helpers-guard.spec.ts` fails a copy of their bodies in the copied shape, or a `setSize` of
its own (issue 1190). It does not catch other shapes of the same work.
Backend: `query/paging.py` + the bulk helpers.
**Grep first.** A raw parallel implementation of a solved surface fails review.
**Screen head controls** take `head` (`UiButton`, `UiSegControl`): one 30px height, the darker
line and the control edge `--control-edge` (issue 1039, option D): a 1px edge with one close layer
under it after issue 1347. Never the soft blurred lift of issue 1004, and never a `:deep` restyle
in the view. **Role ids** show through `roleLabel()`
(`@/lib/roleLabel`): `security_lead` reads "security lead", and the id stays the value.
A **note in a table head** is head text after ` · `, as `Severity mix · Trivy`: no element of its
own, no chip or button in a head (issue 1205, option C). `--soft` on the slate band is 2.19:1.
**Window heads** are the slate band of the table heads, owned by `ModalShell` (issue 1049). A
window never restyles its head, and the ✕ takes the sidebar's on-slate control colors.

**Building a NEW agg-backed panel (chart, board, histogram, leaderboard)** — it is a *lens*, and
lenses are built self-contained: `(cluster_id, T, params)` in, owns its own aggregation fetch, its
own loading/empty/error states, no reliance on host state. The dashboards (issue 440) put the
panels of `src/dashboards/catalog.ts` on that contract, so a host-fed panel cannot go on a dashboard.
Full ruling incl. when host-fed is still right: **DESIGN.md §10**. Don't convert a host-fed panel
in passing.

**Non-negotiable behaviours**
- **Visual feedback is a MUST**: every interactive element ships hover (**wash + border**, never
  border-only), pressed, and focus states. Rows get the hover wash too.
- **One press (issue 1409, operator 2026-12-21)**: each button and each surface that a user presses
  sinks 1px through the `.press` skin of base.css (`--press-shift`). `UiButton` wears it, and the
  primary adds its 97% and ring. A card that its link covers takes `.press-card`. Never write a
  press that moves an element in a component: `style-rules.spec.ts` fails it. Rows that open
  something, menu rows and sidebar items sink too (2026-12-22). A press of a control inside a row
  sinks that control only. A new button or link with no press fails `press-surfaces.spec.ts`. The
  options of a switch, drag handles and links inside a sentence do not sink.
- Every screen needs its **loading, empty and error** states — `EmptyState` exists for this.
- **Server-side everything**: a count or a page is an OpenSearch aggregation, never client math.
- After any design pass on a view, **`wc -l` it**. Passes accrete markup; crossing ~500 lines means
  extracting self-contained panels in the **same PR** (DataOpenSearchView hit 721 before anyone looked).

**Rendering + charts (was mis-scoped into the backend rule; it belongs here)**
- Lazy **server-side** `DataTable` — never client-side paging over a full result set.
- `shallowRef` + `markRaw` for ECharts options/instances; **manual** ECharts module imports
  (no full-bundle import).
- Test the option-builder and the emitted query params as **pure units**, not through the DOM.
- A chart tooltip is `chartTooltip` (`charts/chartTooltip.ts`): DOM nodes, never an HTML string
  formatter. The policy of the frontend server refuses a style attribute in HTML (issue 1272).
