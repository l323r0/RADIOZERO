<template>
  <div
    v-if="hasTiming"
    class="track-progress"
    :class="[`variant-${variant}`, { 'is-eco': isEco }]"
    :style="{ '--p': progress.toFixed(4) }"
    role="progressbar"
    :aria-valuenow="percent"
    aria-valuemin="0"
    aria-valuemax="100"
    :aria-label="`Progression du morceau : ${elapsedLabel} sur ${durationLabel}`"
  >
    <!-- 0: Règle d'architecte graduée (Grid Hairline + quarts) -->
    <div v-if="variant === 0" class="tp-hairline" aria-hidden="true">
      <div class="tp-hairline-track">
        <span class="tp-tick" style="left: 0%"></span>
        <span class="tp-tick" style="left: 25%"></span>
        <span class="tp-tick" style="left: 50%"></span>
        <span class="tp-tick" style="left: 75%"></span>
        <span class="tp-tick" style="left: 100%"></span>
        <div class="tp-hairline-fill"></div>
        <div class="tp-hairline-cursor"></div>
      </div>
    </div>

    <!-- 1: Blocs modulaires (24 unités pleine largeur) -->
    <div v-else-if="variant === 1" class="tp-blocks" aria-hidden="true">
      <span
        v-for="idx in 24"
        :key="idx"
        class="tp-block"
        :style="{ '--bf': blockFill(idx - 1, 24) }"
      ></span>
    </div>

    <!-- 2: Cadran sectoriel (Pie CSS) -->
    <div v-else-if="variant === 2" class="tp-dial-row" aria-hidden="true">
      <span class="tp-pie"></span>
      <span class="tp-rule"><span class="tp-rule-fill"></span></span>
    </div>

    <!-- 3: Anneaux concentriques (Max Bill SVG) -->
    <div v-else-if="variant === 3" class="tp-dial-row" aria-hidden="true">
      <svg class="tp-rings" viewBox="0 0 28 28">
        <circle cx="14" cy="14" r="11.5" class="tp-ring-bg" />
        <circle
          cx="14"
          cy="14"
          r="11.5"
          class="tp-ring-fg"
          :stroke-dasharray="ringCircumference"
          :stroke-dashoffset="ringDashOffset"
        />
        <circle cx="14" cy="14" :r="(1.8 + progress * 5.2).toFixed(2)" class="tp-ring-core" />
      </svg>
      <span class="tp-rule"><span class="tp-rule-fill"></span></span>
    </div>

    <!-- 4: Barre oblique 45° -->
    <div v-else-if="variant === 4" class="tp-oblique" aria-hidden="true">
      <div class="tp-oblique-fill"></div>
    </div>

    <!-- 5: Escalier typographique (24 colonnes pleine largeur) -->
    <div v-else-if="variant === 5" class="tp-stairs" aria-hidden="true">
      <span
        v-for="(h, idx) in stairHeights"
        :key="idx"
        class="tp-stair"
        :class="{ active: progress >= (idx + 0.5) / stairHeights.length }"
        :style="{ height: `${h}%` }"
      ></span>
    </div>

    <!-- 6: Trame de points (Dot Matrix 32 unités) -->
    <div v-else-if="variant === 6" class="tp-dots" aria-hidden="true">
      <span
        v-for="idx in 32"
        :key="idx"
        class="tp-dot"
        :class="{
          done: progress >= idx / 32,
          head: progress >= (idx - 1) / 32 && progress < idx / 32,
        }"
      ></span>
    </div>

    <!-- 7: Curseur typographique inversé -->
    <div v-else class="tp-inverted" aria-hidden="true">
      <div class="tp-inverted-line"></div>
      <div class="tp-inverted-slider"></div>
    </div>
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue";

const props = defineProps({
  track: { type: Object, default: null },
  serverTime: { type: String, default: "" },
  isEco: { type: Boolean, default: false },
});

const stairHeights = [
  24, 32, 42, 52, 64, 76, 88, 100, 100, 88, 76, 64,
  52, 42, 32, 24, 34, 48, 66, 84, 100, 78, 56, 34,
];
const ringCircumference = 2 * Math.PI * 11.5;

const nowMs = ref(Date.now());
const clockOffsetMs = ref(0);
let timerId = null;

const hasTiming = computed(() => {
  const t = props.track;
  return Boolean(t && t.played_at && Number(t.duration) > 0);
});

const variant = computed(() => {
  const id = Number(props.track?.id || 0);
  // Mélange déterministe simple pour varier les formes entre IDs consécutifs
  return Math.abs((id * 2654435761) >>> 0) % 8;
});

const progress = computed(() => {
  if (!hasTiming.value) return 0;
  const startMs = Date.parse(props.track.played_at);
  const durMs = Number(props.track.duration) * 1000;
  if (!Number.isFinite(startMs) || !Number.isFinite(durMs) || durMs <= 0) return 0;
  const elapsed = nowMs.value + clockOffsetMs.value - startMs;
  return Math.max(0, Math.min(1, elapsed / durMs));
});

const percent = computed(() => Math.round(progress.value * 100));

const elapsedLabel = computed(() => {
  const dur = Number(props.track?.duration || 0);
  return formatSeconds(progress.value * dur);
});

const durationLabel = computed(() => formatSeconds(Number(props.track?.duration || 0)));

const ringDashOffset = computed(() =>
  (ringCircumference * (1 - progress.value)).toFixed(2)
);

function blockFill(index, total) {
  const start = index / total;
  const end = (index + 1) / total;
  if (progress.value >= end) return "1";
  if (progress.value <= start) return "0";
  return ((progress.value - start) * total).toFixed(3);
}

function formatSeconds(sec) {
  const s = Math.max(0, Math.floor(sec));
  const m = Math.floor(s / 60);
  const r = s % 60;
  return `${String(m).padStart(2, "0")}:${String(r).padStart(2, "0")}`;
}

function updateClockOffset() {
  if (!props.serverTime) return;
  const srv = Date.parse(props.serverTime);
  if (Number.isFinite(srv)) {
    clockOffsetMs.value = srv - Date.now();
  }
}

function startTicker() {
  stopTicker();
  if (typeof document !== "undefined" && document.hidden) return;
  const prefersReduced =
    typeof window !== "undefined" &&
    window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
  const intervalMs = props.isEco || prefersReduced ? 1000 : 200;
  nowMs.value = Date.now();
  timerId = window.setInterval(() => {
    nowMs.value = Date.now();
  }, intervalMs);
}

function stopTicker() {
  if (timerId !== null) {
    clearInterval(timerId);
    timerId = null;
  }
}

function handleVisibility() {
  if (document.hidden) {
    stopTicker();
  } else {
    startTicker();
  }
}

watch(() => props.serverTime, updateClockOffset, { immediate: true });
watch(() => props.isEco, startTicker);
watch(
  () => props.track?.id,
  () => {
    nowMs.value = Date.now();
  }
);

onMounted(() => {
  startTicker();
  document.addEventListener("visibilitychange", handleVisibility);
});

onBeforeUnmount(() => {
  stopTicker();
  document.removeEventListener("visibilitychange", handleVisibility);
});
</script>
