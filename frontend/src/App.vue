<template>
  <div class="app-shell" :class="{ eco: isEco }">
    <AdminConsole v-if="isAdminRoute" />
    <ReservationView v-else-if="reservationToken" :token="reservationToken" />

    <main v-else-if="betaLocked" class="center-stage beta-gate">
      <div class="beta-title-row">
        <svg
          class="beta-logo"
          viewBox="0 0 440 440"
          role="img"
          aria-label="RADIO-ZERO"
        >
          <rect width="440" height="440" fill="#000000" />
          <rect x="6" y="6" width="428" height="428" fill="none" stroke="#F4E4C1" stroke-width="12" />
          <text
            x="220"
            y="256"
            text-anchor="middle"
            fill="#F4E4C1"
            font-family="IBM Plex Mono, ui-monospace, monospace"
            font-weight="700"
            font-size="220"
          >R0</text>
          <rect x="88" y="328" width="264" height="22" fill="#E02418" />
        </svg>
        <h1 class="track-title">RADIO-ZERO</h1>
      </div>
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
          <button class="pill" @click="toggleEco">
            {{ isEco ? "FULL" : "ECO" }}
          </button>
          <button
            class="pill"
            :class="{ active: !isEco && activeDrawer === 'menu' }"
            @click="toggleMenuDrawer"
            :aria-expanded="!isEco && activeDrawer === 'menu'"
            aria-controls="menu-panel"
          >
            MENU
          </button>
        </div>
      </header>

      <MenuDrawer
        v-if="!isEco && activeDrawer === 'menu'"
        :api-base="apiBase"
        :canonical-tags="canonicalTags"
        :upcoming-slots="upcomingSlots"
        :saved-reservation="savedReservation"
        :format-slot-range="formatSlotRange"
        @reservation-saved="handleReservationSaved"
        @refresh-upcoming="refreshUpcomingAndSaved"
      />

      <main class="center-stage">
        <p v-if="creneauLabel" class="creneau-banner">{{ creneauLabel }}</p>

        <h1 class="track-title">
          {{ currentTrack?.titre || "EN ATTENTE DE FLUX" }}<span v-if="currentTrack?.musical_key" class="track-key"> ~ {{ currentTrack.musical_key }}</span>
        </h1>
        <p class="track-artist">{{ currentTrack?.artiste || "RADIO-ZERO" }}</p>

        <TrackProgress
          :track="currentTrack"
          :server-time="serverTime"
          :is-eco="isEco"
        />

        <p v-if="visibleTags.length" class="tags-line">
          {{ visibleTags.join(" · ") }}
        </p>

        <p v-if="contributorLabel" class="credit-line">
          PROPOSE PAR {{ contributorLabel }}
        </p>

        <div v-if="totalVotes > 0 && publicVoteLine" class="projection stage-projection">
          <p class="projection-line">{{ publicVoteLine }}</p>
        </div>

        <div class="stage-actions">
          <button
            class="play-btn"
            :class="{ playing: isPlaying }"
            @click="toggleAudio"
          >
            {{ audioStatusLabel }}
          </button>
          <button
            v-if="currentTrack?.can_public_skip"
            type="button"
            class="skip-public-btn"
            :disabled="skipPending"
            @click="triggerPublicSkip"
          >
            {{ skipPending ? "SKIP..." : "SKIP" }}
          </button>
        </div>
        <p v-if="skipFeedback" class="feedback">{{ skipFeedback }}</p>
      </main>

      <section v-if="!isEco && (upcomingSlots.length || savedReservation)" class="agenda-bar" aria-live="polite">
        <div class="agenda-main">
          <template v-if="upcomingSlots.length">
            <span class="agenda-label">
              AGENDA{{ upcomingSlots.length > 1 ? ` (${agendaIndex + 1}/${upcomingSlots.length})` : "" }} :
            </span>
            <span class="agenda-item">{{ currentAgendaText }}</span>
          </template>
          <span v-else class="agenda-label">AGENDA</span>
        </div>
        <a
          v-if="savedReservation"
          :href="savedReservation.capability_url"
          class="agenda-my-link"
        >
          MON CRENEAU
        </a>
      </section>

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

      <HistoryDrawer
        v-if="!isEco && activeDrawer === 'history'"
        :history="history"
      />

      <InfluenceDrawer
        v-if="!isEco && activeDrawer === 'influence'"
        :displayed-tags="displayedInfluenceTags"
        :selected-tags="selectedTags"
        :show-all-tags="showAllTags"
        :vote-feedback="voteFeedback"
        @toggle-tag="toggleTag"
        @toggle-show-all="showAllTags = !showAllTags"
      />

      <InstallPrompt
        v-if="!activeDrawer"
        :has-started-playback="hasStartedPlayback"
      />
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
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";
import AdminConsole from "./components/AdminConsole.vue";
import HistoryDrawer from "./components/HistoryDrawer.vue";
import InfluenceDrawer from "./components/InfluenceDrawer.vue";
import InstallPrompt from "./components/InstallPrompt.vue";
import MenuDrawer from "./components/MenuDrawer.vue";
import ReservationView from "./components/ReservationView.vue";
import TrackProgress from "./components/TrackProgress.vue";
import { useAudioPlayer } from "./composables/useAudioPlayer.js";

const apiBase = import.meta.env.VITE_API_URL || "/api/v1";
const wsUrl =
  import.meta.env.VITE_WS_URL ||
  `${window.location.protocol === "https:" ? "wss" : "ws"}://${window.location.host}/ws`;
const streamUrl = import.meta.env.VITE_STREAM_URL || "/live.opus";
const fallbackMp3Url = "/live.mp3";

const isAdminRoute = window.location.pathname.startsWith("/admin");
const reservationMatch = window.location.pathname.match(/^\/res\/([^/]+)$/);
const reservationToken = reservationMatch ? decodeURIComponent(reservationMatch[1]) : "";
const betaChecked = ref(false);
const betaLocked = ref(false);
const betaPassword = ref("");
const betaError = ref("");
const isEco = ref(false);
const activeDrawer = ref(null);
const hasStartedPlayback = ref(false);

const currentTrack = ref(null);
const serverTime = ref("");
const history = ref([]);
const creneauLabel = ref("");

const {
  audioEl,
  isPlaying,
  audioStatusLabel,
  toggleAudio,
  handleAudioPlaying,
  handleAudioPause,
  handleAudioBuffering,
  handleAudioFailure,
  handleNetworkOnline,
  syncMediaSession,
  setupMediaSessionHandlers,
  startAudioWatchdog,
  cleanupAudio,
} = useAudioPlayer({ streamUrl, fallbackMp3Url, currentTrack });

const selectedTags = ref([]);
const showAllTags = ref(false);
const totalVotes = ref(0);
const voteFeedback = ref("");
const voteRemainingSec = ref(0);

const skipPending = ref(false);
const skipFeedback = ref("");

const upcomingSlots = ref([]);
const agendaIndex = ref(0);
let agendaRotateTimer = null;

const currentAgendaText = computed(() => {
  if (!upcomingSlots.value.length) return "";
  const idx = agendaIndex.value % upcomingSlots.value.length;
  const slot = upcomingSlots.value[idx];
  return `${formatSlotRange(slot.debut, slot.fin)} · ${slot.pseudo} — ${slot.raison}`;
});

function loadSavedReservation() {
  try {
    const raw = localStorage.getItem("radio_my_reservation");
    if (!raw) return null;
    const parsed = JSON.parse(raw);
    if (!parsed || !parsed.fin || new Date(parsed.fin) <= new Date()) {
      localStorage.removeItem("radio_my_reservation");
      return null;
    }
    return parsed;
  } catch {
    return null;
  }
}

const savedReservation = ref(loadSavedReservation());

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
const relatedTags = ref([]);
const audienceTags = ref([]);
const audienceTagCounts = ref([]);

const displayedInfluenceTags = computed(() => {
  const ordered = [];
  const addUnique = (tag) => {
    const normalized = String(tag || "").trim().toLowerCase();
    if (canonicalTags.includes(normalized) && !ordered.includes(normalized)) {
      ordered.push(normalized);
    }
  };
  for (const tag of visibleTags.value) addUnique(tag);
  for (const tag of relatedTags.value) addUnique(tag);
  for (const tag of canonicalTags) addUnique(tag);
  return showAllTags.value ? ordered : ordered.slice(0, 8);
});

const publicVoteLine = computed(() => {
  const parts = [];
  let totalTagVotes = 0;
  if (audienceTagCounts.value.length) {
    for (const item of audienceTagCounts.value) {
      totalTagVotes += item.count || 1;
      parts.push(item.count > 1 ? `${item.tag} x${item.count}` : item.tag);
    }
  } else {
    for (const tag of audienceTags.value) {
      totalTagVotes += 1;
      parts.push(tag);
    }
  }
  const label = totalVotes.value > 1 || totalTagVotes > 1 ? "VOTES" : "VOTE";
  return parts.length ? `${label} : ${parts.join(" · ")}` : "";
});

let ws = null;
let wsReconnectTimer = null;
let nowPlayingPollTimer = null;
let voteDebounce = null;
let voteTtlTimer = null;
let isUnmounting = false;

function toggleEco() {
  isEco.value = !isEco.value;
  if (isEco.value) {
    activeDrawer.value = null;
  }
}

function toggleMenuDrawer() {
  if (isEco.value) {
    isEco.value = false;
    activeDrawer.value = "menu";
    return;
  }
  activeDrawer.value = activeDrawer.value === "menu" ? null : "menu";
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
      selectedTags.value = [];
      voteFeedback.value = "";
    }
  }, 1000);
}

async function fetchMyVote() {
  try {
    const res = await fetch(`${apiBase}/votes/me`, { credentials: "include" });
    if (!res.ok) return;
    const data = await res.json();
    if (data.ttl_sec > 0) {
      selectedTags.value = Array.isArray(data.tags) ? data.tags : [];
      scheduleVoteExpiration(data.ttl_sec);
    } else {
      clearInterval(voteTtlTimer);
      voteRemainingSec.value = 0;
      selectedTags.value = [];
    }
  } catch {
    // silence
  }
}

async function sendVote() {
  try {
    const res = await fetch(`${apiBase}/votes`, {
      method: "POST",
      credentials: "include",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        tags: selectedTags.value,
        track_id: currentTrack.value?.id ?? null,
      }),
    });
    if (!res.ok) {
      throw new Error(`HTTP ${res.status}`);
    }
    const data = await res.json();
    totalVotes.value = data.total_votes ?? 0;
    voteFeedback.value = "";
    if (selectedTags.value.length > 0) {
      scheduleVoteExpiration(600);
    } else {
      clearInterval(voteTtlTimer);
      voteRemainingSec.value = 0;
    }
  } catch (err) {
    voteFeedback.value = `Erreur vote : ${err.message}`;
  }
}

async function clearMyVote() {
  clearTimeout(voteDebounce);
  selectedTags.value = [];
  clearInterval(voteTtlTimer);
  voteRemainingSec.value = 0;
  try {
    const res = await fetch(`${apiBase}/votes/me`, {
      method: "DELETE",
      credentials: "include",
    });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    totalVotes.value = data.total_votes ?? 0;
    voteFeedback.value = "";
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

function formatSlotRange(debutIso, finIso) {
  const d = new Date(debutIso);
  const f = new Date(finIso);
  const day = d.toLocaleDateString("fr-FR", { day: "2-digit", month: "2-digit" });
  const t1 = d.toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" });
  const t2 = f.toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" });
  return `${day} ${t1}–${t2}`;
}

async function fetchUpcomingSlots() {
  try {
    const res = await fetch(`${apiBase}/creneaux/upcoming`);
    if (res.ok) {
      upcomingSlots.value = await res.json();
      if (agendaIndex.value >= upcomingSlots.value.length) {
        agendaIndex.value = 0;
      }
    }
  } catch {
    // silence
  }
}

function refreshUpcomingAndSaved() {
  savedReservation.value = loadSavedReservation();
  fetchUpcomingSlots();
}

function handleReservationSaved(saved) {
  try {
    localStorage.setItem("radio_my_reservation", JSON.stringify(saved));
  } catch {
    // ignore storage failure
  }
  savedReservation.value = saved;
}

async function triggerPublicSkip() {
  if (!currentTrack.value?.can_public_skip || skipPending.value) return;
  skipPending.value = true;
  skipFeedback.value = "";
  try {
    const res = await fetch(`${apiBase}/skip`, { method: "POST" });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      throw new Error(data.detail || `HTTP ${res.status}`);
    }
  } catch (err) {
    skipFeedback.value = `Skip impossible : ${err.message}`;
  } finally {
    skipPending.value = false;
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
  if (typeof data.server_time === "string") {
    serverTime.value = data.server_time;
  }
  const next = data.current || data.track || null;
  if (next && next.id !== currentTrack.value?.id) {
    voteFeedback.value = "";
    skipFeedback.value = "";
  }
  if (next) {
    currentTrack.value = next;
    syncMediaSession();
  }
  if (data.history || data.previous)
    history.value = data.history || data.previous;
  if (Array.isArray(data.projection_tags)) projectionTags.value = data.projection_tags;
  if (Array.isArray(data.arc_tags)) arcTags.value = data.arc_tags;
  if (Array.isArray(data.related_tags)) relatedTags.value = data.related_tags;
  if (Array.isArray(data.audience_tags)) audienceTags.value = data.audience_tags;
  if (Array.isArray(data.audience_tag_counts))
    audienceTagCounts.value = data.audience_tag_counts;
  if (typeof data.votes_consideres === "number")
    totalVotes.value = data.votes_consideres;
  if ("creneau_actif" in data) {
    if (data.creneau_actif?.actif) {
      const focus = (data.creneau_actif.focus_tags || []).join(", ");
      if (data.creneau_actif.en_cours === false && data.creneau_actif.debut) {
        const startTime = new Date(data.creneau_actif.debut).toLocaleTimeString("fr-FR", {
          hour: "2-digit",
          minute: "2-digit",
        });
        creneauLabel.value = `BIENTÔT (${startTime}) · ${data.creneau_actif.raison}${focus ? ` · Focus : ${focus}` : ""}`;
      } else {
        creneauLabel.value = `Créneau dédié · ${data.creneau_actif.raison}${focus ? ` · Focus : ${focus}` : ""}`;
      }
    } else {
      creneauLabel.value = "";
    }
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

let pollTicks = 0;

function startRadioLoop() {
  setupMediaSessionHandlers();
  startAudioWatchdog();
  fetchNowPlaying();
  fetchMyVote();
  fetchUpcomingSlots();
  connectWs();
  document.addEventListener("visibilitychange", handleVisibilityChange);
  window.addEventListener("online", handleNetworkOnline);
  nowPlayingPollTimer = setInterval(() => {
    pollTicks += 1;
    if (pollTicks % 6 === 0) {
      fetchUpcomingSlots();
    }
    if (ws && ws.readyState === WebSocket.OPEN && pollTicks % 6 !== 0) {
      return;
    }
    fetchNowPlaying();
  }, 5000);
  agendaRotateTimer = setInterval(() => {
    if (upcomingSlots.value.length > 1) {
      agendaIndex.value = (agendaIndex.value + 1) % upcomingSlots.value.length;
    }
  }, 4500);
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

watch(isPlaying, (playing) => {
  if (playing) hasStartedPlayback.value = true;
});

watch(activeDrawer, async (val) => {
  if (!val) return;
  await nextTick();
  const target =
    val === "menu"
      ? document.getElementById("menu-panel")
      : document.querySelector(".drawer:not(#menu-panel)");
  target?.scrollIntoView({ behavior: "smooth", block: "nearest" });
});

onMounted(() => {
  if (isAdminRoute || reservationToken) return;
  initBetaGate();
});

onBeforeUnmount(() => {
  isUnmounting = true;
  document.removeEventListener("visibilitychange", handleVisibilityChange);
  window.removeEventListener("online", handleNetworkOnline);
  clearInterval(nowPlayingPollTimer);
  clearInterval(agendaRotateTimer);
  clearTimeout(wsReconnectTimer);
  clearTimeout(voteDebounce);
  clearInterval(voteTtlTimer);
  cleanupAudio();
  if (ws) ws.close();
});
</script>

