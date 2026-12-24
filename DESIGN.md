---
name: PodThai Studio
description: Warm Broadcast Studio design system for Thai Study & Paper-to-Podcast Generator
colors:
  primary: "#F59E0B"
  primary-hover: "#FBBF24"
  primary-subtle: "rgba(245, 158, 11, 0.10)"
  host-a: "#10B981"
  host-b: "#38BDF8"
  danger: "#F43F5E"
  canvas-bg: "#0C0D10"
  surface: "#14161D"
  surface-inset: "#0D0F14"
  surface-card: "#13151B"
  text-main: "#F2EFEA"
  text-secondary: "#D4D4D8"
  text-muted: "#A1A1AA"
  border-subtle: "#27272A"
  border-strong: "#3F3F46"
typography:
  sans: '"IBM Plex Sans Thai", "Noto Sans Thai", system-ui, sans-serif'
  mono: '"JetBrains Mono", ui-monospace, SFMono-Regular, monospace'
  title:
    fontSize: "1.125rem"
    fontWeight: 600
    lineHeight: 1.35
  body:
    fontSize: "0.875rem"
    fontWeight: 400
    lineHeight: 1.65
  telemetry:
    fontSize: "0.75rem"
    fontWeight: 500
    fontFamily: "mono"
rounded:
  md: "8px"
  lg: "12px"
  xl: "16px"
  pill: "9999px"
spacing:
  card-padding: "20px"
  section-gap: "24px"
  grid-gap: "16px"
---

# Design System: PodThai Studio

## Overview

**Creative North Star: "Warm Broadcast Studio"**

PodThai Studio blends the tactile clarity of a late-night audio mastering console with clean Thai editorial reading comfort. Dark charcoal-obsidian surfaces reduce eye fatigue while studying long papers, warm studio amber marks primary recording/generation actions and live playback position, and distinct speaker accents immediately separate 2-Host dialogue turns at a glance.

**Key Characteristics:**
- Dark studio console canvas (`#0C0D10`) with subtle amber and sky ambient radial washes (never harsh neon).
- Strict visual hierarchy separating **Source & Configuration** (left 5 columns) from **Live Production Stage, Player & Synced Transcript** (right 7 columns).
- Monospace telemetry (`JetBrains Mono`) reserved exclusively for timestamps (`00:14`), file sizes, chunk counts, Protected Spans, and DevOps metrics (`RTF`, stage latencies).
- Generous Thai line-height (`1.6–1.65`) so Thai stacked vowels and tone marks never clip or collide.

## Color System

### Brand & Playback Accent
- **Studio Amber (`#F59E0B` / `#FBBF24`)**: Primary generate CTA, audio playback scrubber fill, active navigation tab, live equalizer animation, and active transcript highlight border.

### Semantic Speaker & Pipeline Accents
- **Host A — Studio Emerald (`#10B981`)**: Speaker badge for Host A (`พี่มิน`), completed pipeline stages, healthy FFmpeg/API status dot, and Protected-Span verification pills.
- **Host B — Broadcast Sky (`#38BDF8`)**: Speaker badge for Host B (`น้องต้น`) in 2-Host dialogue transcripts.
- **Alert Rose (`#F43F5E`)**: Validation errors, failed job stage banners, mute state, and delete hover state.

### Surfaces & Borders
- **Canvas Ground (`#0C0D10`)**: Root background.
- **Panel Surface (`#14161D`)**: Primary workspace cards, stepper card, and navigation container.
- **Inset Control (`#0D0F14`)**: Textareas, drop zones, selects, and sub-cards.
- **Hairline Border (`#27272A`)**: Quiet structural separation without heavy drop shadows.

## Typography

- **Primary Thai/Latin UI Font:** `IBM Plex Sans Thai` (weights 300–700) — balanced Thai loop proportions paired cleanly with English technical acronyms (`FastAPI`, `FFmpeg`, `FP16`).
- **Telemetry & Code Font:** `JetBrains Mono` (weights 400–600) — tabular readability for audio clocks, chunk metrics, Protected Span tags, and Prometheus endpoints.

## Layout & Component Patterns

1. **Sticky Studio Header:** Single-row bar with brand emblem + version badge, 3-tab segmented switcher (`Podcast Studio` | `Thai NLP Inspector` | `คลังพอดแคสต์`), and live backend health pill (`FFmpeg OK · LOCAL · EDGE`).
2. **12-Column Split Studio (`lg:grid-cols-12`):**
   - Left (`lg:col-span-5`): 2 stacked cards — *1. Document Source (Text/PDF)* and *2. Format, Script Engine & Advanced Voice Settings*.
   - Right (`lg:col-span-7`): Contextual stage — Idle onboarding card → Live 5-stage `PipelineStepper` → Mastered `PodcastPlayer` + 3 inspection sub-tabs (`Synced Transcript`, `Thai Chunks`, `Pipeline Telemetry`).
3. **Interactive Timeline with Turn Ticks:** The audio progress bar displays vertical hairline tick marks at every `turn.start_sec` so users can visually see where speakers alternate before scrubbing.
4. **Synced Transcript Cards:** Clicking any turn seeks audio immediately. The currently playing turn elevates with an amber border (`border-amber-400/60`), subtle amber surface tint (`bg-amber-500/10`), and live `กำลังพูด` pill. Toggling `ดูคำอ่าน TTS-Normalized` reveals an inset box underneath each turn without cluttering the default reading view.
5. **Motion Discipline:** Motion is strictly functional — subtle equalizer bars only while audio is actively playing, smooth progress transitions on SSE stage updates, and no gratuitous decorative animations.
