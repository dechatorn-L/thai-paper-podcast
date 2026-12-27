---
name: PodThai Studio
description: Editorial Paper & Studio Ink design system for Thai study podcasts — warm paper surfaces paired with a high-contrast dark broadcast deck
colors:
  bg-canvas: "#F6F4EF"
  bg-sidebar: "#EFECE5"
  bg-surface: "#FFFFFF"
  bg-subtle: "#FAF8F4"
  bg-muted: "#EFEAE0"
  bg-deck: "#191816"
  bg-deck-elevated: "#252320"
  accent: "#C94520"
  accent-bright: "#E85D35"
  accent-soft: "#FDF1EC"
  host-a: "#16654E"
  host-a-soft: "#EEF7F4"
  host-b: "#1D4ED8"
  host-b-soft: "#EFF5FF"
  recall: "#6D28D9"
  recall-soft: "#F5F1FD"
  ink-primary: "#1A1816"
  ink-secondary: "#4E4841"
  ink-muted: "#696259"
  border-hairline: "#E4DDD2"
  border-strong: "#CCC4B7"
typography:
  display: '"Inter", "Noto Sans Thai", system-ui, sans-serif'
  sans: '"Inter", "Noto Sans Thai", system-ui, sans-serif'
  mono: 'ui-monospace, SFMono-Regular, Menlo, Consolas, monospace'
---

# Design System: PodThai Studio (Editorial Paper & Studio Ink)

## Direction

PodThai Studio pairs calm editorial paper surfaces with a high-contrast dark broadcast deck (`#191816`), taking cues from focused reading tools and tactile studio hardware.

- **Single Clean Typeface for Thai & Latin:** `Inter` paired with `Noto Sans Thai` across headings, controls, and reading body (`15.5px` / `1.85` line-height in transcripts) so Thai vowels, tone marks, and English terms stay crisp and consistent on Windows and macOS. Monospace is reserved strictly for timecodes, URLs, and API keys.
- **Focused Single-Column Composer & Full Listening Stage:** Left navigation rail (`248px`) holds `+ สร้างตอนใหม่`, section navigation, and recent episodes. The Studio switches cleanly between a centered, low-noise **Create View** (`max-w-[700px]`) and a centered **Listening & Reading Stage** (`max-w-[960px]`) whenever an episode is running or playing.
- **Signature Contrast — Dark Studio Deck:** `PodcastPlayer` sits in warm charcoal (`#191816`) with an interactive draggable 64-bar waveform scrubber, live active-speaker readout, and vermilion (`#E85D35`) transport controls directly above the synced transcript sheet.
- **Consistent Surfaces & Accessibility:** Cards use `16px` (`rounded-2xl`) radius with a single elevation signal (hairline border on paper cards; soft drop shadow reserved for the dark player deck). Speaker turns distinguish Host A (Forest `#16654E`), Host B (Cobalt `#1D4ED8`), and Active Recall (Plum `#6D28D9`) via subtle tints and leading speaker pills rather than one-sided accent bars. Every interactive control carries a visible keyboard focus ring, tabular numerals for timecodes/metrics, and `prefers-reduced-motion` support.
