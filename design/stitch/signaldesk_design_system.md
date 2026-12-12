---
name: "SignalDesk Editorial System"
description: "A calm, editorial B2B customer-signal CRM design system built on warm stone neutrals, crisp 1px hairlines, and a single signal-orange accent."
---

## Overview

SignalDesk is a B2B customer-signal CRM for customer success teams at Northwind Spend. The interface reads like a calm, well-edited strategy deck: generous whitespace, quiet stone surfaces, and clear typographic hierarchy between editorial serif headings, legible sans-serif UI copy, and monospaced telemetry.

The aesthetic is **Minimalist Editorial**: flat surfaces with zero drop shadows, 1px hairline borders, and disciplined use of a single orange accent (`#EA580C`)reserved for section labels, active navigation, primary actions, and A/C tags.

## Colors

SignalDesk uses a light-first palette anchored on pure white (`#FFFFFF`) for the main canvas and warm stone (`#FAFAF9`) for the persistent sidebar and hover states. Borders use subtle stone hairlines (`#E7E5E4`).

- **Accent (`#EA580C`):** Used exclusively for small section labels, the active sidebar item, primary action buttons, and A/C tags.
- **Links & Toggles (`#2563EB`):** Used for interactive links and toggle controls.
- **Priority & Status Pills:** Semantic pill pairs for HIGH/Building (`#15803D` on `#DCFCE7`), MEDIUM/New (`#B45309` on `#FEF3C7`), and LOW/Planned (`#57534E` on `#F5F5F4`).
- **Evidence Avatars (`#8B5CF6`):** Purple circular avatars displaying account initials.

```yaml
colors:
  accent: "#EA580C"
  accent-soft: "#FFEDE7"
  link: "#2563EB"
  evidence: "#8B5CF6"
  ink-inverse: "#FFFFFF"
  priority-high: "#DCFCE7"
  on-priority-high: "#15803D"
  priority-medium: "#FEF3C7"
  on-priority-medium: "#B45309"
  priority-low: "#F5F5F4"
  on-priority-low: "#57534E"
  light:
    surface: "#FFFFFF"
    on-surface: "#1C1917"
    surface-subtle: "#FAFAF9"
    on-surface-muted: "#78716C"
    outline: "#E7E5E4"
```

## Typography

Three Google Font families establish clear separation of roles:
- **Source Serif 4** (`headline`, `metric`): Page titles written as full sentences (32px) and large metric figures.
- **Inter** (`body`, `title`, `label`): All UI labels, navigation items, request titles, and descriptions at 14px base.
- **JetBrains Mono** (`eyebrow`, `mono`): Uppercase 11px page eyebrows with wide letter spacing, sidebar counts, and live agent log lines.

```yaml
typography:
  headline-lg:
    fontFamily: "Source Serif 4"
    fontSize: 32px
    fontWeight: 400
    lineHeight: 40px
    letterSpacing: -0.5px
  headline-sm:
    fontFamily: "Source Serif 4"
    fontSize: 20px
    fontWeight: 500
    lineHeight: 28px
    letterSpacing: -0.2px
  metric-lg:
    fontFamily: "Source Serif 4"
    fontSize: 32px
    fontWeight: 400
    lineHeight: 36px
    letterSpacing: -0.5px
  eyebrow:
    fontFamily: "JetBrains Mono"
    fontSize: 11px
    fontWeight: 500
    lineHeight: 16px
    letterSpacing: 1.2px
  mono-sm:
    fontFamily: "JetBrains Mono"
    fontSize: 12px
    fontWeight: 400
    lineHeight: 18px
    letterSpacing: 0px
  mono-xs:
    fontFamily: "JetBrains Mono"
    fontSize: 11px
    fontWeight: 400
    lineHeight: 16px
    letterSpacing: 0px
  title-md:
    fontFamily: "Inter"
    fontSize: 15px
    fontWeight: 600
    lineHeight: 22px
    letterSpacing: -0.1px
  body-md:
    fontFamily: "Inter"
    fontSize: 14px
    fontWeight: 400
    lineHeight: 20px
    letterSpacing: 0px
  body-sm:
    fontFamily: "Inter"
    fontSize: 13px
    fontWeight: 400
    lineHeight: 18px
    letterSpacing: 0px
  label-md:
    fontFamily: "Inter"
    fontSize: 13px
    fontWeight: 500
    lineHeight: 18px
    letterSpacing: 0px
  label-sm:
    fontFamily: "Inter"
    fontSize: 12px
    fontWeight: 500
    lineHeight: 16px
    letterSpacing: 0px
```

## Layout & Spacing

Desktop-first layout featuring a fixed 240px left sidebar (`#FAFAF9`) separated by a 1px `#E7E5E4` hairline from a generous white main content canvas. Content uses an 8px spacing rhythm (`4px` half-step for micro-alignment) with 32px–40px page padding and 24px grid gutters.

```yaml
spacing:
  gutter-xs: 4px
  gutter-sm: 8px
  gutter-md: 16px
  gutter-lg: 24px
  gutter-xl: 32px
  section: 40px
  page-margin: 40px
```

## Elevation & Depth

SignalDesk uses **zero drop shadows**. Hierarchy is created strictly through whitespace, typographic scale, and crisp 1px `#E7E5E4` borders. Interactive rows use `#FAFAF9` background tint on hover rather than elevation shifts.

## Shapes

Cards and containers use an `8px` corner radius (`DEFAULT`). Status pills, priority badges, category chips, and evidence avatars use fully rounded pills (`9999px`).

```yaml
rounded:
  sm: 4px
  DEFAULT: 8px
  md: 8px
  lg: 12px
  full: 9999px
```

## Motion & Micro-interaction

Transitions are understated and immediate. Hover states on sidebar items, table rows, and buttons transition color and background over `120ms` with `ease-out`. Nothing bounces or loops.

```yaml
motion:
  state-change:
    duration: 120ms
    delay: 0ms
    timingFunction: ease-out
  surface-enter:
    duration: 200ms
    delay: 0ms
    timingFunction: cubic-bezier(0.2, 0, 0, 1)
```

## Voice & Content Strategy

- **Tone:** Calm, factual, executive-briefing clarity. No hype, no filler.
- **Capitalisation:** Sentence case for page titles (written as full sentences, e.g., "What your customers told you this week"), section headings, and request names. Uppercase monospaced eyebrows (`SIGNALDESK · OVERVIEW`) and metric labels (`OPEN REQUESTS`).
- **Numbers:** Tabular numerals (`tabular-nums`) for all counts, percentages, and timestamps (`10:42`).

## Components

Component implementations live as individual HTML sticker sheet files in
`components/`. Each file contains the canonical, styled HTML components with
`<!-- COMPONENT: name -->` comment markers. Read each file before use.

- **Badge** → `@components/badge.html` — `badge-numeric`, `badge-dot`
- **Button** → `@components/button.html` — `button-primary`, `button-icon`, `button-with-icon`
- **Card** → `@components/card.html` — `card-elevated`, `card-action`, `card-interactive`, `card-interactive-2`
- **Chip** → `@components/chip.html` — `chip-action`, `chip-input`, `chip-with-icon`
- **Typography** → `@components/typography.html` — `typography-display`, `typography-body`, `typography-label`
