---
name: concordance-motion
description: Motion and interaction rules for the Concordance frontend — duration and easing tokens, the citation-thread choreography, hover/focus/press states, entry and stagger, loading and streaming behaviour, expand/collapse, scroll, and reduced-motion. Use when adding or changing any animation, transition, hover or focus behaviour, drag, or interactive state under frontend/. Covers "make it feel smooth", "animate this", "the UI feels static or janky".
---

# Concordance motion

## The principle

Motion in this product **explains a relationship or a state change, or it does not ship.** This is an
evidence tool: a lawyer's reading room, not a landing page. Delight comes from things responding
instantly and landing exactly where you expect, not from things sliding in.

Three questions before writing a keyframe:

1. What did just change, and would the user otherwise miss it?
2. Does the movement point at the thing that changed, or away from it?
3. Would the interface be worse if this were instant? If not, make it instant.

The one place motion is *the* feature is the **citation thread** — the link between a claim and its
source. Spend the animation budget there.

## Tokens

Copy [tokens.css](tokens.css) into [frontend/app/globals.css](../../../frontend/app/globals.css)
once (it appends to the existing `@theme` block and the reduced-motion guard), then use the
variables — never hand-written durations.

| Token | Value | For |
|---|---|---|
| `--dur-instant` | 90ms | press feedback, hover on a small control |
| `--dur-quick` | 160ms | colour, opacity, border, most state changes |
| `--dur-base` | 240ms | element entry, expand/collapse, chip reveal |
| `--dur-slow` | 400ms | pane and route transitions, code-viewer reveal |
| `--ease-out` | `cubic-bezier(.22,.61,.36,1)` | anything entering or settling |
| `--ease-in-out` | `cubic-bezier(.65,0,.35,1)` | anything moving from A to B |
| `--ease-snap` | `cubic-bezier(.2,0,0,1)` | the citation thread; fast start, hard stop |

**Nothing exceeds 400ms.** No spring, bounce, elastic or overshoot easing anywhere — overshoot reads
as toy, and this product is asking to be trusted about someone's source code.

Distance budget: translate ≤ 8px. Never scale text. Scale only non-text affordances, never past
`1.02`. Opacity may go to 0, position may not go far.

## The signature: the citation thread

Hovering **or keyboard-focusing** either end of a citation lights up the whole thread at once —
amber superscript in the prose, its source chip, and (Phase 8) the line range in the code pane.

- Both ends respond in the **same frame**, `--dur-quick`, no stagger and no delay. A delay here
  breaks the illusion that they are one object.
- The highlight is `background-color` and `border-color` only. The marker does not grow, the chip
  does not lift, nothing moves — movement would imply the source changed, and it did not.
- Hover and `:focus-visible` produce **identical** highlighting. Keyboard users get the signature
  feature too; this is not optional.
- Clicking a chip scrolls the code pane to the range with `scrollIntoView({ block: "center" })` and
  flashes the range once: `--dur-slow`, amber at 18% → 10%, no repeat.
- Amber appears on hover only where amber already belongs. Never light up a non-evidence element in
  amber because it happens to be near one.

## State feedback

| State | Response |
|---|---|
| Hover (control) | `--dur-instant`, border or opacity only |
| Press | `--dur-instant`, `opacity: .85`; no scale-down, no ripple |
| `:focus-visible` | `outline: 2px solid var(--color-graphite); outline-offset: 2px` — **never** `outline:none` without a replacement, and never a focus style that only appears on mouse |
| Disabled | `opacity-35`, `cursor-not-allowed`, no transition on entry to disabled |
| Busy | the control keeps its size and changes its word ("Ask" → "Asking"); it never becomes a spinner and never changes width — reserve the space |
| Invalid | `border-graphite` plus a text reason below; no shake, no red-only signalling |

Hit targets are ≥ 36px in this dense desktop layout. Anything a pointer can click responds within
100ms or it feels broken, regardless of how long the underlying request takes.

## Entry, exit, stagger

- New content enters with `opacity 0 → 1` plus `translateY(4px) → 0`, `--dur-base var(--ease-out)`.
  Use `@starting-style` so it needs no JS; browsers without it simply show the element.
- **Stagger only on a first reveal of a list**, 40ms per item, capped at 6 items (240ms total);
  items after that appear with no delay. Never stagger on re-render, re-sort, or filter — that
  animates the whole list every keystroke and is the single most common way this goes wrong.
- Nothing animates out. Removal is immediate: an exit animation on evidence means the user is
  reading something that is already gone.
- Never animate an element that is already on screen just because a sibling arrived.

## Loading vocabulary

**There are no spinners in this product.** Waiting is communicated three ways, chosen by what is
actually known:

1. **Determinate work** (ingestion) → the barber-pole bar already in `globals.css`, plus the stage
   name and percentage as text. The bar's width transition is `--dur-slow var(--ease-in-out)`; it
   never runs backwards, so clamp progress to a monotonic maximum.
2. **Indeterminate but bounded** (a question in flight) → a skeleton: hairline-bordered blocks on
   `bg-white/55`, opacity pulsing `1 → .55 → 1` over 1.6s. No sweeping shimmer gradient — it is a
   gradient, and it draws the eye to nothing.
3. **Short and uncertain** → a plain sentence of status text, no animation at all.

Show a skeleton only after ~200ms of waiting; below that, flashing a skeleton is worse than nothing.
Skeletons must match the real content's line count and height so nothing jumps when it lands.

## Streaming answers

When answers stream (Phase 8), fade in **whole paragraphs** once (`--dur-quick`) as they complete.
Do not animate per token — the eye tracks a moving edge and cannot read. Keep a caret at the tail:
`graphite/55`, 1s `step-end` blink, removed the moment the stream ends. Citation markers appear
un-animated as soon as their source resolves; if a marker's source is later dropped, the marker is
removed without a transition (see `Answer.tsx` — an unresolvable marker must never wear amber).

Reserve the answer container's height while streaming so the source chips below do not walk down the
page line by line.

## Expand, collapse, scroll

- Expand with `grid-template-rows: 0fr → 1fr` on a wrapper whose child is `overflow: hidden`.
  Never animate `height`, `width`, `top` or `left` — layout properties on the main thread are where
  the jank comes from.
- Animate only `opacity`, `transform`, `background-color`, `border-color`, `color`, and
  `grid-template-rows`. Anything else needs a reason in a comment.
- `scroll-behavior: smooth` on the transcript only, guarded by reduced motion. Scroll to the newest
  exchange's **top**, not the bottom of the page, so the user starts reading at the first line.
- Do not auto-scroll while the user has scrolled up — check before calling `scrollIntoView`.

## Reduced motion

Every animation and transition sits under the guard in [tokens.css](tokens.css), which collapses
durations to `0.01ms` and removes transforms under `prefers-reduced-motion: reduce`.

What survives the guard: **colour and opacity state changes**, because they carry information — the
citation thread must still light up, the disabled state must still read as disabled. What goes:
translation, the barber-pole, the skeleton pulse, the caret blink, smooth scrolling.

Verify by toggling reduced motion in the OS or DevTools rendering panel; the product must remain
fully usable and the thread must still work.

## Libraries

**None, by default.** Everything above is plain CSS, and CSS transitions run off the main thread —
which matters, because this UI shares a machine with a local 7B model and CPU embeddings.

Escalate only for shared-element or layout transitions that CSS genuinely cannot express, and
**ask the user first**: adding a runtime dependency is a pinned-stack decision (CLAUDE.md). If it is
approved, use `motion` (the Framer Motion successor) and confine it to the one component that needs
it. `next/view-transitions` is the cheaper first option for pane and route changes.

## Related

- Colours, type, surfaces, component recipes → the `concordance-ui` skill.
- Before calling UI work done → the `ui-polish-pass` skill.
