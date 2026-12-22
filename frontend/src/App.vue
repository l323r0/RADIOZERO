<template>
  <div class="app-shell" :class="{ eco: isEco }">
    <AdminConsole v-if="isAdminRoute" />

    <template v-else>
      <header class="top-bar">
        <span class="brand">RADIO-ZERO</span>
        <div class="top-actions">
          <button class="pill" @click="isEco = !isEco">
            {{ isEco ? "FULL" : "ECO" }}
          </button>
          <button class="pill skip-pill" :disabled="isSkipping" @click="triggerSkip">
            SKIP
          </button>
          <button
            class="pill"
            :class="{ active: activeDrawer === 'menu' }"
            @click="activeDrawer = activeDrawer === 'menu' ? null : 'menu'"
          >
            MENU
          </button>
        </div>
      </header>

      <main class="center-stage">
        <p v-if="creneauLabel" class="creneau-banner">{{ creneauLabel }}</p>

        <h1 class="track-title">
          {{ currentTrack?.titre || "EN ATTENTE DE FLUX" }}
        </h1>
        <p class="track-artist">{{ currentTrack?.artiste || "RADIO-ZERO" }}</p>

        <div v-if="visibleTags.length" class="tags-row">
          <span v-for="tag in visibleTags" :key="tag" class="tag-pill">{{
            tag
          }}</span>
        </div>

        <p v-if="currentTrack" class="credit-line">
          PROPOSE PAR {{ currentTrack.propose_par || "RADIO-ZERO" }}
        </p>

        <p v-if="totalVotes > 0" class="projection stage-projection">
          {{ projectionSummary }}
        </p>

        <button
          class="play-btn"
          :class="{ playing: isPlaying }"
          @click="toggleAudio"
        >
          {{ audioStatusLabel }}
        </button>
        <p v-if="skipFeedback" class="feedback skip-feedback">
          {{ skipFeedback }}
        </p>
      </main>

      <footer v-if="!isEco" class="bottom-bar">
        <button
          class="drawer-btn"
          :class="{ active: activeDrawer === 'history' }"
          @click="activeDrawer = activeDrawer === 'history' ? null : 'history'"
        >
          HISTORIQUE
        </button>
        <button
          class="drawer-btn"
          :class="{ active: activeDrawer === 'influence' }"
          @click="
            activeDrawer = activeDrawer === 'influence' ? null : 'influence'
          "
        >
          INFLUENCER · {{ countdownLabel }}
        </button>
      </footer>

      <footer v-else class="bottom-bar eco-footer">
        <span>RADIO INFLUENCEE PAR SON PUBLIC</span>
      </footer>

      <section v-if="activeDrawer === 'menu'" class="drawer">
        <h3>Comment ça marche ?</h3>
        <p class="menu-text">
          RADIO-ZERO est une webradio libre et participative diffusant 12h–00h.
          Utilise <strong>INFLUENCER</strong> pour moduler l'énergie et les tags
          des prochains morceaux (1 vote modifiable par titre, réinitialisé à
          chaque piste).
        </p>
        <div class="menu-links">
          <a class="pill" href="/admin">Console Maître (ADMIN)</a>
        </div>
      </section>

      <section v-if="!isEco && activeDrawer === 'history'" class="drawer">
        <h3>Historique récent</h3>
        <ul class="history-list">
          <li v-for="(item, idx) in history" :key="idx">
            <strong>{{ item.titre }}</strong> — {{ item.artiste }}
          </li>
          <li v-if="!history.length">Aucun titre précédent.</li>
        </ul>
      </section>

      <section v-if="!isEco && activeDrawer === 'influence'" class="drawer">
        <h3>Influencer la suite</h3>

        <label class="slider-label">
          Énergie : <strong>{{ voteEnergy }}</strong> / 5
          <input
            v-model.number="voteEnergy"
            type="range"
            min="1"
            max="5"
            step="1"
            @input="scheduleVote"
          />
        </label>

        <div class="tag-cloud">
          <button
            v-for="tag in canonicalTags"
            :key="tag"
            class="cloud-tag"
            :class="{ selected: selectedTags.includes(tag) }"
            @click="toggleTag(tag)"
          >
            {{ tag }}
          </button>
        </div>

        <p class="projection">
          {{ projectionSummary }}
        </p>
        <p v-if="voteFeedback" class="feedback">{{ voteFeedback }}</p>
      </section>
    </template>

    <audio
      ref="audioEl"
      :src="streamUrl"
      preload="none"
      @playing="handleAudioPlaying"
      @pause="handleAudioPause"
      @waiting="handleAudioBuffering"
      @stalled="handleAudioBuffering"
      @error="handleAudioFailure"
      @ended="handleAudioFailure"
    />
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref } from "vue";
import AdminConsole from "./components/AdminConsole.vue";

const apiBase =
  import.meta.env.VITE_API_URL ||
  `http://${window.location.hostname}:8080/api/v1`;
const wsUrl =
  import.meta.env.VITE_WS_URL || `ws://${window.location.hostname}:8080/ws`;
const streamUrl =
  import.meta.env.VITE_STREAM_URL ||
  `http://${window.location.hostname}:8000/live.opus`;

const isAdminRoute = window.location.pathname.startsWith("/admin");
const isEco = ref(false);
const activeDrawer = ref(null);

const currentTrack = ref(null);
const history = ref([]);
const creneauLabel = ref("");

const audioEl = ref(null);
const isPlaying = ref(false);
const isConnecting = ref(false);
const STREAM_RECONNECT_BASE_MS = 1000;
const STREAM_RECONNECT_MAX_MS = 15000;
const STREAM_STALL_GRACE_MS = 4000;
let streamReconnectTimer = null;
const streamReconnectAttempts = ref(0);
let wantsAudioPlayback = false;

const voteEnergy = ref(3);
const selectedTags = ref([]);
const totalVotes = ref(0);
const voteFeedback = ref("");
const countdownSec = ref(30);

const canonicalTags = [
  "afro",
  "jazz",
  "fusion",
  "rock",
  "freestyle",
  "rap",
  "g-funk",
  "hyperpop",
  "reggae",
  "funk",
  "disco",
  "pop",
  "dnb",
  "breakbeat",
  "house",
  "techno",
  "sample",
  "typebeat",
  "acoustic",
  "drumless",
  "fouronthefloor",
];

const visibleTags = computed(() => {
  const raw = currentTrack.value?.tags;
  if (!raw) return [];
  return String(raw)
    .split(",")
    .map((t) => t.trim())
    .filter(Boolean)
    .slice(0, 3);
});

const projectionTags = ref([]);

const projectionSummary = computed(() => {
  const tags = projectionTags.value.length
    ? projectionTags.value.join(", ")
    : visibleTags.value.join(", ") || "dérive libre";
  return `Trajectoire estimée : ${tags}… — votez pour la dévier · ${totalVotes.value} vote(s) considéré(s)`;
});

const audioStatusLabel = computed(() => {
  if (isConnecting.value)
    return streamReconnectAttempts.value ? "RECONNEXION" : "CONNEXION";
  return isPlaying.value ? "PAUSE / EN DIRECT" : "LECTURE";
});

const countdownLabel = computed(
  () => `0:${String(countdownSec.value).padStart(2, "0")}`,
);

const isSkipping = ref(false);
const skipFeedback = ref("");

async function triggerSkip() {
  if (isSkipping.value) return;
  isSkipping.value = true;
  skipFeedback.value = "";
  try {
    const res = await fetch(`${apiBase}/master/skip`, { method: "POST" });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    if (data.status !== "skip_requested")
      throw new Error("Réponse de skip inattendue");
  } catch (err) {
    skipFeedback.value = `Erreur skip : ${err.message}`;
  } finally {
    isSkipping.value = false;
  }
}

let ws = null;
let timer = null;
let voteDebounce = null;

function toggleAudio() {
  if (!audioEl.value) return;
  if (wantsAudioPlayback) {
    wantsAudioPlayback = false;
    clearStreamReconnect();
    streamReconnectAttempts.value = 0;
    audioEl.value.pause();
    isConnecting.value = false;
    isPlaying.value = false;
  } else {
    wantsAudioPlayback = true;
    streamReconnectAttempts.value = 0;
    isConnecting.value = true;
    audioEl.value.play().catch(() => {
      scheduleStreamReconnect();
    });
  }
}

function clearStreamReconnect() {
  if (streamReconnectTimer !== null) {
    clearTimeout(streamReconnectTimer);
    streamReconnectTimer = null;
  }
}

function nextStreamReconnectDelay() {
  return Math.min(
    STREAM_RECONNECT_BASE_MS * 2 ** streamReconnectAttempts.value,
    STREAM_RECONNECT_MAX_MS,
  );
}

function scheduleStreamReconnect(delayMs = nextStreamReconnectDelay()) {
  if (!wantsAudioPlayback || streamReconnectTimer !== null) return;
  isConnecting.value = true;
  streamReconnectTimer = setTimeout(async () => {
    streamReconnectTimer = null;
    const audio = audioEl.value;
    if (!wantsAudioPlayback || !audio) return;

    streamReconnectAttempts.value += 1;
    audio.load();
    try {
      await audio.play();
    } catch {
      scheduleStreamReconnect();
      return;
    }

    if (wantsAudioPlayback && !isPlaying.value)
      scheduleStreamReconnect(nextStreamReconnectDelay());
  }, delayMs);
}

function handleAudioBuffering() {
  if (!wantsAudioPlayback) return;
  isConnecting.value = true;
  scheduleStreamReconnect(
    Math.max(STREAM_STALL_GRACE_MS, nextStreamReconnectDelay()),
  );
}

function handleAudioFailure() {
  scheduleStreamReconnect();
}

function handleAudioPlaying() {
  clearStreamReconnect();
  streamReconnectAttempts.value = 0;
  isConnecting.value = false;
  isPlaying.value = true;
}

function handleAudioPause() {
  isPlaying.value = false;
  if (!wantsAudioPlayback) isConnecting.value = false;
}

function toggleTag(tag) {
  const idx = selectedTags.value.indexOf(tag);
  if (idx >= 0) {
    selectedTags.value.splice(idx, 1);
  } else if (selectedTags.value.length < 3) {
    selectedTags.value.push(tag);
  }
  scheduleVote();
}

function scheduleVote() {
  clearTimeout(voteDebounce);
  voteDebounce = setTimeout(sendVote, 300);
}

async function sendVote() {
  try {
    const res = await fetch(`${apiBase}/votes`, {
      method: "POST",
      credentials: "include",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        energie: voteEnergy.value,
        tags: selectedTags.value,
      }),
    });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    totalVotes.value = data.total_votes ?? 0;
    voteFeedback.value = `Vote pris en compte (énergie moy. ${data.target_energy})`;
  } catch (err) {
    voteFeedback.value = `Erreur vote : ${err.message}`;
  }
}

async function fetchNowPlaying() {
  try {
    const res = await fetch(`${apiBase}/now-playing`);
    if (!res.ok) return;
    applyPayload(await res.json());
  } catch {
    // silence
  }
}

function connectWs() {
  try {
    ws = new WebSocket(wsUrl);
    ws.onmessage = (event) => {
      try {
        applyPayload(JSON.parse(event.data));
      } catch {
        // silence
      }
    };
  } catch {
    // silence
  }
}

function applyPayload(data) {
  const next = data.current || data.track || null;
  if (next && next.id !== currentTrack.value?.id) {
    voteEnergy.value = 3;
    selectedTags.value = [];
    voteFeedback.value = "";
    skipFeedback.value = "";
    countdownSec.value = 30;
  }
  if (next) currentTrack.value = next;
  if (data.history || data.previous)
    history.value = data.history || data.previous;
  if (data.projection_tags) projectionTags.value = data.projection_tags;
  if (typeof data.votes_consideres === "number")
    totalVotes.value = data.votes_consideres;
  if (data.creneau_actif?.actif) {
    const focus = (data.creneau_actif.focus_tags || []).join(", ");
    creneauLabel.value = `Créneau dédié · ${data.creneau_actif.raison}${focus ? ` · Focus : ${focus}` : ""}`;
  } else {
    creneauLabel.value = "";
  }
}

onMounted(() => {
  if (isAdminRoute) return;
  fetchNowPlaying();
  connectWs();
  timer = setInterval(() => {
    countdownSec.value = countdownSec.value > 0 ? countdownSec.value - 1 : 30;
  }, 1000);
});

onBeforeUnmount(() => {
  clearInterval(timer);
  clearTimeout(voteDebounce);
  wantsAudioPlayback = false;
  clearStreamReconnect();
  audioEl.value?.pause();
  if (ws) ws.close();
});
</script>

<style scoped>
.app-shell {
  min-height: 100vh;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  background: #000000;
  color: #f4e4c1;
  font-family:
    ui-monospace,
    "Cascadia Mono",
    "DejaVu Sans Mono",
    monospace;
  padding: 0;
  box-sizing: border-box;
  font-variant-numeric: tabular-nums;
}
.top-bar,
.bottom-bar {
  display: flex;
  justify-content: space-between;
  align-items: stretch;
  border-bottom: 2px solid #f4e4c1;
}
.bottom-bar {
  border-bottom: none;
  border-top: 2px solid #f4e4c1;
}
.brand {
  font-weight: 800;
  letter-spacing: 0.16em;
  padding: 0.9rem 1.25rem;
  display: flex;
  align-items: center;
}
.top-actions {
  display: flex;
}
.pill,
.drawer-btn,
.play-btn,
.cloud-tag {
  border: none;
  border-left: 1px solid #f4e4c1;
  background: #000000;
  color: #f4e4c1;
  border-radius: 0;
  padding: 0.85rem 1.15rem;
  cursor: pointer;
  text-decoration: none;
  font-family: inherit;
  font-size: 0.82rem;
  font-weight: 700;
  letter-spacing: 0.08em;
  text-transform: uppercase;
}
.pill.active,
.drawer-btn.active {
  background: #f4e4c1;
  color: #000000;
}
.drawer-btn {
  flex: 1;
  text-align: left;
  border-left: none;
}
.drawer-btn + .drawer-btn {
  border-left: 2px solid #f4e4c1;
}
.center-stage {
  text-align: left;
  width: 100%;
  max-width: 960px;
  margin: auto 0;
  padding: 2.5rem 1.5rem;
}
.creneau-banner {
  display: inline-block;
  font-size: 0.78rem;
  font-weight: 700;
  letter-spacing: 0.08em;
  text-transform: uppercase;
  color: #000000;
  background: #e02418;
  padding: 0.25rem 0.6rem;
  margin: 0 0 1.25rem;
}
.track-title {
  font-family:
    system-ui,
    -apple-system,
    "Helvetica Neue",
    Arial,
    sans-serif;
  font-size: clamp(2.1rem, 6.5vw, 4.75rem);
  font-weight: 800;
  letter-spacing: -0.03em;
  margin: 0;
  line-height: 0.98;
  text-transform: uppercase;
}
.track-artist {
  font-family:
    system-ui,
    -apple-system,
    "Helvetica Neue",
    Arial,
    sans-serif;
  font-size: clamp(1.05rem, 2.4vw, 1.65rem);
  font-weight: 600;
  color: #f4e4c1;
  margin: 0.65rem 0 1.5rem;
  padding-bottom: 1rem;
  border-bottom: 2px solid #f4e4c1;
}
.tags-row {
  display: flex;
  justify-content: flex-start;
  gap: 0.5rem;
  flex-wrap: wrap;
  margin-bottom: 1rem;
}
.tag-pill {
  border: 1px solid #f4e4c1;
  border-radius: 0;
  padding: 0.25rem 0.6rem;
  font-size: 0.75rem;
  font-weight: 700;
  letter-spacing: 0.08em;
  text-transform: uppercase;
  color: #f4e4c1;
}
.credit-line {
  font-size: 0.8rem;
  letter-spacing: 0.06em;
  color: #f4e4c1;
  margin: 0 0 1.75rem;
}
.play-btn {
  border: 2px solid #f4e4c1;
  padding: 0.9rem 2rem;
  font-size: 0.95rem;
  font-weight: 800;
  background: #f4e4c1;
  color: #000000;
}
.play-btn.playing {
  background: #e02418;
  border-color: #e02418;
  color: #000000;
}
.eco-footer {
  justify-content: flex-start;
  padding: 0.85rem 1.25rem;
  color: #f4e4c1;
  font-size: 0.78rem;
  letter-spacing: 0.08em;
}
.skip-pill {
  background: #e02418;
  border-left: 1px solid #f4e4c1;
  color: #000000;
  font-weight: 800;
}
.skip-pill:disabled {
  background: #000000;
  color: #e02418;
  cursor: wait;
}
.skip-feedback {
  margin-top: 1rem;
  color: #e02418;
}
.drawer {
  margin: 0 1.25rem 1.25rem;
  width: calc(100% - 2.5rem);
  max-width: 920px;
  background: #000000;
  border: 2px solid #f4e4c1;
  border-radius: 0;
  padding: 1.25rem;
}
.drawer h3 {
  margin: 0 0 1rem;
  font-size: 0.9rem;
  letter-spacing: 0.1em;
  text-transform: uppercase;
  border-bottom: 1px solid #f4e4c1;
  padding-bottom: 0.5rem;
}
.menu-text {
  font-size: 0.85rem;
  line-height: 1.5;
  margin: 0 0 1rem;
}
.menu-links .pill {
  display: inline-block;
  border: 1px solid #f4e4c1;
}
.slider-label {
  display: flex;
  flex-direction: column;
  gap: 0.5rem;
  margin-bottom: 1rem;
  font-size: 0.82rem;
  text-transform: uppercase;
  letter-spacing: 0.06em;
}
.slider-label input[type="range"] {
  -webkit-appearance: none;
  appearance: none;
  width: 100%;
  height: 4px;
  background: #f4e4c1;
  outline: none;
  border-radius: 0;
}
.slider-label input[type="range"]::-webkit-slider-thumb {
  -webkit-appearance: none;
  appearance: none;
  width: 18px;
  height: 18px;
  background: #e02418;
  border: 2px solid #f4e4c1;
  border-radius: 0;
  cursor: pointer;
}
.slider-label input[type="range"]::-moz-range-thumb {
  width: 18px;
  height: 18px;
  background: #e02418;
  border: 2px solid #f4e4c1;
  border-radius: 0;
  cursor: pointer;
}
.tag-cloud {
  display: flex;
  flex-wrap: wrap;
  gap: 0.4rem;
  margin-bottom: 1rem;
}
.cloud-tag {
  border: 1px solid #f4e4c1;
  padding: 0.4rem 0.65rem;
  font-size: 0.75rem;
}
.cloud-tag.selected {
  background: #e02418;
  color: #000000;
  border-color: #e02418;
}
.projection {
  font-size: 0.82rem;
  line-height: 1.45;
  color: #f4e4c1;
  border-left: 4px solid #e02418;
  padding-left: 0.75rem;
}
.stage-projection {
  margin: -0.75rem 0 1.5rem;
}
.feedback {
  font-size: 0.8rem;
  color: #e02418;
  margin-top: 0.5rem;
}
.history-list {
  list-style: none;
  padding: 0;
  margin: 0.5rem 0 0;
  display: flex;
  flex-direction: column;
  gap: 0.5rem;
  font-size: 0.85rem;
}
</style>
