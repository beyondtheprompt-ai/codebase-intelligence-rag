---
name: concordance-ui
description: The Concordance design system for this repo's frontend — palette with measured contrast, type roles, surfaces, layout rhythm, component recipes, and copy rules. Use whenever creating or changing anything under frontend/ (components, pages, globals.css), and when reviewing UI work. Covers "make this look professional", "build the dashboard / file tree / code viewer", "style this", Phase 8 UI work.
---

# Concordance UI

## Read this first

**The visual identity is already decided** (pinned 2026-08-27, mockup approved). Your job is to
*apply* it, not to invent a new direction. If the generic `frontend-design` skill is also loaded,
skip its "commit to a BOLD aesthetic direction" step — that decision is made. Its craft advice
(typographic care, no templated AI aesthetics, motion spent on high-impact moments) still applies,
inside the constraints below.

**What the design encodes.** CLAUDE.md rule 6: retrieval finds the evidence, the LLM only explains
it. So the interface separates the two physically — explanation is serif prose on a light ground,
evidence is monospace on a dark pane, and one amber thread connects a claim to its source. Every
styling decision should keep that legible. A change that blurs commentary and evidence is wrong even
if it looks good.

## Tokens

Defined in [frontend/app/globals.css](../../../frontend/app/globals.css) under `@theme`, so they are
available as Tailwind utilities (`bg-porcelain`, `text-graphite`, `border-hairline`, …).

| Token | Hex | Only ever used for |
|---|---|---|
| Porcelain | `#F0F1EC` | the page ground |
| Graphite | `#232823` | ink; the primary button fill |
| Chamber | `#161B19` | **the code surface, nothing else** |
| Marker | `#E9A83B` | **citations and evidence, nothing else** — never a button, never decoration |
| Verdigris | `#4E8A76` | status, success, graph accents |
| Hairline | `#DADCD1` | borders and rules |

Two derived inks exist because the raw accents fail contrast on the light ground (numbers below).
Add them to `@theme` when you first need amber or verdigris as *readable text on porcelain*:

```css
--color-marker-ink: #956411;    /* amber @ 4.5:1 on porcelain — small text, links */
--color-verdigris-ink: #447866; /* verdigris @ 4.5:1 on porcelain — status text   */
```

Marker `#E9A83B` stays as-is on Chamber (8.4:1) and as a fill or rule on light surfaces.

## Contrast — measured, not guessed

Ratios for `graphite` at opacity over porcelain. **AA needs 4.5:1 for text under 24px** (or 18.7px
bold), 3:1 for icons, borders and other non-text UI.

| Utility | Ratio | Verdict |
|---|---|---|
| `text-graphite` | 13.2 | ✅ |
| `text-graphite/85` | 8.5 | ✅ |
| `text-graphite/75` | 6.2 | ✅ |
| `text-graphite/70` | 5.3 | ✅ — **the floor for any real text** |
| `text-graphite/60` | 3.9 | ⚠️ decorative only |
| `text-graphite/55` | 3.4 | ⚠️ borders and icons only |
| `text-graphite/45` | 2.6 | ❌ never for text |
| `text-graphite/35` | 2.1 | ❌ |
| `text-marker` on porcelain | 1.8 | ❌ use `marker-ink` |
| `text-verdigris` on porcelain | 3.5 | ❌ for text; ✅ as a rule or dot |

The Phase 1 UI uses `/45` and `/35` for labels and meta lines — that is a defect carried over from
the mockup, not a style choice. When you touch a component, raise its muted text to `/70`; the
hierarchy survives, because size, weight and case are doing most of the work anyway.

Never encode meaning in colour alone. The amber marker also carries a number; a status colour also
carries a word.

## Type

Three faces, three jobs — never mix them up.

| Face | Utility | Job |
|---|---|---|
| Martian Mono 700–800 | `.wordmark`, `.label`, `font-display` | wordmark, section labels, button text |
| Source Serif 4 | `.prose-answer` | **answer prose only** — the one serif surface in the product |
| IBM Plex Mono | `font-code` | everything that is code, a path, a number, or data |

Scale: display 1.125rem · labels 0.625rem uppercase tracked `0.14em` · prose 1.0625rem at 1.7 ·
body-code 0.875rem · meta 0.6875rem · micro 0.625rem. Add a step only if none of these fit.

`tabular-nums` on every number that can change (counts, line numbers, percentages, durations) so
digits do not jitter. `break-all` on file paths; they must never force a horizontal scrollbar.

## Surfaces and elevation

This is a flat, print-like identity: **no drop shadows, no blur, no glass.** Depth comes from
borders and ground contrast.

- Card / panel: `border border-hairline bg-white/55` (≈ `#F8F9F6`), square corners.
- Recessed / quiet: no border, `bg-white/40`.
- Emphasis rail: a 2px left border (`border-l-2 border-graphite/25`), used for the asked question
  and for error text. It costs nothing and reads as a margin note, which suits the product.
- Radius: `0` everywhere except inline code and chips, which get `rounded-sm` (2px).
- Chamber is the code pane and nothing else. No dark headers, no dark cards, and no dark mode — a
  light/dark toggle would destroy the light-prose / dark-evidence contract. Do not add one.

## Layout

- Page: `mx-auto max-w-6xl px-6`; sidebar/main split `lg:grid-cols-[19rem_minmax(0,1fr)]`.
- **Always `minmax(0,1fr)` and `min-w-0` on grid or flex children** that can contain code or paths.
  The default `min-width:auto` is what silently produces a sideways-scrolling page here.
- Spacing is a 4px scale. Rhythm in use: `gap-1.5` inside a group, `gap-6` between groups, `gap-9`
  between exchanges, `gap-10`/`gap-12` between the two columns.
- Density: this is a professional tool. Dense controls, generous prose. Do not pad the chrome out to
  marketing-site proportions.
- Every scrollable region owns its own `overflow` container; the page body never scrolls sideways.

## Component recipes

**Primary button** — `border border-graphite bg-graphite px-6 py-2.5 font-display text-[0.6875rem]
font-bold tracking-[0.14em] text-porcelain uppercase`; disabled at `opacity-35` with
`cursor-not-allowed`. **Quiet button** — same geometry, `border-hairline bg-transparent
text-graphite/75`, hover `border-graphite/50`. There is no third button style, and no button is ever
amber.

**Input** — `border border-hairline bg-white/70 px-3 py-2.5 font-code text-sm`, focus
`border-graphite/50` *plus* a visible ring (see the motion skill). Placeholder at `/45` is
acceptable because a placeholder is not content — the real label is the `.label` above it.

**Source chip** — `path:start–end · symbol`, identical in every context (answer, list, log, code
viewer), produced by `formatCitation` in [frontend/lib/types.ts](../../../frontend/lib/types.ts).
Never invent a second citation format.

**Stat** — a `.label` over a `font-code tabular-nums` value. Unknown values render `—`, never `0`.

**Status line** — fact plus timestamp ("Indexed · 12 min ago"), never reassurance ("Hang tight!").

**Code pane (Phase 8)** — Chamber ground, Plex Mono, porcelain text at 15.4:1, line numbers at
`porcelain/45`, the cited range marked with a 2px amber left rule and `bg-marker/[0.10]`. The pane
scrolls; the page does not.

**Every data component ships five states**: empty, loading, error, partial/truncated, ready. The
existing page models this ("No sources", "context truncated") — keep it up. Empty states say what to
do next; error states show the actual message, not a friendly substitute.

## Copy

Buttons name the action: *Ask*, *Index repository*, *Re-index*. Sentence case in prose, uppercase
only in `.label`. No exclamation marks, no first person from the product, no emoji anywhere in the
UI. Numbers carry units ("231 chunks", "3.2 s"). Say "sources", not "documents".

## Never

Gradients (the ingestion barber-pole is the single exception) · drop shadows · purple · pill or
rounded buttons · icon fonts or emoji as icons · a spinner · Inter / Roboto / system-ui · a dark-mode
toggle · amber on anything that is not evidence · Chamber on anything that is not code · a second
citation format.

Icons, where genuinely needed, are inline SVG, 1.25px stroke, `currentColor`, 16px. No icon library
without asking first — adding a dependency is a pinned-stack decision (CLAUDE.md).

## Related

- Motion, hover/focus, loading choreography → the `concordance-motion` skill.
- Before calling UI work done → the `ui-polish-pass` skill.
- Charts (Phase 8 architecture graph, language stats) → the `dataviz` skill, then re-map its palette
  onto these tokens: verdigris → graphite → marker-ink as the categorical ramp.
