---
name: ui-polish-pass
description: The checklist that separates "it renders" from "it ships" for this repo's frontend — contrast, focus, states, layout overflow, motion, copy, and the build gate. Run it before declaring any frontend/ work done, after finishing a component or page, and at the end of Phase 8. Also use when asked to review, audit, or polish the UI.
---

# UI polish pass

Run this against the diff you just wrote, not the whole app. Report findings as
`file:line — what is wrong — the fix`. Fix the ones you introduced; list the pre-existing ones rather
than silently expanding scope.

Load `concordance-ui` and `concordance-motion` first if they are not already in context — this
checklist assumes their tokens and rules.

## 1. It builds

```bash
cd frontend && npm run build     # strict TS, must stay clean — this is a hard gate
```

No `any`, no `@ts-expect-error`, no unused props. A component with an unused prop is a component
whose API is wrong.

## 2. Contrast and colour

- [ ] No text below `text-graphite/70` on porcelain (2.6:1 at `/45` — see the measured table).
- [ ] Amber as text on light uses `marker-ink`; raw `marker` only on Chamber, or as a fill or rule.
- [ ] Amber appears **only** on citations and evidence. Chamber appears **only** on the code pane.
- [ ] Nothing is distinguished by colour alone — a marker also carries a number, a status also a word.
- [ ] Borders are `hairline`; no shadows, no gradients (the barber-pole excepted).

## 3. Keyboard and focus

- [ ] Tab through the whole feature. Every interactive element is reachable, in reading order.
- [ ] `:focus-visible` is visible on all of them — no `outline: none` without a replacement.
- [ ] Hover-only behaviour has a focus equivalent, the citation thread included.
- [ ] Enter submits the form; Escape closes anything that opened.
- [ ] Real `<button>`, `<a>`, `<label for>` — never a `div` with `onClick`.
- [ ] Icon-only controls carry `aria-label`; decorative marks carry `aria-hidden`.

## 4. States

Every data-bearing component answers all five:

- [ ] **Empty** — says what to do next, not just "no data".
- [ ] **Loading** — skeleton after ~200ms, or a status sentence; never a spinner.
- [ ] **Error** — shows the real message, and the action stays retryable.
- [ ] **Partial** — truncation is stated ("context truncated…"), never silent.
- [ ] **Ready.**

Plus: does the disabled state explain *why* it is disabled ("Index a repository first")?

## 5. Layout

- [ ] Resize to 1280 / 1024 / 768. Nothing overlaps, nothing clips.
- [ ] The page body never scrolls horizontally. Long paths use `break-all`; grid and flex children
      that hold code or paths have `min-w-0` / `minmax(0,1fr)`.
- [ ] Nothing jumps when content lands — skeletons match real heights, busy buttons keep their width.
- [ ] Numbers are `tabular-nums`.
- [ ] Scrollable regions own their overflow; the sidebar scrolls independently of the transcript.

## 6. Motion

- [ ] Every duration comes from a token; nothing exceeds 400ms; no spring or bounce easing.
- [ ] Only `opacity`, `transform`, colour, and `grid-template-rows` are animated.
- [ ] No stagger on re-render, filter, or sort — first reveal only.
- [ ] Nothing animates out.
- [ ] Reduced motion verified (DevTools → Rendering → emulate `prefers-reduced-motion`): movement
      stops, the citation thread still lights, the product stays usable.
- [ ] No animation loops forever in an idle, settled state.

## 7. Copy

- [ ] Buttons name the action; status is fact plus timestamp.
- [ ] No exclamation marks, no emoji, no product first-person, no "Oops".
- [ ] Citations are formatted by `formatCitation` — identical everywhere.
- [ ] Numbers carry units. Unknown values render `—`.

## 8. Truthfulness — the one specific to this product

The interface must not overstate what the system knows. CLAUDE.md rules 6 and 7:

- [ ] Amber marks only claims a retrieved source backs; inferred sentences get the dotted `.inferred`
      treatment and never amber.
- [ ] A citation the backend dropped renders as nothing, never as an un-linked marker.
- [ ] `sources_considered`, `context_truncated` and the model name stay visible — they are how a user
      calibrates trust in the answer.
- [ ] Nothing in the UI implies a file was read that was not indexed at the cited commit.

## Reporting

State plainly what you fixed and what you left. If the build fails, show the output — do not describe
it as passing.
