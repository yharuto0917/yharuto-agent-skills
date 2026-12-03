<!--
  Sakura Mat × Washi Card — Slidev Global Layer (global-bottom.vue)

  Renders behind slide content:
  1. Full-bleed pastel sakura outer mat with faint botanical petals on outer margins only
  2. Floating rounded warm cream-white paper card (#FFFEFC -> #FCF9F6)
  3. Bird-on-sakura-branch illustration (/images/character.png) overlapping the card's
     bottom-right corner (larger on cover/end, compact on content, hidden on full/none)
  4. Subtle page folio on the bottom-left outer mat (hidden on cover/end)

  Export tip: run `pnpm run export` (`slidev export --per-slide`) so per-slide
  layout sizing and page numbers stay accurate in PDF exports.
-->
<script setup lang="ts">
import { computed } from 'vue'
import { useNav } from '@slidev/client'

const { currentLayout, currentPage, total } = useNav()

const isHeroLayout = computed(
  () => currentLayout.value === 'cover' || currentLayout.value === 'end',
)
const isPlainLayout = computed(
  () => currentLayout.value === 'full' || currentLayout.value === 'none',
)
const formattedPage = computed(() => String(currentPage.value).padStart(2, '0'))
const formattedTotal = computed(() => String(total.value).padStart(2, '0'))
const characterSrc = `${import.meta.env.BASE_URL}images/character.png`
</script>

<template>
  <div
    v-if="!isPlainLayout"
    class="sakura-card-frame pointer-events-none select-none"
    :class="{ 'is-hero': isHeroLayout }"
    aria-hidden="true"
  >
    <!-- Layer 1: Full-bleed pastel sakura mat -->
    <div class="sakura-mat">
      <svg
        class="sakura-mat-petals"
        viewBox="0 0 1280 720"
        preserveAspectRatio="none"
        xmlns="http://www.w3.org/2000/svg"
      >
        <defs>
          <path
            id="sakura-petal-shape"
            d="M 0,0 C -8,-11 -13,-24 -6,-35 C -3,-39 -1,-37 0,-33 C 1,-37 3,-39 6,-35 C 13,-24 8,-11 0,0 Z"
          />
          <g id="sakura-blossom-shape">
            <use href="#sakura-petal-shape" transform="rotate(0)" />
            <use href="#sakura-petal-shape" transform="rotate(72)" />
            <use href="#sakura-petal-shape" transform="rotate(144)" />
            <use href="#sakura-petal-shape" transform="rotate(216)" />
            <use href="#sakura-petal-shape" transform="rotate(288)" />
            <circle cx="0" cy="0" r="3.5" fill="rgba(255,255,255,0.68)" />
          </g>
        </defs>

        <!-- Top-right outer margin -->
        <use
          href="#sakura-blossom-shape"
          transform="translate(1232 30) scale(1.12) rotate(14)"
          fill="rgba(255, 255, 255, 0.36)"
        />
        <use
          href="#sakura-blossom-shape"
          transform="translate(1130 16) scale(0.76) rotate(-18)"
          fill="rgba(255, 255, 255, 0.30)"
        />
        <use
          href="#sakura-petal-shape"
          transform="translate(1042 22) scale(0.72) rotate(118)"
          fill="rgba(255, 255, 255, 0.32)"
        />
        <use
          href="#sakura-petal-shape"
          transform="translate(1258 148) scale(0.68) rotate(-32)"
          fill="rgba(255, 255, 255, 0.28)"
        />

        <!-- Top-left outer margin -->
        <use
          href="#sakura-blossom-shape"
          transform="translate(34 26) scale(0.88) rotate(-22)"
          fill="rgba(255, 255, 255, 0.30)"
        />
        <use
          href="#sakura-petal-shape"
          transform="translate(124 18) scale(0.62) rotate(72)"
          fill="rgba(255, 255, 255, 0.26)"
        />
        <use
          href="#sakura-petal-shape"
          transform="translate(18 140) scale(0.65) rotate(155)"
          fill="rgba(255, 255, 255, 0.24)"
        />

        <!-- Left-lower & bottom outer margin (keeps bottom-left folio clean) -->
        <use
          href="#sakura-blossom-shape"
          transform="translate(18 592) scale(0.84) rotate(24)"
          fill="rgba(255, 255, 255, 0.28)"
        />
        <use
          href="#sakura-petal-shape"
          transform="translate(380 704) scale(0.58) rotate(86)"
          fill="rgba(255, 255, 255, 0.26)"
        />
        <use
          href="#sakura-petal-shape"
          transform="translate(590 708) scale(0.52) rotate(-65)"
          fill="rgba(255, 255, 255, 0.22)"
        />

        <!-- Right outer margin -->
        <use
          href="#sakura-petal-shape"
          transform="translate(1266 360) scale(0.62) rotate(-140)"
          fill="rgba(255, 255, 255, 0.24)"
        />
      </svg>
    </div>

    <!-- Layer 2: Floating rounded cream-white paper card -->
    <div class="washi-card" />

    <!-- Layer 3: Bird-on-sakura-branch character overlapping bottom-right corner -->
    <img
      :src="characterSrc"
      alt=""
      draggable="false"
      class="sakura-character"
    />

    <!-- Layer 4: Subtle editorial folio on bottom-left outer mat -->
    <div v-if="!isHeroLayout" class="sakura-folio">
      <span class="folio-page">{{ formattedPage }} / {{ formattedTotal }}</span>
      <template v-if="$slidev?.configs?.title">
        <span class="folio-sep" aria-hidden="true">·</span>
        <span class="folio-title">{{ $slidev.configs.title }}</span>
      </template>
    </div>
  </div>
</template>

<style scoped>
.sakura-card-frame {
  position: absolute;
  inset: 0;
  overflow: hidden;
  pointer-events: none;
  user-select: none;
  z-index: 0;
}

.sakura-mat {
  position: absolute;
  inset: 0;
  background: linear-gradient(
    135deg,
    var(--sakura-mat-start, #f9dbd9) 0%,
    var(--sakura-mat-mid, #f8d1d2) 54%,
    var(--sakura-mat-end, #f5c3c8) 100%
  );
}

.sakura-mat-petals {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  display: block;
}

.washi-card {
  position: absolute;
  top: var(--mat-content-top, 24px);
  left: var(--mat-content-x, 28px);
  right: var(--mat-content-x, 28px);
  bottom: var(--mat-content-bottom, 34px);
  border-radius: 16px;
  background: linear-gradient(
    180deg,
    var(--washi-card-bg, #fffefc) 0%,
    var(--washi-card-tint, #fcf9f6) 100%
  );
  border: 1px solid rgba(255, 255, 255, 0.9);
  box-shadow:
    0 10px 28px rgba(132, 74, 84, 0.12),
    0 1px 4px rgba(132, 74, 84, 0.06);
}

/* Deeper gallery mat on cover & closing slides (single clean card, no double border) */
.sakura-card-frame.is-hero .washi-card {
  top: var(--mat-cover-y, 42px);
  left: var(--mat-cover-x, 48px);
  right: var(--mat-cover-x, 48px);
  bottom: var(--mat-cover-y, 42px);
  border-radius: 20px;
}

/* Compact character overlapping bottom-right corner on content slides */
.sakura-character {
  position: absolute;
  right: 16px;
  bottom: 8px;
  width: 200px;
  height: auto;
  object-fit: contain;
  filter: drop-shadow(0 3px 7px rgba(120, 74, 82, 0.09));
}

/* Larger warm character framing on cover & closing slides */
.sakura-card-frame.is-hero .sakura-character {
  right: 32px;
  bottom: 24px;
  width: 344px;
  filter: drop-shadow(0 6px 14px rgba(120, 74, 82, 0.11));
}

/* Subtle bottom-left folio on outer sakura mat */
.sakura-folio {
  position: absolute;
  left: 34px;
  bottom: 8px;
  display: inline-flex;
  align-items: center;
  gap: 8px;
  font-family: var(--font-sans, 'Noto Sans JP', sans-serif);
  font-size: 12.5px;
  font-weight: 500;
  letter-spacing: 0.04em;
  color: var(--folio-ink, #5d3840);
  font-variant-numeric: tabular-nums;
}

.folio-page {
  font-family: var(--font-mono, 'Fira Code', monospace);
  font-weight: 600;
  font-size: 12px;
}

.folio-sep {
  opacity: 0.55;
}

.folio-title {
  opacity: 0.9;
}
</style>
