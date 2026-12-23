<template>
  <div class="app-shell" :class="{ eco: isEco }">
    <AdminConsole v-if="isAdminRoute" />

    <main v-else-if="betaLocked" class="center-stage beta-gate">
      <h1 class="track-title">RADIO-ZERO</h1>
      <form class="gate-form" @submit.prevent="submitBetaPassword()">
        <input
          v-model="betaPassword"
          type="password"
          class="gate-input"
          placeholder="MOT DE PASSE"
          autocomplete="current-password"
          autofocus
        />
        <button type="submit" class="play-btn">ENTRER</button>
      </form>
      <p v-if="betaError" class="feedback">{{ betaError }}</p>
    </main>

    <template v-else-if="betaChecked">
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

        <p v-if="visibleTags.length" class="tags-line">
          {{ visibleTags.join(" · ") }}
        </p>

        <p v-if="contributorLabel" class="credit-line">
          PROPOSE PAR {{ contributorLabel }}
        </p>

        <div v-if="arcTrajectoryLine || publicVoteLine" class="projection stage-projection">
          <p v-if="arcTrajectoryLine" class="projection-line">{{ arcTrajectoryLine }}</p>
          <p v-if="publicVoteLine" class="projection-line">{{ publicVoteLine }}</p>
        </div>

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
          INFLUENCER
        </button>
      </footer>

      <section v-if="activeDrawer === 'menu'" class="drawer">
        <h3>Comment ça marche ?</h3>
        <p class="menu-text">
          Webradio participative 12h–00h : utilise <strong>INFLUENCER</strong> pour
          voter sur l'énergie (-1 ou +1, une fois par titre) et proposer des tags.
        </p>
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
        <div class="drawer-header">
          <h3>Influencer la suite</h3>
          <div v-if="voteRemainingSec > 0" class="vote-meta">
            <span class="vote-ttl">{{ voteTtlLabel }}</span>
            <button type="button" class="clear-vote-btn" @click="clearMyVote">
              EFFACER
            </button>
          </div>
        </div>

        <div class="energy-control">
          <span class="energy-label">Énergie</span>
          <div class="energy-stepper">
            <button
              type="button"
              class="energy-btn"
              :class="{ locked: voteEnergy === 2, 'locked-other': voteEnergy === 4 }"
              :disabled="voteEnergy !== 3"
              @click="adjustEnergy(-1)"
            >
              -1
            </button>
            <button
              type="button"
              class="energy-btn"
              :class="{ locked: voteEnergy === 4, 'locked-other': voteEnergy === 2 }"
              :disabled="voteEnergy !== 3"
              @click="adjustEnergy(1)"
            >
              +1
            </button>
          </div>
        </div>

        <div class="tag-cloud">
          <button
            v-for="tag in displayedInfluenceTags"
            :key="tag"
            class="cloud-tag"
            :class="{ selected: selectedTags.includes(tag) }"
            @click="toggleTag(tag)"
          >
            {{ tag }}
          </button>
          <button
            type="button"
            class="cloud-tag cloud-toggle"
            @click="showAllTags = !showAllTags"
          >
            {{ showAllTags ? "- REDUIRE" : "+ TOUS LES TAGS" }}
          </button>
        </div>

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

const apiBase = import.meta.env.VITE_API_URL || "/api/v1";
const wsUrl =
  import.meta.env.VITE_WS_URL ||
  `${window.location.protocol === "https:" ? "wss" : "ws"}://${window.location.host}/ws`;
const streamUrl = import.meta.env.VITE_STREAM_URL || "/live.opus";

const isAdminRoute = window.location.pathname.startsWith("/admin");
const betaChecked = ref(false);
const betaLocked = ref(false);
const betaPassword = ref("");
const betaError = ref("");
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
const STREAM_STALL_GRACE_MS = 7000;
let streamReconnectTimer = null;
const streamReconnectAttempts = ref(0);
let wantsAudioPlayback = false;

const voteEnergy = ref(3);
const selectedTags = ref([]);
const showAllTags = ref(false);
const totalVotes = ref(0);
const voteFeedback = ref("");
const voteRemainingSec = ref(0);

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

const contributorLabel = computed(() => {
  const author = String(currentTrack.value?.propose_par || "").trim();
  if (!author || author.toUpperCase() === "RADIO-ZERO") return "";
  return author;
});

const projectionTags = ref([]);
const arcTags = ref([]);
const audienceTags = ref([]);
const audienceEnergyDelta = ref(null);

const displayedInfluenceTags = computed(() => {
  if (showAllTags.value) return canonicalTags;
  const prioritized = [];
  const addUnique = (tag) => {
    const normalized = String(tag || "").trim().toLowerCase();
    if (canonicalTags.includes(normalized) && !prioritized.includes(normalized)) {
      prioritized.push(normalized);
    }
  };
  for (const tag of visibleTags.value) addUnique(tag);
  for (const tag of selectedTags.value) addUnique(tag);
  for (const tag of audienceTags.value) addUnique(tag);
  for (const tag of arcTags.value) addUnique(tag);
  for (const tag of canonicalTags) {
    if (prioritized.length >= 8) break;
    addUnique(tag);
  }
  return prioritized;
});

const arcTrajectoryLine = computed(() => {
  const tags = arcTags.value.length ? arcTags.value : projectionTags.value;
  if (!tags.length) return "";
  return `TRAJECTOIRE : ${tags.join(" · ")}`;
});

const publicVoteLine = computed(() => {
  const count = totalVotes.value;
  if (!count) return "";
  const voteLabel = count > 1 ? `${count} VOTES` : `${count} VOTE`;
  const parts = [...audienceTags.value];
  if (typeof audienceEnergyDelta.value === "number" && audienceEnergyDelta.value !== 0) {
    const sign = audienceEnergyDelta.value > 0 ? "+" : "";
    parts.push(`${sign}${audienceEnergyDelta.value}`);
  }
  return parts.length
    ? `PUBLIC (${voteLabel}) : ${parts.join(" · ")}`
    : `PUBLIC (${voteLabel})`;
});

const audioStatusLabel = computed(() => {
  if (isConnecting.value)
    return streamReconnectAttempts.value ? "RECONNEXION" : "CONNEXION";
  return isPlaying.value ? "PAUSE / EN DIRECT" : "LECTURE";
});

const voteTtlLabel = computed(() => {
  if (voteRemainingSec.value <= 0) return "";
  const mins = Math.ceil(voteRemainingSec.value / 60);
  return `ACTIF · ${mins} MIN`;
});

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
    setTimeout(fetchNowPlaying, 1500);
    setTimeout(fetchNowPlaying, 3500);
  } catch (err) {
    skipFeedback.value = `Erreur skip : ${err.message}`;
  } finally {
    isSkipping.value = false;
  }
}

let ws = null;
let wsReconnectTimer = null;
let nowPlayingPollTimer = null;
let voteDebounce = null;
let voteTtlTimer = null;
let isUnmounting = false;

function freshStreamUrl() {
  const separator = streamUrl.includes("?") ? "&" : "?";
  return `${streamUrl}${separator}t=${Date.now()}`;
}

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
    audioEl.value.src = freshStreamUrl();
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
    audio.src = freshStreamUrl();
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

function adjustEnergy(delta) {
  if (voteEnergy.value !== 3) return;
  voteEnergy.value = delta < 0 ? 2 : 4;
  scheduleVote();
}

function toggleTag(tag) {
  const idx = selectedTags.value.indexOf(tag);
  if (idx >= 0) {
    selectedTags.value.splice(idx, 1);
  } else {
    selectedTags.value.push(tag);
  }
  scheduleVote();
}

function scheduleVote() {
  clearTimeout(voteDebounce);
  voteDebounce = setTimeout(sendVote, 300);
}

function scheduleVoteExpiration(ttlSec = 600) {
  clearInterval(voteTtlTimer);
  voteRemainingSec.value = Math.max(0, Math.round(ttlSec));
  if (voteRemainingSec.value <= 0) return;
  voteTtlTimer = setInterval(() => {
    if (voteRemainingSec.value > 1) {
      voteRemainingSec.value -= 1;
    } else {
      clearInterval(voteTtlTimer);
      voteRemainingSec.value = 0;
      voteEnergy.value = 3;
      selectedTags.value = [];
      voteFeedback.value = "";
    }
  }, 1000);
}

async function clearMyVote() {
  clearTimeout(voteDebounce);
  clearInterval(voteTtlTimer);
  voteRemainingSec.value = 0;
  voteEnergy.value = 3;
  selectedTags.value = [];
  voteFeedback.value = "";
  try {
    const res = await fetch(`${apiBase}/votes/me`, {
      method: "DELETE",
      credentials: "include",
    });
    if (res.ok) {
      const data = await res.json();
      totalVotes.value = data.total_votes ?? 0;
    }
  } catch {
    // silence
  }
}

async function fetchMyVote() {
  try {
    const res = await fetch(`${apiBase}/votes/me`, { credentials: "include" });
    if (!res.ok) return;
    const data = await res.json();
    if (data.ttl_sec > 0) {
      voteEnergy.value = data.energie === 2 || data.energie === 4 ? data.energie : 3;
      selectedTags.value = Array.isArray(data.tags) ? data.tags : [];
      scheduleVoteExpiration(data.ttl_sec);
    } else {
      clearInterval(voteTtlTimer);
      voteRemainingSec.value = 0;
      voteEnergy.value = 3;
      selectedTags.value = [];
    }
  } catch {
    // silence
  }
}

async function sendVote() {
  const sentEnergy = voteEnergy.value;
  try {
    const res = await fetch(`${apiBase}/votes`, {
      method: "POST",
      credentials: "include",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        energie: sentEnergy === 3 ? null : sentEnergy,
        tags: selectedTags.value,
        track_id: currentTrack.value?.id ?? null,
      }),
    });
    if (!res.ok) {
      if (res.status === 409) {
        fetchMyVote();
        fetchNowPlaying();
      } else if (sentEnergy !== 3) {
        voteEnergy.value = 3;
      }
      throw new Error(`HTTP ${res.status}`);
    }
    const data = await res.json();
    totalVotes.value = data.total_votes ?? 0;
    voteFeedback.value = "";
    if (sentEnergy !== 3 || selectedTags.value.length > 0) {
      scheduleVoteExpiration(600);
    } else {
      clearInterval(voteTtlTimer);
      voteRemainingSec.value = 0;
    }
  } catch (err) {
    if (!(err instanceof Error && err.message.startsWith("HTTP ")) && sentEnergy !== 3) {
      voteEnergy.value = 3;
    }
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

function scheduleWsReconnect() {
  if (isUnmounting || wsReconnectTimer) return;
  wsReconnectTimer = setTimeout(() => {
    wsReconnectTimer = null;
    fetchNowPlaying();
    connectWs();
  }, 2000);
}

function connectWs() {
  if (isUnmounting) return;
  try {
    ws = new WebSocket(wsUrl);
    ws.onmessage = (event) => {
      try {
        applyPayload(JSON.parse(event.data));
      } catch {
        // silence
      }
    };
    ws.onclose = () => {
      ws = null;
      scheduleWsReconnect();
    };
    ws.onerror = () => {
      if (ws) ws.close();
    };
  } catch {
    scheduleWsReconnect();
  }
}

function applyPayload(data) {
  const next = data.current || data.track || null;
  if (next && next.id !== currentTrack.value?.id) {
    voteFeedback.value = "";
  }
  if (next) currentTrack.value = next;
  if (data.history || data.previous)
    history.value = data.history || data.previous;
  if (Array.isArray(data.projection_tags)) projectionTags.value = data.projection_tags;
  if (Array.isArray(data.arc_tags)) arcTags.value = data.arc_tags;
  if (Array.isArray(data.audience_tags)) audienceTags.value = data.audience_tags;
  if (data.audience_energy_delta !== undefined)
    audienceEnergyDelta.value = data.audience_energy_delta;
  if (typeof data.votes_consideres === "number")
    totalVotes.value = data.votes_consideres;
  if (data.creneau_actif?.actif) {
    const focus = (data.creneau_actif.focus_tags || []).join(", ");
    creneauLabel.value = `Créneau dédié · ${data.creneau_actif.raison}${focus ? ` · Focus : ${focus}` : ""}`;
  } else {
    creneauLabel.value = "";
  }
}

function handleVisibilityChange() {
  if (document.visibilityState === "visible") {
    fetchNowPlaying();
    if (!ws || ws.readyState === WebSocket.CLOSED) {
      connectWs();
    }
  }
}

function handleNetworkOnline() {
  if (wantsAudioPlayback && !isPlaying.value) {
    clearStreamReconnect();
    streamReconnectAttempts.value = 0;
    scheduleStreamReconnect(0);
  }
}

let pollTicks = 0;

function startRadioLoop() {
  fetchNowPlaying();
  fetchMyVote();
  connectWs();
  document.addEventListener("visibilitychange", handleVisibilityChange);
  window.addEventListener("online", handleNetworkOnline);
  nowPlayingPollTimer = setInterval(() => {
    pollTicks += 1;
    if (ws && ws.readyState === WebSocket.OPEN && pollTicks % 6 !== 0) {
      return;
    }
    fetchNowPlaying();
  }, 5000);
}

async function submitBetaPassword(candidate = betaPassword.value) {
  betaError.value = "";
  try {
    const res = await fetch(`${apiBase}/beta/unlock`, {
      method: "POST",
      credentials: "include",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ password: candidate }),
    });
    if (!res.ok) {
      betaError.value = "MOT DE PASSE INCORRECT";
      return false;
    }
    betaLocked.value = false;
    betaChecked.value = true;
    startRadioLoop();
    return true;
  } catch {
    betaError.value = "ERREUR CONNEXION";
    return false;
  }
}

async function initBetaGate() {
  const params = new URLSearchParams(window.location.search);
  const urlCode = params.get("k") || params.get("pass");
  if (urlCode) {
    params.delete("k");
    params.delete("pass");
    const cleanQuery = params.toString();
    const cleanUrl = `${window.location.pathname}${cleanQuery ? `?${cleanQuery}` : ""}`;
    window.history.replaceState({}, "", cleanUrl);
    if (await submitBetaPassword(urlCode)) return;
  }
  try {
    const res = await fetch(`${apiBase}/beta/status`, { credentials: "include" });
    if (res.ok) {
      const data = await res.json();
      if (data.required) {
        betaLocked.value = true;
        betaChecked.value = true;
        return;
      }
    }
  } catch {
    // repli direct si statut indisponible
  }
  betaLocked.value = false;
  betaChecked.value = true;
  startRadioLoop();
}

onMounted(() => {
  if (isAdminRoute) return;
  initBetaGate();
});

onBeforeUnmount(() => {
  isUnmounting = true;
  document.removeEventListener("visibilitychange", handleVisibilityChange);
  window.removeEventListener("online", handleNetworkOnline);
  clearInterval(nowPlayingPollTimer);
  clearTimeout(wsReconnectTimer);
  clearTimeout(voteDebounce);
  clearInterval(voteTtlTimer);
  wantsAudioPlayback = false;
  clearStreamReconnect();
  audioEl.value?.pause();
  if (ws) ws.close();
});
</script>

<style scoped>
.app-shell {
  min-height: 100vh;
  min-height: 100dvh;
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
  overflow-x: hidden;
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
  font-size: clamp(1rem, 2.2vw, 1.2rem);
  letter-spacing: 0.16em;
  padding: 0.9rem clamp(0.85rem, 3vw, 1.5rem);
  display: flex;
  align-items: center;
}
.top-actions {
  display: flex;
  flex-wrap: wrap;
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
  padding: 0.85rem clamp(0.75rem, 2.2vw, 1.25rem);
  cursor: pointer;
  text-decoration: none;
  font-family: inherit;
  font-size: clamp(0.88rem, 2vw, 1rem);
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
  min-width: 0;
  text-align: left;
  border-left: none;
  font-size: clamp(0.95rem, 2.2vw, 1.12rem);
  padding: 1rem clamp(0.85rem, 3vw, 1.5rem);
}
.drawer-btn + .drawer-btn {
  border-left: 2px solid #f4e4c1;
}
.center-stage {
  text-align: left;
  width: 100%;
  max-width: 1120px;
  margin: auto 0;
  padding: clamp(1.5rem, 4.5vw, 3.25rem) clamp(1rem, 4vw, 2.5rem);
}
.creneau-banner {
  display: inline-block;
  font-size: clamp(0.88rem, 2vw, 1rem);
  font-weight: 700;
  letter-spacing: 0.08em;
  text-transform: uppercase;
  color: #000000;
  background: #e02418;
  padding: 0.35rem 0.7rem;
  margin: 0 0 1.25rem;
}
.track-title {
  font-family:
    system-ui,
    -apple-system,
    "Helvetica Neue",
    Arial,
    sans-serif;
  font-size: clamp(2.25rem, 6.8vw, 5.4rem);
  font-weight: 800;
  letter-spacing: -0.03em;
  margin: 0;
  line-height: 0.98;
  text-transform: uppercase;
  overflow-wrap: anywhere;
}
.track-artist {
  font-family:
    system-ui,
    -apple-system,
    "Helvetica Neue",
    Arial,
    sans-serif;
  font-size: clamp(1.25rem, 2.8vw, 1.95rem);
  font-weight: 600;
  color: #f4e4c1;
  margin: 0.75rem 0 1.5rem;
  padding-bottom: 1rem;
  border-bottom: 2px solid #f4e4c1;
  overflow-wrap: anywhere;
}
.tags-line {
  font-size: clamp(0.92rem, 2.1vw, 1.08rem);
  font-weight: 700;
  letter-spacing: 0.1em;
  text-transform: uppercase;
  color: #f4e4c1;
  margin: 0 0 1.25rem;
}
.credit-line {
  font-size: clamp(0.92rem, 2vw, 1.05rem);
  letter-spacing: 0.06em;
  color: #f4e4c1;
  margin: 0 0 1.25rem;
}
.play-btn {
  border: 2px solid #f4e4c1;
  margin-top: 0.5rem;
  padding: 1rem 2.35rem;
  font-size: clamp(1.05rem, 2.2vw, 1.18rem);
  font-weight: 800;
  background: #f4e4c1;
  color: #000000;
}
.play-btn.playing {
  background: #e02418;
  border-color: #e02418;
  color: #000000;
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
.gate-form {
  display: flex;
  flex-wrap: wrap;
  gap: 0.75rem;
  margin-top: 1.75rem;
  align-items: stretch;
}
.gate-input {
  flex: 1 1 220px;
  min-width: 0;
  padding: 0.95rem 1.1rem;
  border: 2px solid #f4e4c1;
  border-radius: 0;
  background: #000000;
  color: #f4e4c1;
  font-family: inherit;
  font-size: clamp(1rem, 2.2vw, 1.15rem);
  letter-spacing: 0.08em;
}
.gate-form .play-btn {
  margin-top: 0;
}
.drawer {
  margin: 0 clamp(0.75rem, 3.5vw, 2.5rem) clamp(0.9rem, 3vw, 1.5rem);
  width: calc(100% - 2 * clamp(0.75rem, 3.5vw, 2.5rem));
  max-width: 1040px;
  background: #000000;
  border: 2px solid #f4e4c1;
  border-radius: 0;
  padding: clamp(1.1rem, 3vw, 1.75rem);
  overflow-wrap: anywhere;
}
.drawer h3 {
  margin: 0 0 1.15rem;
  font-size: clamp(1.1rem, 2.4vw, 1.32rem);
  letter-spacing: 0.1em;
  text-transform: uppercase;
  border-bottom: 1px solid #f4e4c1;
  padding-bottom: 0.6rem;
}
.drawer-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 0.75rem;
  flex-wrap: wrap;
  border-bottom: 1px solid #f4e4c1;
  padding-bottom: 0.6rem;
  margin-bottom: 1.15rem;
}
.drawer-header h3 {
  margin: 0;
  border-bottom: none;
  padding-bottom: 0;
}
.vote-meta {
  display: flex;
  align-items: center;
  gap: 0.65rem;
}
.vote-ttl {
  font-size: clamp(0.82rem, 1.8vw, 0.94rem);
  font-weight: 700;
  letter-spacing: 0.08em;
  color: #e02418;
}
.clear-vote-btn {
  border: 1px solid #f4e4c1;
  border-radius: 0;
  background: #000000;
  color: #f4e4c1;
  padding: 0.35rem 0.65rem;
  font-family: inherit;
  font-size: clamp(0.78rem, 1.7vw, 0.88rem);
  font-weight: 700;
  letter-spacing: 0.08em;
  cursor: pointer;
}
.clear-vote-btn:hover,
.clear-vote-btn:active {
  background: #e02418;
  border-color: #e02418;
  color: #000000;
}
.menu-text {
  font-size: clamp(1.02rem, 2.2vw, 1.16rem);
  line-height: 1.55;
  margin: 0;
}
.energy-control {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 1rem;
  flex-wrap: wrap;
  margin-bottom: 1.25rem;
}
.energy-label {
  font-size: clamp(1.02rem, 2.2vw, 1.18rem);
  font-weight: 700;
  text-transform: uppercase;
  letter-spacing: 0.08em;
}
.energy-stepper {
  display: flex;
  align-items: stretch;
  border: 1px solid #f4e4c1;
}
.energy-btn {
  min-width: 60px;
  min-height: 46px;
  padding: 0.6rem 1.1rem;
  border: none;
  border-radius: 0;
  background: #000000;
  color: #f4e4c1;
  font-family: inherit;
  font-size: clamp(1.02rem, 2.2vw, 1.18rem);
  font-weight: 800;
  cursor: pointer;
}
.energy-btn:hover:not(:disabled),
.energy-btn:active:not(:disabled) {
  background: #e02418;
  color: #000000;
}
.energy-btn:disabled {
  opacity: 0.35;
  cursor: not-allowed;
}
.energy-btn.locked:disabled {
  background: #e02418;
  color: #000000;
  opacity: 1;
}
.energy-btn.locked-other:disabled {
  background: #000000;
  color: #e02418;
  opacity: 0.55;
}
.energy-btn + .energy-btn {
  border-left: 1px solid #f4e4c1;
}
.tag-cloud {
  display: flex;
  flex-wrap: wrap;
  gap: 0.5rem;
  margin-bottom: 1.25rem;
}
.cloud-tag {
  border: 1px solid #f4e4c1;
  padding: 0.6rem 0.95rem;
  font-size: clamp(0.95rem, 2.1vw, 1.08rem);
}
.cloud-toggle {
  border-style: dashed;
}
.cloud-tag.selected {
  background: #e02418;
  color: #000000;
  border-color: #e02418;
}
.projection {
  font-size: clamp(1rem, 2.2vw, 1.16rem);
  line-height: 1.55;
  color: #f4e4c1;
  border-left: 4px solid #e02418;
  padding-left: 0.85rem;
}
.stage-projection {
  margin: 0 0 1.25rem;
}
.projection-line {
  margin: 0;
}
.projection-line + .projection-line {
  margin-top: 0.35rem;
}
.feedback {
  font-size: clamp(0.96rem, 2vw, 1.08rem);
  color: #e02418;
  margin-top: 0.65rem;
}
.history-list {
  list-style: none;
  padding: 0;
  margin: 0.5rem 0 0;
  display: flex;
  flex-direction: column;
  gap: 0.75rem;
  font-size: clamp(1.02rem, 2.2vw, 1.2rem);
  line-height: 1.45;
}
.history-list li + li {
  border-top: 1px solid #f4e4c1;
  padding-top: 0.75rem;
}
@media (max-width: 640px) {
  .top-bar {
    flex-wrap: wrap;
  }
  .brand {
    width: 100%;
    border-bottom: 1px solid #f4e4c1;
  }
  .top-actions {
    width: 100%;
  }
  .top-actions .pill {
    flex: 1;
    text-align: center;
  }
  .top-actions .pill:first-child {
    border-left: none;
  }
  .play-btn {
    width: 100%;
    text-align: center;
  }
}
</style>
