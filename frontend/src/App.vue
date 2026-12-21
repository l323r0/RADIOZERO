<template>
  <div class="app-shell" :class="{ eco: isEco }">
    <AdminConsole v-if="isAdminRoute" />

    <template v-else>
      <header class="top-bar">
        <span class="brand">RADIO-ZERO</span>
        <div class="top-actions">
          <button class="pill" @click="isEco = !isEco">
            {{ isEco ? "FULL" : "ÉCO" }}
          </button>
          <button class="pill" :disabled="isSkipping" @click="triggerSkip">
            {{ isSkipping ? "SKIP…" : "⏭ SKIP" }}
          </button>
          <button
            class="pill"
            @click="activeDrawer = activeDrawer === 'menu' ? null : 'menu'"
          >
            MENU
          </button>
        </div>
      </header>

      <main class="center-stage">
        <p v-if="creneauLabel" class="creneau-banner">{{ creneauLabel }}</p>

        <h1 class="track-title">
          {{ currentTrack?.titre || "En attente de flux…" }}
        </h1>
        <p class="track-artist">{{ currentTrack?.artiste || "RADIO-ZERO" }}</p>

        <div v-if="visibleTags.length" class="tags-row">
          <span v-for="tag in visibleTags" :key="tag" class="tag-pill">{{
            tag
          }}</span>
        </div>

        <p v-if="currentTrack" class="credit-line">
          Proposé par {{ currentTrack.propose_par || "RADIO-ZERO" }}
          <template v-if="trackReason">
            · Choisi pour : {{ trackReason }}</template
          >
        </p>

        <button class="play-btn" @click="toggleAudio">
          {{ audioStatusLabel }}
        </button>
        <p v-if="skipFeedback" class="feedback skip-feedback">
          {{ skipFeedback }}
        </p>
      </main>

      <footer v-if="!isEco" class="bottom-bar">
        <button
          class="drawer-btn"
          @click="activeDrawer = activeDrawer === 'history' ? null : 'history'"
        >
          HISTORIQUE
        </button>
        <button
          class="drawer-btn"
          @click="
            activeDrawer = activeDrawer === 'influence' ? null : 'influence'
          "
        >
          INFLUENCER · {{ countdownLabel }}
        </button>
      </footer>

      <footer v-else class="bottom-bar eco-footer">
        <span>« La radio influencée par son public »</span>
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
          Trajectoire estimée :
          {{
            projectionTags.length
              ? projectionTags.join(", ")
              : visibleTags.join(", ") || "dérive libre"
          }}… — votez pour la dévier · {{ totalVotes }} vote(s) considéré(s)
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

const trackReason = computed(() => {
  if (currentTrack.value?.raison) return currentTrack.value.raison;
  if (currentTrack.value?.bpm)
    return `${Math.round(currentTrack.value.bpm)} BPM`;
  return "";
});

const audioStatusLabel = computed(() => {
  if (isConnecting.value)
    return streamReconnectAttempts.value ? "Reconnexion…" : "Connexion…";
  return isPlaying.value ? "⏸ PAUSE" : "▶ LECTURE";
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
    skipFeedback.value = "Skip demandé; attente du prochain titre.";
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
  background: #0d0d0f;
  color: #f4f4f5;
  font-family:
    system-ui,
    -apple-system,
    sans-serif;
  padding: 1rem 1.25rem;
  box-sizing: border-box;
}
.top-bar,
.bottom-bar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 0.75rem;
}
.brand {
  font-weight: 800;
  letter-spacing: 0.14em;
}
.top-actions {
  display: flex;
  gap: 0.5rem;
}
.pill,
.drawer-btn,
.play-btn,
.cloud-tag {
  border: 1px solid #3f3f46;
  background: #18181b;
  color: #f4f4f5;
  border-radius: 999px;
  padding: 0.4rem 0.85rem;
  cursor: pointer;
  text-decoration: none;
  font-size: 0.85rem;
}
.center-stage {
  text-align: center;
  max-width: 780px;
  margin: auto;
  padding: 2rem 0;
}
.creneau-banner {
  font-size: 0.85rem;
  color: #fbbf24;
  margin-bottom: 0.75rem;
}
.track-title {
  font-size: clamp(1.75rem, 5vw, 3.75rem);
  margin: 0.25rem 0;
  line-height: 1.08;
}
.track-artist {
  font-size: clamp(1rem, 2.5vw, 1.6rem);
  color: #a1a1aa;
  margin: 0.25rem 0 1rem;
}
.tags-row {
  display: flex;
  justify-content: center;
  gap: 0.5rem;
  flex-wrap: wrap;
  margin-bottom: 0.75rem;
}
.tag-pill {
  border: 1px solid #3f3f46;
  border-radius: 999px;
  padding: 0.2rem 0.65rem;
  font-size: 0.8rem;
  color: #d4d4d8;
}
.credit-line {
  font-size: 0.9rem;
  color: #a1a1aa;
  margin-bottom: 1.5rem;
}
.play-btn {
  padding: 0.7rem 1.8rem;
  font-size: 1rem;
  font-weight: 600;
  background: #f4f4f5;
  color: #0d0d0f;
}
.eco-footer {
  justify-content: center;
  color: #71717a;
  font-size: 0.85rem;
}
.skip-pill {
  background: #b91c1c;
  border-color: #ef4444;
  font-weight: 600;
}
.skip-pill:disabled {
  opacity: 0.6;
  cursor: wait;
}
.skip-feedback {
  margin-top: 1rem;
  color: #fbbf24;
}
.drawer {
  margin: 0.75rem auto 0;
  width: 100%;
  max-width: 720px;
  background: #18181b;
  border: 1px solid #27272a;
  border-radius: 12px;
  padding: 1rem;
}
.slider-label {
  display: flex;
  flex-direction: column;
  gap: 0.4rem;
  margin-bottom: 0.75rem;
}
.tag-cloud {
  display: flex;
  flex-wrap: wrap;
  gap: 0.4rem;
  margin-bottom: 0.75rem;
}
.cloud-tag.selected {
  background: #f4f4f5;
  color: #0d0d0f;
  border-color: #f4f4f5;
}
.projection {
  font-size: 0.88rem;
  color: #d4d4d8;
}
.feedback {
  font-size: 0.85rem;
  color: #93c5fd;
  margin-top: 0.35rem;
}
.history-list {
  list-style: none;
  padding: 0;
  margin: 0.5rem 0 0;
  display: flex;
  flex-direction: column;
  gap: 0.4rem;
  font-size: 0.9rem;
}
</style>
