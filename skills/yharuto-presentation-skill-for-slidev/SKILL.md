---
name: yharuto-presentation-skill-for-slidev
description: Create or restyle Slidev presentations using yharuto's Sakura Mat & Washi Card design system — a calm, AI-slop-free two-layer passe-partout frame (pastel sakura outer mat with faint outer-margin petals, floating warm cream paper card, Shippori Mincho headings + Noto Sans JP body + Fira Code light code blocks) featuring the transparent uguisu-on-sakura-branch character in the bottom-right corner. Use this skill whenever the user asks for the sakura/washi Slidev template, mentions the sakura frame or uguisu/bird character, references yharuto-slide-template or "桜フレームのSlidev / 和紙カード / うぐいすキャラ / このテンプレートでSlidev", or wants to apply this sakura design to an existing Slidev deck. Do not use for Marp decks or requests explicitly asking for the older pastel-border Marp port style.
---

# Sakura Mat × Washi Card Slidev Presentation Skill

Builds calm, editorial Japanese-ready Slidev presentations anchored by a two-layer passe-partout frame (soft pastel sakura mat + floating warm cream paper card) and the bundled uguisu-on-sakura-branch illustration in the bottom-right corner.

The aesthetic is intentionally restrained and free of decorative clichés ("AI slop"): rely on whitespace, typographic hierarchy, and clean native Markdown rather than colored accent bars, pill badges, highlighter stripes, or boxed comparison cards.

For general Slidev syntax, animations (`v-click`, `magic-move`), Mermaid diagrams, or hosting options, pair this skill with the general `slidev` skill.

## Bundled Assets

All visual building blocks live in this skill's `assets/` directory:

| Asset | Destination in Slidev project | Purpose |
| --- | --- | --- |
| `assets/index.css` | `styles/index.css` | Global typography, layout safe areas, light Shiki code styling, tables, blockquotes |
| `assets/global-bottom.vue` | `global-bottom.vue` | Sakura outer mat, faint outer-margin SVG petals, floating washi card, layout-aware character, bottom-left folio |
| `assets/character.png` | `public/images/character.png` | Pre-cutout transparent RGBA illustration (819×387, opaque cream belly & petals, no halo) |
| `assets/slides.md` | `slides.md` (optional starter) | Clean 6-slide reference deck demonstrating every supported layout |

## Setup Workflow

### 1. Ensure a Slidev project exists

- **Existing project**: Keep existing `package.json` and deck content; back up or merge carefully if `styles/index.css` or `global-bottom.vue` already exists.
- **New project**: Create a minimal project root with `package.json`, `.gitignore`, `styles/`, `public/images/`, `global-bottom.vue`, and `slides.md`. Keep it lean — avoid scaffolding unused demo components or generating an unrequested `README.md`.

Minimal `package.json` scripts and dependencies:

```json
{
  "name": "my-slidev-deck",
  "private": true,
  "scripts": {
    "dev": "slidev --open",
    "build": "slidev build",
    "export": "slidev export --per-slide"
  },
  "dependencies": {
    "@slidev/cli": "^53.0.0",
    "@slidev/theme-default": "^0.25.0",
    "vue": "^3.5.0"
  }
}
```

Use `--per-slide` on `export` because `global-bottom.vue` adapts hero sizing and folio visibility from `$nav.currentLayout` / `currentPage` per slide. Install dependencies with `pnpm install` (or the user's preferred package manager).

### 2. Copy the three required design files

Copy all three bundled assets into their exact Slidev paths:

1. `assets/index.css` → `<project>/styles/index.css`
   - Why: `<style>` blocks inside `slides.md` are scoped to a single slide in Slidev. `styles/index.css` is automatically loaded globally across every slide.
2. `assets/global-bottom.vue` → `<project>/global-bottom.vue`
   - Why: Renders the frame behind transparent `.slidev-layout` slides with `pointer-events-none select-none` so links, text selection, and Monaco editors remain fully interactive. It resolves the character via `${import.meta.env.BASE_URL}images/character.png` so both `dev` and subpath static builds find it.
3. `assets/character.png` → `<project>/public/images/character.png`
   - Why: Slidev serves everything under `public/` at the site base URL. Never embed the unedited white-background JPG; always copy this verified transparent PNG.

### 3. Configure the combined headmatter + cover slide in `slides.md`

In Slidev, the **first** `--- ... ---` block serves as both deck-wide headmatter and Slide 1's frontmatter. Adding a second `--- layout: cover ---` block right after it produces an accidental blank Slide 1. Keep them in one single block:

```yaml
---
theme: default
colorSchema: light
aspectRatio: 16/9
canvasWidth: 1280
fonts:
  sans: 'Noto Sans JP'
  serif: 'Shippori Mincho'
  mono: 'Fira Code'
  provider: google
title: プレゼンテーションタイトル
layout: cover
class: cover
---
```

Why each key matters:
- `colorSchema: light`: Pins Shiki syntax highlighting to a light theme so code tokens harmonize with the `#FAF7F5` code surface instead of rendering dark boxes.
- `canvasWidth: 1280`: Matches the calibrated mat widths, card radii, font sizes, and `118px` bottom safe area that keeps content clear of the bottom-right bird.
- `title`: Displayed alongside the `02 / 06` folio on the bottom-left outer sakura mat of content slides (automatically hidden on `cover` and `end`).
- `layout: cover` + `class: cover`: Activates the deeper gallery mat, centered-left title composition, and larger (`344px`) cover character framing.

## Writing Clean, AI-Slop-Free Slides

Write slides in **plain Markdown** and let `styles/index.css` handle hierarchy. Do **not** inject raw HTML wrapper `<div>` / `<span>` blocks or inline `<style>` overrides that reintroduce common decorative clichés:

- **No colored side bars** on code blocks or `h3` headings (`index.css` uses a uniform `1px solid #eae2df` border on code blocks and pure typography on `h3`).
- **No decorative gradient bars** under `h1` or `h2` (`h2` uses a single crisp `1px` bottom hairline).
- **No dot-prefixed uppercase pill badges** (e.g., `TECH TALK · 2026` pills) on cover or comparison slides.
- **No highlighter-marker backgrounds** on `**bold**` text (use weight + deep ink only).
- **No red-vs-green boxed SaaS comparison cards** or dashed footer callouts — use plain `two-cols` / `two-cols-header` with `###` headings and bullets; CSS already provides generous column padding and a whisper-subtle vertical divider.
- **No chunky tinted callout boxes** for `blockquote` (CSS styles `>` as a calm `2px` left rule with transparent background).

### Supported Layouts & Markdown Patterns

- **Cover (`layout: cover`, Slide 1)**:
  - `# Main Title` (use `<br>` only when intentional Japanese line breaks improve balance)
  - First paragraph = subtitle; second paragraph = presenter / date metadata (styled automatically via `.cover p + p`, no HTML classes needed).
- **Standard content (`default`, no `layout:` needed)**:
  - Reserve `#` for `cover`, `section`, `center`, and `end`; start content slides with `## Slide Heading`.
  - Keep content concise (roughly 3–5 bullets or 3 bullets + ~12 lines of code) so nothing extends past the `118px` bottom safe area into the bottom-right character.
  - If using `<Toc />`, add `title: "スライド名"` to content slide frontmatter so TOC nesting stays accurate despite `##` headings.
- **Two columns (`layout: two-cols-header` or `layout: two-cols`)**:
  - Use standard `::left::` and `::right::` slots with `###` headings and plain bullet lists. (`index.css` targets both `.two-cols` and Slidev's `.two-columns` class.)
- **Section divider (`layout: section` or `layout: center`)**:
  - `# Section Title` + optional single-sentence subtitle.
- **Tables & Quotes**:
  - Standard Markdown tables and `>` blockquotes render cleanly out of the box.
- **Closing slide (`layout: end`)**:
  - `# ご清聴ありがとうございました` + optional contact/Q&A line. `index.css` automatically overrides Slidev's default black/white `end` layout, and `global-bottom.vue` switches to the larger hero mat & bird framing while hiding the folio.
- **Full-bleed slides (`layout: full` or `layout: none`)**:
  - `global-bottom.vue` automatically hides the sakura mat, card, character, and folio, and `index.css` resets layout padding to `0` so edge-to-edge images, iframes, or live demos fill the canvas cleanly without positioning hacks.

See `assets/slides.md` for a complete 6-slide example covering all of these patterns.

## Verification

Before wrapping up a generated deck:

1. **Build check**: Run `pnpm run build` (or `npm run build`) and verify exit code `0`.
2. **Live browser inspection**: Start `pnpm run dev` and inspect slides in a browser (16:9 / 1280×720):
   - Zero console errors and zero 404s (confirm `/images/character.png` loads cleanly with no white box or halo).
   - Code blocks render with a light Shiki theme and uniform `1px` border (no dark background, no colored left stripe).
   - No text, bullets, tables, or code blocks overlap the bottom-right bird illustration.
   - `cover` and `end` use the deeper mat and larger character with no folio; content slides display the bottom-left `NN / MM · title` folio cleanly.
   - Watch for awkward 1–2 character Japanese orphan line wraps and tighten wording if needed.
